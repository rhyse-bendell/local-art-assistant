<#
.SYNOPSIS
  Sets up Faerie Art Lab. Safe to run again at any time.
.DESCRIPTION
  Installs the desktop app and the classical (no AI) styles into .venv inside this folder.
  The AI engine and AI model are separate, optional downloads that are always asked about first.
.PARAMETER ProjectsRoot
  Where projects are saved. Default: %USERPROFILE%\Documents\FaerieArtLab\Projects
.PARAMETER SkipAI
  Don't ask about the AI engine.
.PARAMETER ComfyDir
  Use a ComfyUI portable folder you already have.
.PARAMETER AllowOtherSystem
  For development only: continue on something other than 64-bit Windows 11.
#>
param(
    [string]$ProjectsRoot = '',
    [switch]$SkipAI,
    [string]$ComfyDir = '',
    [switch]$AllowOtherSystem
)
. (Join-Path $PSScriptRoot 'Common.ps1')

function Find-Python312 {
    $check = "import platform, struct, sys; ok = sys.version_info[:2] == (3, 12) and struct.calcsize('P') == 8; print(sys.executable if ok and platform.machine() in ('AMD64', 'x86_64') else '')"
    $candidates = @()
    if (Get-Command 'py' -ErrorAction SilentlyContinue) { $candidates += , @('py', '-3.12') }
    if ($env:LOCALAPPDATA) { $candidates += , @((Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe')) }
    if ($env:ProgramFiles) { $candidates += , @((Join-Path $env:ProgramFiles 'Python312\python.exe')) }
    $candidates += , @('python3.12')
    $candidates += , @('python')
    foreach ($candidate in $candidates) {
        if (-not (Get-Command $candidate[0] -ErrorAction SilentlyContinue)) { continue }
        $extra = @($candidate | Select-Object -Skip 1)
        $found = ''
        try { $found = & $candidate[0] @extra '-c' $check } catch { continue }
        if ($LASTEXITCODE -eq 0 -and $found) { return "$found".Trim() }
    }
    return $null
}

function Install-Python312 {
    Write-Host 'Python 3.12 (64-bit) is needed and was not found.'
    if ((Get-Command 'winget' -ErrorAction SilentlyContinue) -and
        (Confirm-Choice 'Install Python 3.12 for your user account now, using winget?')) {
        & winget install --id Python.Python.3.12 --exact --scope user --source winget
        $python = Find-Python312
        if ($python) { return $python }
        Write-Host 'Python was installed but is not visible yet. Close this window and run setup again.'
        exit 1
    }
    Write-Host 'Install it from https://www.python.org/downloads/windows/ (the latest 3.12, "Windows installer (64-bit)"), then run setup again.'
    exit 1
}

function Expand-Portable([string]$Archive, [string]$Target) {
    $sevenZip = @('7z', "$env:ProgramFiles\7-Zip\7z.exe") |
        Where-Object { Get-Command $_ -ErrorAction SilentlyContinue } | Select-Object -First 1
    if (-not $sevenZip) {
        Write-Host '7-Zip is needed to unpack the AI engine.'
        if ((Get-Command 'winget' -ErrorAction SilentlyContinue) -and (Confirm-Choice 'Install 7-Zip now, using winget?')) {
            & winget install --id 7zip.7zip --exact --source winget
            $sevenZip = "$env:ProgramFiles\7-Zip\7z.exe"
        }
    }
    if (-not $sevenZip -or -not (Get-Command $sevenZip -ErrorAction SilentlyContinue)) {
        throw "Install 7-Zip from https://www.7-zip.org/ and run setup again. The download is kept in $Archive"
    }
    & $sevenZip 'x' $Archive "-o$Target" '-y' '-bso0' '-bsp1'
    if ($LASTEXITCODE -ne 0) { throw "Unpacking failed (7-Zip code $LASTEXITCODE)." }
}

function Install-AI([string]$Python) {
    $gpu = Get-NvidiaGpu
    if ($ComfyDir) {
        & $Python '-m' 'app.setup_tool' '--comfy-dir' $ComfyDir
        if ($LASTEXITCODE -ne 0) { throw 'That ComfyUI folder could not be used.' }
    }
    else {
        if (-not $gpu) {
            Write-Host 'No NVIDIA graphics card (or driver) was found, so the AI engine cannot be set up automatically.'
            Write-Host 'The classical styles work fully without it. If you do have an NVIDIA card, install its driver from'
            Write-Host 'https://www.nvidia.com/Download/index.aspx and run setup again.'
            return
        }
        Write-Host "Found $($gpu.Name) with $($gpu.VramGB) GB, driver $($gpu.Driver)."
        if ($gpu.VramGB -lt 7.5) {
            Write-Host 'That is probably too little graphics memory for the AI styles (8 GB is a bare minimum, 12 GB is comfortable).'
            if (-not (Confirm-Choice 'Set up the AI engine anyway?')) { return }
        }
        $comfy = $Manifest.comfyui
        # CUDA 13 builds of PyTorch need compute capability 7.5 (GTX 16 / RTX 20 series) or newer.
        $build = if ($gpu.Capability -lt 7.5) { $comfy.builds.nvidia_legacy } else { $comfy.builds.nvidia }
        $target = Join-Path $RuntimeDir 'comfyui'
        $portable = Join-Path $target 'ComfyUI_windows_portable'
        $stamp = Join-Path $target 'installed_version.txt'
        if ((Test-Path -LiteralPath $stamp) -and (Get-Content -LiteralPath $stamp) -eq $comfy.version) {
            Write-Host "ComfyUI $($comfy.version) is already installed."
        }
        else {
            $free = Get-FreeGB $RepoRoot
            Write-Host ''
            Write-Host "AI engine:   ComfyUI $($comfy.version), $($build.description)"
            Write-Host "Download:    $([math]::Round($build.bytes / 1e9, 1)) GB, about 7 GB once unpacked"
            Write-Host "From:        $($build.url)"
            Write-Host "Into:        $target"
            Write-Host "License:     $($comfy.license), $($comfy.license_url)"
            Write-Host "Free space:  $free GB"
            if ($free -lt 20) { Write-Host 'The engine and the AI model together need about 20 GB free. Free some space first.' -ForegroundColor Yellow; return }
            if (-not (Confirm-Choice 'Download and install the AI engine?')) { return }
            $archive = Join-Path $RuntimeDir 'downloads/comfyui_portable.7z'
            if (-not (Test-Hash $archive $build.sha256)) { Get-VerifiedFile $build.url $archive $build.sha256 }
            New-Item -ItemType Directory -Force -Path $target | Out-Null
            Expand-Portable $archive $target
            Set-Content -LiteralPath $stamp -Value $comfy.version
            Remove-Item -LiteralPath $archive
        }
        & $Python '-m' 'app.setup_tool' '--comfy-dir' $portable
        if ($LASTEXITCODE -ne 0) { throw 'The unpacked AI engine looks incomplete. Run setup again.' }
    }

    & (Join-Path $PSScriptRoot 'Download_Model.ps1')
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'The AI model is not installed, so the AI styles stay off. Run setup again when you want it.'
        return
    }
    $script:AIReadyToTest = $true
}

try {
    Set-Location -LiteralPath $RepoRoot
    Write-Stage 'Checking this computer'
    $isWin = $env:OS -eq 'Windows_NT'
    if (-not ($isWin -and [Environment]::Is64BitOperatingSystem) -and -not $AllowOtherSystem) {
        Write-Host 'Faerie Art Lab needs 64-bit Windows 11.'; exit 1
    }
    if ($isWin -and [Environment]::OSVersion.Version.Build -lt 22000) {
        Write-Host 'This is not Windows 11. The app may work, but only Windows 11 is supported.' -ForegroundColor Yellow
    }
    if ($RepoRoot.Length -gt 80) {
        Write-Host 'This folder has a long path, which can break the AI engine. A short one such as C:\FaerieArtLab is safer.' -ForegroundColor Yellow
    }
    $free = Get-FreeGB $RepoRoot
    Write-Host "Free disk space: $free GB"
    if ($free -lt 2) { Write-Host 'At least 2 GB must be free.'; exit 1 }
    New-Item -ItemType Directory -Force -Path (Join-Path $RuntimeDir 'logs') | Out-Null
    Set-Content -LiteralPath (Join-Path $RuntimeDir 'write_test.txt') -Value 'ok'
    Remove-Item -LiteralPath (Join-Path $RuntimeDir 'write_test.txt')
    $gpu = Get-NvidiaGpu
    if ($gpu) { Write-Host "NVIDIA graphics: $($gpu.Name), $($gpu.VramGB) GB, driver $($gpu.Driver)" }
    else { Write-Host 'NVIDIA graphics: none found (only needed for the optional AI styles)' }

    Write-Stage 'Python environment'
    $venvPython = Get-VenvPython
    if ($venvPython) {
        & $venvPython '-c' 'import sys; sys.exit(sys.version_info[:2] != (3, 12))'
        if ($LASTEXITCODE -ne 0) {
            Write-Host 'The .venv folder exists but does not work. Delete the .venv folder, then run setup again.'; exit 1
        }
        Write-Host "Using $venvPython"
    }
    else {
        $python = Find-Python312
        if (-not $python) { $python = Install-Python312 }
        Write-Host "Creating .venv with $python"
        & $python '-m' 'venv' (Join-Path $RepoRoot '.venv')
        if ($LASTEXITCODE -ne 0) { Write-Host 'The Python environment could not be created.'; exit 1 }
        $venvPython = Get-VenvPython
    }

    Write-Stage 'Installing the desktop app (about 200 MB from pypi.org)'
    & $venvPython '-m' 'pip' 'install' '--disable-pip-version-check' '--upgrade' 'pip'
    if ($LASTEXITCODE -ne 0) { Write-Host 'pip could not be updated. Check your internet connection.'; exit 1 }
    # Every package is pinned and checked against a known hash.
    & $venvPython '-m' 'pip' 'install' '--disable-pip-version-check' '--require-hashes' '--only-binary' ':all:' '-r' (Join-Path $RepoRoot 'requirements-lock.txt')
    if ($LASTEXITCODE -ne 0) { Write-Host 'Installing the packages failed. The message above says why.'; exit 1 }
    $others = & $venvPython '-m' 'pip' 'list' '--disable-pip-version-check' '--format=freeze' |
        Where-Object { $_ -match '^opencv' -and $_ -notmatch '^opencv-contrib-python==' }
    if ($others) {
        Write-Host "Another OpenCV package conflicts with this app: $others. Delete the .venv folder, then run setup again."; exit 1
    }

    Write-Stage 'Projects folder'
    if (-not $ProjectsRoot) {
        $current = & $venvPython '-m' 'app.setup_tool' '--print' 'projects-root'
        Write-Host "Projects are saved in: $current"
        Write-Host 'You can change this in the app under Settings.'
    }
    else {
        & $venvPython '-m' 'app.setup_tool' '--projects-root' $ProjectsRoot
    }
    if ($LASTEXITCODE -ne 0) { exit 1 }

    $script:AIReadyToTest = $false
    if (-not $SkipAI) {
        Write-Stage 'Optional: AI styles'
        Write-Host 'The AI styles run entirely on this computer. They need an NVIDIA card and about 9 GB of downloads.'
        Write-Host 'Your photos are never sent anywhere. Everything else works without this.'
        if ($ComfyDir -or (Confirm-Choice 'Install local AI engine?')) {
            try { Install-AI $venvPython }
            catch { Write-Host "AI setup stopped: $($_.Exception.Message)" -ForegroundColor Yellow }
        }
    }

    Write-Stage 'Testing the installation'
    $arguments = @('-m', 'app.validate', '--json', (Join-Path $RuntimeDir 'health.json'))
    if ($script:AIReadyToTest) { $arguments += '--ai' }
    & $venvPython @arguments
    $result = $LASTEXITCODE
    if ($result -eq 1) { exit 1 }
    Write-Host ''
    Write-Host 'Setup is finished. Start the app by double-clicking scripts\Start_Art_Lab.bat' -ForegroundColor Green
    exit 0
}
catch {
    Write-Host "Setup stopped: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
