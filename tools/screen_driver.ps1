# Gives the screen's picture part (interface 0 of USB 303A:2986, driver WinUSB) a device interface ID, so libusb can
# open it. Windows keeps this per USB port: rerun after moving the cable. Needs admin. Undo: -Remove.
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$InterfaceGuid = '{b24885ff-c1dc-4d30-ae6b-36476c20bbfb}'
$Report = Join-Path $env:USERPROFILE 'screen-driver.txt'
Start-Transcript -Path $Report -Force | Out-Null
try {
    $parts = @(Get-PnpDevice -PresentOnly | Where-Object InstanceId -like 'USB\VID_303A&PID_2986&MI_00\*')
    if ($parts.Count -ne 1) { throw "expected one connected picture part, found $($parts.Count)" }
    $id = $parts[0].InstanceId
    $key = "HKLM:\SYSTEM\CurrentControlSet\Enum\$id\Device Parameters"
    if ($Remove) {
        Remove-ItemProperty -Path $key -Name DeviceInterfaceGUIDs -ErrorAction SilentlyContinue
    } else {
        New-ItemProperty -Path $key -Name DeviceInterfaceGUIDs -PropertyType MultiString -Value @($InterfaceGuid) -Force | Out-Null
    }
    pnputil /restart-device "$id"
    "now: " + ((Get-ItemProperty -Path $key).DeviceInterfaceGUIDs -join ', ')
    "status: " + (Get-PnpDevice -InstanceId $id).Status
} finally {
    Stop-Transcript | Out-Null
}
