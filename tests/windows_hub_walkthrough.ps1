# Uses the installed app the way a person does, through Windows' accessibility interface:
# launcher -> Hub -> Faerie in Art Studio -> make a stencil -> Hub -> Ironwood in Art Studio -> Hub -> close
# -> start again -> Ironwood is still selected -> force Art Studio to stop -> the Hub recovers.
# Uses its own runtime and projects folders, so your projects aren't touched.
param([string]$Screenshots = '')

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, System.Windows.Forms, System.Drawing
$Repo = Split-Path -Parent $PSScriptRoot
$Work = Join-Path ([IO.Path]::GetTempPath()) ("Hub walk-through " + [guid]::NewGuid().ToString('N').Substring(0, 6))
$env:FAERIE_ART_LAB_RUNTIME = Join-Path $Work 'runtime'
$Projects = Join-Path $Work 'My projects'
$A = [System.Windows.Automation.AutomationElement]
$Shot = 0

function Step([string]$Text) { Write-Host ("{0:HH:mm:ss}  {1}" -f (Get-Date), $Text) }

function Save-Screen([string]$Name) {
    if (-not $Screenshots) { return }
    New-Item -ItemType Directory -Force -Path $Screenshots | Out-Null
    $script:Shot++
    $area = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
    $bitmap = New-Object System.Drawing.Bitmap $area.Width, $area.Height
    [System.Drawing.Graphics]::FromImage($bitmap).CopyFromScreen(0, 0, 0, 0, $bitmap.Size)
    $bitmap.Save((Join-Path (Resolve-Path $Screenshots) ("{0:00}_{1}.png" -f $script:Shot, $Name)))
}

function Wait-For([string]$What, [scriptblock]$Test, [int]$Seconds = 60) {
    $end = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $end) {
        try { $found = & $Test } catch { $found = $null }
        if ($found) { return $found }
        Start-Sleep -Milliseconds 250
    }
    Save-Screen 'failed'
    throw "Timed out waiting for: $What"
}

function Get-Window([string]$Title) {
    $all = $A::RootElement.FindAll('Children', [System.Windows.Automation.Condition]::TrueCondition)
    foreach ($window in $all) { if ($window.Current.Name -like $Title) { return $window } }
}

function Get-Control($Window, [string]$Name) {
    $condition = New-Object System.Windows.Automation.PropertyCondition($A::NameProperty, $Name)
    foreach ($item in $Window.FindAll('Descendants', $condition)) { if ($item.Current.IsEnabled) { return $item } }
}

function Press([string]$Title, [string]$Name) {
    Step "Press '$Name'"
    $button = Wait-For "button '$Name' in '$Title'" { Get-Control (Get-Window $Title) $Name }
    $button.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
}

function Assert([bool]$Condition, [string]$Text) {
    if (-not $Condition) { Save-Screen 'failed'; throw "Not true: $Text" }
    Step "OK: $Text"
}

function Get-Active { 
    $list = Get-Content -Raw -Encoding UTF8 (Join-Path $env:FAERIE_ART_LAB_RUNTIME 'hub\projects.json') | ConvertFrom-Json
    return ($list.projects | Where-Object { $_.hub_project_id -eq $list.active }).name
}

function Get-Runs([string]$Folder) { @(Get-ChildItem (Join-Path $Projects "$Folder\runs") -Directory).Count }

try {
    New-Item -ItemType Directory -Force -Path $Projects, $env:FAERIE_ART_LAB_RUNTIME | Out-Null
    $utf8 = New-Object System.Text.UTF8Encoding $false
    foreach ($name in 'Faerie', 'Ironwood') {
        $folder = Join-Path $Projects $name
        Copy-Item -Recurse (Join-Path $Repo 'tests\fixtures\legacy_project') $folder
        New-Item -ItemType Directory -Force -Path "$folder\logs", "$folder\exports" | Out-Null
        $file = "$folder\project.json"
        $text = [IO.File]::ReadAllText($file) -replace '"display_name": "[^"]*"', "`"display_name`": `"$name`""
        [IO.File]::WriteAllText($file, ($text -replace '"project_id": "[^"]*"', "`"project_id`": `"$name`""), $utf8)
    }
    $settings = @{ projects_root = $Projects; comfy_port = 1025; comfy_autostart = $false } | ConvertTo-Json
    [IO.File]::WriteAllText((Join-Path $env:FAERIE_ART_LAB_RUNTIME 'settings.json'), $settings, $utf8)
    $Hub = 'Faerie Art Lab'

    Step 'Start with scripts\Start_Art_Lab.bat'
    cmd /c "`"$Repo\scripts\Start_Art_Lab.bat`""
    Wait-For 'the Hub window' { Get-Window $Hub } | Out-Null
    Assert (-not (Get-Window '*Art Studio*')) 'the Hub opens, not Art Studio'
    Press $Hub 'Add the 2 Projects Found'
    Wait-For 'both projects listed' { Get-Control (Get-Window $Hub) 'Open Art Studio' } | Out-Null
    if ((Get-Active) -ne 'Faerie') { Press $Hub 'Faerie' }
    Wait-For 'Faerie to be current' { (Get-Active) -eq 'Faerie' } | Out-Null
    Save-Screen 'hub'

    Press $Hub 'Open Art Studio'
    Wait-For 'Faerie in Art Studio' { Get-Window 'Faerie - Art Studio*' } | Out-Null
    Wait-For 'the Hub to step aside' { -not (Get-Window $Hub) } | Out-Null
    Assert (Test-Path "$Projects\Faerie\.in_use.lock") 'Art Studio holds the project'
    Press 'Faerie - Art Studio*' 'Process This Photo'
    Wait-For 'a new finished stencil' {
        (Get-Runs 'Faerie') -eq 3 -and @(Select-String -Path "$Projects\Faerie\runs\*\run.json" -Pattern '"status": "completed"').Count -eq 3
    } | Out-Null
    Start-Sleep -Seconds 1
    Save-Screen 'art_studio_faerie'
    Press 'Faerie - Art Studio*' ([string][char]0x2190 + ' Return to Hub')
    Wait-For 'the Hub to come back' { (Get-Window $Hub) -and -not (Get-Window '*Art Studio*') } | Out-Null
    Assert (-not (Test-Path "$Projects\Faerie\.in_use.lock")) 'the project was released'
    Assert ((Get-Active) -eq 'Faerie') 'Faerie is still current'
    Start-Sleep -Seconds 1
    Save-Screen 'back_at_hub'

    foreach ($place in 'Project Library', 'Training Studio') {
        Press $Hub "Open $place"
        Wait-For "Faerie in $place" { Get-Window "Faerie - $place*" } | Out-Null
        Wait-For 'the Hub to step aside' { -not (Get-Window $Hub) } | Out-Null
        if ($place -eq 'Training Studio') {
            foreach ($tab in 'Dataset', 'Train', 'Model Library') {
                Step "Choose '$tab'"
                $item = Wait-For "tab '$tab'" {
                    $kind = New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, [System.Windows.Automation.ControlType]::TabItem)
                    (Get-Window "Faerie - $place*").FindAll('Descendants', $kind) | Where-Object { $_.Current.Name -eq $tab } | Select-Object -First 1
                }
                $item.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select()
                Start-Sleep -Milliseconds 700
                Save-Screen ("training_" + $tab.Replace(' ', '_').ToLower())
            }
        }
        else { Start-Sleep -Seconds 2; Save-Screen 'library' }
        Press "Faerie - $place*" ([string][char]0x2190 + ' Return to Hub')
        Wait-For 'the Hub to come back' { (Get-Window $Hub) -and -not (Get-Window "*$place*") } | Out-Null
    }
    Assert (Test-Path "$Projects\Faerie\library\assets.sqlite") 'the project has its library'

    Press $Hub 'Ironwood'
    Wait-For 'Ironwood to be current' { (Get-Active) -eq 'Ironwood' } | Out-Null
    Press $Hub 'Open Art Studio'
    Wait-For 'Ironwood in Art Studio' { Get-Window 'Ironwood - Art Studio*' } | Out-Null
    Save-Screen 'art_studio_ironwood'
    Press 'Ironwood - Art Studio*' ([string][char]0x2190 + ' Return to Hub')
    Wait-For 'the Hub to come back' { (Get-Window $Hub) -and -not (Get-Window '*Art Studio*') } | Out-Null
    Assert ((Get-Runs 'Ironwood') -eq 2 -and (Get-Runs 'Faerie') -eq 3) 'each project kept its own results'

    Step 'Close the Hub and start again'
    (Get-Window $Hub).GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern).Close()
    Wait-For 'the app to end' { -not (Get-Process pythonw -ErrorAction SilentlyContinue) } | Out-Null
    cmd /c "`"$Repo\scripts\Start_Art_Lab.bat`""
    Wait-For 'the Hub window' { Get-Window $Hub } | Out-Null
    Assert ((Get-Active) -eq 'Ironwood') 'Ironwood is remembered'

    Press $Hub 'Open Art Studio'
    $studio = Wait-For 'Ironwood in Art Studio' { Get-Window 'Ironwood - Art Studio*' }
    Wait-For 'the Hub to step aside' { -not (Get-Window $Hub) } | Out-Null
    Step 'Force Art Studio to stop'
    Stop-Process -Id $studio.Current.ProcessId -Force
    Wait-For 'the Hub to report it' { Get-Control (Get-Window $Hub) 'Show Log' } | Out-Null
    Save-Screen 'after_forced_stop'
    Press $Hub 'Open Art Studio'
    Wait-For 'Ironwood to open again' { Get-Window 'Ironwood - Art Studio*' } | Out-Null
    Press 'Ironwood - Art Studio*' ([string][char]0x2190 + ' Return to Hub')
    Wait-For 'the Hub to come back' { (Get-Window $Hub) -and -not (Get-Window '*Art Studio*') } | Out-Null
    (Get-Window $Hub).GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern).Close()
    Wait-For 'the app to end' { -not (Get-Process pythonw -ErrorAction SilentlyContinue) } | Out-Null
    Step 'Everything worked.'
    exit 0
} catch {
    Write-Host "FAILED: $_" -ForegroundColor Red
    Get-Content "$env:FAERIE_ART_LAB_RUNTIME\logs\*.log" -ErrorAction SilentlyContinue
    exit 1
}
