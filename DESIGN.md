# Design & Architecture — Mini Clinical Data Platform

## 1. Architecture & Key Decisions
- **Single Protected Store (SQLite):** Ingests all 4 CSVs (`1.89M` total rows) into `out/clinical_protected.sqlite` with indexes on `patient_id`, `code`, and `generic_name`. SQLite (Python stdlib) was chosen over DuckDB for zero-dependency portability on Python 3.14. No raw store with real IDs is ever written to `out/`.
- **Modular, Parameterised Pipeline:** `CohortQueryParams` (`cdp/config.py`) parameterises `drug_keyword`, `condition_code`, `lab_code`, `lab_unit`, `lab_threshold`, `min_age_years`, and `strict_later_day` so new research questions require minimal changes.
- **Dual Independent Verification:** `cdp/cohort_sql.py` (SQLite SQL) and `cdp/cohort_pandas.py` (pandas + exact `Decimal` comparison) both compute **66** on the protected store; `scripts/independent_check.py` on raw CSVs also yields **66**. Only relaxing strict-later-day (**+4** -> 70) or `> 5.7` (**+2** -> 68) moves the answer; age, lifespan filter, and dedup move it by **0**.
- **Privacy & Date Shifting:** Drops 19/25 PII/quasi-identifier columns from `patients.csv`, replaces IDs with keyed HMAC-SHA256 pseudonyms (`secrets/hmac.key` outside git), and shifts each patient's dates by a deterministic keyed offset (`[-180, +180]` days). Calendar-year age before vs. after shift matched (**66 -> 66**), though leap-year boundaries can shift completed-year age by 1 day on exact-birthday edge cases.

## 2. Multi-Query / Differencing Attacks & Our Own Feature
- **The Risk:** Even when a Query API refuses counts `< 10`, an attacker can issue two valid queries whose counts are both `>= 10` (e.g., all diabetic metformin patients `N = 215` vs. diabetic metformin patients excluding one subgroup `N = 214`) and subtract them to isolate **1** patient (a **differencing attack**), or use a boolean **tracker** formula (Statistical Disclosure Control).
- **What We Built (`cdp/auditor.py`):** A stateful `SessionAuditor` that caches each prior query's internal pseudonym set in memory during a session and refuses any new query whose set difference (`|A - B|`, `|B - A|`) or intersection (`|A & B|`) is between `1` and `9`.
- **Production Approach:** Beyond in-memory session checks, a production platform should persist a per-user **query budget** across sessions, enforce **differential privacy** (calibrated noise), or restrict queries to pre-aggregated cubes.

## 3. Limits & What Was Left Out
- **Cross-session & intersection limits:** `SessionAuditor` is in-memory per `session_id`; rotating `session_id` bypasses history (tested in `tests/test_bad_inputs.py`). Conversely, the strict intersection rule (`0 < |A & B| < 10`) can refuse some legitimate query pairs on unrelated cohorts that happen to overlap by 1–9 patients.
- **Combination drugs:** Metformin matching checks `generic_name`, `description`, and `code`; no combination products appeared in this dataset, but external RxNorm synonym tables were left out to avoid network/external dependencies.
- **Unit conversion & data-quality note:** Non-`%` HbA1c rows (e.g. `mmol/mol`) are rejected with `INVALID_UNIT` rather than converted, keeping unit rules explicit and auditable. HbA1c values below ~4% occur in this synthetic data (cohort median 3.0% after metformin); they were kept because the question uses the data as written; this explains why only 70/215 ever exceed 5.7%.

## 4. AI Log Summary (see `AI_LOG.md` for full log)
- **Used AI for:** `.gitignore` safety setup, aggregate-only CSV profiling, modular `cdp/` scaffolding, SQL + pandas dual implementation, SDC auditor, automated bad-input tests, and documentation.
- **What AI got wrong:** Initially assumed `duckdb` was installed before checking the Python 3.14 environment; initially summarised from prompt before `Dumroo-Hackathon-3-Clinical-Data-Platform.pdf` was placed in the workspace, then corrected against the PDF.
- **What I changed / rejected:**
  - "I asked for the privacy checks to run before any commit, so no data could reach git."
  - "I told the AI not to claim HIPAA compliance or anonymity, and to report limits honestly."
  - "I asked for the HbA1c value distribution because 66 of 215 looked low."
