# StockCrypto installer for Windows.
# Creates a local .venv, installs the dependencies, checks that everything
# imports, and adds this folder to your user PATH so `StockCrypto` works from
# any new terminal.

$ErrorActionPreference = "Stop"
$Dir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Dir

$App = Join-Path $Dir "StockCrypto.py"
if (-not (Test-Path $App)) {
    Write-Host "StockCrypto.py wasn't found next to install.ps1." -ForegroundColor Red
    Write-Host "Keep the whole StockCrypto folder together and run install.ps1 again."
    exit 1
}

function Find-Python {
    $candidates = @(
        @{ Exe = "python"; Args = @() },
        @{ Exe = "py"; Args = @("-3") }
    )
    foreach ($c in $candidates) {
        $cmd = Get-Command $c.Exe -ErrorAction SilentlyContinue
        if (-not $cmd) { continue }
        & $c.Exe @($c.Args) -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" *> $null
        if ($LASTEXITCODE -eq 0) { return $c }
    }
    return $null
}

$py = Find-Python
if (-not $py) {
    Write-Host "Couldn't find Python 3.12 or newer." -ForegroundColor Red
    Write-Host "Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'),"
    Write-Host "then run this script again."
    exit 1
}

$venvPython = Join-Path $Dir ".venv\Scripts\python.exe"
if (Test-Path $venvPython) {
    & $venvPython -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "The existing .venv uses an unsupported Python version. Recreating it ..." -ForegroundColor Yellow
        Remove-Item -Recurse -Force (Join-Path $Dir ".venv")
    }
}
if (-not (Test-Path $venvPython)) {
    Write-Host "Creating a virtual environment in .venv ..."
    & $py.Exe @($py.Args) -m venv .venv
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Couldn't create the virtual environment." -ForegroundColor Red
        exit 1
    }
}

Write-Host "Installing dependencies ..."
& $venvPython -m pip install --quiet --upgrade pip
& $venvPython -m pip install --quiet -r requirements.txt
if ($LASTEXITCODE -ne 0) {
    Write-Host "Installing the dependencies failed. Check your internet connection and try again." -ForegroundColor Red
    exit 1
}

Write-Host "Building the optional Rust history processor (Python fallback remains available) ..."
& $venvPython -m pip install --quiet --no-deps -e .
if ($LASTEXITCODE -ne 0) {
    Write-Host "The package install failed. Check the build output above and try again." -ForegroundColor Red
    exit 1
}

Write-Host "Checking the install ..."
& $venvPython -c "import numpy, pandas, scipy, rich, plotext, yfinance, requests" *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "The packages installed, but importing them failed." -ForegroundColor Red
    Write-Host "Try deleting the .venv folder and running install.ps1 again."
    exit 1
}
$rustStatus = & $venvPython -c "from stockcrypto.providers.normalize import RUST_ACCELERATION_AVAILABLE; print('enabled' if RUST_ACCELERATION_AVAILABLE else 'Python fallback')"
Write-Host "History processor: $rustStatus"
$version = & $venvPython -X utf8 $App --version
if ($LASTEXITCODE -ne 0 -or -not $version) {
    Write-Host "StockCrypto couldn't start after installing. Check the error above." -ForegroundColor Red
    exit 1
}
Write-Host "Installed $version" -ForegroundColor Green

# Add this folder to the user PATH if it isn't already there.
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
$parts = @()
if ($userPath) { $parts = $userPath -split ";" | Where-Object { $_ -ne "" } }
if ($parts -notcontains $Dir) {
    $newPath = (@($parts) + $Dir) -join ";"
    [Environment]::SetEnvironmentVariable("Path", $newPath, "User")
    Write-Host "Added $Dir to your user PATH."
}

Write-Host ""
Write-Host "Done! Open a new terminal and type:" -ForegroundColor Green
Write-Host "  StockCrypto"
Write-Host "Try 'StockCrypto AAPL' for a single report or 'StockCrypto --help' for every option."
