<#
.SYNOPSIS
    Windows settings that matter to real-time work (audio, games), read only. Prints ONE JSON
    document. A value that is absent from the registry is null (Windows default); a query that
    fails goes to `collection_errors`.
#>
$ErrorActionPreference = "Stop"
$errors = New-Object System.Collections.Generic.List[string]

function Try-Get([string]$What, [scriptblock]$Block) {
    try { return & $Block } catch { $errors.Add("${What}: $($_.Exception.Message)"); return $null }
}
function Get-RegValue([string]$Path, [string]$Name) {
    if (-not (Test-Path $Path)) { return $null }
    $item = Get-ItemProperty -Path $Path
    if ($item.PSObject.Properties.Name -contains $Name) { return $item.$Name } else { return $null }
}
# /qh also shows hidden settings. Labels are localised; the last two hexadecimal values are
# always "plugged in" and then "on battery".
function Get-PowerAc([string]$What, [string]$Group, [string]$Setting) {
    Try-Get $What {
        $text = (powercfg /qh SCHEME_CURRENT $Group $Setting) -join "`n"
        $values = [regex]::Matches($text, ':\s*0x([0-9a-fA-F]{8})\s*(?=\n|$)')
        if ($values.Count -lt 2) { throw "setting not available" }
        [Convert]::ToInt64($values[$values.Count - 2].Groups[1].Value, 16)
    }
}

$profileKey = "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile"
$services = "HKLM:\SYSTEM\CurrentControlSet\Services"
$cpu = "54533251-82be-4824-96c1-47b60b740d00"

[ordered]@{
    cpu_vendor = Try-Get "cpu" { (Get-CimInstance Win32_Processor | Select-Object -First 1).Manufacturer }
    product_type = Try-Get "product_type" { (Get-CimInstance Win32_OperatingSystem).ProductType }
    gpu_vendors = @(Try-Get "gpu" { Get-CimInstance Win32_VideoController | ForEach-Object { $_.AdapterCompatibility } })
    power = [ordered]@{
        cpu_min_pct = Get-PowerAc "cpu_min_pct" $cpu "893dee8e-2bef-41e0-89c6-b55d0929964c"
        unparked_cores_pct = Get-PowerAc "unparked_cores_pct" $cpu "0cc5b647-c1df-4637-891a-dec35c318583"
        cpu_idle_disabled = Get-PowerAc "cpu_idle_disabled" $cpu "5d76a2ca-e8c0-402f-a133-2158492d58ad"
        usb_suspend = Get-PowerAc "usb_suspend" "2a737441-1930-4402-8d77-b2bebba308a3" "48e6b7a6-50f5-4782-a5d4-53bb8f07e226"
        pcie_saving = Get-PowerAc "pcie_saving" "501a4d13-42af-4429-9fd1-a8218c268e20" "ee12f906-d277-404b-b6da-e5fa1a576df5"
    }
    multimedia = [ordered]@{
        system_responsiveness = Try-Get "mmcss" { Get-RegValue $profileKey "SystemResponsiveness" }
        # Registry DWORDs read as signed: 0xFFFFFFFF arrives as -1.
        network_throttling = Try-Get "throttling" { Get-RegValue $profileKey "NetworkThrottlingIndex" }
    }
    priority_separation = Try-Get "priority_separation" { Get-RegValue "HKLM:\SYSTEM\CurrentControlSet\Control\PriorityControl" "Win32PrioritySeparation" }
    power_drivers = @(Try-Get "power_drivers" {
        foreach ($name in "intelpep", "IntelPMT") {
            $start = Get-RegValue "$services\$name" "Start"
            if ($null -ne $start) { [ordered]@{ name = $name; start = $start } }
        }
    })
    running_services = @(Try-Get "services" {
        Get-CimInstance Win32_Service -Filter "State='Running'" | ForEach-Object {
            [ordered]@{ name = $_.Name; title = $_.DisplayName }
        }
    })
    wifi_connected = @(Try-Get "wifi" {
        # NdisPhysicalMedium 9 = native 802.11 (ntddndis.h NdisPhysicalMediumNative802_11).
        Get-NetAdapter -Physical | Where-Object { $_.Status -eq "Up" -and $_.NdisPhysicalMedium -eq 9 } |
            ForEach-Object { $_.InterfaceDescription }
    })
    bluetooth_radios = @(Try-Get "bluetooth" {
        # Radios sit on USB or PCI; paired devices are enumerated under BTH*.
        Get-PnpDevice -PresentOnly -Class Bluetooth | Where-Object { $_.InstanceId -match '^(USB|PCI)\\' } |
            ForEach-Object { $_.FriendlyName }
    })
    collection_errors = @($errors)
} | ConvertTo-Json -Depth 4 -Compress
