<#
.SYNOPSIS
    Windows hardware and OS inventory for bench-suite. Prints ONE JSON document on stdout.
    Every query that fails is listed in `collection_errors` (never silently dropped);
    a value that could not be read is null, never 0.
#>
$ErrorActionPreference = "Stop"
$errors = New-Object System.Collections.Generic.List[string]

function Try-Get([string]$What, [scriptblock]$Block) {
    try { return & $Block } catch { $errors.Add("${What}: $($_.Exception.Message)"); return $null }
}

$os = Try-Get "os" { Get-CimInstance Win32_OperatingSystem }
$cs = Try-Get "computer_system" { Get-CimInstance Win32_ComputerSystem }
$cpu = Try-Get "cpu" { Get-CimInstance Win32_Processor | Select-Object -First 1 }
$board = Try-Get "baseboard" { Get-CimInstance Win32_BaseBoard }
$bios = Try-Get "bios" { Get-CimInstance Win32_BIOS }
$dg = Try-Get "device_guard" { Get-CimInstance -ClassName Win32_DeviceGuard -Namespace root\Microsoft\Windows\DeviceGuard }
# No page file = no instance: that is a measured 0, different from a failed query (null).
$pf = Try-Get "pagefile" {
    $files = @(Get-CimInstance Win32_PageFileUsage)
    [ordered]@{ mb = [int64]($files | Measure-Object AllocatedBaseSize -Sum).Sum }
}

$powerPlan = Try-Get "power_plan" {
    $raw = (powercfg /getactivescheme) -join " "
    if ($raw -match 'GUID:\s*([0-9a-fA-F-]+)\s*\(([^)]+)\)') { [ordered]@{ guid = $matches[1]; name = $matches[2] } } else { $null }
}
$minCpuAc = Try-Get "cpu_min_state" {
    $q = (powercfg /query SCHEME_CURRENT SUB_PROCESSOR PROCTHROTTLEMIN) -join "`n"
    if ($q -match '(?:AC|CA)[^:\r\n]*:\s*0x([0-9a-fA-F]+)') { [Convert]::ToInt32($matches[1], 16) } else { $null }
}
# A registry value that is absent means "Windows default" (null here), not a collection error.
function Get-RegValue([string]$Path, [string]$Name) {
    if (-not (Test-Path $Path)) { return $null }
    $item = Get-ItemProperty -Path $Path
    if ($item.PSObject.Properties.Name -contains $Name) { return $item.$Name } else { return $null }
}
$gameMode = Try-Get "game_mode" { Get-RegValue "HKCU:\Software\Microsoft\GameBar" "AutoGameModeEnabled" }
$hags = Try-Get "hags" { Get-RegValue "HKLM:\SYSTEM\CurrentControlSet\Control\GraphicsDrivers" "HwSchMode" }

$dimms = @(Try-Get "dimms" { Get-CimInstance Win32_PhysicalMemory } | Where-Object { $_ } | ForEach-Object {
    [ordered]@{
        slot = $_.DeviceLocator; bank = $_.BankLabel
        capacity_gb = [math]::Round($_.Capacity / 1GB, 1)
        speed_mts = $_.Speed; configured_mts = $_.ConfiguredClockSpeed
        manufacturer = $_.Manufacturer; part_number = ($_.PartNumber -replace '\s+', '')
        form_factor = $_.FormFactor; smbios_memory_type = $_.SMBIOSMemoryType
    }
})

$gpus = @(Try-Get "gpus" { Get-CimInstance Win32_VideoController } | Where-Object { $_ } | ForEach-Object {
    [ordered]@{
        name = $_.Name; driver_version = $_.DriverVersion
        driver_date = if ($_.DriverDate) { $_.DriverDate.ToString("yyyy-MM-dd") } else { $null }
        adapter_ram_mb_wmi = if ($_.AdapterRAM) { [math]::Round($_.AdapterRAM / 1MB) } else { $null }
        mode = "$($_.CurrentHorizontalResolution)x$($_.CurrentVerticalResolution)@$($_.CurrentRefreshRate)Hz"
    }
})

$disks = @(Try-Get "physical_disks" { Get-PhysicalDisk } | Where-Object { $_ } | ForEach-Object {
    $d = $_
    $rel = Try-Get "reliability_$($d.DeviceId)" { $d | Get-StorageReliabilityCounter }
    [ordered]@{
        device_id = $d.DeviceId; model = $d.FriendlyName; bus_type = [string]$d.BusType
        media_type = [string]$d.MediaType; size_gb = [math]::Round($d.Size / 1e9, 1)
        health = [string]$d.HealthStatus; operational = [string]$d.OperationalStatus
        firmware = $d.FirmwareVersion
        temperature_c = if ($rel) { $rel.Temperature } else { $null }
        wear_pct = if ($rel) { $rel.Wear } else { $null }
        read_errors_total = if ($rel) { $rel.ReadErrorsTotal } else { $null }
        write_errors_total = if ($rel) { $rel.WriteErrorsTotal } else { $null }
        power_on_hours = if ($rel) { $rel.PowerOnHours } else { $null }
    }
})

$volumes = @(Try-Get "volumes" { Get-Volume } | Where-Object { $_ -and $_.DriveLetter } | ForEach-Object {
    [ordered]@{
        letter = [string]$_.DriveLetter; label = $_.FileSystemLabel; fs = $_.FileSystem
        drive_type = [string]$_.DriveType; size_gb = [math]::Round($_.Size / 1e9, 1)
        free_gb = [math]::Round($_.SizeRemaining / 1e9, 1)
    }
})

$audioDevices = @(Try-Get "audio_devices" { Get-CimInstance Win32_SoundDevice } | Where-Object { $_ } | ForEach-Object {
    [ordered]@{ name = $_.Name; manufacturer = $_.Manufacturer; status = $_.Status; pnp_id = $_.PNPDeviceID }
})

$problemDevices = @(Try-Get "problem_devices" { Get-CimInstance Win32_PnPEntity -Filter "ConfigManagerErrorCode <> 0" } | Where-Object { $_ } | ForEach-Object {
    [ordered]@{ name = $_.Name; error_code = $_.ConfigManagerErrorCode; pnp_id = $_.PNPDeviceID }
})

$nics = @(Try-Get "network_adapters" { Get-NetAdapter } | Where-Object { $_ -and $_.Status -eq 'Up' } | ForEach-Object {
    [ordered]@{ name = $_.Name; description = $_.InterfaceDescription; link_speed = $_.LinkSpeed; media = [string]$_.PhysicalMediaType }
})
$defaultRoutes = @(Try-Get "default_routes" { Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction Stop } | Where-Object { $_ } | Select-Object -ExpandProperty InterfaceAlias -Unique)

$av = @(Try-Get "antivirus" { Get-CimInstance -Namespace root\SecurityCenter2 -ClassName AntiVirusProduct } | Where-Object { $_ } | ForEach-Object {
    # productState bit 12 (0x1000) = real-time protection on (documented by the WSC SDK samples).
    [ordered]@{ name = $_.displayName; realtime_on = (($_.productState -band 0x1000) -ne 0) }
})

$battery = Try-Get "battery" { Get-CimInstance Win32_Battery | Select-Object -First 1 }
$batteryInfo = $null
if ($battery) {
    $full = Try-Get "battery_full_capacity" { (Get-CimInstance -Namespace root\wmi -ClassName BatteryFullChargedCapacity | Select-Object -First 1).FullChargedCapacity }
    $design = Try-Get "battery_design_capacity" { (Get-CimInstance -Namespace root\wmi -ClassName BatteryStaticData | Select-Object -First 1).DesignedCapacity }
    $batteryInfo = [ordered]@{
        present = $true; charge_pct = $battery.EstimatedChargeRemaining
        full_charge_mwh = $full; design_capacity_mwh = $design
    }
}

$result = [ordered]@{
    os = [ordered]@{
        caption = if ($os) { $os.Caption } else { $null }
        version = if ($os) { $os.Version } else { $null }
        build = if ($os) { $os.BuildNumber } else { $null }
        last_boot = if ($os) { $os.LastBootUpTime.ToString("o") } else { $null }
    }
    computer = [ordered]@{
        manufacturer = if ($cs) { $cs.Manufacturer } else { $null }
        model = if ($cs) { $cs.Model } else { $null }
        board = if ($board) { "$($board.Manufacturer) $($board.Product)" } else { $null }
        bios = if ($bios) { "$($bios.SMBIOSBIOSVersion) ($(if ($bios.ReleaseDate) { $bios.ReleaseDate.ToString('yyyy-MM-dd') }))" } else { $null }
    }
    cpu = [ordered]@{
        name = if ($cpu) { $cpu.Name.Trim() } else { $null }
        cores = if ($cpu) { $cpu.NumberOfCores } else { $null }
        threads = if ($cpu) { $cpu.NumberOfLogicalProcessors } else { $null }
        base_mhz = if ($cpu) { $cpu.MaxClockSpeed } else { $null }
        l2_kb = if ($cpu) { $cpu.L2CacheSize } else { $null }
        l3_kb = if ($cpu) { $cpu.L3CacheSize } else { $null }
        virtualization_firmware = if ($cpu) { $cpu.VirtualizationFirmwareEnabled } else { $null }
    }
    memory = [ordered]@{
        total_gb = if ($cs) { [math]::Round($cs.TotalPhysicalMemory / 1e9, 2) } else { $null }
        modules = $dimms
        pagefile_mb = if ($pf) { $pf.mb } else { $null }
    }
    gpus = $gpus
    disks = $disks
    volumes = $volumes
    audio_devices = $audioDevices
    network = [ordered]@{ adapters_up = $nics; default_route_interfaces = $defaultRoutes }
    power = [ordered]@{
        plan = $powerPlan; cpu_min_state_ac_pct = $minCpuAc
        battery = $batteryInfo
    }
    security = [ordered]@{
        vbs_status = if ($dg) { $dg.VirtualizationBasedSecurityStatus } else { $null }
        vbs_services_running = if ($dg) { @($dg.SecurityServicesRunning) } else { @() }
        antivirus = $av
    }
    gaming = [ordered]@{ game_mode_auto = $gameMode; hw_gpu_scheduling = $hags }
    problem_devices = $problemDevices
    collection_errors = @($errors)
}
$result | ConvertTo-Json -Depth 6 -Compress
