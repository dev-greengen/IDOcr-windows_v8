# Auto-restarting launcher for the document watcher on Windows.
# Place this script in the project root (v8) and configure Task Scheduler to run it at logon.

# Debug info for troubleshooting
"[debug] Script dir: $($MyInvocation.MyCommand.Path)" | Write-Host

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$watcherDir = Split-Path -Parent $scriptDir
$venvActivate = Join-Path $watcherDir ".venv\Scripts\Activate.ps1"
$pythonExe = Join-Path $watcherDir ".venv\Scripts\python.exe"
$logDir = Join-Path $watcherDir "logs"
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
$logFile = Join-Path $logDir "watcher_autostart.log"
$controllerPath = [System.IO.Path]::GetFullPath((Join-Path $scriptDir "..\controller.py"))

"[debug] watcherDir: $watcherDir" | Write-Host
"[debug] venv activate: $venvActivate" | Write-Host
"[debug] pythonExe: $pythonExe" | Write-Host
"[debug] controller path: $controllerPath" | Write-Host
$logDir = Join-Path $watcherDir "logs"
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
$logFile = Join-Path $logDir "watcher_autostart.log"

if (-not (Test-Path $pythonExe)) {
    $message = "[$(Get-Date -Format o)] Missing virtual environment at $pythonExe"
    $message | Out-File -FilePath $logFile -Append
    Write-Host $message
    exit 1
}

if (-not (Test-Path $controllerPath)) {
    $message = "[$(Get-Date -Format o)] controller.py not found at $controllerPath"
    $message | Out-File -FilePath $logFile -Append
    Write-Host $message
    exit 1
}

. $venvActivate

while ($true) {
    $startTime = Get-Date -Format o
    $startMessage = "[$startTime] Starting controller.py"
    $startMessage | Out-File -FilePath $logFile -Append
    Write-Host $startMessage

    try {
        Push-Location $watcherDir
        $stdoutLog = Join-Path $logDir "controller_stdout.log"
        $stderrLog = Join-Path $logDir "controller_stderr.log"
        $quotedController = '"' + $controllerPath + '"'
        $process = Start-Process -FilePath $pythonExe `
            -ArgumentList @($quotedController) `
            -WorkingDirectory $watcherDir `
            -RedirectStandardOutput $stdoutLog `
            -RedirectStandardError $stderrLog `
            -WindowStyle Hidden -PassThru
        "[debug] controller.py started (PID $($process.Id))" | Write-Host
        $process.WaitForExit()
        $exitCode = $process.ExitCode
    }
    catch {
        $exitCode = -1
        "[$(Get-Date -Format o)] Unhandled error: $_" | Out-File -FilePath $logFile -Append
    }
    finally {
        Pop-Location
    }

    $endTime = Get-Date -Format o
    $endMessage = "[$endTime] controller.py exited with code $exitCode"
    $endMessage | Out-File -FilePath $logFile -Append
    Write-Host $endMessage
    Start-Sleep -Seconds 5
}
