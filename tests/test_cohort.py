"""Tests for SQLite SQL vs pandas cohort parity, parameterisation, and date-shift invariance."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from cdp.cohort_pandas import run_cohort_pandas, sensitivity_analysis
from cdp.cohort_sql import run_cohort_sql
from cdp.config import CohortQueryParams
from cdp.ingest import ingest_dataset

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def test_sql_and_pandas_match_on_fixtures(tmp_path: Path) -> None:
    db_path, _, _ = ingest_dataset(
        FIXTURES_DIR, tmp_path / "out", tmp_path / "hmac.key", shift_dates=True
    )
    sql_res = run_cohort_sql(db_path)
    pd_res = run_cohort_pandas(db_path)
    assert sql_res == pd_res
    assert sql_res.final_cohort_count == 2
    assert sql_res.adult_at_first_drug_patients == 4


def test_date_shift_invariance_on_fixtures(tmp_path: Path) -> None:
    key_path = tmp_path / "hmac.key"
    db_unshifted, _, _ = ingest_dataset(
        FIXTURES_DIR, tmp_path / "out_unshifted", key_path, shift_dates=False
    )
    db_shifted, _, _ = ingest_dataset(
        FIXTURES_DIR, tmp_path / "out_shifted", key_path, shift_dates=True
    )
    assert run_cohort_sql(db_unshifted) == run_cohort_sql(db_shifted)
    assert run_cohort_pandas(db_unshifted) == run_cohort_pandas(db_shifted)


def test_parameterised_query_variants(tmp_path: Path) -> None:
    db_path, _, _ = ingest_dataset(
        FIXTURES_DIR, tmp_path / "out", tmp_path / "hmac.key", shift_dates=True
    )
    # Allowing same-day HbA1c includes SYNTH-P004 -> 3 patients
    same_day = CohortQueryParams(strict_later_day=False)
    assert run_cohort_sql(db_path, same_day).final_cohort_count == 3
    assert run_cohort_pandas(db_path, same_day).final_cohort_count == 3

    # Higher threshold excludes SYNTH-P002 (5.8) -> 1 patient (SYNTH-P001 with 6.2)
    high_thresh = CohortQueryParams(lab_threshold=Decimal("6.0"))
    assert run_cohort_sql(db_path, high_thresh).final_cohort_count == 1
    assert run_cohort_pandas(db_path, high_thresh).final_cohort_count == 1

    sens = sensitivity_analysis(db_path)
    assert len(sens) == 4
