$ErrorActionPreference = 'Stop'
$ScriptDir = $PSScriptRoot
if (-not $ScriptDir) { $ScriptDir = 'D:\Projects\ZeptoNew' }
$ScriptPath = Join-Path $ScriptDir 'zepto_quick_scan.py'

# Locate pythonw.exe safely (windowless python so no console popups appear)
$PythonwExe = 'C:\Users\jaira\AppData\Local\Programs\Python\Python313\pythonw.exe'
if (-not (Test-Path $PythonwExe)) {
    $cmd = Get-Command 'pythonw.exe' -ErrorAction SilentlyContinue
    if ($cmd) {
        $PythonwExe = $cmd.Source
    } else {
        $cmdPy = Get-Command 'python.exe' -ErrorAction SilentlyContinue
        if ($cmdPy) {
            $dir = Split-Path $cmdPy.Source
            $candidate = Join-Path $dir 'pythonw.exe'
            if (Test-Path $candidate) {
                $PythonwExe = $candidate
            } else {
                $PythonwExe = $cmdPy.Source
            }
        } else {
            $PythonwExe = 'pythonw.exe'
        }
    }
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  Configuring Zepto Deals Hourly Task (:02 of every hour)   " -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  Script:     $ScriptPath"
Write-Host "  Python:     $PythonwExe (Background/Silent, No Command Prompt)"
Write-Host "  WorkingDir: $ScriptDir"
Write-Host ""

# 1. Remove legacy batch tasks and any prior single task
Write-Host "[1/2] Removing legacy or duplicate tasks..." -ForegroundColor Yellow
$oldTasks = @("ZeptoQuickScanBot", "ZeptoQuickScanBot_BatchA", "ZeptoQuickScanBot_BatchB")
foreach ($tname in $oldTasks) {
    try {
        Unregister-ScheduledTask -TaskName $tname -Confirm:$false -ErrorAction SilentlyContinue
    } catch {}
    try {
        & schtasks /delete /tn $tname /f 2>$null | Out-Null
    } catch {}
    Write-Host "  ✔ Cleared '$tname'" -ForegroundColor Gray
}

# Settings
$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 10) `
    -Hidden

# 2. Register single hourly task at :02 of every hour
$now = Get-Date
$startAt = Get-Date -Hour $now.Hour -Minute 2 -Second 0
if ($startAt -le $now) {
    $startAt = $startAt.AddHours(1)
}

$Action = New-ScheduledTaskAction -Execute $PythonwExe -Argument "`"$ScriptPath`"" -WorkingDirectory $ScriptDir
$Trigger = New-ScheduledTaskTrigger -Once -At $startAt -RepetitionInterval (New-TimeSpan -Hours 1) -RepetitionDuration (New-TimeSpan -Days 3650)

Write-Host "`n[2/2] Registering 'ZeptoQuickScanBot' (:02 minute mark, every hour)..." -ForegroundColor Cyan
$registered = $false
try {
    Register-ScheduledTask -TaskName 'ZeptoQuickScanBot' `
        -Action $Action `
        -Trigger $Trigger `
        -Settings $Settings `
        -Description "Zepto Deals Hourly Watchlist Scan (at :02 of every hour)" -Force | Out-Null
    $registered = $true
} catch {
    Write-Host "[!] Register-ScheduledTask warning: $($_.Exception.Message). Trying schtasks..." -ForegroundColor Yellow
    try {
        & schtasks /Create /TN "ZeptoQuickScanBot" /SC HOURLY /MO 1 /ST $startAt.ToString("HH:mm") /TR "`"$PythonwExe`" `"$ScriptPath`"" /F 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { $registered = $true }
    } catch {}
}

if ($registered) {
    Write-Host "  ✔ 'ZeptoQuickScanBot' registered! Next run: $($startAt.ToString('yyyy-MM-dd HH:mm:ss'))" -ForegroundColor Green
} else {
    Write-Host "  ✖ Failed to register 'ZeptoQuickScanBot'." -ForegroundColor Red
}

Write-Host "`n============================================================" -ForegroundColor Cyan
Write-Host "  Current Task Scheduler Status" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Get-ScheduledTask -TaskName 'ZeptoQuickScanBot*' -ErrorAction SilentlyContinue | Format-Table TaskName, State
Get-ScheduledTaskInfo -TaskName 'ZeptoQuickScanBot' -ErrorAction SilentlyContinue | Format-List TaskName, NextRunTime, LastRunTime
