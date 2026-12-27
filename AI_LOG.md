# AI Log — Mini Clinical Data Platform

A running, honest log of what AI was used for, what AI got wrong, and what I changed or rejected.

## Entries

- **Step 0 — Initial Planning & PDF Verification**
  - *Used AI for:* Checking `.gitignore` before `git init`, profiling `coherent-clinical-data-csv/` with aggregate-only statistics, reading `Dumroo-Hackathon-3-Clinical-Data-Platform.pdf`, and drafting the modular architecture.
  - *What AI got wrong:* Initially assumed `duckdb` might be used before checking the Python 3.14 environment (`duckdb` is not installed, so SQLite from the Python stdlib was chosen instead). Also initially summarized from the prompt before the organizer PDF was placed in the workspace, then corrected against the PDF once provided.
  - *What I changed / rejected:* *(Your notes here)*

- **Steps 1–3 — Implementation, Dual Verification & Testing**
  - *Used AI for:* Implementing `cdp/privacy.py` (HMAC + date shift), `cdp/ingest.py` (normalisation + PII-free reject log), `cdp/cohort_sql.py` + `cdp/cohort_pandas.py`, `cdp/auditor.py` (SDC differencing/tracker auditor), `cdp/api.py`, `cdp/__main__.py`, and 17 `pytest` tests (including 8 bad-input/attack/limitation tests).
  - *What AI got wrong:* Initial `cdp/ingest.py` had a dead placeholder assignment before `rows_loaded["medications"]` and several lines exceeding the 100-char `ruff` limit; caught and fixed during `ruff check`.
  - *What I changed / rejected:* *(Your notes here)*

- **Step 4 — Pre-Submission Checks & Walkthrough**
  - *Used AI for:* Writing `scripts/independent_check.py` (raw-CSV check confirming `66`), breaking down the `2,292` `IMPOSSIBLE_DATE` rejects, adding the 215-patient funnel and sensitivity delta notes, and writing `WALKTHROUGH.md`.
  - *What AI got wrong:* In the initial `DESIGN.md`, the differencing attack example wrote "all diabetic patients N = 215" instead of "all diabetic patients on metformin N = 215" (all diabetic patients is `382`). Fixed in `DESIGN.md` and `DESIGN.pdf`.
  - *What I changed / rejected:* *(Your notes here)*

<!-- Add your own entries below -->
- **What I changed / rejected:**
  - "I asked for the privacy checks to run before any commit, so no data could reach git."
  - "I told the AI not to claim HIPAA compliance or anonymity, and to report limits honestly."
  - "I asked for the HbA1c value distribution because 66 of 215 looked low."
