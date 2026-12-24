@echo off
cd /d "%~dp0"
set C=%ProgramFiles%\Google\Chrome\Application\chrome.exe
if not exist "%C%" set C=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe
if not exist "%C%" set C=%LocalAppData%\Google\Chrome\Application\chrome.exe
if exist "%C%" (start "" /b cmd /c "timeout /t 2 >nul & "%C%" --app=http://localhost:8771/editor") else (start "" /b cmd /c "timeout /t 2 >nul & start msedge --app=http://localhost:8771/editor")
python server.py 8771
