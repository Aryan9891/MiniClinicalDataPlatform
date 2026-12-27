"""Independent second cohort implementation using pandas and exact Decimal comparisons."""

from __future__ import annotations

import sqlite3
from decimal import Decimal
from pathlib import Path

import pandas as pd

from cdp.cohort_sql import CohortResult
from cdp.config import CohortQueryParams
from cdp.ingest import compute_age_years


def run_cohort_pandas(db_path: Path, params: CohortQueryParams | None = None) -> CohortResult:
    """Execute the parameterised cohort query in pandas against the protected SQLite store."""
    p = params or CohortQueryParams()
    drug_kw = p.drug_keyword.strip().lower()

    conn = sqlite3.connect(db_path)
    try:
        patients_df = pd.read_sql_query("SELECT patient_id, birthdate FROM patients", conn)
        cond_df = pd.read_sql_query(
            "SELECT DISTINCT patient_id FROM conditions WHERE code = ?",
            conn,
            params=(p.condition_code,),
        )
        med_df = pd.read_sql_query(
            "SELECT patient_id, start_date, code, description, generic_name FROM medications",
            conn,
        )
        obs_df = pd.read_sql_query(
            "SELECT patient_id, obs_date, value_text, units FROM observations WHERE code = ?",
            conn,
            params=(p.lab_code,),
        )
    finally:
        conn.close()

    total_patients = len(patients_df)
    cond_pids = set(cond_df["patient_id"])

    drug_mask = (
        med_df["generic_name"].str.lower().str.contains(drug_kw, na=False, regex=False)
        | med_df["description"].str.lower().str.contains(drug_kw, na=False, regex=False)
        | (med_df["code"].str.lower() == drug_kw)
    )
    drug_rows = med_df.loc[drug_mask, ["patient_id", "start_date"]]
    first_drug = drug_rows.groupby("patient_id", as_index=False)["start_date"].min()
    first_drug = first_drug.rename(columns={"start_date": "first_date"})
    drug_pids = set(first_drug["patient_id"])

    both_pids = cond_pids & drug_pids
    base_df = patients_df[patients_df["patient_id"].isin(both_pids)].merge(
        first_drug, on="patient_id", how="inner"
    )
    base_df["age_years"] = [
        compute_age_years(b, f) for b, f in zip(base_df["birthdate"], base_df["first_date"])
    ]
    adult_df = base_df[base_df["age_years"] >= p.min_age_years]

    obs_unit = obs_df[obs_df["units"] == p.lab_unit].copy()
    obs_unit["val_dec"] = obs_unit["value_text"].map(lambda x: Decimal(str(x)))
    obs_high = obs_unit[obs_unit["val_dec"] > p.lab_threshold]

    joined = adult_df.merge(obs_high, on="patient_id", how="inner")
    if p.strict_later_day:
        matched = joined[joined["obs_date"] > joined["first_date"]]
    else:
        matched = joined[joined["obs_date"] >= joined["first_date"]]

    return CohortResult(
        total_patients=total_patients,
        condition_patients=len(cond_pids),
        drug_patients=len(drug_pids),
        condition_and_drug_patients=len(both_pids),
        adult_at_first_drug_patients=len(adult_df),
        final_cohort_count=matched["patient_id"].nunique(),
    )


def sensitivity_analysis(db_path: Path, base: CohortQueryParams | None = None) -> list[dict]:
    """Compute cohort counts under key alternative rule choices."""
    p = base or CohortQueryParams()
    scenarios = [
        ("Baseline (documented rules)", p),
        (
            "Allow same-day HbA1c (obs_date >= first_date)",
            CohortQueryParams(
                drug_keyword=p.drug_keyword,
                condition_code=p.condition_code,
                lab_code=p.lab_code,
                lab_unit=p.lab_unit,
                lab_threshold=p.lab_threshold,
                min_age_years=p.min_age_years,
                strict_later_day=False,
            ),
        ),
        (
            "Include HbA1c == 5.7 (threshold > 5.6999)",
            CohortQueryParams(
                drug_keyword=p.drug_keyword,
                condition_code=p.condition_code,
                lab_code=p.lab_code,
                lab_unit=p.lab_unit,
                lab_threshold=Decimal("5.6999"),
                min_age_years=p.min_age_years,
                strict_later_day=p.strict_later_day,
            ),
        ),
        (
            "No minimum age filter (min_age_years = 0)",
            CohortQueryParams(
                drug_keyword=p.drug_keyword,
                condition_code=p.condition_code,
                lab_code=p.lab_code,
                lab_unit=p.lab_unit,
                lab_threshold=p.lab_threshold,
                min_age_years=0,
                strict_later_day=p.strict_later_day,
            ),
        ),
    ]
    results = []
    for label, params in scenarios:
        res = run_cohort_pandas(db_path, params)
        results.append({"scenario": label, "count": res.final_cohort_count})
    return results
