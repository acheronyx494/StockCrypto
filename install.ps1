# StockCrypto installer for Windows.
# Creates a local .venv, installs the dependencies, and adds this folder to
# your user PATH so `StockCrypto` works from any new terminal.

$ErrorActionPreference = "Stop"
$Dir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Dir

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
