<#
.SYNOPSIS
    Settings that unwanted software commonly alters, for pcstate.anomalies. Read-only. Prints ONE
    JSON document; what cannot be read is in `collection_errors`.
#>
$ErrorActionPreference = "Stop"
$errors = New-Object System.Collections.Generic.List[string]
function Read-Part([string]$name, [scriptblock]$block) {
    try { return & $block } catch { $errors.Add("${name}: $($_.Exception.Message)"); return $null }
}
$nt = "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion"
$out = [ordered]@{}
$out.winlogon = Read-Part "winlogon" {
    $k = Get-ItemProperty "$nt\Winlogon"; [ordered]@{ shell = $k.Shell; userinit = $k.Userinit }
}
$out.appinit = Read-Part "appinit" {
    $k = Get-ItemProperty "$nt\Windows"
    [ordered]@{ dlls = $k.AppInit_DLLs; enabled = $k.LoadAppInit_DLLs }
}
$out.debuggers = @(Read-Part "image_file_execution_options" {
    Get-ChildItem "$nt\Image File Execution Options" -ErrorAction SilentlyContinue |
        Where-Object { $_.GetValue("Debugger") } |
        ForEach-Object { [ordered]@{ program = $_.PSChildName; debugger = [string]$_.GetValue("Debugger") } }
})
$out.hosts = @(Read-Part "hosts" {
    Get-Content "$env:SystemRoot\System32\drivers\etc\hosts" |
        Where-Object { $_ -match '^\s*[^#\s]' } | ForEach-Object { ($_ -split '#')[0].Trim() }
})
$out.proxy = Read-Part "proxy" {
    $k = Get-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings"
    [ordered]@{ enabled = $k.ProxyEnable; server = $k.ProxyServer; auto_config = $k.AutoConfigURL }
}
# Permanent WMI subscriptions that run a command or a script (the usual log consumer is not one).
$out.wmi_consumers = @(Read-Part "wmi_consumers" {
    Get-CimInstance -Namespace root\subscription -ClassName __EventConsumer |
        Where-Object { $_.CimClass.CimClassName -match 'CommandLine|ActiveScript' } |
        ForEach-Object { [ordered]@{ name = $_.Name; type = $_.CimClass.CimClassName } }
})
$out.detections = @(Read-Part "defender_detections" {
    Get-MpThreatDetection | Sort-Object InitialDetectionTime -Descending |
        Select-Object -First 20 | ForEach-Object {
            [ordered]@{
                time = $_.InitialDetectionTime.ToString("yyyy-MM-dd")
                threat_id = [string]$_.ThreatID; resources = @($_.Resources)
            }
        }
})
$out.collection_errors = $errors
$out | ConvertTo-Json -Depth 5 -Compress
