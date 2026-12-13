<#
.SYNOPSIS
    Health signals from the Windows event logs over the last -Days days, for pcstate.events.
    Read-only. Each query returns the raw events (time, provider, id, level, properties) so
    the grouping is done (and unit-tested) in Python. "No events" is an empty list; any other
    failure (e.g. access denied) is listed in `collection_errors`, never mistaken for 0.
    A query that returned -MaxEvents events was truncated: its label is listed in `capped`
    (its count is a lower bound).
#>
param(
    [Parameter(Mandatory = $true)][int]$Days,
    [Parameter(Mandatory = $true)][int]$MaxEvents,
    [Parameter(Mandatory = $true)][string]$DiskProviders,  # "provider=id,id;provider=id"
    [Parameter(Mandatory = $true)][string]$ScmIds
)
$ErrorActionPreference = "Stop"
$errors = New-Object System.Collections.Generic.List[string]
$capped = New-Object System.Collections.Generic.List[string]
$since = (Get-Date).AddDays(-$Days)
$maxProps = 8

function Get-Events([string]$Label, [hashtable]$Filter) {
    $out = New-Object System.Collections.Generic.List[object]
    try {
        $Filter["StartTime"] = $since
        foreach ($e in (Get-WinEvent -FilterHashtable $Filter -MaxEvents $MaxEvents)) {
            $props = @($e.Properties | Select-Object -First $maxProps | ForEach-Object { [string]$_.Value })
            $out.Add([ordered]@{
                time = $e.TimeCreated.ToUniversalTime().ToString("o"); provider = $e.ProviderName
                id = $e.Id; level = $e.Level; props = $props
            })
        }
        if ($out.Count -ge $MaxEvents) { $capped.Add($Label) }
    } catch {
        if ($_.FullyQualifiedErrorId -notlike "NoMatchingEventsFound*") {
            $errors.Add("${Label}: $($_.Exception.Message)")
            return $null
        }
    }
    return , $out
}

# A provider that is not registered (driver never installed) cannot have logged anything:
# skipped, not an error.
$knownProviders = @{}
try {
    foreach ($n in [System.Diagnostics.Eventing.Reader.EventLogSession]::GlobalSession.GetProviderNames()) { $knownProviders[$n] = $true }
} catch { $errors.Add("provider_names: $($_.Exception.Message)") }
$disk = New-Object System.Collections.Generic.List[object]
$diskFailed = $false
foreach ($pair in $DiskProviders.Split(";")) {
    $name, $idList = $pair.Split("=")
    if ($knownProviders.Count -gt 0 -and -not $knownProviders.ContainsKey($name)) { continue }
    $ids = @($idList.Split(",") | ForEach-Object { [int]$_ })
    $found = Get-Events "disk $name" @{ LogName = "System"; ProviderName = $name; Id = $ids }
    if ($null -eq $found) { $diskFailed = $true } else { foreach ($e in $found) { $disk.Add($e) } }
}

$result = [ordered]@{
    days = $Days
    whea = Get-Events "whea" @{ LogName = "System"; ProviderName = "Microsoft-Windows-WHEA-Logger" }
    kernel_power = Get-Events "kernel_power" @{ LogName = "System"; ProviderName = "Microsoft-Windows-Kernel-Power"; Id = 41 }
    bugcheck = Get-Events "bugcheck" @{ LogName = "System"; ProviderName = "Microsoft-Windows-WER-SystemErrorReporting"; Id = 1001 }
    disk = if ($diskFailed -and $disk.Count -eq 0) { $null } else { $disk }
    app_crash = Get-Events "app_crash" @{ LogName = "Application"; ProviderName = "Application Error"; Id = 1000 }
    service_failures = Get-Events "service_failures" @{ LogName = "System"; ProviderName = "Service Control Manager"; Id = @($ScmIds.Split(",") | ForEach-Object { [int]$_ }) }
    last_hotfix = $null
    collection_errors = $errors
    capped = $capped
}
try {
    $hf = Get-HotFix | Where-Object { $_.InstalledOn } | Sort-Object InstalledOn -Descending | Select-Object -First 1
    if ($hf) { $result.last_hotfix = [ordered]@{ id = $hf.HotFixID; date = $hf.InstalledOn.ToString("yyyy-MM-dd") } }
} catch { $errors.Add("hotfix: $($_.Exception.Message)") }

$result | ConvertTo-Json -Depth 6 -Compress
