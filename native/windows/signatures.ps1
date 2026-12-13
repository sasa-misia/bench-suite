<#
.SYNOPSIS
    Authenticode status of the files listed one per line in -ListFile. Read-only. Prints ONE JSON
    document: status is the .NET enum name (Valid, NotSigned, HashMismatch, NotTrusted...), never
    a localised message; files that cannot be read are in `collection_errors`.
#>
param([Parameter(Mandatory = $true)][string]$ListFile)
$ErrorActionPreference = "Stop"
$errors = New-Object System.Collections.Generic.List[string]
$files = New-Object System.Collections.Generic.List[object]

foreach ($line in (Get-Content -LiteralPath $ListFile -Encoding UTF8)) {
    $path = [string]$line
    if (-not $path) { continue }
    $item = [ordered]@{ path = $path; exists = $false; status = $null; signer = $null }
    try {
        $item.exists = Test-Path -LiteralPath $path -PathType Leaf
        if ($item.exists) {
            $s = Get-AuthenticodeSignature -LiteralPath $path
            $item.status = [string]$s.Status
            if ($s.SignerCertificate) {
                $item.signer = $s.SignerCertificate.GetNameInfo("SimpleName", $false)
            }
        }
    } catch { $errors.Add("signature ${path}: $($_.Exception.Message)") }
    $files.Add($item)
}
[ordered]@{ files = $files; collection_errors = $errors } | ConvertTo-Json -Depth 4 -Compress
