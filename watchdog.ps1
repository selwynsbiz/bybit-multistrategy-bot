# ============================================================
# Bybit Bot Watchdog — Auto-Restart on Crash
# ============================================================
# Monitors the bot process and restarts it whenever it stops.
# Logs every restart with a timestamp to watchdog.log.
#
# HOW TO RUN (keep this terminal open):
#   cd c:\Users\selwy\Documents\Bybit_Bot
#   powershell -ExecutionPolicy Bypass -File watchdog.ps1
#
# HOW TO STOP:
#   Press Ctrl+C in this terminal, OR close the terminal window.
# ============================================================

$PythonExe  = "C:\Users\selwy\AppData\Local\Programs\Python\Python312\python.exe"
$BotScript  = "main.py"
$BotDir     = "c:\Users\selwy\Documents\Bybit_Bot"
$LogFile    = Join-Path $BotDir "watchdog.log"
$RestartDelaySec = 10   # Wait 10s before restarting after a crash

function Write-Log($msg) {
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $line = "$ts  $msg"
    Write-Host $line
    Add-Content -Path $LogFile -Value $line
}

Write-Log "=== Watchdog Started ==="
Write-Log "Monitoring: $PythonExe $BotScript"
Write-Log "Bot directory: $BotDir"

$restartCount = 0

while ($true) {
    Write-Log "--- Starting bot (restart #$restartCount) ---"

    # Launch bot — wait for it to exit
    $proc = Start-Process `
        -FilePath $PythonExe `
        -ArgumentList $BotScript `
        -WorkingDirectory $BotDir `
        -NoNewWindow `
        -PassThru

    $proc.WaitForExit()
    $exitCode = $proc.ExitCode

    Write-Log "Bot exited with code $exitCode."

    # Check whether the kill switch fired (read last 20 lines of bot log)
    $killSwitchFired = $false
    try {
        $recentLog = Get-Content (Join-Path $BotDir "bot_run.log") -Tail 20 -ErrorAction SilentlyContinue
        if ($recentLog -match "KILL SWITCH") {
            $killSwitchFired = $true
        }
    } catch {}

    if ($killSwitchFired) {
        Write-Log "!!! KILL SWITCH detected in logs — NOT auto-restarting. Market conditions may be dangerous."
        Write-Log "!!! Bot will resume in 30 minutes. Close this window to cancel."
        Write-Log "!!! Or run: python manual_override.py status"
        Start-Sleep -Seconds 1800   # 30 minute cooldown
        Write-Log "Kill switch cooldown complete. Restarting bot..."
    } else {
        Write-Log "Waiting ${RestartDelaySec}s before restart #$($restartCount + 1)..."
        Start-Sleep -Seconds $RestartDelaySec
    }

    $restartCount++
}
