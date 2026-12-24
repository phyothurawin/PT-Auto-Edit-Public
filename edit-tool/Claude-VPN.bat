
@echo off
title Claude Code - Hiddify Proxy

echo =====================================
echo       CLAUDE CODE VPN LAUNCHER
echo =====================================
echo.

echo Checking Hiddify proxy...

powershell -NoProfile -Command "if (Test-NetConnection 127.0.0.1 -Port 12334 -InformationLevel Quiet) { exit 0 } else { exit 1 }"

if errorlevel 1 (
    echo.
    echo ERROR: Hiddify proxy is not running!
    echo Please connect Hiddify and try again.
    echo.
    pause
    exit /b 1
)

echo Hiddify proxy detected!
echo Configuring Claude Code...

set "HTTP_PROXY=http://127.0.0.1:12334"
set "HTTPS_PROXY=http://127.0.0.1:12334"
set "http_proxy=http://127.0.0.1:12334"
set "https_proxy=http://127.0.0.1:12334"

echo.
echo Starting Claude Code...
echo.

claude

echo.
echo Claude Code has exited.
pause
