param([string]$Output = "windows-verification.json")
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
$revision = (git rev-parse HEAD).Trim()
$os = (Get-CimInstance Win32_OperatingSystem).Caption
$installedPython = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"
if (Test-Path -LiteralPath $installedPython) {
    & $installedPython -m venv .venv
} else {
    py -3.12 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Python 3.12 is required." }
}
$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
& $python -m pip install -r requirements.txt
& $python -m pytest -q
$env:AGRI_DB = Join-Path $env:TEMP ("agriculture-review-" + [guid]::NewGuid().ToString() + ".sqlite3")
$server = Start-Process -FilePath $python -ArgumentList "-m","uvicorn","app:app","--host","127.0.0.1","--port","8012" -PassThru -WindowStyle Hidden
try {
    $ready = $false
    for ($i = 0; $i -lt 30; $i++) {
        try {
            $health = Invoke-RestMethod "http://127.0.0.1:8012/health" -TimeoutSec 2
            $ready = $true
            break
        } catch { Start-Sleep -Seconds 1 }
    }
    if (-not $ready) { throw "Application did not become ready on port 8012." }
    $results = @()
    foreach ($name in @("scenario_success.json","scenario_unavailable.json")) {
        $file = Join-Path $PSScriptRoot ("scenarios\irrigation\" + $name)
        $body = Get-Content -LiteralPath $file -Raw -Encoding UTF8
        $case = Invoke-RestMethod -Uri "http://127.0.0.1:8012/api/irrigation/run" -Method Post -ContentType "application/json" -Body $body
        $results += [pscustomobject]@{
            file = $name
            clock = $case.run.time
            water_valid_until = $case.run.submitted.water.valid_until
            decision_state = $case.run.decision_payload.decision_state
            reason_code = $case.run.decision_payload.reason_code
            has_recommended_m3 = $case.run.decision_payload.PSObject.Properties.Name -contains "recommended_m3"
            recommended_m3 = $case.run.decision_payload.recommended_m3
        }
    }
    [pscustomobject]@{
        os = $os
        python = (& $python --version)
        revision = $revision
        health = $health
        results = $results
    } | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $Output -Encoding UTF8
    Write-Host "Verification saved to $Output"
} finally {
    Stop-Process -Id $server.Id -ErrorAction SilentlyContinue
    Remove-Item Env:AGRI_DB -ErrorAction SilentlyContinue
}
