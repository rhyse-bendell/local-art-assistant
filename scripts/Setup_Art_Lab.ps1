<#
.SYNOPSIS
  Sets up Faerie Art Lab. Safe to run again at any time.
.DESCRIPTION
  Installs the desktop app and the classical (no AI) styles into .venv inside this folder, and the subject finder.
  With a suitable NVIDIA card it also offers the AI engine, the AI model and the LoRA trainer.
  Everything is listed on one screen with sizes and licenses, and there is one question. Nothing is downloaded before it.
.PARAMETER ProjectsRoot
  Where projects are saved. Default: %USERPROFILE%\Documents\FaerieArtLab\Projects
.PARAMETER SkipAI
  Leave out the AI engine, the AI model and the trainer.
.PARAMETER ComfyDir
  Use a ComfyUI portable folder you already have.
.PARAMETER LowMemory
  Include the AI styles on a card with less than 8 GB of memory. They may be very slow or fail.
.PARAMETER Approved
  Install everything listed without asking. This accepts the licenses shown.
.PARAMETER SkipTrainingTest
  Leave out the short real training at the end.
.PARAMETER AllowOtherSystem
  For development only: continue on something other than 64-bit Windows 11.
#>
param(
    [string]$ProjectsRoot = '',
    [switch]$SkipAI,
    [string]$ComfyDir = '',
    [switch]$LowMemory,
    [switch]$Approved,
    [switch]$SkipTrainingTest,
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
    # Installs for this user only, so Windows doesn't ask for an administrator.
    & winget install --id Python.Python.3.12 --exact --scope user --source winget --silent --accept-package-agreements --accept-source-agreements | Out-Host
    $python = Find-Python312
    if (-not $python) { throw 'Python was installed but is not visible yet. Close this window and run setup again.' }
    return $python
}

function Get-ConfiguredComfy {
    # The ComfyUI folder chosen in Settings, if it still looks complete.
    $file = Join-Path $RuntimeDir 'settings.json'
    if (-not (Test-Path -LiteralPath $file)) { return '' }
    try { $folder = (Get-Content -Raw -LiteralPath $file | ConvertFrom-Json).comfy_dir } catch { return '' }
    if ($folder -and (Get-ModelFolder $folder)) { return $folder }
    return ''
}

function Get-ModelFolder([string]$Comfy) {
    foreach ($base in (Join-Path $Comfy 'ComfyUI'), $Comfy) {
        if (Test-Path -LiteralPath (Join-Path $base 'main.py')) { return (Join-Path $base 'models/checkpoints') }
    }
    return ''
}

function Get-ModelFolderPath([string]$Comfy) {
    # The same, also for a portable ComfyUI that isn't unpacked yet.
    $folder = Get-ModelFolder $Comfy
    if ($folder) { return $folder }
    return (Join-Path $Comfy 'ComfyUI/models/checkpoints')
}

function Get-MissingFinder {
    # The two models that find the subject of a photo. They run on any computer.
    $missing = @()
    foreach ($name in 'auto', 'person') {
        $model = $Manifest.subject_models.$name
        if (-not (Test-Hash (Join-Path $RuntimeDir "models/subject/$($model.filename)") $model.sha256)) { $missing += $model }
    }
    return , $missing
}

function Get-VisionFile([string]$Comfy, $Model) {
    # Where a model that looks at photos or cuts things out belongs: next to the painting model's folder.
    return (Join-Path (Split-Path -Parent (Get-ModelFolderPath $Comfy)) "$($Model.folder)/$($Model.filename)")
}

function Get-MissingVision([string]$Comfy, $Gpu) {
    # The best model that fits the card and looks at photos, and the one that cuts things out. A file only gets its
    # final name after its checksum was right, so a file that is there is complete.
    $memory = 0
    if ($Gpu) { $memory = $Gpu.VramGB }
    $look = @($Manifest.vision_models.look | Where-Object { $memory -ge $_.min_vram_gb })[0]
    $missing = @()
    foreach ($model in $look, $Manifest.vision_models.cut) {
        if (-not (Test-Path -LiteralPath (Get-VisionFile $Comfy $model))) { $missing += $model }
    }
    return , $missing
}

function Get-MissingFaces([string]$Comfy) {
    # The three files that make up a new face for a photo.
    $missing = @()
    foreach ($name in 'picture', 'text', 'coder') {
        $model = $Manifest.synthetic_face_models.$name
        if (-not (Test-Path -LiteralPath (Get-VisionFile $Comfy $model))) { $missing += $model }
    }
    return , $missing
}

function Get-Plan($Gpu) {
    # Finds out what is missing and what this computer can use. Changes nothing.
    $plan = @{ Python = $false; App = $false; Finder = (Get-MissingFinder); Comfy = $ComfyDir; Keep = $false; Engine = $false; Model = $false; Vision = @(); Faces = @(); AI = $false; Trainer = $false; Notes = @() }
    $plan.App = -not (Get-VenvPython)
    $plan.Python = $plan.App -and -not (Find-Python312)
    if ($SkipAI) { return $plan }
    if (-not $ComfyDir) {
        if (-not $Gpu) {
            $plan.Notes += 'The AI styles are left out: no NVIDIA card (or driver) was found. If you have one, install its driver from https://www.nvidia.com/Download/index.aspx and run setup again.'
            return $plan
        }
        if ($Gpu.VramGB -lt 7.5 -and -not $LowMemory) {
            $plan.Notes += "The AI styles are left out: they need a card with at least 8 GB of memory, and this one has $($Gpu.VramGB) GB. To try anyway, run setup with -LowMemory."
            return $plan
        }
        $portable = Join-Path $RuntimeDir 'comfyui/ComfyUI_windows_portable'
        $stamp = Join-Path $RuntimeDir 'comfyui/installed_version.txt'
        $current = (Test-Path -LiteralPath $stamp) -and (Get-Content -LiteralPath $stamp) -eq $Manifest.comfyui.version
        $chosen = Get-ConfiguredComfy
        # A ComfyUI that the user chose in Settings is used as it is.
        if ($chosen -and -not $chosen.StartsWith($RuntimeDir, [StringComparison]::OrdinalIgnoreCase)) { $plan.Comfy = $chosen; $plan.Keep = $true }
        else { $plan.Comfy = $portable; $plan.Engine = -not $current }
    }
    $plan.AI = $true
    $models = Get-ModelFolder $plan.Comfy
    $plan.Model = -not ($models -and (Test-Path -LiteralPath (Join-Path $models $Manifest.checkpoints[0].filename)) -and
        (Test-Path -LiteralPath (Join-Path $RuntimeDir 'models/installed_model.json')))
    $plan.Vision = Get-MissingVision $plan.Comfy $Gpu
    $plan.Faces = Get-MissingFaces $plan.Comfy
    if ($Gpu -and $Gpu.Capability -ge 7.5 -and $Gpu.VramGB -ge 7.5) {
        $record = Join-Path $RuntimeDir 'trainer/installed.json'
        $plan.Trainer = -not ((Test-Path -LiteralPath $record) -and
            (Get-Content -Raw -LiteralPath $record | ConvertFrom-Json).version -eq $Manifest.trainer.version)
    }
    else { $plan.Notes += 'The trainer is left out: it needs a GTX 16 or RTX 20 series card or newer, with at least 8 GB of memory. The AI styles work without it.' }

    # Unpacking needs room for the download and the result at the same time.
    $free = Get-FreeGB $RepoRoot
    $need = 2
    if ($plan.Engine) { $need += 10 }
    if ($plan.Model) { $need += 8 }
    if (($plan.Engine -or $plan.Model) -and $free -lt $need) {
        $plan.Notes = @("The AI styles are left out: they need $need GB of free space, and there is $free GB. Free some, then run setup again.")
        $plan.AI = $false; $plan.Engine = $false; $plan.Model = $false; $plan.Vision = @(); $plan.Faces = @(); $plan.Trainer = $false
    }
    $look = 0
    foreach ($model in $plan.Vision) { $look += $model.approx_gb }
    if ($look -and $free -lt ($need + $look)) {
        $plan.Notes += "Picking things in a photo with AI is left out: together with the rest it needs $([math]::Ceiling($need + $look)) GB of free space, and there is $free GB."
        $plan.Vision = @()
    }
    else { $need += [math]::Ceiling($look) }
    $look = 0
    foreach ($model in $plan.Faces) { $look += $model.approx_gb }
    if ($look -and $free -lt ($need + $look)) {
        $plan.Notes += "Made-up faces are left out: together with the rest they need $([math]::Ceiling($need + $look)) GB of free space, and there is $free GB."
        $plan.Faces = @()
    }
    else { $need += [math]::Ceiling($look) }
    if ($plan.Trainer -and $free -lt ($need + 14)) {
        $plan.Notes += "The trainer is left out: together with the rest it needs $($need + 14) GB of free space, and there is $free GB."
        $plan.Trainer = $false
    }
    return $plan
}

function Get-EngineBuild($Gpu) {
    # CUDA 13 builds of PyTorch need compute capability 7.5 (GTX 16 / RTX 20 series) or newer.
    if ($Gpu.Capability -lt 7.5) { return $Manifest.comfyui.builds.nvidia_legacy }
    return $Manifest.comfyui.builds.nvidia
}

function Confirm-Plan($Plan, $Gpu) {
    # The only question of the whole setup. Returns all, basic or none.
    $optional = $Plan.Engine -or $Plan.Model -or $Plan.Vision.Count -or $Plan.Faces.Count -or $Plan.Trainer
    foreach ($note in $Plan.Notes) { Write-Host $note -ForegroundColor Yellow }
    if (-not ($Plan.Python -or $Plan.App -or $Plan.Finder.Count -or $optional)) {
        Write-Host 'Everything is already installed. Checking and repairing it.'
        return 'all'
    }
    Write-Stage 'What will be installed'
    if ($Plan.Python) { Write-Part 'Python 3.12, for your user account' 0.03 'https://www.python.org, through winget' 'PSF-2.0' 'https://docs.python.org/3/license.html' }
    if ($Plan.App) { Write-Part 'Faerie Art Lab: stencils and paintings, no AI' 0.2 'https://pypi.org' 'Open source' 'packages are listed in requirements-lock.txt' }
    foreach ($model in $Plan.Finder) { Write-Part "$($model.title), for stencils" ($model.bytes / 1e9) $model.url $model.license $model.license_url }
    if ($optional) {
        Write-Host ''
        Write-Host '  Optional, for your NVIDIA card:'
        if ($Plan.Engine) {
            $comfy = $Manifest.comfyui
            $build = Get-EngineBuild $Gpu
            Write-Part "ComfyUI $($comfy.version), runs the AI" ($build.bytes / 1e9) $build.url $comfy.license $comfy.license_url
            Write-Part "7-Zip's unpacker, for ComfyUI" ($comfy.unpacker.bytes / 1e9) $comfy.unpacker.url $comfy.unpacker.license $comfy.unpacker.license_url
        }
        if ($Plan.Model) {
            $model = $Manifest.checkpoints[0]
            Write-Part "$($model.title), the AI model" $model.approx_gb $model.url $model.license $model.license_url
            Write-Host '               It allows personal and commercial use but forbids certain uses. Please read it.'
        }
        foreach ($model in $Plan.Vision) {
            Write-Part $model.title $model.approx_gb $model.url $model.license $model.license_url
            if ($model.license -eq 'SAM License') {
                Write-Host '               It allows personal and commercial use, but no military, weapons, nuclear or espionage use,'
                Write-Host '               no use against trade controls, and no reverse engineering. Please read it.'
            }
        }
        foreach ($model in $Plan.Faces) { Write-Part $model.title $model.approx_gb $model.url $model.license $model.license_url }
        if ($Plan.Trainer) { Write-TrainerParts }
    }
    Write-Host ''
    Write-Host "Into:       $RepoRoot"
    Write-Host "Free space: $(Get-FreeGB $RepoRoot) GB"
    Write-Host 'Your photos are never sent anywhere. After this question, setup runs on its own until it is done.'
    if ($optional) { Write-Host 'The AI parts are large, so this can take a long time. They end with a short test.' }
    if ($Approved) { return 'all' }
    Write-Host ''
    if (-not $optional) {
        if (Confirm-Choice 'Install this and accept the licenses above?') { return 'all' }
        return 'none'
    }
    Write-Host '  Y = install everything above and accept the licenses'
    Write-Host '  B = only the basics, without the parts for the NVIDIA card'
    Write-Host '  N = cancel'
    $answer = Read-Host 'Your choice [Y/B/N]'
    if ($answer -match '^\s*(y|yes)\s*$') { return 'all' }
    if ($answer -match '^\s*b\s*$') { return 'basic' }
    return 'none'
}

function Install-Engine($Gpu) {
    $comfy = $Manifest.comfyui
    $build = Get-EngineBuild $Gpu
    $downloads = Join-Path $RuntimeDir 'downloads'
    $target = Join-Path $RuntimeDir 'comfyui'
    $archive = Join-Path $downloads 'comfyui_portable.7z'
    $unpacker = Join-Path $downloads $comfy.unpacker.filename
    if (-not (Test-Hash $unpacker $comfy.unpacker.sha256)) { Get-VerifiedFile $comfy.unpacker.url $unpacker $comfy.unpacker.sha256 }
    if (-not (Test-Hash $archive $build.sha256)) { Get-VerifiedFile $build.url $archive $build.sha256 }
    New-Item -ItemType Directory -Force -Path $target | Out-Null
    & $unpacker 'x' $archive "-o$target" '-y' '-bso0' '-bsp1'
    if ($LASTEXITCODE -ne 0) { throw "Unpacking failed (7-Zip code $LASTEXITCODE)." }
    Set-Content -LiteralPath (Join-Path $target 'installed_version.txt') -Value $comfy.version
    Remove-Item -LiteralPath $archive, $unpacker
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
    $plan = Get-Plan $gpu
    if ($plan.Python -and -not (Get-Command 'winget' -ErrorAction SilentlyContinue)) {
        Write-Host 'Python 3.12 (64-bit) is needed and was not found. Install it from https://www.python.org/downloads/windows/'
        Write-Host '(the latest 3.12, "Windows installer (64-bit)"), then run setup again.'
        exit 1
    }
    $choice = Confirm-Plan $plan $gpu
    if ($choice -eq 'none') { Write-Host 'Nothing was installed.'; exit 3 }
    if ($choice -eq 'basic') { $plan.AI = $false; $plan.Trainer = $false }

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

    $problems = @()
    if ($plan.Finder.Count) {
        Write-Stage 'Subject finder for stencils'
        try {
            foreach ($model in $plan.Finder) { Get-VerifiedFile $model.url (Join-Path $RuntimeDir "models/subject/$($model.filename)") $model.sha256 }
        }
        catch { $problems += "Subject finder: $($_.Exception.Message)" }
    }
    $aiReady = $false
    if ($plan.AI) {
        Write-Stage 'AI styles'
        try {
            if ($plan.Engine) { Install-Engine $gpu }
            if (-not $plan.Keep) {
                & $venvPython '-m' 'app.setup_tool' '--comfy-dir' $plan.Comfy
                if ($LASTEXITCODE -ne 0) { throw 'The AI engine looks incomplete.' }
            }
            & (Join-Path $PSScriptRoot 'Download_Model.ps1') -Approved
            if ($LASTEXITCODE -ne 0) { throw 'The AI model could not be installed.' }
            $aiReady = $true
        }
        catch { $problems += "AI styles: $($_.Exception.Message)" }
        if ($aiReady -and $plan.Vision.Count) {
            Write-Stage 'Picking things in a photo'
            try {
                foreach ($model in $plan.Vision) { Get-VerifiedFile $model.url (Get-VisionFile $plan.Comfy $model) $model.sha256 }
            }
            catch { $problems += "Picking things in a photo: $($_.Exception.Message)" }
        }
        if ($aiReady -and $plan.Faces.Count) {
            Write-Stage 'Made-up faces'
            try {
                foreach ($model in $plan.Faces) { Get-VerifiedFile $model.url (Get-VisionFile $plan.Comfy $model) $model.sha256 }
            }
            catch { $problems += "Made-up faces: $($_.Exception.Message)" }
        }
    }

    Write-Stage 'Testing the installation'
    $arguments = @('-m', 'app.validate', '--json', (Join-Path $RuntimeDir 'health.json'))
    if ($aiReady) { $arguments += '--ai' }
    & $venvPython @arguments
    $result = $LASTEXITCODE
    if ($result -eq 1) { exit 1 }
    if ($aiReady -and $result -ne 0) { $problems += 'AI styles: they are installed, but the test above failed.' }

    if ($plan.Trainer -and $aiReady) {
        # Without a working AI engine the short training can't finish, so it is left out.
        $skip = $SkipTrainingTest -or $result -ne 0
        & (Join-Path $PSScriptRoot 'Setup_Training_Studio.ps1') -Approved -SkipTest:$skip
        if ($LASTEXITCODE -ne 0) { $problems += 'Trainer: it did not finish. The message above says why.' }
    }
    if ($problems) {
        Write-Host ''
        Write-Host 'Stencils and paintings are ready, but an optional part is not:' -ForegroundColor Yellow
        foreach ($problem in $problems) { Write-Host "  $problem" -ForegroundColor Yellow }
        Write-Host 'Double-click scripts\Setup_Art_Lab.bat to try again. It continues where it stopped.'
        exit 2
    }
    Write-Host ''
    Write-Host 'Setup is finished. Start the app by double-clicking scripts\Start_Art_Lab.bat' -ForegroundColor Green
    exit 0
}
catch {
    Write-Host "Setup stopped: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
