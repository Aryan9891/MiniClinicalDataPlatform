"""Automated bad-input and privacy-attack tests showing exact pipeline responses."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from cdp.auditor import DifferencingAttackRefusal, SessionAuditor, SmallCellRefusal
from cdp.ingest import ingest_dataset

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _copy_fixtures(tmp_path: Path) -> Path:
    d = tmp_path / "data"
    shutil.copytree(FIXTURES_DIR, d)
    return d


def test_bad_input_wrong_lab_unit_rejected(tmp_path: Path) -> None:
    d = _copy_fixtures(tmp_path)
    # Fixture already has SYNTH-P006 with 48 mmol/mol; add one more wrong-unit row
    with (d / "observations.csv").open("a", encoding="utf-8", newline="") as f:
        f.write(
            "2020-07-01T00:00:00Z,SYNTH-P001,ENC-1,4548-4,"
            "Hemoglobin A1c/Hemoglobin.total in Blood,52,mmol/mol,numeric\n"
        )
    _, reject_path, stats = ingest_dataset(d, tmp_path / "out", tmp_path / "hmac.key")
    assert stats.rule_counts["INVALID_UNIT"] == 2
    assert "INVALID_UNIT" in reject_path.read_text(encoding="utf-8")


def test_bad_input_impossible_and_pre_birth_dates_rejected(tmp_path: Path) -> None:
    d = _copy_fixtures(tmp_path)
    with (d / "conditions.csv").open("a", encoding="utf-8", newline="") as f:
        f.write("2020-02-30,,SYNTH-P001,ENC-1,44054006,Diabetes\n")
        f.write("1970-01-01,,SYNTH-P001,ENC-1,44054006,Diabetes\n")  # before 1980-05-10 birth
    _, _, stats = ingest_dataset(d, tmp_path / "out", tmp_path / "hmac.key")
    assert stats.rule_counts["INVALID_DATE"] == 1
    assert stats.rule_counts["IMPOSSIBLE_DATE"] == 1


def test_bad_input_orphan_patient_rejected(tmp_path: Path) -> None:
    d = _copy_fixtures(tmp_path)
    with (d / "medications.csv").open("a", encoding="utf-8", newline="") as f:
        f.write(
            "2020-01-10T08:00:00Z,,UNKNOWN-PAT-999,PAY-1,ENC-X,860975,"
            "24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet,10,5,1,10,,\n"
        )
    _, _, stats = ingest_dataset(d, tmp_path / "out", tmp_path / "hmac.key")
    # 1 orphan in conditions fixture + 1 orphan added to medications
    assert stats.rule_counts["ORPHAN_PATIENT"] == 2


def test_bad_input_duplicate_row_logged(tmp_path: Path) -> None:
    d = _copy_fixtures(tmp_path)
    _, _, stats = ingest_dataset(d, tmp_path / "out", tmp_path / "hmac.key")
    assert stats.rule_counts["DUPLICATE_ROW"] == 1


def test_bad_input_non_numeric_lab_rejected(tmp_path: Path) -> None:
    d = _copy_fixtures(tmp_path)
    with (d / "observations.csv").open("a", encoding="utf-8", newline="") as f:
        f.write(
            "2020-07-01T00:00:00Z,SYNTH-P001,ENC-1,4548-4,"
            "Hemoglobin A1c/Hemoglobin.total in Blood,pending,%,numeric\n"
        )
    _, _, stats = ingest_dataset(d, tmp_path / "out", tmp_path / "hmac.key")
    assert stats.rule_counts["NON_NUMERIC_VALUE"] == 1


def test_bad_query_small_cell_refused() -> None:
    auditor = SessionAuditor(min_cell_count=10)
    with pytest.raises(SmallCellRefusal):
        auditor.check_and_record({f"pat_{i}" for i in range(9)})
    assert auditor.check_and_record({f"pat_{i}" for i in range(10)}) == 10


def test_small_change_cell_size_15() -> None:
    auditor = SessionAuditor(min_cell_count=15)
    with pytest.raises(SmallCellRefusal):
        auditor.check_and_record({f"pat_{i}" for i in range(14)})
    assert auditor.check_and_record({f"pat_{i}" for i in range(15)}) == 15


def test_bad_query_differencing_pair_refused() -> None:
    auditor = SessionAuditor(min_cell_count=10)
    cohort_a = {f"pat_{i}" for i in range(15)}
    cohort_b = {f"pat_{i}" for i in range(16)}  # differs by 1 patient!
    assert auditor.check_and_record(cohort_a) == 15
    with pytest.raises(DifferencingAttackRefusal):
        auditor.check_and_record(cohort_b)


def test_limitation_separate_sessions_bypass_in_memory_auditor() -> None:
    """Honest failure/limitation case: separate session auditors do not share history."""
    s1 = SessionAuditor(min_cell_count=10)
    s2 = SessionAuditor(min_cell_count=10)
    assert s1.check_and_record({f"pat_{i}" for i in range(15)}) == 15
    # A second session can still query the overlapping 16-patient cohort
    assert s2.check_and_record({f"pat_{i}" for i in range(16)}) == 16
