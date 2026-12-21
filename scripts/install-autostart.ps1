# Registers a per-user scheduled task that keeps Docker and the web-router containers running.
# Runs at logon (after 45 s) and then every 5 minutes. Uses pythonw.exe so no console window appears.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $root '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $pythonw)) { throw "pythonw.exe not found at $pythonw. Run 'uv sync' first." }
$user = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute $pythonw -Argument '-m web_router.ensure --wait 240' -WorkingDirectory $root
$atLogon = New-ScheduledTaskTrigger -AtLogOn -User $user
$atLogon.Delay = 'PT45S'
$every5 = New-ScheduledTaskTrigger -Once -At (Get-Date).Date.AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName 'web-router-watchdog' -TaskPath '\WebRouter\' -Action $action -Trigger @($atLogon, $every5) -Settings $settings -Principal $principal -Description 'Keeps Docker Desktop, SearXNG and Crawl4AI running for the web-router MCP' -Force | Out-Null
Get-ScheduledTask -TaskName 'web-router-watchdog' -TaskPath '\WebRouter\' | Select-Object TaskName, State

