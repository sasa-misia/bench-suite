<#
.SYNOPSIS
    Publisher (FileVersionInfo CompanyName) of the files listed one per line in -ListFile, for
    the pcstate scan. Read-only. Prints ONE JSON document; unreadable files are listed in
    `collection_errors`, a missing file has exists=false and company=null (never invented).
#>
param([Parameter(Mandatory = $true)][string]$ListFile)
$ErrorActionPreference = "Stop"
$errors = New-Object System.Collections.Generic.List[string]
$files = New-Object System.Collections.Generic.List[object]

foreach ($line in (Get-Content -LiteralPath $ListFile -Encoding UTF8)) {
    $path = [string]$line  # plain string: Get-Content adds PS* note properties
    if (-not $path) { continue }
    $exists = Test-Path -LiteralPath $path -PathType Leaf
    $company = $null
    $product = $null
    if ($exists) {
        try {
            $vi = [System.Diagnostics.FileVersionInfo]::GetVersionInfo($path)
            if ($vi.CompanyName) { $company = $vi.CompanyName.Trim() }
            if ($vi.ProductName) { $product = $vi.ProductName.Trim() }
        } catch { $errors.Add("versione ${path}: $($_.Exception.Message)") }
    }
    $files.Add([ordered]@{ path = $path; exists = $exists; company = $company; product = $product })
}

[ordered]@{ files = $files; collection_errors = $errors } | ConvertTo-Json -Depth 4 -Compress
