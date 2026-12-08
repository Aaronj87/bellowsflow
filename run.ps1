# BellowsFlow - local launcher (Windows PowerShell).
# Creates a project-local virtualenv on first run, installs the single
# runtime dependency (Flask), and starts the app on 127.0.0.1:5860.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path ".venv")) {
    python -m venv .venv
    & .\.venv\Scripts\pip install -q -r requirements.txt
}
& .\.venv\Scripts\python app.py
