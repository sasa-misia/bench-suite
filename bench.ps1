<#
.SYNOPSIS
    bench-suite launcher for Windows: installs everything it needs into .bench\ (git-ignored),
    then runs the `bench` CLI. Nothing is installed system-wide.
.EXAMPLE
    .\bench.ps1 run --level quick
    .\bench.ps1 run --level standard --domains audio,cpu --label "studio-pc"
    .\bench.ps1 help              # quick guide; help <command|module|benchmark> for details
    .\bench.ps1 clean             # remove temporary files left by an interrupted run
    .\bench.ps1 list
    .\bench.ps1 compare latest previous --open
    .\bench.ps1 check        # developer check: format, lint, types, tests, conventions
#>
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # Invoke-WebRequest is 10x slower with the progress bar

$Root = $PSScriptRoot
$BenchDir = Join-Path $Root ".bench"

# Pinned uv release; hashes from the release's .sha256 assets (astral-sh/uv 0.13.15, 2026-12-13).
$UvVersion = "0.13.15"
$UvAssets = @{
    "AMD64" = @{ Name = "uv-x86_64-pc-windows-msvc.zip"; Sha256 = "acd56d3aa1f34368c52f7f5d3230abdf3e17f43247c396c0096821f5219b5c6c" }
    "ARM64" = @{ Name = "uv-aarch64-pc-windows-msvc.zip"; Sha256 = "3992b7145b046670430ef0b7797c6df30072f934c944cc3cd0ef67630eef2055" }
}

function Get-Uv {
    $arch = $env:PROCESSOR_ARCHITECTURE
    if (-not $UvAssets.ContainsKey($arch)) { throw "Unsupported Windows architecture: $arch" }
    $asset = $UvAssets[$arch]
    $uvDir = Join-Path $BenchDir "tools\uv\$UvVersion"
    $uvExe = Join-Path $uvDir "uv.exe"
    if (Test-Path $uvExe) { return $uvExe }

    New-Item -ItemType Directory -Force -Path $uvDir | Out-Null
    $zip = Join-Path $uvDir $asset.Name
    $url = "https://github.com/astral-sh/uv/releases/download/$UvVersion/$($asset.Name)"
    Write-Host "[bench] Downloading uv $UvVersion (local Python manager) from $url"
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
    $hash = (Get-FileHash -Algorithm SHA256 -Path $zip).Hash.ToLower()
    if ($hash -ne $asset.Sha256) {
        Remove-Item $zip -Force
        throw "Wrong uv checksum: expected $($asset.Sha256), got $hash"
    }
    Expand-Archive -Path $zip -DestinationPath $uvDir -Force
    Remove-Item $zip -Force
    $found = Get-ChildItem -Path $uvDir -Recurse -Filter "uv.exe" | Select-Object -First 1
    if (-not $found) { throw "uv.exe not found after extraction in $uvDir" }
    if ($found.FullName -ne $uvExe) { Move-Item $found.FullName $uvExe -Force }
    return $uvExe
}

# A script shares the environment of the window it is run from: what is set here is put back at the
# end, or other programs started from that window would write into .bench\ too.
$Before = @{}
function Set-Env([string]$Name, [string]$Value) {
    if (-not $Before.ContainsKey($Name)) { $Before[$Name] = [Environment]::GetEnvironmentVariable($Name) }
    [Environment]::SetEnvironmentVariable($Name, $Value)
}

Push-Location $Root
try {
    # uv leaves its lock files in TEMP. BENCH_USER_TEMP (core/footprint.py) keeps the user's own
    # folder, which the checks of the PC's state look at.
    if (-not $env:BENCH_USER_TEMP) {
        $userTemp = if ($env:TEMP) { $env:TEMP } else { [IO.Path]::GetTempPath().TrimEnd("\") }
        Set-Env "BENCH_USER_TEMP" $userTemp
    }
    $temp = Join-Path $BenchDir "cache\tmp"
    New-Item -ItemType Directory -Force -Path $temp | Out-Null
    Set-Env "TEMP" $temp
    Set-Env "TMP" $temp

    $uv = Get-Uv
    # Everything uv creates stays inside .bench\: interpreter, package cache, virtual environment.
    Set-Env "UV_PYTHON_INSTALL_DIR" (Join-Path $BenchDir "python")
    Set-Env "UV_CACHE_DIR" (Join-Path $BenchDir "cache\uv")
    Set-Env "UV_PROJECT_ENVIRONMENT" (Join-Path $BenchDir "venv")
    Set-Env "UV_PYTHON_PREFERENCE" "only-managed"
    Set-Env "PYTHONUTF8" "1"
    Set-Env "PYTHONPYCACHEPREFIX" (Join-Path $BenchDir "cache\pycache")   # no __pycache__ in src\

    if ($args.Count -gt 0 -and $args[0] -eq "check") {
        & $uv run --quiet --frozen --all-extras python scripts/check.py @($args | Select-Object -Skip 1)
    } else {
        & $uv run --quiet --frozen --all-extras bench @args
    }
    exit $LASTEXITCODE
} finally {
    foreach ($name in $Before.Keys) {
        # $null alone would become "" and leave an empty variable on PowerShell 7.
        $value = if ($null -eq $Before[$name]) { [NullString]::Value } else { $Before[$name] }
        [Environment]::SetEnvironmentVariable($name, $value)
    }
    Pop-Location
}
