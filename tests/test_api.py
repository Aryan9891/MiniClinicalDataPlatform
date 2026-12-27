"""Tests for the FastAPI HTTP endpoint and CLI runner."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from cdp.__main__ import main
from cdp.api import create_app

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _build_large_synthetic_db(db_path: Path, n_patients: int = 25) -> None:
    """Create a minimal protected SQLite DB with >= 10 patients to test HTTP API."""
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE patients (
            patient_id TEXT PRIMARY KEY, birthdate TEXT, deathdate TEXT, gender TEXT, state TEXT
        );
        CREATE TABLE conditions (
            patient_id TEXT, encounter_id TEXT, start_date TEXT, stop_date TEXT,
            code TEXT, description TEXT
        );
        CREATE TABLE medications (
            patient_id TEXT, encounter_id TEXT, start_date TEXT, stop_date TEXT,
            code TEXT, description TEXT, generic_name TEXT
        );
        CREATE TABLE observations (
            patient_id TEXT, encounter_id TEXT, obs_date TEXT, code TEXT,
            description TEXT, value_text TEXT, value_num REAL, units TEXT, obs_type TEXT
        );
        """
    )
    for i in range(n_patients):
        pid = f"pat_{i:04d}"
        gender = "M" if i < 20 else "F"
        conn.execute("INSERT INTO patients VALUES (?, '1980-01-01', NULL, ?, 'MA')", (pid, gender))
        conn.execute(
            "INSERT INTO conditions VALUES "
            "(?, 'enc_1', '2020-01-01', NULL, '44054006', 'Diabetes')",
            (pid,),
        )
        conn.execute(
            "INSERT INTO medications VALUES (?, 'enc_1', '2020-02-01', NULL, '860975', "
            "'Metformin', 'metformin')",
            (pid,),
        )
    conn.commit()
    conn.close()


def test_http_api_allows_safe_counts_and_refuses_small_or_differencing(tmp_path: Path) -> None:
    db_path = tmp_path / "protected.sqlite"
    _build_large_synthetic_db(db_path, n_patients=25)
    client = TestClient(create_app(db_path))

    assert client.get("/health").status_code == 200

    # 25 patients >= 10 -> allowed
    r_all = client.post("/query", json={"condition_code": "44054006", "session_id": "s1"})
    assert r_all.status_code == 200
    assert r_all.json()["count"] == 25

    # Female subgroup has 5 patients (< 10) -> refused with 403
    r_small = client.post(
        "/query", json={"condition_code": "44054006", "gender": "F", "session_id": "s1"}
    )
    assert r_small.status_code == 403

    # Male subgroup has 20 patients, but differs from 25 by 5 (< 10) -> refused as differencing!
    r_diff = client.post(
        "/query", json={"condition_code": "44054006", "gender": "M", "session_id": "s1"}
    )
    assert r_diff.status_code == 403


def test_cli_run_end_to_end_on_fixtures(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    key_file = tmp_path / "secrets" / "hmac.key"
    rc = main(
        [
            "run",
            "--data",
            str(FIXTURES_DIR),
            "--out",
            str(out_dir),
            "--key-file",
            str(key_file),
        ]
    )
    assert rc == 0
    assert (out_dir / "clinical_protected.sqlite").exists()
    assert (out_dir / "reject_log.csv").exists()
    assert (out_dir / "summary.json").exists()
