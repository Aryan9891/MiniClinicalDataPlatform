# Interactive demo runner for captioned screen recording (max 3 minutes).
# Usage: .\scripts\run_demo.ps1

$ErrorActionPreference = "Stop"
Clear-Host

Write-Host "=== STEP 1: Run Privacy-Protected Pipeline (Real Data, Aggregate Output Only) ===" -ForegroundColor Cyan
python -m cdp run --data coherent-clinical-data-csv --out out
Read-Host "`nPress Enter for Step 2 (Independent Raw-CSV Check & Funnel)..."

Clear-Host
Write-Host "=== STEP 2: Independent Raw-CSV Check, Reject Breakdown & 215-Patient Funnel ===" -ForegroundColor Cyan
python scripts/independent_check.py --data coherent-clinical-data-csv
Read-Host "`nPress Enter for Step 3 (Bad-Input & Privacy Attack Tests)..."

Clear-Host
Write-Host "=== STEP 3: Automated Bad-Input & Privacy Attack Tests ===" -ForegroundColor Cyan
python -m pytest -v -k "wrong_lab_unit or impossible or small_cell_refused or differencing"
Write-Host "`nDemo complete!" -ForegroundColor Green
