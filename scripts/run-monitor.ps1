# Run the SMS monitoring service with auto-restart on crash
$ErrorActionPreference = 'Continue'
$projectDir = Split-Path -Parent $PSScriptRoot
$venvPython = Join-Path $projectDir '.venv\Scripts\python.exe'

Set-Location $projectDir

while ($true) {
    Write-Host "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] Starting SMS monitor..."
    & $venvPython -m site_monitor.cli service start
    $exitCode = $LASTEXITCODE
    Write-Host "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] Monitor exited with code $exitCode. Restarting in 10s..."
    Start-Sleep -Seconds 10
}
