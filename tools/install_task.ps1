<#
Creates or updates the scheduled task 'Case control center' and starts it. Run from an admin PowerShell.
The task starts watchdog.py hidden at every sign-in of this user, with admin rights (the sensors and fans need them)
and no time limit; the watchdog starts the live display and restarts it after a crash or a hang.
Afterwards it can be started and stopped without an admin prompt:
  Start-ScheduledTask -TaskName 'Case control center'   /   Stop-ScheduledTask -TaskName 'Case control center'
Undo: Unregister-ScheduledTask -TaskName 'Case control center'
#>
param([string]$OutFile)
$ErrorActionPreference = 'Stop'
$result = try {
    $repo = Split-Path -Parent $PSScriptRoot
    $user = "$env:USERDOMAIN\$env:USERNAME"
    $action = New-ScheduledTaskAction -Execute "$repo\.venv\Scripts\pythonw.exe" -Argument 'watchdog.py' -WorkingDirectory "$repo\tools"
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Register-ScheduledTask -TaskName 'Case control center' -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force -Description "Live display, room lights and case fans, from $repo" | Out-Null
    Start-ScheduledTask -TaskName 'Case control center'
    "OK: task 'Case control center' set up for $user and started"
} catch {
    "FAILED: $($_.Exception.Message)"
}
if ($OutFile) { $result | Out-File -Encoding utf8 $OutFile } else { $result }
