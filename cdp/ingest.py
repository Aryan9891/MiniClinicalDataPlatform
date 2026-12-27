"""CSV ingestion, normalisation, validation, and privacy-protected SQLite store creation."""

from __future__ import annotations

import csv
import json
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from cdp.privacy import load_or_create_key, patient_shift_days, pseudonymise_id, shift_iso_date

ISO_DATE_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?)?$"
)
DOSE_FORM_RE = re.compile(
    r"^(?:\d+(?:\.\d+)?\s*HR\s+)?(.+?)(?:\s+\d+(?:\.\d+)?\s*(?:MG|MCG|G|ML|UNT|ACTUAT).*)$",
    re.IGNORECASE,
)

# Expected canonical units for key labs (extensible)
CANONICAL_LAB_UNITS: dict[str, str] = {
    "4548-4": "%",  # Hemoglobin A1c
}


@dataclass
class IngestStats:
    """Aggregate counts of processed, accepted, and rejected rows (no PII)."""

    rows_read: dict[str, int] = field(default_factory=dict)
    rows_loaded: dict[str, int] = field(default_factory=dict)
    rule_counts: Counter[str] = field(default_factory=Counter)
    excluded_diabetes_codes: list[dict[str, object]] = field(default_factory=list)
    metformin_variants: list[dict[str, object]] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "rows_read": self.rows_read,
            "rows_loaded": self.rows_loaded,
            "rule_counts": dict(self.rule_counts),
            "excluded_diabetes_codes": self.excluded_diabetes_codes,
            "metformin_variants": self.metformin_variants,
        }


def parse_calendar_date(raw: str | None) -> str | None:
    """Extract YYYY-MM-DD as written without timezone conversion; None if blank."""
    if raw is None or not raw.strip():
        return None
    m = ISO_DATE_RE.match(raw.strip())
    if not m:
        raise ValueError(f"Unrecognised date format (len={len(raw.strip())})")
    iso = m.group(1)
    date.fromisoformat(iso)  # validates real calendar date (e.g. rejects 2020-02-30)
    return iso


def normalise_generic_drug(description: str) -> str:
    """Normalise a medication description to a lowercase generic drug name."""
    desc = " ".join((description or "").split()).strip()
    if not desc:
        return ""
    if "metformin" in desc.lower():
        return "metformin"
    m = DOSE_FORM_RE.match(desc)
    base = m.group(1) if m else desc
    return base.lower().strip()


def compute_age_years(birth_iso: str, event_iso: str) -> int:
    """Completed years between birth_iso and event_iso."""
    b = date.fromisoformat(birth_iso)
    e = date.fromisoformat(event_iso)
    return (e.year - b.year) - ((e.month, e.day) < (b.month, b.day))


def _init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        PRAGMA journal_mode = WAL;
        PRAGMA synchronous = NORMAL;

        DROP TABLE IF EXISTS observations;
        DROP TABLE IF EXISTS medications;
        DROP TABLE IF EXISTS conditions;
        DROP TABLE IF EXISTS patients;

        CREATE TABLE patients (
            patient_id TEXT PRIMARY KEY,
            birthdate TEXT NOT NULL,
            deathdate TEXT,
            gender TEXT,
            state TEXT
        );

        CREATE TABLE conditions (
            patient_id TEXT NOT NULL,
            encounter_id TEXT,
            start_date TEXT NOT NULL,
            stop_date TEXT,
            code TEXT NOT NULL,
            description TEXT NOT NULL
        );

        CREATE TABLE medications (
            patient_id TEXT NOT NULL,
            encounter_id TEXT,
            start_date TEXT NOT NULL,
            stop_date TEXT,
            code TEXT NOT NULL,
            description TEXT NOT NULL,
            generic_name TEXT NOT NULL
        );

        CREATE TABLE observations (
            patient_id TEXT NOT NULL,
            encounter_id TEXT,
            obs_date TEXT NOT NULL,
            code TEXT NOT NULL,
            description TEXT NOT NULL,
            value_text TEXT,
            value_num REAL,
            units TEXT,
            obs_type TEXT
        );
        """
    )


def _create_indexes(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE INDEX idx_cond_patient ON conditions(patient_id);
        CREATE INDEX idx_cond_code ON conditions(code);
        CREATE INDEX idx_med_patient ON medications(patient_id);
        CREATE INDEX idx_med_generic ON medications(generic_name);
        CREATE INDEX idx_med_code ON medications(code);
        CREATE INDEX idx_obs_patient ON observations(patient_id);
        CREATE INDEX idx_obs_code ON observations(code);
        CREATE INDEX idx_obs_patient_code ON observations(patient_id, code);
        """
    )


def ingest_dataset(
    data_dir: Path,
    out_dir: Path,
    key_path: Path,
    shift_dates: bool = True,
    max_shift_days: int = 180,
) -> tuple[Path, Path, IngestStats]:
    """Ingest all 4 CSVs into a single privacy-protected SQLite store + PII-free reject log."""
    out_dir.mkdir(parents=True, exist_ok=True)
    db_path = out_dir / "clinical_protected.sqlite"
    reject_path = out_dir / "reject_log.csv"
    report_path = out_dir / "ingest_report.json"

    key = load_or_create_key(key_path)
    stats = IngestStats()

    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(db_path)
    _init_db(conn)

    with reject_path.open("w", encoding="utf-8", newline="") as rej_f:
        rej_writer = csv.writer(rej_f)
        rej_writer.writerow(["table", "row_number", "pseudonym_id", "rule", "reason"])

        def log_reject(table: str, row_num: int, pid: str, rule: str, reason: str) -> None:
            stats.rule_counts[rule] += 1
            rej_writer.writerow([table, row_num, pid, rule, reason])

        # 1. Patients
        patient_meta: dict[str, tuple[str, str | None, str, int]] = {}
        seen_patient_ids: set[str] = set()
        patients_batch: list[tuple[str, str, str | None, str, str]] = []
        p_read = 0
        with (data_dir / "patients.csv").open("r", encoding="utf-8", newline="") as f:
            for row_num, row in enumerate(csv.DictReader(f), start=2):
                p_read += 1
                raw_id = (row.get("Id") or "").strip()
                if not raw_id:
                    log_reject(
                        "patients", row_num, "MISSING_ID", "MISSING_PATIENT_ID", "Blank patient Id"
                    )
                    continue
                pid = pseudonymise_id(key, raw_id, "pat")
                if raw_id in seen_patient_ids:
                    log_reject(
                        "patients", row_num, pid, "DUPLICATE_PATIENT", "Duplicate patient Id"
                    )
                    continue
                try:
                    bdate = parse_calendar_date(row.get("BIRTHDATE"))
                    if not bdate:
                        log_reject("patients", row_num, pid, "MISSING_BIRTHDATE", "Blank BIRTHDATE")
                        continue
                    ddate = parse_calendar_date(row.get("DEATHDATE"))
                    if ddate and ddate < bdate:
                        log_reject(
                            "patients",
                            row_num,
                            pid,
                            "IMPOSSIBLE_DATE",
                            "DEATHDATE before BIRTHDATE",
                        )
                        continue
                except ValueError as exc:
                    log_reject("patients", row_num, pid, "INVALID_DATE", str(exc))
                    continue

                seen_patient_ids.add(raw_id)
                shift = patient_shift_days(key, raw_id, max_shift_days) if shift_dates else 0
                patient_meta[raw_id] = (bdate, ddate, pid, shift)
                patients_batch.append(
                    (
                        pid,
                        shift_iso_date(bdate, shift) or bdate,
                        shift_iso_date(ddate, shift),
                        (row.get("GENDER") or "").strip(),
                        (row.get("STATE") or "").strip(),
                    )
                )
        conn.executemany("INSERT INTO patients VALUES (?, ?, ?, ?, ?)", patients_batch)
        stats.rows_read["patients"] = p_read
        stats.rows_loaded["patients"] = len(patients_batch)

        # 2. Conditions
        cond_batch: list[tuple[str, str | None, str, str | None, str, str]] = []
        seen_cond: set[tuple[str, ...]] = set()
        diabetes_counter: Counter[tuple[str, str]] = Counter()
        c_read = 0
        with (data_dir / "conditions.csv").open("r", encoding="utf-8", newline="") as f:
            for row_num, row in enumerate(csv.DictReader(f), start=2):
                c_read += 1
                raw_pid = (row.get("PATIENT") or "").strip()
                meta = patient_meta.get(raw_pid)
                if meta is None:
                    pid = pseudonymise_id(key, raw_pid, "pat") if raw_pid else "MISSING_ID"
                    log_reject(
                        "conditions", row_num, pid, "ORPHAN_PATIENT", "Patient not in patients.csv"
                    )
                    continue
                bdate, ddate, pid, shift = meta
                try:
                    start_d = parse_calendar_date(row.get("START"))
                    if not start_d:
                        log_reject("conditions", row_num, pid, "MISSING_DATE", "Blank START date")
                        continue
                    stop_d = parse_calendar_date(row.get("STOP"))
                except ValueError as exc:
                    log_reject("conditions", row_num, pid, "INVALID_DATE", str(exc))
                    continue

                if start_d < bdate or (ddate and start_d > ddate) or (stop_d and stop_d < start_d):
                    log_reject(
                        "conditions",
                        row_num,
                        pid,
                        "IMPOSSIBLE_DATE",
                        "Condition date outside lifespan or STOP < START",
                    )
                    continue

                code = (row.get("CODE") or "").strip()
                desc = (row.get("DESCRIPTION") or "").strip()
                dedup_key = (
                    raw_pid,
                    (row.get("ENCOUNTER") or "").strip(),
                    start_d,
                    stop_d or "",
                    code,
                )
                if dedup_key in seen_cond:
                    log_reject(
                        "conditions", row_num, pid, "DUPLICATE_ROW", "Exact duplicate condition row"
                    )
                    continue
                seen_cond.add(dedup_key)

                if ("diabet" in desc.lower() or code == "44054006") and code != "44054006":
                    diabetes_counter[(code, desc)] += 1

                enc_raw = (row.get("ENCOUNTER") or "").strip()
                enc_id = pseudonymise_id(key, enc_raw, "enc") if enc_raw else None
                cond_batch.append(
                    (
                        pid,
                        enc_id,
                        shift_iso_date(start_d, shift) or start_d,
                        shift_iso_date(stop_d, shift),
                        code,
                        desc,
                    )
                )
        conn.executemany("INSERT INTO conditions VALUES (?, ?, ?, ?, ?, ?)", cond_batch)
        stats.rows_read["conditions"] = c_read
        stats.rows_loaded["conditions"] = len(cond_batch)
        stats.excluded_diabetes_codes = [
            {"code": c, "description": d, "count": n}
            for (c, d), n in diabetes_counter.most_common()
        ]

        # 3. Medications
        med_batch: list[tuple[str, str | None, str, str | None, str, str, str]] = []
        seen_med: set[tuple[str, ...]] = set()
        met_counter: Counter[tuple[str, str, str]] = Counter()
        m_read = 0
        with (data_dir / "medications.csv").open("r", encoding="utf-8", newline="") as f:
            for row_num, row in enumerate(csv.DictReader(f), start=2):
                m_read += 1
                raw_pid = (row.get("PATIENT") or "").strip()
                meta = patient_meta.get(raw_pid)
                if meta is None:
                    pid = pseudonymise_id(key, raw_pid, "pat") if raw_pid else "MISSING_ID"
                    log_reject(
                        "medications", row_num, pid, "ORPHAN_PATIENT", "Patient not in patients.csv"
                    )
                    continue
                bdate, ddate, pid, shift = meta
                try:
                    start_d = parse_calendar_date(row.get("START"))
                    if not start_d:
                        log_reject("medications", row_num, pid, "MISSING_DATE", "Blank START date")
                        continue
                    stop_d = parse_calendar_date(row.get("STOP"))
                except ValueError as exc:
                    log_reject("medications", row_num, pid, "INVALID_DATE", str(exc))
                    continue

                if start_d < bdate or (ddate and start_d > ddate) or (stop_d and stop_d < start_d):
                    log_reject(
                        "medications",
                        row_num,
                        pid,
                        "IMPOSSIBLE_DATE",
                        "Medication date outside lifespan or STOP < START",
                    )
                    continue

                code = (row.get("CODE") or "").strip()
                desc = (row.get("DESCRIPTION") or "").strip()
                generic = normalise_generic_drug(desc)
                enc_raw = (row.get("ENCOUNTER") or "").strip()
                dedup_key = (raw_pid, enc_raw, start_d, stop_d or "", code)
                if dedup_key in seen_med:
                    log_reject(
                        "medications",
                        row_num,
                        pid,
                        "DUPLICATE_ROW",
                        "Exact duplicate medication row",
                    )
                    continue
                seen_med.add(dedup_key)

                if "metformin" in generic or "metformin" in desc.lower():
                    met_counter[(code, desc, generic)] += 1

                enc_id = pseudonymise_id(key, enc_raw, "enc") if enc_raw else None
                med_batch.append(
                    (
                        pid,
                        enc_id,
                        shift_iso_date(start_d, shift) or start_d,
                        shift_iso_date(stop_d, shift),
                        code,
                        desc,
                        generic,
                    )
                )
                if len(med_batch) >= 50_000:
                    conn.executemany(
                        "INSERT INTO medications VALUES (?, ?, ?, ?, ?, ?, ?)", med_batch
                    )
                    med_batch.clear()
        if med_batch:
            conn.executemany("INSERT INTO medications VALUES (?, ?, ?, ?, ?, ?, ?)", med_batch)
        stats.rows_read["medications"] = m_read
        stats.rows_loaded["medications"] = m_read - sum(
            v
            for k, v in stats.rule_counts.items()
            if False  # tracked below via SQL count
        )
        stats.rows_loaded["medications"] = conn.execute(
            "SELECT COUNT(*) FROM medications"
        ).fetchone()[0]
        stats.metformin_variants = [
            {"code": c, "description": d, "generic_name": g, "count": n}
            for (c, d, g), n in met_counter.most_common()
        ]

        # 4. Observations
        obs_batch: list[tuple[str, str | None, str, str, str, str, float | None, str, str]] = []
        seen_obs: set[tuple[str, ...]] = set()
        o_read = 0
        with (data_dir / "observations.csv").open("r", encoding="utf-8", newline="") as f:
            for row_num, row in enumerate(csv.DictReader(f), start=2):
                o_read += 1
                raw_pid = (row.get("PATIENT") or "").strip()
                meta = patient_meta.get(raw_pid)
                if meta is None:
                    pid = pseudonymise_id(key, raw_pid, "pat") if raw_pid else "MISSING_ID"
                    log_reject(
                        "observations",
                        row_num,
                        pid,
                        "ORPHAN_PATIENT",
                        "Patient not in patients.csv",
                    )
                    continue
                bdate, ddate, pid, shift = meta
                try:
                    obs_d = parse_calendar_date(row.get("DATE"))
                    if not obs_d:
                        log_reject("observations", row_num, pid, "MISSING_DATE", "Blank DATE")
                        continue
                except ValueError as exc:
                    log_reject("observations", row_num, pid, "INVALID_DATE", str(exc))
                    continue

                if obs_d < bdate or (ddate and obs_d > ddate):
                    log_reject(
                        "observations",
                        row_num,
                        pid,
                        "IMPOSSIBLE_DATE",
                        "Observation date outside lifespan",
                    )
                    continue

                code = (row.get("CODE") or "").strip()
                desc = (row.get("DESCRIPTION") or "").strip()
                val_raw = (row.get("VALUE") or "").strip()
                units = (row.get("UNITS") or "").strip()
                obs_type = (row.get("TYPE") or "").strip().lower()
                enc_raw = (row.get("ENCOUNTER") or "").strip()

                expected_unit = CANONICAL_LAB_UNITS.get(code)
                if expected_unit is not None and units != expected_unit:
                    log_reject(
                        "observations",
                        row_num,
                        pid,
                        "INVALID_UNIT",
                        f"Lab {code} expected unit '{expected_unit}', got '{units or '<BLANK>'}'",
                    )
                    continue

                val_num: float | None = None
                if obs_type == "numeric" or code in CANONICAL_LAB_UNITS:
                    try:
                        val_num = float(Decimal(val_raw))
                    except (InvalidOperation, ValueError):
                        log_reject(
                            "observations",
                            row_num,
                            pid,
                            "NON_NUMERIC_VALUE",
                            f"Non-numeric value for numeric/lab observation {code}",
                        )
                        continue

                dedup_key = (raw_pid, enc_raw, obs_d, code, val_raw, units)
                if dedup_key in seen_obs:
                    log_reject(
                        "observations",
                        row_num,
                        pid,
                        "DUPLICATE_ROW",
                        "Exact duplicate observation row",
                    )
                    continue
                seen_obs.add(dedup_key)

                enc_id = pseudonymise_id(key, enc_raw, "enc") if enc_raw else None
                obs_batch.append(
                    (
                        pid,
                        enc_id,
                        shift_iso_date(obs_d, shift) or obs_d,
                        code,
                        desc,
                        val_raw,
                        val_num,
                        units,
                        obs_type,
                    )
                )
                if len(obs_batch) >= 50_000:
                    conn.executemany(
                        "INSERT INTO observations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", obs_batch
                    )
                    obs_batch.clear()
        if obs_batch:
            conn.executemany(
                "INSERT INTO observations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", obs_batch
            )
        stats.rows_read["observations"] = o_read
        stats.rows_loaded["observations"] = conn.execute(
            "SELECT COUNT(*) FROM observations"
        ).fetchone()[0]

    _create_indexes(conn)
    conn.commit()
    conn.close()

    report_path.write_text(json.dumps(stats.to_dict(), indent=2), encoding="utf-8")
    return db_path, reject_path, stats
