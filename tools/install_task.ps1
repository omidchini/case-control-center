<#
Creates or updates the scheduled task 'Case control center' and starts it. Run from an admin PowerShell.
The task starts watchdog.py hidden at every Windows start, before anyone signs in, and at this user's sign-in should
it not be running: as this user without a stored password (Windows' S4U logon, enough for everything but Windows file
shares), with admin rights (the sensors and fans need them) and no time limit. It runs in the background session, so
it keeps going through sign-outs. The watchdog starts the live display and restarts it after a crash or a hang.
A task already running is stopped first, and its programs get up to 30 s to park the fans and end: the new display's
wait for the last one reaches only displays in its own session.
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
    $triggers = @((New-ScheduledTaskTrigger -AtStartup), (New-ScheduledTaskTrigger -AtLogOn -User $user))
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType S4U -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    if (Get-ScheduledTask -TaskName 'Case control center' -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName 'Case control center'
        $deadline = (Get-Date).AddSeconds(30)
        while ((Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" | Where-Object { $_.CommandLine -match '(watchdog|live_display|screen_link)\.py' }) -and (Get-Date) -lt $deadline) {
            Start-Sleep -Seconds 1
        }
    }
    Register-ScheduledTask -TaskName 'Case control center' -Action $action -Trigger $triggers -Principal $principal -Settings $settings -Force -Description "Live display, room lights and case fans, from $repo" | Out-Null
    Start-ScheduledTask -TaskName 'Case control center'
    "OK: task 'Case control center' set up for $user and started"
} catch {
    "FAILED: $($_.Exception.Message)"
}
if ($OutFile) { $result | Out-File -Encoding utf8 $OutFile } else { $result }
