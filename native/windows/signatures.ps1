<#
.SYNOPSIS
    Authenticode status of the files listed one per line in -ListFile. Read-only. Prints ONE JSON
    document: status is the .NET enum name (Valid, NotSigned, HashMismatch, NotTrusted...), never
    a localised message. exists is null when Windows does not let this user look (protected folder):
    not the same as missing. Files that cannot be read are in `collection_errors`.
#>
param([Parameter(Mandatory = $true)][string]$ListFile)
$ErrorActionPreference = "Stop"
$errors = New-Object System.Collections.Generic.List[string]
$files = New-Object System.Collections.Generic.List[object]

foreach ($line in (Get-Content -LiteralPath $ListFile -Encoding UTF8)) {
    $path = [string]$line
    if (-not $path) { continue }
    $item = [ordered]@{ path = $path; exists = $null; status = $null; signer = $null }
    try {
        # Test-Path answers "no" also for "access denied": the file's attributes tell them apart.
        try {
            $item.exists = -not ([IO.File]::GetAttributes($path) -band [IO.FileAttributes]::Directory)
        } catch {
            $why = $_.Exception.GetBaseException()
            if ($why -isnot [IO.FileNotFoundException] -and $why -isnot [IO.DirectoryNotFoundException]) { throw }
            $item.exists = $false
        }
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
