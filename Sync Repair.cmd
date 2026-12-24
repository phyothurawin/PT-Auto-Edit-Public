@echo off
cd /d "%~dp0clip-tool"
start "" pythonw.exe "%~dp0clip-tool\sync_repair.py"
