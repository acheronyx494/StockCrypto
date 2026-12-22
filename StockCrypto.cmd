@echo off
setlocal EnableExtensions
rem ==========================================================================
rem  StockCrypto launcher for Windows.
rem
rem  Order of preference:
rem    1. The local .venv created by install.ps1
rem    2. python on PATH
rem    3. the py -3 launcher
rem
rem  Before starting the app it checks that Python is 3.12 or newer and that
rem  the packages from requirements.txt can be found. If something is missing
rem  it prints a short, plain-English hint instead of a Python traceback.
rem ==========================================================================

set "DIR=%~dp0"
set "APP=%DIR%StockCrypto.py"
set "VENV_PY=%DIR%.venv\Scripts\python.exe"
set "MODULES=numpy pandas scipy rich plotext yfinance requests"

if not exist "%APP%" (
    echo StockCrypto.py was not found next to this launcher.
    echo Keep StockCrypto.cmd in the same folder as StockCrypto.py and try again.
    exit /b 1
)

if exist "%VENV_PY%" goto use_venv

rem --- python on PATH ---------------------------------------------------------
python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>nul
if errorlevel 1 goto try_py
python -c "import importlib.util as u; raise SystemExit(0 if all(u.find_spec(m) for m in '%MODULES%'.split()) else 1)" >nul 2>nul
if errorlevel 1 goto missing_deps
goto use_python

rem --- py -3 launcher ---------------------------------------------------------
:try_py
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>nul
if errorlevel 1 goto no_python
py -3 -c "import importlib.util as u; raise SystemExit(0 if all(u.find_spec(m) for m in '%MODULES%'.split()) else 1)" >nul 2>nul
if errorlevel 1 goto missing_deps
goto use_py

:no_python
echo StockCrypto needs Python 3.12 or newer, but I couldn't find it.
echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
echo Or run install.ps1 in this folder, then try again.
exit /b 1

:missing_deps
echo Python is installed, but StockCrypto's packages are missing or incomplete.
echo Run install.ps1 once to set everything up in a local .venv:
echo   powershell -ExecutionPolicy Bypass -File "%DIR%install.ps1"
echo Then open a new terminal and type: StockCrypto
exit /b 1

rem --- start the app in UTF-8 mode so the charts and tables draw cleanly -------
:use_venv
"%VENV_PY%" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>nul
if errorlevel 1 goto old_venv
"%VENV_PY%" -c "import importlib.util as u; raise SystemExit(0 if all(u.find_spec(m) for m in '%MODULES%'.split()) else 1)" >nul 2>nul
if errorlevel 1 goto broken_venv
chcp 65001 >nul 2>nul
"%VENV_PY%" -X utf8 "%APP%" %*
exit /b %errorlevel%

:old_venv
echo The local .venv uses Python older than 3.12.
echo Run install.ps1 to recreate it with a supported Python version:
echo   powershell -ExecutionPolicy Bypass -File "%DIR%install.ps1"
exit /b 1

:broken_venv
echo The local .venv exists, but StockCrypto's packages are missing from it.
echo Run install.ps1 again to repair it:
echo   powershell -ExecutionPolicy Bypass -File "%DIR%install.ps1"
exit /b 1

:use_python
chcp 65001 >nul 2>nul
python -X utf8 "%APP%" %*
exit /b %errorlevel%

:use_py
chcp 65001 >nul 2>nul
py -3 -X utf8 "%APP%" %*
exit /b %errorlevel%
