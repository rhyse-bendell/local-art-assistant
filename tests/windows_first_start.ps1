<#
  Starts a fresh copy with Start_Art_Lab.bat and answers Y exactly once. For a clean test machine only.
  Real: the launcher, setup, ComfyUI, the unpacker, PyTorch and the trainer, all downloaded.
  Pretend: the graphics card (nvidia-smi is replaced) and the SDXL, Qwen3-VL, SAM and FLUX.2 models (a small file takes their place).
  So the AI test must fail here, and setup has to say so, finish the rest and still open the app.
#>
param([string]$Folder = 'C:\FaerieFirstStart')
$ErrorActionPreference = 'Stop'
$source = Split-Path -Parent $PSScriptRoot
function Assert($Condition, [string]$Text) { if (-not $Condition) { throw "FAILED: $Text" }; Write-Host "OK: $Text" }

New-Item -ItemType Directory -Force $Folder, "$Folder\runtime", "$Folder-tools" | Out-Null
foreach ($item in (& git -C $source ls-files | ForEach-Object { $_.Split('/')[0] } | Sort-Object -Unique)) {
    Copy-Item -LiteralPath (Join-Path $source $item) -Destination $Folder -Recurse
}
Set-Content -Path "$Folder-tools\nvidia-smi.bat" -Encoding ASCII -Value '@echo Pretend Test Card, 12288, 600.10, 8.9'
$env:PATH = "$Folder-tools;$env:PATH"
$small = "$Folder-tools\small.txt"
$address = 'https://raw.githubusercontent.com/Comfy-Org/ComfyUI/v0.49.0/LICENSE'
& curl.exe --fail --silent --show-error --location -o $small $address
$file = "$Folder\config\model_manifest.json"
$manifest = Get-Content -Raw $file | ConvertFrom-Json
$manifest.checkpoints[0].url = $address
$manifest.checkpoints[0].sha256 = (Get-FileHash $small -Algorithm SHA256).Hash.ToLower()
foreach ($model in @($manifest.vision_models.look) + $manifest.vision_models.cut + $manifest.synthetic_face_models.PSObject.Properties.Value) {
    $model.url = $address
    $model.sha256 = $manifest.checkpoints[0].sha256
    $model.approx_gb = 0.1
}
# The small model needs no space, and the test machine has about 25 GB free. Setup normally asks for 34.
$setup = "$Folder\scripts\Setup_Art_Lab.ps1"
$original = [IO.File]::ReadAllText($setup)
$changed = $original.Replace('$need += 8 }', '$need += 0 }').Replace('($need + 14)', '($need + 9)')
Assert ($changed -ne $original) 'the space check was adapted to this machine'
[IO.File]::WriteAllText($setup, $changed)
$manifest.trainer.pytorch.installed_gb = 1
[IO.File]::WriteAllText($file, ($manifest | ConvertTo-Json -Depth 20))
[IO.File]::WriteAllText("$Folder\runtime\settings.json", '{"comfy_cpu": true}')

$log = "$Folder-tools\first_start.txt"
Set-Content -Path "$Folder-tools\answers.txt" -Encoding ASCII -Value 'Y'
& cmd /c "`"$Folder\scripts\Start_Art_Lab.bat`" < `"$Folder-tools\answers.txt`" > `"$log`" 2>&1"
$code = $LASTEXITCODE
Get-Content $log
Assert ($code -eq 0) 'the launcher finished'
$text = Get-Content -Raw $log
# Windows doesn't write the question itself into the log. The answers file holds one Y, so a second question would get
# no answer, and the parts checked below would be missing.
Assert ($text -match 'Y = install everything above') 'the question was shown'
Assert ($text -match '7-Zip''s unpacker' -and $text -match 'trains LoRAs' -and $text -match 'Stable Diffusion XL') 'every part was listed'
Assert (Test-Path "$Folder\runtime\comfyui\ComfyUI_windows_portable\python_embeded\python.exe") 'ComfyUI was unpacked'
$models = "$Folder\runtime\comfyui\ComfyUI_windows_portable\ComfyUI\models"
Assert ($text -match 'SAM License' -and (Test-Path "$models\checkpoints\sam3.1_multiplex_fp16.safetensors")) 'the model that cuts things out was listed and installed'
Assert ((Test-Path "$models\text_encoders\qwen3vl_8b_fp8_scaled.safetensors") -and -not (Test-Path "$models\text_encoders\qwen3vl_4b_fp8_scaled.safetensors")) 'the model that fits a 12 GB card was installed'
Assert ($text -match 'FLUX.2' -and (Test-Path "$models\diffusion_models\$($manifest.synthetic_face_models.picture.filename)")) 'the models for made-up faces were listed and installed'
Assert (Test-Path "$Folder\runtime\models\installed_model.json") 'the model was recorded'
Assert (Test-Path "$Folder\runtime\trainer\installed.json") 'the trainer was installed'
Assert ((Get-ChildItem "$Folder\runtime\models\subject\*.onnx").Count -eq 2 -and $text -match 'IS-Net') 'the subject finder was listed and installed'
Assert ($text -match 'an optional part is not') 'the failed AI test was reported'

$app = $null
foreach ($try in 1..30) {
    $app = Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowTitle -like 'Faerie Art Lab*' } | Select-Object -First 1
    if ($app) { break }
    Start-Sleep -Seconds 1
}
Assert $app 'the app opened by itself'
$app.CloseMainWindow() | Out-Null
Assert ($app.WaitForExit(20000)) 'the app closed'

$again = '' | & powershell -NoProfile -ExecutionPolicy Bypass -File "$Folder\scripts\Setup_Art_Lab.ps1"
Assert ($LASTEXITCODE -eq 2 -and ($again -join "`n") -match 'Everything is already installed') 'a second setup asks nothing'
Push-Location $Folder
& '.venv\Scripts\python.exe' 'tests\check_trainer_options.py'
$code = $LASTEXITCODE
Pop-Location
Assert ($code -eq 0) 'the trainer starts and knows every option the app uses'
exit 0
