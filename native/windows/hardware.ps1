<#
.SYNOPSIS
    Detailed Windows hardware report for bench-suite (complements inventory.ps1, no overlap).
    Prints ONE JSON document. Failed queries go to `collection_errors`; unreadable values are null.
#>
$ErrorActionPreference = "Stop"
$errors = New-Object System.Collections.Generic.List[string]

function Try-Get([string]$What, [scriptblock]$Block) {
    try { return & $Block } catch { $errors.Add("${What}: $($_.Exception.Message)"); return $null }
}

function Decode-WmiString($codes) {
    if (-not $codes) { return $null }
    $text = -join ($codes | Where-Object { $_ -ne 0 } | ForEach-Object { [char]$_ })
    if ($text) { return $text.Trim() } else { return $null }
}

# CPU details beyond the inventory (identification and capabilities).
$cpu = Try-Get "cpu" { Get-CimInstance Win32_Processor | Select-Object -First 1 }
$cpuDetail = if ($cpu) {
    [ordered]@{
        manufacturer = $cpu.Manufacturer; socket = $cpu.SocketDesignation
        family = $cpu.Family; caption = $cpu.Caption; processor_id = $cpu.ProcessorId
        current_mhz = $cpu.CurrentClockSpeed; address_width = $cpu.AddressWidth
        virtualization_firmware = $cpu.VirtualizationFirmwareEnabled
        slat = $cpu.SecondLevelAddressTranslationExtensions
    }
} else { $null }

# Memory slots: total slots and maximum capacity of the board.
$memArray = Try-Get "memory_array" { Get-CimInstance Win32_PhysicalMemoryArray | Select-Object -First 1 }
$memorySlots = if ($memArray) {
    [ordered]@{ slots_total = $memArray.MemoryDevices; max_capacity_gb = [math]::Round($memArray.MaxCapacityEx / 1MB, 0) }
} else { $null }

# Real dedicated VRAM: Win32_VideoController.AdapterRAM is a 32-bit field (caps at 4 GB);
# the display driver's registry key holds the 64-bit HardwareInformation.qwMemorySize.
$vram = @(Try-Get "gpu_vram" {
    $base = "HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    $children = Get-ChildItem $base -ErrorAction SilentlyContinue -ErrorVariable listErrors
    # The sibling "Properties" key is readable only by administrators and holds no adapter:
    # that one denial is expected; any other listing error is recorded.
    foreach ($e in $listErrors) {
        if ("$($e.TargetObject)" -notlike '*\Properties') { $errors.Add("gpu_vram: $($e.Exception.Message)") }
    }
    $children | Where-Object { $_.PSChildName -match '^\d{4}$' } | ForEach-Object {
        $p = Get-ItemProperty $_.PSPath
        $names = $p.PSObject.Properties.Name
        if ($names -contains "DriverDesc") {
            [ordered]@{
                name = $p.DriverDesc
                vram_mb = if ($names -contains "HardwareInformation.qwMemorySize") { [math]::Round([double]$p."HardwareInformation.qwMemorySize" / 1MB) } else { $null }
                driver_version = if ($names -contains "DriverVersion") { $p.DriverVersion } else { $null }
                driver_provider = if ($names -contains "ProviderName") { $p.ProviderName } else { $null }
            }
        }
    }
} | Where-Object { $_ })

# Monitors (EDID data exposed by WMI).
$monitors = @(Try-Get "monitors" { Get-CimInstance -Namespace root\wmi -ClassName WmiMonitorID } | Where-Object { $_ } | ForEach-Object {
    $id = $_.InstanceName
    $params = Try-Get "monitor_params" { Get-CimInstance -Namespace root\wmi -ClassName WmiMonitorBasicDisplayParams | Where-Object { $_.InstanceName -eq $id } | Select-Object -First 1 }
    [ordered]@{
        manufacturer = Decode-WmiString $_.ManufacturerName
        model = Decode-WmiString $_.UserFriendlyName
        year = $_.YearOfManufacture
        size_cm = if ($params) { "$($params.MaxHorizontalImageSize)x$($params.MaxVerticalImageSize)" } else { $null }
    }
})

# Network adapters (physical), with driver.
$adapters = @(Try-Get "net_adapters" { Get-NetAdapter -Physical } | Where-Object { $_ } | ForEach-Object {
    [ordered]@{
        name = $_.Name; description = $_.InterfaceDescription; status = [string]$_.Status
        link_speed = $_.LinkSpeed; media = [string]$_.PhysicalMediaType
        driver = "$($_.DriverProvider) $($_.DriverVersion) ($($_.DriverDate))"
    }
})

# Wi-Fi link details (radio standard, band, signal) from netsh, parsed by key position because
# labels are localised: the order of fields is stable across languages.
$wifi = Try-Get "wifi" {
    $lines = @(netsh wlan show interfaces 2>$null)
    if ($LASTEXITCODE -ne 0 -or -not $lines) { return $null }
    $kv = [ordered]@{}
    foreach ($l in $lines) {
        if ($l -match '^\s{4}([^:]+?)\s*:\s(.*)$') { $kv[$matches[1].Trim()] = $matches[2].Trim() }
    }
    if ($kv.Count -eq 0) { return $null }
    $kv
}

# USB and Bluetooth devices currently present.
$usb = @(Try-Get "usb_devices" { Get-PnpDevice -PresentOnly -Class USB } | Where-Object { $_ } | ForEach-Object {
    [ordered]@{ name = $_.FriendlyName; status = [string]$_.Status; instance = $_.InstanceId }
})
$bluetooth = @(Try-Get "bluetooth" { Get-PnpDevice -PresentOnly -Class Bluetooth } | Where-Object { $_ } | ForEach-Object {
    [ordered]@{ name = $_.FriendlyName; status = [string]$_.Status }
})

# Battery cycles (root\wmi; not every firmware exposes it).
$cycles = Try-Get "battery_cycles" {
    $c = Get-CimInstance -Namespace root\wmi -ClassName BatteryCycleCount -ErrorAction Stop | Select-Object -First 1
    if ($c) { $c.CycleCount } else { $null }
}

# Security hardware: TPM and Secure Boot need administrator rights.
$tpm = Try-Get "tpm" {
    $t = Get-CimInstance -Namespace root\cimv2\security\microsofttpm -ClassName Win32_Tpm -ErrorAction Stop
    if ($t) { [ordered]@{ present = $true; enabled = $t.IsEnabled_InitialValue; spec_version = $t.SpecVersion; manufacturer_version = $t.ManufacturerVersion } } else { [ordered]@{ present = $false } }
}
$secureBoot = Try-Get "secure_boot" { Confirm-SecureBootUEFI }
$firmware = Try-Get "firmware_type" { $env:firmware_type }

$result = [ordered]@{
    cpu = $cpuDetail
    memory_slots = $memorySlots
    gpu_adapters = $vram
    monitors = $monitors
    network_adapters = $adapters
    wifi = $wifi
    usb_devices = $usb
    bluetooth_devices = $bluetooth
    battery_cycle_count = $cycles
    tpm = $tpm
    secure_boot = $secureBoot
    firmware_type = $firmware
    collection_errors = @($errors)
}
$result | ConvertTo-Json -Depth 6 -Compress
