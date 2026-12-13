<#
.SYNOPSIS
    Scans the Windows component store for corruption (DISM /ScanHealth). It repairs nothing.
    Needs administrator rights. Prints ONE JSON document.
#>
$ErrorActionPreference = "Stop"
$state = $null; $message = $null
try { $state = [string](Repair-WindowsImage -Online -ScanHealth -NoRestart).ImageHealthState }
catch { $message = $_.Exception.Message }
[ordered]@{ state = $state; error = $message } | ConvertTo-Json -Compress
