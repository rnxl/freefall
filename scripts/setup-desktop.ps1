param([string]$Python = 'python', [switch]$Dev)
$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
$venvPython = Join-Path $repo '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $venvPython)) {
    & $Python -m venv (Join-Path $repo '.venv')
    if ($LASTEXITCODE -ne 0) { throw 'Creating the Freefall environment failed. Install Python 3.11 or newer.' }
}
$package = if ($Dev) { "${repo}[dev]" } else { $repo }
& $venvPython -m pip install -e $package
if ($LASTEXITCODE -ne 0) { throw 'Installing Freefall dependencies failed.' }
Write-Host "Freefall desktop ready: $venvPython -m freefall desktop --mode drive"
