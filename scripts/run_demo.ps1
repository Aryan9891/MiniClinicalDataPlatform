# Interactive demo runner for captioned screen recording (max 3 minutes).
# Usage: .\scripts\run_demo.ps1

$ErrorActionPreference = "Stop"
function global:prompt { "cdp> " }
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
python -m pytest -rA -q -W ignore -k "wrong_lab_unit or impossible or orphan or duplicate or non_numeric or small_cell_refused or differencing"
Read-Host "`nPress Enter for Step 4 (Query CLI: Allowed vs. Refused < 10)..."

Clear-Host
Write-Host "=== STEP 4: Query CLI (Allowed >= 10 vs. Refused < 10) ===" -ForegroundColor Cyan
Write-Host "> Allowed query (Diabetes 44054006 + metformin):" -ForegroundColor Yellow
python -m cdp query --db out/clinical_protected.sqlite --condition-code 44054006 --drug metformin
Write-Host "`n> Refused query (Diabetes + metformin + HbA1c > 8.5%, count < 10):" -ForegroundColor Yellow
$ErrorActionPreference = "Continue"
python -m cdp query --db out/clinical_protected.sqlite --condition-code 44054006 --drug metformin --lab-code 4548-4 --lab-gt 8.5
$ErrorActionPreference = "Stop"
Write-Host "`nDemo complete!" -ForegroundColor Green
Read-Host "`nPress Enter to close..."
