<#
.SYNOPSIS
  Installs the optional LoRA trainer for Training Studio. Safe to run again at any time.
.DESCRIPTION
  Sorting, tagging, captions and datasets need none of this. Training needs an NVIDIA card, and the AI engine and SDXL
  model from Setup_Art_Lab. The trainer gets a Python environment of its own in runtime\trainer, so it can't disturb
  the app. Nothing is downloaded before you agree.
.PARAMETER AllowNoGpu
  For development only: install without an NVIDIA card. Training still needs one.
.PARAMETER SkipTest
  Don't offer the short real training test at the end.
#>
param([switch]$SkipTest, [switch]$AllowNoGpu)
. (Join-Path $PSScriptRoot 'Common.ps1')

function Invoke-Checked([string]$Program, [string[]]$Arguments, [string]$Problem) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw $Problem }
}

try {
    Set-Location -LiteralPath $RepoRoot
    Write-Stage 'Checking this computer'
    $python = Get-VenvPython
    if (-not $python) { Write-Host 'Double-click scripts\Setup_Art_Lab.bat first.'; exit 1 }
    $checkpoints = & $python '-m' 'app.setup_tool' '--print' 'checkpoints-dir'
    if ($LASTEXITCODE -ne 0 -or -not $checkpoints) {
        Write-Host 'Training uses the AI engine and the SDXL model, which are not set up yet.'
        Write-Host 'Double-click scripts\Setup_Art_Lab.bat, say yes to the AI engine, then run this again.'; exit 1
    }
    if (-not (Test-Path -LiteralPath (Join-Path $checkpoints $Manifest.checkpoints[0].filename))) {
        Write-Host "The SDXL model isn't in $checkpoints yet. Double-click scripts\Setup_Art_Lab.bat to add it."; exit 1
    }
    $gpu = Get-NvidiaGpu
    if (-not $gpu -and -not $AllowNoGpu) {
        Write-Host 'No NVIDIA graphics card (or driver) was found. Training needs one. Everything else works without it.'; exit 1
    }
    if (-not $gpu) { $gpu = New-Object PSObject -Property @{ Name = 'no NVIDIA card'; VramGB = 99; Driver = 'none'; Capability = 99 } }
    Write-Host "Found $($gpu.Name) with $($gpu.VramGB) GB, driver $($gpu.Driver)."
    if ($gpu.Capability -lt 7.5) {
        Write-Host 'This card is too old for the trainer. It needs a GTX 16 or RTX 20 series card, or newer.'; exit 1
    }
    if ($gpu.VramGB -lt 7.5) {
        Write-Host 'That is probably too little graphics memory: 8 GB is a bare minimum for SDXL, 12 GB is comfortable.' -ForegroundColor Yellow
        if (-not (Confirm-Choice 'Install the trainer anyway?')) { exit 1 }
    }

    $trainer = $Manifest.trainer
    $torch = $trainer.pytorch
    $target = Join-Path $RuntimeDir 'trainer'
    $wheelBytes = ($torch.wheels | Measure-Object -Property bytes -Sum).Sum
    Write-Host ''
    Write-Host "Trainer:     $($trainer.title), version $($trainer.version)"
    Write-Host "             $($trainer.url)"
    Write-Host "             License: $($trainer.license), $($trainer.license_url)"
    Write-Host "PyTorch:     version $($torch.version) for NVIDIA cards, from download.pytorch.org"
    Write-Host "             License: $($torch.license), $($torch.license_url)"
    Write-Host '             It uses NVIDIA CUDA and cuDNN libraries from pypi.org, under NVIDIA licenses:'
    Write-Host '             https://docs.nvidia.com/cuda/eula/index.html'
    Write-Host '             https://docs.nvidia.com/deeplearning/cudnn/latest/eula.html'
    Write-Host '             The other packages come from pypi.org too, and are listed in config\trainer-requirements-lock.txt'
    Write-Host "Download:    about $([math]::Round(($wheelBytes + $trainer.packages_bytes) / 1e9, 1)) GB, $($trainer.pytorch.installed_gb) GB once installed"
    Write-Host "Into:        $target"
    Write-Host "Free space:  $(Get-FreeGB $RepoRoot) GB. Each training run needs 1 to 3 GB more."
    Write-Host 'Your photos are never sent anywhere. The trainer works without internet once it is installed.'
    if ((Get-FreeGB $RepoRoot) -lt ($trainer.pytorch.installed_gb + 8)) {
        Write-Host 'There is not enough free space. Free some first.' -ForegroundColor Yellow; exit 1
    }
    if (-not (Confirm-Choice 'Download and install the trainer?')) { Write-Host 'Nothing was downloaded.'; exit 1 }

    Write-Stage 'Downloading'
    $downloads = Join-Path $RuntimeDir 'downloads'
    $archive = Join-Path $downloads 'sd-scripts.zip'
    if (-not (Test-Hash $archive $trainer.sha256)) { Get-VerifiedFile $trainer.url $archive $trainer.sha256 }
    $wheels = foreach ($wheel in $torch.wheels) {
        $file = Join-Path $downloads $wheel.filename
        if (-not (Test-Hash $file $wheel.sha256)) { Get-VerifiedFile $wheel.url $file $wheel.sha256 }
        $file
    }

    Write-Stage 'Installing'
    $venv = Join-Path $target 'venv'
    # The environment is built again from nothing, so an interrupted or older one can't cause trouble.
    if (Test-Path -LiteralPath $venv) { Remove-Item -LiteralPath $venv -Recurse -Force }
    Invoke-Checked $python @('-m', 'venv', $venv) 'The Python environment could not be created.'
    $own = Join-Path $venv 'Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $own)) { $own = Join-Path $venv 'bin/python' }
    # The list is complete, PyTorch follows separately, and pip check confirms that nothing is missing.
    Invoke-Checked $own @('-m', 'pip', 'install', '--disable-pip-version-check', '--no-deps', '--require-hashes', '--only-binary', ':all:',
        '-r', (Join-Path $RepoRoot $trainer.requirements)) 'Installing the packages failed. The message above says why.'
    Invoke-Checked $own (@('-m', 'pip', 'install', '--disable-pip-version-check', '--no-deps', '--no-index') + $wheels) 'Installing PyTorch failed.'
    Invoke-Checked $own @('-m', 'pip', 'check') 'The packages do not fit together. The message above says why.'
    Write-Host 'Trying it. The first start takes a minute...'
    Invoke-Checked $python @('-m', 'training_studio.install_trainer', $archive, $own) 'The trainer is not ready.'
    Remove-Item -LiteralPath (@($archive) + $wheels)
    Write-Host 'The trainer is ready. Open Training Studio from the Hub.' -ForegroundColor Green

    if (-not $SkipTest) {
        Write-Stage 'Optional: a short real test'
        Write-Host 'This trains for a few steps on the sample pictures that come with the app, then makes two small pictures.'
        Write-Host 'It takes about 5 to 10 minutes and shows that everything works together. Close Faerie Art Lab first.'
        if (Confirm-Choice 'Run the test now?') {
            & $python '-m' 'training_studio.selftest'
            if ($LASTEXITCODE -ne 0) { Write-Host 'The trainer is installed, but the test failed. The message above says why.' -ForegroundColor Red; exit 1 }
        }
    }
    exit 0
}
catch {
    Write-Host "Trainer setup stopped: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
