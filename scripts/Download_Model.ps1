<#
.SYNOPSIS
  Downloads the supported AI model, after showing its size, destination and license.
.PARAMETER Destination
  The checkpoints folder. Default: the one belonging to the configured ComfyUI.
.PARAMETER Approved
  The download and its license were already accepted in Setup_Art_Lab. Don't ask again.
.PARAMETER Force
  Replace an existing file that has the same name but different contents.
#>
param([string]$Destination = '', [switch]$Force, [switch]$Approved)
. (Join-Path $PSScriptRoot 'Common.ps1')

try {
    Set-Location -LiteralPath $RepoRoot
    $python = Get-VenvPython
    if (-not $python) { Write-Host 'Double-click scripts\Setup_Art_Lab.bat first.'; exit 1 }
    if (-not $Destination) {
        $Destination = & $python '-m' 'app.setup_tool' '--print' 'checkpoints-dir'
        if ($LASTEXITCODE -ne 0 -or -not $Destination) {
            Write-Host 'No AI engine is set up yet. Double-click scripts\Setup_Art_Lab.bat first, or pass -Destination.'; exit 1
        }
    }
    $model = $Manifest.checkpoints[0]
    $file = Join-Path $Destination $model.filename

    if (Test-Path -LiteralPath $file) {
        Write-Host "Checking the existing $($model.filename). This takes a minute..."
        if (Test-Hash $file $model.sha256) { Write-Host 'The AI model is already installed and intact.' }
        elseif (-not $Force) {
            Write-Host "A different file is already at $file. It was left alone. Use -Force to replace it."; exit 1
        }
    }
    Write-Host ''
    Write-Host "AI model:    $($model.title)"
    Write-Host "Download:    about $($model.approx_gb) GB (an interrupted download can be continued)"
    Write-Host "From:        $($model.url)"
    Write-Host "Into:        $file"
    Write-Host "Free space:  $(Get-FreeGB $Destination) GB"
    Write-Host "License:     $($model.license)"
    Write-Host "             $($model.license_url)"
    Write-Host 'The license allows personal and commercial use but forbids certain uses. Please read it before accepting.'
    if (-not $Approved -and -not (Confirm-Choice 'Accept the license and install the model?')) { Write-Host 'Nothing was downloaded.'; exit 1 }
    & $python '-m' 'app.setup_tool' '--accept-model-license'
    if ($LASTEXITCODE -ne 0) { exit 1 }

    if (-not (Test-Hash $file $model.sha256)) {
        if ((Get-FreeGB $Destination) -lt 8) { Write-Host 'At least 8 GB must be free for the model.'; exit 1 }
        Get-VerifiedFile $model.url $file $model.sha256
    }
    $record = @{
        filename = $model.filename; path = $file; sha256 = $model.sha256; source = $model.url
        license = $model.license; license_url = $model.license_url; installed_at = (Get-Date).ToString('o')
    }
    $folder = Join-Path $RuntimeDir 'models'
    New-Item -ItemType Directory -Force -Path $folder | Out-Null
    $record | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $folder 'installed_model.json') -Encoding UTF8
    Write-Host 'The AI model is ready.' -ForegroundColor Green
    exit 0
}
catch {
    Write-Host "Model setup stopped: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
