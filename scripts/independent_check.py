"""Independent raw-CSV check of the PDF research question (no cdp.ingest, no cleaning).

Prints aggregate counts only (never prints patient IDs or row contents).
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path


def _cal_date(val: str) -> str:
    return val.strip()[:10]


def _age_years(birth_iso: str, event_iso: str) -> int:
    b = date.fromisoformat(birth_iso)
    e = date.fromisoformat(event_iso)
    return (e.year - b.year) - ((e.month, e.day) < (b.month, b.day))


def _quartiles(sorted_vals: list[float]) -> tuple[float, float, float, float, float]:
    """Return (min, Q1, median, Q3, max) using linear interpolation."""
    n = len(sorted_vals)
    if n == 0:
        return (0.0, 0.0, 0.0, 0.0, 0.0)

    def pct(p: float) -> float:
        idx = p * (n - 1)
        lo = int(idx)
        hi = min(lo + 1, n - 1)
        frac = idx - lo
        return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac

    return (sorted_vals[0], pct(0.25), pct(0.50), pct(0.75), sorted_vals[-1])


def main() -> None:
    parser = argparse.ArgumentParser(description="Raw-CSV independent check (aggregate only)")
    parser.add_argument("--data", default="coherent-clinical-data-csv", help="CSV folder")
    args = parser.parse_args()
    data_dir = Path(args.data)

    # 1. Patients: BIRTHDATE, DEATHDATE (kept only for reject breakdown)
    birthdates: dict[str, str] = {}
    deathdates: dict[str, str | None] = {}
    with (data_dir / "patients.csv").open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            pid = r["Id"].strip()
            birthdates[pid] = _cal_date(r["BIRTHDATE"])
            deathdates[pid] = _cal_date(r["DEATHDATE"]) if r["DEATHDATE"].strip() else None

    # 2. Conditions: SNOMED 44054006 (Diabetes) on any date, plus IMPOSSIBLE_DATE breakdown
    diabetes_pids: set[str] = set()
    imp_breakdown: Counter[tuple[str, str]] = Counter()
    with (data_dir / "conditions.csv").open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            pid = r["PATIENT"].strip()
            if r["CODE"].strip() == "44054006":
                diabetes_pids.add(pid)
            b, d = birthdates.get(pid), deathdates.get(pid)
            s, st = _cal_date(r["START"]), _cal_date(r["STOP"]) if r["STOP"].strip() else None
            if b:
                if s < b:
                    imp_breakdown[("conditions", "START < BIRTHDATE")] += 1
                elif d and s > d:
                    imp_breakdown[("conditions", "START > DEATHDATE")] += 1
                elif st and st < s:
                    imp_breakdown[("conditions", "STOP < START")] += 1

    # 3. Medications: earliest metformin START date (raw, no lifespan filter, no dedup)
    first_metformin: dict[str, str] = {}
    met_imp_count = 0
    with (data_dir / "medications.csv").open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            pid = r["PATIENT"].strip()
            s = _cal_date(r["START"])
            st = _cal_date(r["STOP"]) if r["STOP"].strip() else None
            is_met = "metformin" in (r["DESCRIPTION"] or "").lower()
            if is_met:
                if pid not in first_metformin or s < first_metformin[pid]:
                    first_metformin[pid] = s
            b, d = birthdates.get(pid), deathdates.get(pid)
            if b:
                reason = None
                if s < b:
                    reason = "START < BIRTHDATE"
                elif d and s > d:
                    reason = "START > DEATHDATE"
                elif st and st < s:
                    reason = "STOP < START"
                if reason:
                    imp_breakdown[("medications", reason)] += 1
                    if is_met:
                        met_imp_count += 1

    # Eligible base: diabetes + metformin + age >= 18 at first metformin
    eligible_215: dict[str, str] = {}
    for pid in diabetes_pids & set(first_metformin):
        if _age_years(birthdates[pid], first_metformin[pid]) >= 18:
            eligible_215[pid] = first_metformin[pid]

    # 4. Observations: HbA1c 4548-4 in % (raw, no lifespan filter, no dedup)
    any_hba1c_after: set[str] = set()
    any_hba1c_gt_57: set[str] = set()
    any_hba1c_ever: set[str] = set()
    final_raw: set[str] = set()
    all_hba1c_vals: list[float] = []
    cohort_after_vals: list[float] = []
    hba1c_imp_count = 0

    with (data_dir / "observations.csv").open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            pid = r["PATIENT"].strip()
            obs_d = _cal_date(r["DATE"])
            is_hba1c = r["CODE"].strip() == "4548-4" and r["UNITS"].strip() == "%"

            b, d = birthdates.get(pid), deathdates.get(pid)
            if b:
                reason = None
                if obs_d < b:
                    reason = "DATE < BIRTHDATE"
                elif d and obs_d > d:
                    reason = "DATE > DEATHDATE"
                if reason:
                    imp_breakdown[("observations", reason)] += 1
                    if is_hba1c:
                        hba1c_imp_count += 1

            if is_hba1c:
                val_dec = Decimal(r["VALUE"].strip())
                val_flt = float(val_dec)
                all_hba1c_vals.append(val_flt)
                if pid in eligible_215:
                    any_hba1c_ever.add(pid)
                    later = obs_d > eligible_215[pid]
                    high = val_dec > Decimal("5.7")
                    if later:
                        any_hba1c_after.add(pid)
                        cohort_after_vals.append(val_flt)
                    if high:
                        any_hba1c_gt_57.add(pid)
                    if later and high:
                        final_raw.add(pid)

    all_hba1c_vals.sort()
    cohort_after_vals.sort()
    q_all = _quartiles(all_hba1c_vals)
    q_coh = _quartiles(cohort_after_vals)

    no_after_count = len(eligible_215) - len(any_hba1c_after)
    no_after_pct = (no_after_count / len(eligible_215) * 100.0) if eligible_215 else 0.0

    print("=== RAW-CSV INDEPENDENT CHECK (NO CLEANING / NO LIFESPAN FILTER / NO DEDUP) ===")
    print(f"Eligible diabetes + metformin + age>=18: {len(eligible_215)}")
    print(f"  - With ANY HbA1c ever:                 {len(any_hba1c_ever)}")
    print(f"  - With ANY HbA1c > first metformin:    {len(any_hba1c_after)}")
    print(f"  - With ANY HbA1c > 5.7 (any date):     {len(any_hba1c_gt_57)}")
    print(
        f"  - All HbA1c on/before first metformin: {no_after_count} / {len(eligible_215)} "
        f"({no_after_pct:.1f}%)"
    )
    print(f"Final raw-CSV answer (later & >5.7):     {len(final_raw)}")

    print("\n=== HbA1c (4548-4, %) VALUE DISTRIBUTION ===")
    print(
        f"  All 4548-4 rows (n={len(all_hba1c_vals):,}): "
        f"min={q_all[0]:.2f}, Q1={q_all[1]:.2f}, median={q_all[2]:.2f}, "
        f"Q3={q_all[3]:.2f}, max={q_all[4]:.2f}"
    )
    print(
        f"  215-cohort after 1st metformin (n={len(cohort_after_vals):,}): "
        f"min={q_coh[0]:.2f}, Q1={q_coh[1]:.2f}, median={q_coh[2]:.2f}, "
        f"Q3={q_coh[3]:.2f}, max={q_coh[4]:.2f}"
    )

    print("\n=== IMPOSSIBLE_DATE BREAKDOWN ===")
    total_imp = sum(imp_breakdown.values())
    for (tbl, rule), cnt in sorted(imp_breakdown.items()):
        print(f"  {tbl:14s} | {rule:20s}: {cnt:,}")
    print(f"  TOTAL IMPOSSIBLE_DATE: {total_imp:,}")
    print(f"  Metformin rows rejected as IMPOSSIBLE_DATE: {met_imp_count:,}")
    print(f"  HbA1c rows rejected as IMPOSSIBLE_DATE:     {hba1c_imp_count:,}")


if __name__ == "__main__":
    main()
