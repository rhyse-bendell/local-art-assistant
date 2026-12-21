# Shared helpers. Dot-sourced by the other scripts; works in Windows PowerShell 5.1.

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
$RuntimeDir = Join-Path $RepoRoot 'runtime'
$Manifest = Get-Content -Raw -Path (Join-Path $RepoRoot 'config/model_manifest.json') | ConvertFrom-Json

function Write-Stage([string]$Text) { Write-Host ''; Write-Host "== $Text" -ForegroundColor Cyan }

function Get-VenvPython {
    foreach ($relative in '.venv/Scripts/python.exe', '.venv/bin/python') {
        $path = Join-Path $RepoRoot $relative
        if (Test-Path -LiteralPath $path) { return $path }
    }
    return $null
}

function Confirm-Choice([string]$Question) {
    # Anything except a clear yes means no.
    $answer = Read-Host "$Question [Y/N]"
    return ($answer -match '^\s*(y|yes)\s*$')
}

function Get-FreeGB([string]$Path) {
    while (-not (Test-Path -LiteralPath $Path)) { $Path = Split-Path -Parent $Path }
    $root = [System.IO.Path]::GetPathRoot((Resolve-Path -LiteralPath $Path).ProviderPath)
    return [math]::Round((New-Object System.IO.DriveInfo($root)).AvailableFreeSpace / 1GB, 1)
}

function Get-NvidiaGpu {
    # The NVIDIA card with the most memory, or $null.
    $tool = Get-Command 'nvidia-smi' -ErrorAction SilentlyContinue
    if (-not $tool) { return $null }
    $lines = & $tool.Source '--query-gpu=name,memory.total,driver_version,compute_cap' '--format=csv,noheader,nounits'
    if ($LASTEXITCODE -ne 0) { return $null }
    $gpus = foreach ($line in $lines) {
        $parts = $line.Split(',') | ForEach-Object { $_.Trim() }
        if ($parts.Count -eq 4 -and $parts[1] -match '^\d+$') {
            New-Object PSObject -Property @{
                Name = $parts[0]; VramGB = [math]::Round([int]$parts[1] / 1024, 1)
                Driver = $parts[2]
                Capability = [double]::Parse($parts[3], [Globalization.CultureInfo]::InvariantCulture)
            }
        }
    }
    return $gpus | Sort-Object -Property VramGB -Descending | Select-Object -First 1
}

function Test-Hash([string]$Path, [string]$Sha256) {
    if (-not (Test-Path -LiteralPath $Path)) { return $false }
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash -eq $Sha256
}

function Get-VerifiedFile([string]$Url, [string]$Destination, [string]$Sha256) {
    # Downloads to <Destination>.part, resuming if possible, and only renames it once the checksum matches.
    $part = "$Destination.part"
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Destination) | Out-Null
    $curl = Get-Command 'curl.exe', 'curl' -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $curl) { throw "curl.exe wasn't found. Download $Url in your browser and save it as $Destination" }
    if (Test-Path -LiteralPath $part) { Write-Host 'Continuing an earlier download.' }
    & $curl.Source '--location' '--fail' '--proto' '=https' '--proto-redir' '=https' '--retry' '3' '--continue-at' '-' '--output' $part $Url
    $code = $LASTEXITCODE
    Write-Host 'Checking the downloaded file...'
    if (Test-Hash $part $Sha256) {
        Move-Item -LiteralPath $part -Destination $Destination -Force
        return
    }
    if ($code -ne 0) {
        throw "The download stopped early (curl code $code). Run this again to continue where it left off. Address: $Url"
    }
    Remove-Item -LiteralPath $part -Force
    throw "The downloaded file didn't match its expected checksum, so it was removed. Run this again. Address: $Url"
}
