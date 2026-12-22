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

function Write-Part([string]$Name, [double]$GB, [string]$From, [string]$License, [string]$LicenseUrl) {
    # One line of the list that is shown before anything is downloaded.
    $size = if ($GB -ge 0.1) { "$([math]::Round($GB, 1)) GB" } else { 'under 0.1 GB' }
    Write-Host "  $Name ($size)"
    Write-Host "      From:    $From"
    Write-Host "      License: $License, $LicenseUrl"
}

function Write-TrainerParts {
    $trainer = $Manifest.trainer
    $torch = $trainer.pytorch
    Write-Part "$($trainer.title) $($trainer.version), trains LoRAs" ($trainer.bytes / 1e9) $trainer.url $trainer.license $trainer.license_url
    Write-Part "PyTorch $($torch.version) for the trainer" (($torch.wheels | Measure-Object -Property bytes -Sum).Sum / 1e9) 'https://download.pytorch.org' $torch.license $torch.license_url
    Write-Part 'NVIDIA CUDA and cuDNN libraries, and other packages for the trainer' ($trainer.packages_bytes / 1e9) 'https://pypi.org' 'NVIDIA licenses' 'https://docs.nvidia.com/cuda/eula/index.html'
    Write-Host '               and https://docs.nvidia.com/deeplearning/cudnn/latest/eula.html'
    Write-Host '               The other packages are listed in config\trainer-requirements-lock.txt'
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
    foreach ($try in 1..5) {
        & $curl.Source '--location' '--fail' '--proto' '=https' '--proto-redir' '=https' '--retry' '3' '--speed-limit' '1000' '--speed-time' '60' '--continue-at' '-' '--output' $part $Url
        $code = $LASTEXITCODE
        # 22: the server refused, which trying again doesn't change. Otherwise the connection was lost, so go on from there.
        if ($code -in 0, 22 -or $try -eq 5) { break }
        Write-Host 'The connection was lost. Continuing in a few seconds...'
        Start-Sleep -Seconds (3 * $try)
    }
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
