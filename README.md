# Mini Clinical Data Platform

A modular, privacy-preserving clinical data ingestion, normalisation, and aggregate query platform built for the **Dumroo Hackathon 2026 (Problem 3: Mini Clinical Data Platform)**.

## Research Question

> How many patients aged 18 or over when they started metformin, with type 2 diabetes, had at least one HbA1c above 5.7% after their first metformin date?

### Headline Answer (Privacy-Protected Store): **66 patients**

| Cohort Step | Count |
|---|---:|
| Total patients loaded | 3,539 |
| With Type 2 diabetes (SNOMED `44054006` "Diabetes", any date) | 382 |
| With metformin (case-insensitive match, RxNorm `860975`) | 215 |
| Diabetes + Metformin | 215 |
| Age >= 18 completed years at earliest metformin `START` | 215 |
| **>= 1 HbA1c (`4548-4`, `%`) > 5.7 on a strictly later calendar day** | **66** |

- **SQLite SQL vs. pandas cross-check:** Both independent implementations return **66** (`sql_pandas_parity = True`).
- **Date-shift invariance:** Answer before date shifting = **66**, after per-patient date shifting = **66** (`invariant = True`).

### Sensitivity Analysis (Alternative Decisions)

| Scenario | Count | Delta vs. Baseline |
|---|---:|---:|
| Baseline (documented rules) | 66 | 0 |
| Allow same-day HbA1c (`obs_date >= first_date`) | 70 | **+4** |
| Include HbA1c == 5.7 (`> 5.6999`) | 68 | **+2** |
| No minimum age filter (`min_age_years = 0`) | 66 | 0 |
| No lifespan filter (`IMPOSSIBLE_DATE` kept) | 66 | 0 |

**Which decisions move the answer:** Only the strict-later-day rule (**+4** if same-day is allowed) and the strict `> 5.7` threshold (**+2** if `== 5.7` is included) change the count. Age >= 18, lifespan filtering, and deduplication have **0** net impact on the headline count of 66.

### Diabetic Metformin Cohort Funnel (N = 215)

| Subgroup of the 215 Diabetic Metformin Patients (Age >= 18) | Count | Share |
|---|---:|---:|
| Total diabetic metformin patients (age >= 18) | 215 | 100.0% |
| With any HbA1c (`4548-4`, `%`) on any date | 209 | 97.2% |
| With any HbA1c **after** first metformin day (`obs_date > first_date`) | 206 | 95.8% |
| With any HbA1c **> 5.7%** on any date | 70 | 32.6% |
| With all HbA1c rows on/before first metformin day (or no later HbA1c) | 9 | 4.2% |
| **With HbA1c > 5.7% after first metformin day (Final Cohort)** | **66** | **30.7%** |

### Independent Raw-CSV Cross-Check

Running `python scripts/independent_check.py --data coherent-clinical-data-csv` directly on the raw CSVs (no `cdp.ingest`, no cleaning, no lifespan filter, no deduplication) yields **66** — matching the protected pipeline exactly.

**HbA1c (`4548-4`, `%`) distribution:** All rows (`n=31,234`): `min=2.30, Q1=3.90, median=5.40, Q3=6.10, max=9.60`; 215-cohort post-metformin rows (`n=9,563`): `min=2.30, Q1=2.50, median=3.00, Q3=5.40, max=9.60` — showing that over 75% of post-metformin tests in this synthetic cohort are at or below 5.40%, so only the upper tail drives the 66 patients above 5.7%.

**Data-quality note:** HbA1c values below ~4% occur in this synthetic data (cohort median 3.0% after metformin); they were kept because the question uses the data as written; this explains why only 70/215 ever exceed 5.7%.

### Excluded Diabetes-Related Codes

Only SNOMED `44054006` ("Diabetes") was matched. Other diabetes-related codes present in `conditions.csv` and excluded: `15777000` (Prediabetes: 1,516), `127013003` (Diabetic renal disease: 234), `368581000119106` (Neuropathy due to T2DM: 139), `422034002` (Diabetic retinopathy: 111), `1551000119108` (Nonproliferative retinopathy: 66), `90781000119102` (Microalbuminuria: 35), `97331000119101` (Macular edema/retinopathy: 32), `1501000119109` (Proliferative retinopathy: 25), `60951000119105` (Blindness due to T2DM: 1), `427089005` (Diabetes from Cystic Fibrosis: 1), `157141000119108` (Proteinuria due to T2DM: 1).

---

## Quick Start

### 1. Setup (One Command)
```bash
pip install -e ".[dev]"
```

### 2. Run Pipeline (One Command)
```bash
python -m cdp run --data coherent-clinical-data-csv --out out
```
Works on any folder with the same 4-CSV layout (`patients.csv`, `conditions.csv`, `medications.csv`, `observations.csv`).

### 3. Query API (CLI & HTTP)
```bash
# CLI aggregate query (refuses counts < 10)
python -m cdp query --db out/clinical_protected.sqlite --condition-code 44054006 --drug metformin

# Start FastAPI server (POST /query, GET /health)
python -m cdp serve --db out/clinical_protected.sqlite --port 8000
```

### 4. Run Automated Tests & Linter
```bash
python -m pytest -v
python -m ruff check cdp tests
```

---

## Normalisation Rules & Impact

| Rule | Description | Rows Affected |
|---|---|---:|
| ISO Date Normalisation | Truncate timestamps (`YYYY-MM-DDTHH:MM:SSZ`) to calendar `YYYY-MM-DD` without timezone conversion | All dated rows |
| `DUPLICATE_ROW` | Remove exact duplicate rows on `(patient, encounter, date, code, ...)` | 1,355 |
| `IMPOSSIBLE_DATE` | Reject dates before `BIRTHDATE`, after `DEATHDATE`, or `STOP < START` (`medications`: 141 `START > DEATHDATE`, 70 `STOP < START` [incl. 1 metformin row]; `observations`: 2,081 `DATE > DEATHDATE` [0 HbA1c rows]; `conditions`: 0) | 2,292 |
| `ORPHAN_PATIENT` | Reject clinical rows whose `PATIENT` is missing from `patients.csv` | 0 (real) / tested |
| `INVALID_UNIT` | Require canonical unit (`%`) for HbA1c (`4548-4`) | 0 (real) / tested |
| `NON_NUMERIC_VALUE` | Reject non-numeric `VALUE` on numeric-typed or lab rows | 0 (real) / tested |
| Generic Drug Normalisation | Normalise medication descriptions to lowercase generic names (`metformin`) | 28,064 metformin rows |

All rejected/removed rows are written to `out/reject_log.csv` using row numbers and pseudonymised IDs only (no PII).

---

## Privacy Method & Residual Risks

- **Field Minimization:** 19 of 25 `patients.csv` columns (names, SSN, drivers, passport, address, city, ZIP, lat/lon, etc.) are dropped at ingestion; only `patient_id`, `birthdate`, `deathdate`, `gender`, and `state` are retained.
- **Keyed Pseudonymisation:** `Id`/`PATIENT` and `ENCOUNTER` are replaced with keyed HMAC-SHA256 tokens (`pat_...`, `enc_...`) using a 256-bit key stored outside git (`secrets/hmac.key`).
- **Per-Patient Date Shifting:** All dates for a patient are shifted by the same deterministic keyed offset (`[-180, +180]` days) across all 4 tables.
- **Small-Cell & Differencing Protection:** Query API refuses any count `< 10` and blocks session differencing/tracker queries.
- **Residual Risks (What Remains Risky):** This system is **not** claimed to be "HIPAA compliant" or "anonymous". Rare clinical combinations (quasi-identifiers), unlinked multi-session queries (`session_id` rotation), or compromise of `secrets/hmac.key` could still enable re-identification.

---

## Credits

- **Dataset:** Coherent Data Set, MITRE Corporation, licensed under **CC BY 4.0**.
- **Libraries:** Python 3.14 standard library (`sqlite3`, `hmac`, `hashlib`, `csv`, `decimal`), `pandas`, `FastAPI`, `Uvicorn`, `Pydantic`, `pytest`, `ruff`.
