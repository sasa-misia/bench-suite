<#
.SYNOPSIS
    Scans the Windows component store for corruption (DISM /ScanHealth) and, with -Sfc, verifies
    every protected file (sfc /verifyonly, its findings go to CBS.log). It repairs nothing.
    Needs administrator rights: bench-suite starts it with the Windows prompt. Writes ONE JSON
    document to -Out (an elevated process has no output its caller can read).
#>
param([Parameter(Mandatory = $true)][string]$Out, [switch]$Sfc)
$ErrorActionPreference = "Stop"
$state = $null; $message = $null; $sfcExit = $null
try { $state = [string](Repair-WindowsImage -Online -ScanHealth -NoRestart).ImageHealthState }
catch { $message = $_.Exception.Message }
if ($Sfc) {
    & (Join-Path $env:SystemRoot "System32\sfc.exe") /verifyonly | Out-Null
    $sfcExit = $LASTEXITCODE
}
$json = [ordered]@{ state = $state; error = $message; sfc_exit = $sfcExit } | ConvertTo-Json -Compress
[IO.File]::WriteAllText($Out, $json, (New-Object Text.UTF8Encoding $false))
