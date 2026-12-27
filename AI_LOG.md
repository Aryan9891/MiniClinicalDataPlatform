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

<!-- Add your own entries below -->
