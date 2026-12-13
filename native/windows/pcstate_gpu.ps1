<#
.SYNOPSIS
    GPU utilisation per process over -Seconds, for pcstate.processes. Read-only.
    Reads the raw "GPU Engine" counters (class names are not localised, unlike Get-Counter
    paths) twice and computes, per process and engine type, busy time / elapsed time; the value
    per process is the busiest engine type (the Task Manager convention). Prints ONE JSON
    document; failures go to `collection_errors`, never silently dropped.
#>
param([Parameter(Mandatory = $true)][double]$Seconds)
$ErrorActionPreference = "Stop"
$errors = New-Object System.Collections.Generic.List[string]
$class = "Win32_PerfRawData_GPUPerformanceCounters_GPUEngine"

function Read-Engines {
    $map = @{}
    foreach ($e in (Get-CimInstance -ClassName $class)) {
        $map[$e.Name] = @{ busy = [double]$e.UtilizationPercentage; ts = [double]$e.Timestamp_Sys100NS }
    }
    return $map
}

$pids = [ordered]@{}
try {
    $first = Read-Engines
    Start-Sleep -Milliseconds ([int]($Seconds * 1000))
    $second = Read-Engines
    $byPidType = @{}
    foreach ($name in $second.Keys) {
        if (-not $first.ContainsKey($name)) { continue }
        if ($name -notmatch '^pid_(\d+)_.*engtype_(.+)$') { continue }
        $dt = $second[$name].ts - $first[$name].ts
        if ($dt -le 0) { continue }
        $pct = ($second[$name].busy - $first[$name].busy) / $dt * 100
        $key = "$($matches[1])|$($matches[2])"
        if ($byPidType.ContainsKey($key)) { $byPidType[$key] += $pct } else { $byPidType[$key] = $pct }
    }
    foreach ($key in $byPidType.Keys) {
        $procId = $key.Split("|")[0]
        $value = [math]::Min([math]::Max($byPidType[$key], 0), 100)
        if (-not $pids.Contains($procId) -or $pids[$procId] -lt $value) { $pids[$procId] = $value }
    }
} catch { $errors.Add("gpu_engine: $($_.Exception.Message)") }

[ordered]@{ pids = $pids; collection_errors = $errors } | ConvertTo-Json -Depth 4 -Compress
