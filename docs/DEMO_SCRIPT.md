# Demo Recording Script (Max 3 Minutes)

**Setup before recording:**
- Open your own PowerShell terminal inside the repo root with a large, readable font (16–18 pt).
- Keep `coherent-clinical-data-csv/`, `out/`, and `secrets/` contents off-screen (only aggregate numbers appear).
- Run `.\scripts\run_demo.ps1` and press **Enter** between steps while speaking or adding captions.

---

## Step-by-Step Captions & Timing (~2 min 45 sec total)

1. **[0:00 – 1:15] Run the Pipeline on the Real Data Folder (`66` + Reject Summary + Date-Shift Check)**
   - *Command:* `python -m cdp run --data coherent-clinical-data-csv --out out`
   - *Caption:* "Ingesting 1.89M synthetic rows into a privacy-protected SQLite store (HMAC IDs + per-patient date shift). SQLite SQL and pandas both answer 66, date-shift check is 66 -> 66 (invariant=True), and 3,647 bad/duplicate rows are logged without PII."

2. **[1:15 – 1:45] Independent Raw-CSV Check & 215-Patient Funnel**
   - *Command:* `python scripts/independent_check.py --data coherent-clinical-data-csv`
   - *Caption:* "Independent raw-CSV parser confirms 66, breaks down the 2,292 IMPOSSIBLE_DATE rejects, and shows the 215-patient funnel (95.8% tested after metformin; 4.2% all on/before)."

3. **[1:45 – 2:20] Automated Bad-Input & Privacy Attack Tests**
   - *Command:* `python -m pytest -v -k "wrong_lab_unit or impossible or orphan or duplicate or non_numeric or small_cell_refused or differencing"`
   - *Caption:* "Automated tests prove the pipeline rejects wrong units (mmol/mol), impossible/pre-birth dates, unknown patients, duplicate rows, non-numeric values, small-cell queries (<10), and differencing pairs."

4. **[2:20 – 2:55] Query CLI (Allowed >= 10 vs. Refused < 10)**
   - *Commands:*
     - `python -m cdp query --db out/clinical_protected.sqlite --condition-code 44054006 --drug metformin`
     - `python -m cdp query --db out/clinical_protected.sqlite --condition-code 44054006 --drug metformin --lab-code 4548-4 --lab-gt 8.5`
   - *Caption:* "Query CLI returns aggregate count (215) when >= 10, and refuses (< 10) without leaking individual records."
