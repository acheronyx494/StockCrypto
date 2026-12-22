@echo off
setlocal
set "DIR=%~dp0"
if exist "%DIR%.venv\Scripts\python.exe" goto use_venv
python -c "import sys" >nul 2>nul
if not errorlevel 1 goto use_python
py -3 -c "import sys" >nul 2>nul
if not errorlevel 1 goto use_py
echo StockCrypto needs Python 3.12 or newer, but I couldn't find it.
echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
echo Or run install.ps1 in this folder, then try again.
exit /b 1

:use_venv
"%DIR%.venv\Scripts\python.exe" "%DIR%StockCrypto.py" %*
exit /b %errorlevel%

:use_python
python "%DIR%StockCrypto.py" %*
exit /b %errorlevel%

:use_py
py -3 "%DIR%StockCrypto.py" %*
exit /b %errorlevel%
