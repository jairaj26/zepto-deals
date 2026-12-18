@echo off
setlocal
cd /d "%~dp0"

echo ========================================================
echo   Setting up Zepto Quick Scan Dual Batch Tasks
echo   - Batch A: Staples & Groceries at :02 of every hour
echo   - Batch B: Personal Care & Home at :32 of every hour
echo ========================================================
echo.

:: Check for Administrative Rights and elevate if needed
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Requesting Administrator privileges to configure Scheduled Tasks...
    powershell -NoProfile -Command "Start-Process cmd -ArgumentList '/c \"\"%~f0\"\"' -Verb RunAs"
    exit /b
)

:: Run PowerShell script with ExecutionPolicy Bypass
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_task.ps1"

if %errorlevel% equ 0 (
    echo.
    echo Tasks successfully registered!
    echo   - Legacy ZeptoQuickScanBot removed.
    echo   - Batch A (Staples) runs at :02 of every hour.
    echo   - Batch B (Home/Personal Care) runs at :32 of every hour.
    echo   - Both tasks run on AC and Battery power.
    echo.
    echo Useful commands:
    echo   Run Batch A now: schtasks /run /tn "ZeptoQuickScanBot_BatchA"
    echo   Run Batch B now: schtasks /run /tn "ZeptoQuickScanBot_BatchB"
    echo   List tasks:      schtasks /query /tn "ZeptoQuickScanBot*"
    echo   Delete Batch A:  schtasks /delete /tn "ZeptoQuickScanBot_BatchA" /f
    echo   Delete Batch B:  schtasks /delete /tn "ZeptoQuickScanBot_BatchB" /f
) else (
    echo.
    echo [!] Failed to register tasks.
)
echo.
pause
