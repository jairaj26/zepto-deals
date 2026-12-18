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
Write-Host "  Configuring Zepto Quick Scan Dual Batch Tasks (:02 & :32) " -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  Script:     $ScriptPath"
Write-Host "  Python:     $PythonwExe (Background/Silent, No Command Prompt)"
Write-Host "  WorkingDir: $ScriptDir"
Write-Host ""

# 1. Delete legacy single task if present
Write-Host "[1/3] Removing legacy or duplicate tasks..." -ForegroundColor Yellow
$legacyTasks = @("ZeptoQuickScanBot", "ZeptoQuickScanBot_BatchA", "ZeptoQuickScanBot_BatchB")
foreach ($tname in $legacyTasks) {
    try {
        Unregister-ScheduledTask -TaskName $tname -Confirm:$false -ErrorAction SilentlyContinue
    } catch {}
    try {
        & schtasks /delete /tn $tname /f 2>$null | Out-Null
    } catch {}
    Write-Host "  ✔ Cleared '$tname'" -ForegroundColor Gray
}

# Settings shared across both batches
$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 10) `
    -Hidden

$now = Get-Date

# ------------------------------------------------------------
# 2. Configure Batch A: Staples & Groceries (:02 of every hour)
# ------------------------------------------------------------
$startAtA = Get-Date -Hour $now.Hour -Minute 2 -Second 0
if ($startAtA -le $now) {
    $startAtA = $startAtA.AddHours(1)
}

$ActionA = New-ScheduledTaskAction -Execute $PythonwExe -Argument "`"$ScriptPath`" --batch A" -WorkingDirectory $ScriptDir
$TriggerA = New-ScheduledTaskTrigger -Once -At $startAtA -RepetitionInterval (New-TimeSpan -Hours 1) -RepetitionDuration (New-TimeSpan -Days 3650)

Write-Host "`n[2/3] Registering 'ZeptoQuickScanBot_BatchA' (:02 minute mark)..." -ForegroundColor Cyan
$registeredA = $false
try {
    Register-ScheduledTask -TaskName 'ZeptoQuickScanBot_BatchA' `
        -Action $ActionA `
        -Trigger $TriggerA `
        -Settings $Settings `
        -Description "Zepto Quick Scan Hourly Deals: Batch A (Staples & Groceries at :02)" -Force | Out-Null
    $registeredA = $true
} catch {
    Write-Host "[!] Register-ScheduledTask warning for Batch A: $($_.Exception.Message). Trying schtasks..." -ForegroundColor Yellow
    try {
        & schtasks /Create /TN "ZeptoQuickScanBot_BatchA" /SC HOURLY /MO 1 /ST $startAtA.ToString("HH:mm") /TR "`"$PythonwExe`" `"$ScriptPath`" --batch A" /F 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { $registeredA = $true }
    } catch {}
}

if ($registeredA) {
    Write-Host "  ✔ Batch A registered successfully! Next run: $($startAtA.ToString('yyyy-MM-dd HH:mm:ss'))" -ForegroundColor Green
} else {
    Write-Host "  ✖ Failed to register Batch A." -ForegroundColor Red
}

# ------------------------------------------------------------
# 3. Configure Batch B: Personal Care & Home (:32 of every hour)
# ------------------------------------------------------------
$startAtB = Get-Date -Hour $now.Hour -Minute 32 -Second 0
if ($startAtB -le $now) {
    $startAtB = $startAtB.AddHours(1)
}

$ActionB = New-ScheduledTaskAction -Execute $PythonwExe -Argument "`"$ScriptPath`" --batch B" -WorkingDirectory $ScriptDir
$TriggerB = New-ScheduledTaskTrigger -Once -At $startAtB -RepetitionInterval (New-TimeSpan -Hours 1) -RepetitionDuration (New-TimeSpan -Days 3650)

Write-Host "`n[3/3] Registering 'ZeptoQuickScanBot_BatchB' (:32 minute mark)..." -ForegroundColor Cyan
$registeredB = $false
try {
    Register-ScheduledTask -TaskName 'ZeptoQuickScanBot_BatchB' `
        -Action $ActionB `
        -Trigger $TriggerB `
        -Settings $Settings `
        -Description "Zepto Quick Scan Hourly Deals: Batch B (Personal Care & Home at :32)" -Force | Out-Null
    $registeredB = $true
} catch {
    Write-Host "[!] Register-ScheduledTask warning for Batch B: $($_.Exception.Message). Trying schtasks..." -ForegroundColor Yellow
    try {
        & schtasks /Create /TN "ZeptoQuickScanBot_BatchB" /SC HOURLY /MO 1 /ST $startAtB.ToString("HH:mm") /TR "`"$PythonwExe`" `"$ScriptPath`" --batch B" /F 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { $registeredB = $true }
    } catch {}
}

if ($registeredB) {
    Write-Host "  ✔ Batch B registered successfully! Next run: $($startAtB.ToString('yyyy-MM-dd HH:mm:ss'))" -ForegroundColor Green
} else {
    Write-Host "  ✖ Failed to register Batch B." -ForegroundColor Red
}

Write-Host "`n============================================================" -ForegroundColor Cyan
Write-Host "  Current Task Scheduler Status" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Get-ScheduledTask -TaskName 'ZeptoQuickScanBot*' -ErrorAction SilentlyContinue | Format-Table TaskName, State
Get-ScheduledTaskInfo -TaskName 'ZeptoQuickScanBot_BatchA' -ErrorAction SilentlyContinue | Format-List TaskName, NextRunTime, LastRunTime
Get-ScheduledTaskInfo -TaskName 'ZeptoQuickScanBot_BatchB' -ErrorAction SilentlyContinue | Format-List TaskName, NextRunTime, LastRunTime
