# Runs AudioRtProbe.cs in-process (Add-Type) inside the signed powershell.exe.
# Fallback for machines where the antivirus blocks the unsigned AudioRtProbe.exe built by
# core.native.build (Bitdefender and Defender sometimes quarantine freshly compiled exes).
# All arguments are passed through to AudioRtProbe.Run; stdout is the probe's JSON document.
$ErrorActionPreference = "Stop"
$source = Join-Path $PSScriptRoot "AudioRtProbe.cs"
Add-Type -Path $source
[Console]::Out.Write([BenchSuite.AudioRtProbe]::Run([string[]]$args))
