"""Tests for privacy (HMAC pseudonymisation, date shifting) and CSV ingestion/normalisation."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from cdp.ingest import ingest_dataset, normalise_generic_drug, parse_calendar_date
from cdp.privacy import load_or_create_key, patient_shift_days, pseudonymise_id, shift_iso_date

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def test_hmac_pseudonymisation_is_stable_and_opaque(tmp_path: Path) -> None:
    key_path = tmp_path / "hmac.key"
    k1 = load_or_create_key(key_path)
    k2 = load_or_create_key(key_path)
    assert k1 == k2

    p1 = pseudonymise_id(k1, "SYNTH-P001", "pat")
    p2 = pseudonymise_id(k1, "SYNTH-P001", "pat")
    assert p1 == p2
    assert "SYNTH-P001" not in p1
    assert p1.startswith("pat_")


def test_date_shifting_preserves_day_differences(tmp_path: Path) -> None:
    key = load_or_create_key(tmp_path / "hmac.key")
    shift = patient_shift_days(key, "SYNTH-P001")
    assert shift != 0
    d1 = shift_iso_date("2020-01-10", shift)
    d2 = shift_iso_date("2020-04-15", shift)
    assert d1 is not None and d2 is not None
    assert d2 > d1


def test_normalisation_helpers() -> None:
    assert parse_calendar_date("2020-01-10T23:59:59Z") == "2020-01-10"
    assert parse_calendar_date("  ") is None
    assert (
        normalise_generic_drug("24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet")
        == "metformin"
    )


def test_ingest_fixtures_removes_pii_and_logs_rejects(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    key_path = tmp_path / "secrets" / "hmac.key"
    db_path, reject_path, stats = ingest_dataset(FIXTURES_DIR, out_dir, key_path, shift_dates=True)

    assert stats.rows_loaded["patients"] == 6
    assert stats.rule_counts["ORPHAN_PATIENT"] == 1
    assert stats.rule_counts["DUPLICATE_ROW"] == 1
    assert stats.rule_counts["INVALID_UNIT"] == 1

    # Verify no raw IDs or names appear in the protected SQLite DB or reject log
    reject_text = reject_path.read_text(encoding="utf-8")
    assert "SYNTH-" not in reject_text
    assert "Fake" not in reject_text

    conn = sqlite3.connect(db_path)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(patients)").fetchall()]
    assert cols == ["patient_id", "birthdate", "deathdate", "gender", "state"]
    pids = [r[0] for r in conn.execute("SELECT patient_id FROM patients").fetchall()]
    assert all(p.startswith("pat_") and "SYNTH-" not in p for p in pids)
    conn.close()
