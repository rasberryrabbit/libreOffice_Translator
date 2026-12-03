@echo off
setlocal
cd /d "%~dp0"
py -m pip install --upgrade pyinstaller
py -m PyInstaller --clean --onefile --name calctranslator_native_host host.py
if errorlevel 1 exit /b 1
echo Built native\dist\calctranslator_native_host.exe
