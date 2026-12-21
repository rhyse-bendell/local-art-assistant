<#
.SYNOPSIS
  Checks the installation and saves runtime\health.json.
  Exit codes: 0 all good, 1 a required part failed, 2 only the AI part failed.
.PARAMETER AI
  Also start the AI engine and make two real test pictures.
#>
param([switch]$AI)
. (Join-Path $PSScriptRoot 'Common.ps1')
Set-Location -LiteralPath $RepoRoot
$python = Get-VenvPython
if (-not $python) { Write-Host 'Faerie Art Lab is not set up yet. Double-click scripts\Setup_Art_Lab.bat first.'; exit 1 }
$report = Join-Path $RuntimeDir 'health.json'
$arguments = @('-m', 'app.validate', '--json', $report)
if ($AI) { $arguments += '--ai' }
& $python @arguments
$code = $LASTEXITCODE
Write-Host "Full report: $report"
exit $code
