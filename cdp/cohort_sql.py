"""Primary cohort query implementation using SQLite SQL on the protected store."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from cdp.config import CohortQueryParams


@dataclass(frozen=True)
class CohortResult:
    """Aggregate-only cohort funnel counts (never contains patient IDs)."""

    total_patients: int
    condition_patients: int
    drug_patients: int
    condition_and_drug_patients: int
    adult_at_first_drug_patients: int
    final_cohort_count: int


def run_cohort_sql(db_path: Path, params: CohortQueryParams | None = None) -> CohortResult:
    """Execute the parameterised cohort query in SQLite SQL against the protected store."""
    p = params or CohortQueryParams()
    drug_kw = p.drug_keyword.strip().lower()
    drug_like = f"%{drug_kw}%"
    date_op = ">" if p.strict_later_day else ">="
    threshold = float(p.lab_threshold)

    conn = sqlite3.connect(db_path)
    try:
        total_patients = conn.execute("SELECT COUNT(*) FROM patients").fetchone()[0]

        cond_patients = conn.execute(
            "SELECT COUNT(DISTINCT patient_id) FROM conditions WHERE code = ?",
            (p.condition_code,),
        ).fetchone()[0]

        drug_patients = conn.execute(
            """
            SELECT COUNT(DISTINCT patient_id)
            FROM medications
            WHERE LOWER(generic_name) LIKE ?
               OR LOWER(description) LIKE ?
               OR LOWER(code) = ?
            """,
            (drug_like, drug_like, drug_kw),
        ).fetchone()[0]

        cond_and_drug = conn.execute(
            """
            WITH cond AS (
                SELECT DISTINCT patient_id FROM conditions WHERE code = ?
            ),
            first_drug AS (
                SELECT patient_id, MIN(start_date) AS first_date
                FROM medications
                WHERE LOWER(generic_name) LIKE ?
                   OR LOWER(description) LIKE ?
                   OR LOWER(code) = ?
                GROUP BY patient_id
            )
            SELECT COUNT(*)
            FROM cond
            JOIN first_drug ON cond.patient_id = first_drug.patient_id
            """,
            (p.condition_code, drug_like, drug_like, drug_kw),
        ).fetchone()[0]

        adult_count = conn.execute(
            """
            WITH cond AS (
                SELECT DISTINCT patient_id FROM conditions WHERE code = ?
            ),
            first_drug AS (
                SELECT patient_id, MIN(start_date) AS first_date
                FROM medications
                WHERE LOWER(generic_name) LIKE ?
                   OR LOWER(description) LIKE ?
                   OR LOWER(code) = ?
                GROUP BY patient_id
            ),
            eligible_base AS (
                SELECT
                    p.patient_id,
                    fd.first_date,
                    (
                        CAST(strftime('%Y', fd.first_date) AS INTEGER)
                        - CAST(strftime('%Y', p.birthdate) AS INTEGER)
                        - (strftime('%m-%d', fd.first_date) < strftime('%m-%d', p.birthdate))
                    ) AS age_years
                FROM patients p
                JOIN cond c ON p.patient_id = c.patient_id
                JOIN first_drug fd ON p.patient_id = fd.patient_id
            )
            SELECT COUNT(*) FROM eligible_base WHERE age_years >= ?
            """,
            (p.condition_code, drug_like, drug_like, drug_kw, p.min_age_years),
        ).fetchone()[0]

        final_count = conn.execute(
            f"""
            WITH cond AS (
                SELECT DISTINCT patient_id FROM conditions WHERE code = ?
            ),
            first_drug AS (
                SELECT patient_id, MIN(start_date) AS first_date
                FROM medications
                WHERE LOWER(generic_name) LIKE ?
                   OR LOWER(description) LIKE ?
                   OR LOWER(code) = ?
                GROUP BY patient_id
            ),
            eligible_base AS (
                SELECT
                    p.patient_id,
                    fd.first_date,
                    (
                        CAST(strftime('%Y', fd.first_date) AS INTEGER)
                        - CAST(strftime('%Y', p.birthdate) AS INTEGER)
                        - (strftime('%m-%d', fd.first_date) < strftime('%m-%d', p.birthdate))
                    ) AS age_years
                FROM patients p
                JOIN cond c ON p.patient_id = c.patient_id
                JOIN first_drug fd ON p.patient_id = fd.patient_id
            )
            SELECT COUNT(DISTINCT eb.patient_id)
            FROM eligible_base eb
            JOIN observations o ON o.patient_id = eb.patient_id
            WHERE eb.age_years >= ?
              AND o.code = ?
              AND o.units = ?
              AND o.value_num IS NOT NULL
              AND o.value_num > ?
              AND o.obs_date {date_op} eb.first_date
            """,
            (
                p.condition_code,
                drug_like,
                drug_like,
                drug_kw,
                p.min_age_years,
                p.lab_code,
                p.lab_unit,
                threshold,
            ),
        ).fetchone()[0]

        return CohortResult(
            total_patients=total_patients,
            condition_patients=cond_patients,
            drug_patients=drug_patients,
            condition_and_drug_patients=cond_and_drug,
            adult_at_first_drug_patients=adult_count,
            final_cohort_count=final_count,
        )
    finally:
        conn.close()
