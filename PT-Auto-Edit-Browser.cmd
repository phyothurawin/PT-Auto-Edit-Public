@echo off
setlocal
pushd "%~dp0clip-tool" 2>nul || (
  echo Place this launcher beside PT Auto Edit.bat in your PT-Auto-Edit folder.
  pause
  exit /b 1
)
python.exe -c "import desktop, os; desktop.ensure_tool('clip'); os.startfile(desktop.origin('clip') + '/desktop/choose')"
if errorlevel 1 (
  echo Could not open PT Auto Edit in your default browser.
  pause
  popd
  exit /b 1
)
popd
