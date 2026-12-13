<#
.SYNOPSIS
    Drivers known to Windows and health of the volumes, for integrity.components. Read-only.
    Prints ONE JSON document; what cannot be read is in `collection_errors`.
#>
$ErrorActionPreference = "Stop"
$errors = New-Object System.Collections.Generic.List[string]
$drivers = @(); $volumes = @()
try {
    $drivers = @(Get-CimInstance Win32_SystemDriver | Where-Object { $_.State -eq "Running" -or $_.StartMode -in "Boot", "System", "Auto" } | ForEach-Object {
        [ordered]@{ name = $_.Name; path = $_.PathName; running = ($_.State -eq "Running"); start = $_.StartMode }
    })
} catch { $errors.Add("drivers: $($_.Exception.Message)") }
try {
    $volumes = @(Get-Volume | Where-Object { $_.DriveLetter } | ForEach-Object {
        [ordered]@{ letter = [string]$_.DriveLetter; health = [string]$_.HealthStatus; status = [string]$_.OperationalStatus; fs = $_.FileSystem }
    })
} catch { $errors.Add("volumes: $($_.Exception.Message)") }
[ordered]@{ drivers = $drivers; volumes = $volumes; collection_errors = $errors } | ConvertTo-Json -Depth 4 -Compress
