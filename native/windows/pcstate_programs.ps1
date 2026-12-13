<#
.SYNOPSIS
    Microsoft Store (AppX/MSIX) apps of the current user, for pcstate.programs and the
    leftover heuristic of pcstate.disk_usage. Read-only. Frameworks and system apps are left
    out. Prints ONE JSON document; failures go to `collection_errors`.
#>
$ErrorActionPreference = "Stop"
$errors = New-Object System.Collections.Generic.List[string]
$apps = New-Object System.Collections.Generic.List[object]
try {
    foreach ($p in (Get-AppxPackage)) {
        if ($p.IsFramework -or $p.IsResourcePackage -or [string]$p.SignatureKind -eq "System") { continue }
        $apps.Add([ordered]@{
            name = $p.Name; family = $p.PackageFamilyName; publisher = $p.Publisher
            version = [string]$p.Version; location = $p.InstallLocation
            non_removable = [bool]$p.NonRemovable; signature = [string]$p.SignatureKind
        })
    }
} catch { $errors.Add("appx: $($_.Exception.Message)") }
[ordered]@{ apps = $apps; collection_errors = $errors } | ConvertTo-Json -Depth 4 -Compress
