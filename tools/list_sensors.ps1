<#
Lists every sensor LibreHardwareMonitor's library finds on this PC: hardware, sensor type, name, value, id.
Needs admin rights and the PawnIO driver. Usage (admin):
  powershell -ExecutionPolicy Bypass -File tools\list_sensors.ps1 -OutFile sensors\sensor-list.txt
#>
param([Parameter(Mandatory)][string]$OutFile)

$ErrorActionPreference = 'Stop'
$library = Join-Path $PSScriptRoot '..\sensors\LibreHardwareMonitor'
[AppDomain]::CurrentDomain.add_AssemblyResolve({
    param($sender, $request)
    $dll = Join-Path $library "$(([Reflection.AssemblyName]$request.Name).Name).dll"
    if (Test-Path $dll) { [Reflection.Assembly]::LoadFrom($dll) }
})

try {
    Add-Type -Path (Join-Path $library 'LibreHardwareMonitorLib.dll')
    $computer = [LibreHardwareMonitor.Hardware.Computer]::new()
    foreach ($group in 'Cpu', 'Gpu', 'Memory', 'Motherboard', 'Controller', 'Storage', 'Network', 'Psu') {
        $computer."Is${group}Enabled" = $true
    }
    $computer.Open()
    $hardware = @($computer.Hardware) + @($computer.Hardware | ForEach-Object { $_.SubHardware })
    foreach ($pass in 1, 2) {
        $hardware | ForEach-Object { $_.Update() }
        Start-Sleep -Seconds 1
    }
    $hardware | ForEach-Object {
        $device = $_
        $device.Sensors | Sort-Object SensorType, Name | ForEach-Object {
            '{0} | {1} | {2} | {3} | {4}' -f $device.Name, $_.SensorType, $_.Name, $_.Value, $_.Identifier
        }
    } | Set-Content -Encoding utf8 $OutFile
    $computer.Close()
} catch {
    "FAILED: $($_.Exception.GetType().FullName): $($_.Exception.Message)`n$($_.ScriptStackTrace)" |
        Set-Content -Encoding utf8 $OutFile
}
