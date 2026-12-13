<#
.SYNOPSIS
    What starts at logon/boot, for pcstate.startup and pcstate.programs. Read-only: registry
    Run/RunOnce keys (with the StartupApproved state Task Manager shows), Startup folders,
    scheduled tasks with logon/boot triggers outside \Microsoft\ and,
    unless -EntriesOnly, the boot performance events (Diagnostics-Performance 100-110, admin).
    Prints ONE JSON document; every failed query is listed in `collection_errors`.
#>
param([switch]$EntriesOnly, [int]$MaxBootEvents = 200)
$ErrorActionPreference = "Stop"
$errors = New-Object System.Collections.Generic.List[string]

function Try-Get([string]$What, [scriptblock]$Block) {
    try { return & $Block } catch { $errors.Add("${What}: $($_.Exception.Message)"); return $null }
}

# First byte of each StartupApproved value, by value name; an absent key is no error (never
# toggled in Task Manager).
function Get-Approved([string]$Path) {
    $map = @{}
    if (-not (Test-Path $Path)) { return $map }
    $item = Get-Item -Path $Path
    foreach ($name in $item.GetValueNames()) {
        $bytes = $item.GetValue($name)
        if ($bytes -is [byte[]] -and $bytes.Length -gt 0) { $map[$name] = [int]$bytes[0] }
    }
    return $map
}

$approvedRoot = "Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved"
$runSources = @(
    @{ hive = "HKCU"; key = "Software\Microsoft\Windows\CurrentVersion\Run"; approved = "HKCU:\$approvedRoot\Run" },
    @{ hive = "HKCU"; key = "Software\Microsoft\Windows\CurrentVersion\RunOnce"; approved = $null },
    @{ hive = "HKLM"; key = "SOFTWARE\Microsoft\Windows\CurrentVersion\Run"; approved = "HKLM:\$approvedRoot\Run" },
    @{ hive = "HKLM"; key = "SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce"; approved = $null },
    @{ hive = "HKLM"; key = "SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run"; approved = "HKLM:\$approvedRoot\Run32" },
    @{ hive = "HKLM"; key = "SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\RunOnce"; approved = $null }
)
$run = New-Object System.Collections.Generic.List[object]
foreach ($src in $runSources) {
    $path = "$($src.hive):\$($src.key)"
    Try-Get "run $path" {
        if (-not (Test-Path $path)) { return }
        $approved = if ($src.approved) { Get-Approved $src.approved } else { @{} }
        $item = Get-Item -Path $path
        foreach ($name in $item.GetValueNames()) {
            if (-not $name) { continue }
            $run.Add([ordered]@{
                location = "$($src.hive)\$($src.key)"; name = $name
                command = [string]$item.GetValue($name, $null, 'DoNotExpandEnvironmentNames')
                approved_byte = if ($approved.ContainsKey($name)) { $approved[$name] } else { $null }
            })
        }
    } | Out-Null
}

$folders = New-Object System.Collections.Generic.List[object]
$shell = Try-Get "wscript_shell" { New-Object -ComObject WScript.Shell }
foreach ($f in @(
        @{ kind = "Startup"; approved = "HKCU:\$approvedRoot\StartupFolder" },
        @{ kind = "CommonStartup"; approved = "HKLM:\$approvedRoot\StartupFolder" })) {
    Try-Get "startup_folder $($f.kind)" {
        $dir = [Environment]::GetFolderPath($f.kind)
        if (-not $dir -or -not (Test-Path -LiteralPath $dir)) { return }
        $approved = Get-Approved $f.approved
        foreach ($file in (Get-ChildItem -LiteralPath $dir -File -Force)) {
            if ($file.Name -ieq "desktop.ini") { continue }
            $target = $file.FullName; $arguments = ""
            if ($file.Extension -ieq ".lnk" -and $shell) {
                # CreateShortcut only reads an existing .lnk here; nothing is saved.
                $lnk = $shell.CreateShortcut($file.FullName)
                $target = $lnk.TargetPath; $arguments = $lnk.Arguments
            }
            $folders.Add([ordered]@{
                location = $f.kind; name = $file.Name; target = $target; arguments = $arguments
                approved_byte = if ($approved.ContainsKey($file.Name)) { $approved[$file.Name] } else { $null }
            })
        }
    } | Out-Null
}

$tasks = New-Object System.Collections.Generic.List[object]
Try-Get "scheduled_tasks" {
    foreach ($t in (Get-ScheduledTask | Where-Object { $_.TaskPath -notlike "\Microsoft\*" })) {
        $kinds = @($t.Triggers | Where-Object { $_ } | ForEach-Object {
                switch ($_.CimClass.CimClassName) { "MSFT_TaskLogonTrigger" { "logon" } "MSFT_TaskBootTrigger" { "boot" } }
            })
        if ($kinds.Count -eq 0) { continue }
        $exec = @($t.Actions | Where-Object { $_.CimClass.CimClassName -eq "MSFT_TaskExecAction" } | Select-Object -First 1)
        $tasks.Add([ordered]@{
            path = "$($t.TaskPath)$($t.TaskName)"; state = [string]$t.State; triggers = $kinds
            execute = if ($exec) { $exec[0].Execute } else { $null }
            arguments = if ($exec) { $exec[0].Arguments } else { $null }
            author = $t.Author
        })
    }
} | Out-Null

$boot = $null
if (-not $EntriesOnly) {
    $boot = New-Object System.Collections.Generic.List[object]
    $log = "Microsoft-Windows-Diagnostics-Performance/Operational"
    try {
        # A filtered query on a log the user may not read reports "no events" instead of
        # "access denied": probe the log itself first so a denial is never mistaken for 0.
        Get-WinEvent -LogName $log -MaxEvents 1 | Out-Null
        $events = Get-WinEvent -MaxEvents $MaxBootEvents -FilterHashtable @{
            LogName = $log; Id = 100..110 }
        foreach ($e in $events) {
            $data = [ordered]@{}
            foreach ($d in ([xml]$e.ToXml()).Event.EventData.Data) {
                if ($d.Name -in @("BootTime", "MainPathBootTime", "BootPostBootTime", "Name", "FriendlyName", "TotalTime", "DegradationTime")) {
                    $data[$d.Name] = $d.'#text'
                }
            }
            $boot.Add([ordered]@{ id = $e.Id; time = $e.TimeCreated.ToString("o"); data = $data })
        }
    } catch {
        if ($_.FullyQualifiedErrorId -notlike "NoMatchingEventsFound*") {
            $errors.Add("boot_events: $($_.Exception.Message)"); $boot = $null
        }
    }
}

[ordered]@{
    run = $run; folders = $folders; tasks = $tasks; boot_events = $boot
    collection_errors = $errors
} | ConvertTo-Json -Depth 6 -Compress
