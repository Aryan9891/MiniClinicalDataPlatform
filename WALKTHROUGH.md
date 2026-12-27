# Plain-English Walkthrough (Final Round Reference)

This guide explains every module in `cdp/`, how the research query works step by step, and where to make common "small live changes" during the final round.

---

## 1. Module-by-Module Overview

- **`cdp/config.py`**: Holds `CohortQueryParams` (the default research question parameters: `drug_keyword="metformin"`, `condition_code="44054006"`, `lab_code="4548-4"`, `lab_unit="%"`, `lab_threshold=Decimal("5.7")`, `min_age_years=18`, `strict_later_day=True`), default paths, and `MIN_CELL_COUNT = 10`.
- **`cdp/privacy.py`**:
  - `load_or_create_key`: Reads or generates a 256-bit secret key in `secrets/hmac.key` (outside git).
  - `pseudonymise_id`: Converts real patient/encounter IDs into stable `pat_...` / `enc_...` HMAC-SHA256 tokens.
  - `patient_shift_days` & `shift_iso_date`: Computes a deterministic per-patient day offset in `[-180, +180]` and shifts all dates for that patient consistently across all 4 tables.
- **`cdp/ingest.py`**:
  - Reads `patients.csv`, `conditions.csv`, `medications.csv`, `observations.csv` from `--data`.
  - Drops 19 of 25 PII/quasi-identifier columns from `patients.csv` (keeping only `patient_id`, `birthdate`, `deathdate`, `gender`, `state`).
  - Normalises dates to `YYYY-MM-DD` without timezone conversion, normalises drug names (`normalise_generic_drug`), checks units (`CANONICAL_LAB_UNITS`), rejects orphan/impossible/non-numeric/duplicate rows into `out/reject_log.csv` (using row numbers + pseudonymised IDs only), and writes `out/clinical_protected.sqlite`.
- **`cdp/cohort_sql.py`**: Primary research query in SQLite SQL against `clinical_protected.sqlite`. Returns `CohortResult` (aggregate counts only).
- **`cdp/cohort_pandas.py`**: Independent second implementation using `pandas` + `Decimal` comparisons + `sensitivity_analysis`. Used to cross-check `cohort_sql.py`.
- **`cdp/auditor.py`**: `SessionAuditor` enforces `count >= 10` (`SmallCellRefusal`) and blocks differencing/tracker attacks within a session (`DifferencingAttackRefusal`).
- **`cdp/api.py`**: FastAPI service (`GET /health`, `POST /query`) + `execute_audited_query` helper. Refuses violating queries with HTTP 403.
- **`cdp/__main__.py`**: CLI entry point (`python -m cdp run`, `query`, `serve`).
- **`scripts/independent_check.py`**: Standalone raw-CSV verification script (no `cdp.ingest`, no cleaning) confirming the headline count of **66**.

---

## 2. How the Research Query Works (Step by Step)

1. **Condition (`conditions`):** Find all distinct `patient_id`s with `code = '44054006'` ("Diabetes") on any date (**382** patients).
2. **First Drug Date (`medications`):** Find all rows matching `drug_keyword` (`metformin`) case-insensitively on `generic_name`, `description`, or `code`, and take each patient's earliest `start_date` (**215** patients, all 215 also have `44054006`).
3. **Age Check (`patients` + `medications`):** Compute completed years from `birthdate` to `first_date`: `(year2 - year1) - ((month2, day2) < (month1, day1))`, keeping `>= 18` (**215** patients).
4. **Follow-up Lab (`observations`):** Join to `observations` where `code = '4548-4'`, `units = '%'`, `value_num > 5.7` (or `Decimal > 5.7` in pandas), and `obs_date > first_date` (strictly later calendar day). Count distinct `patient_id`s (**66** patients).

---

## 3. Five Example "Small Change" Requests & Where to Edit

1. **"Change the HbA1c threshold (e.g. `> 6.0%`) or a different lab."** — **Tested on `tests/fixtures/`** (`test_parameterised_query_variants`: `lab_threshold=Decimal("6.0")` returns **1** in both `run_cohort_sql` and `run_cohort_pandas`).
   - *Where:* `cdp/config.py` (`CohortQueryParams.lab_threshold`, `lab_code`, `lab_unit`) or pass `--lab-threshold 6.0` / `--lab-code ...` on the CLI. For `>=` instead of `>`, change `o.value_num > ?` in `cdp/cohort_sql.py` and `obs_unit["val_dec"] > p.lab_threshold` in `cdp/cohort_pandas.py`.
2. **"Include Prediabetes (`15777000`) as well as Diabetes (`44054006`)."** — **Not yet tested.**
   - *Where:* Update `condition_code` in `cdp/config.py` to a tuple/list `("44054006", "15777000")` and change `WHERE code = ?` to `WHERE code IN (?, ?)` in `cdp/cohort_sql.py` and `.isin(...)` in `cdp/cohort_pandas.py`.
3. **"Count patients who had an HbA1c test within 90 days *after* starting metformin."** — **Not yet tested.**
   - *Where:* In `cdp/cohort_sql.py`, add `AND julianday(o.obs_date) - julianday(eb.first_date) <= 90` in the `final_count` query; in `cdp/cohort_pandas.py`, add the corresponding `pd.to_datetime` day-difference filter.
4. **"Raise the minimum cell suppression threshold from 10 to 15."** — **Tested** (`test_small_change_cell_size_15`: `SessionAuditor(min_cell_count=15)` refuses 14 patients with `SmallCellRefusal` and allows 15).
   - *Where:* Change `MIN_CELL_COUNT = 10` to `15` in `cdp/config.py`. Both `SessionAuditor` and the FastAPI `/query` endpoint pick it up automatically.
5. **"Accept HbA1c in `mmol/mol` and convert it to `%` instead of rejecting it."** — **Not yet tested.**
   - *Where:* In `cdp/ingest.py` (observations loop), when `code == "4548-4"` and `units == "mmol/mol"`, convert using NGSP formula `pct = (mmol_mol / 10.929) + 2.15`, set `units = "%"`, and log a `UNIT_CONVERTED` note instead of rejecting with `INVALID_UNIT`.
