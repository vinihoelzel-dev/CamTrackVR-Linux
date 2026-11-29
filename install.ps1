$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Get-Command py -ErrorAction SilentlyContinue)) { throw "Python launcher 'py' was not found." }
& py -3.11 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install --upgrade pip setuptools wheel
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path models\pose_landmarker_lite.task)) {
  & .\.venv\Scripts\python.exe tools\download_model.py
}
Write-Host "CamTrackVR installed. Run .\run.bat" -ForegroundColor Green
