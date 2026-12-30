# FOR TESTING ONLY. This does not leave yt2md on the computer: it removes an earlier one, and at the end the new one, too.
# To install yt2md for use, take the line from the README instead.
#
# The complete test of yt2md on your own Windows computer, with the real YouTube and the real SurfSense.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File full.ps1 prepare     5 minutes
#   ...                                                          test       10 to 25 minutes, SurfSense open
#   ...                                                          closed     asks you to close SurfSense
#   ...                                                          finish     removes everything, writes the report
#
# prepare looks for an earlier yt2md, copies its saved progress to a safe place, removes it and installs the new one.
# finish removes the new one, too. What stays is the report, %USERPROFILE%\yt2md-test-report.md, and the copy, if one was made.
# Everything the test itself needs is in one folder, %USERPROFILE%\yt2md-test. No administrator rights.
# In SurfSense it uses a workspace of its own, which it deletes again. It opens no personal files, takes no pictures, and
# masks the names of user and computer. If something breaks off in the middle, finish can always be run.
param([Parameter(Mandatory)][ValidateSet('prepare', 'test', 'closed', 'finish')][string]$Part, [string]$Version = 'local-extraction')

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$folder = Join-Path $env:USERPROFILE 'yt2md-test'
$mark = Join-Path $folder 'this folder belongs to the test of yt2md'
$report = Join-Path $env:USERPROFILE 'yt2md-test-report.md'
$repository = 'vigneshbytes/youtubePlaylistExtractor'
$python = 'cpython-3.13-windows-x86_64-none'

function Stop-Here($why) { Write-Host "`nSTOPPED: $why"; exit 1 }

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if ($admin -and -not $env:CI) { Stop-Here 'Use a normal window, not one opened as administrator.' }

# Some apps from the Microsoft Store give their programs a private copy of AppData. An installation in there would not be real.
$probe = "yt2md-probe-$PID"
New-Item -ItemType Directory (Join-Path $env:LOCALAPPDATA $probe) | Out-Null
$private = @(Get-ChildItem (Join-Path $env:LOCALAPPDATA 'Packages') -Directory -ErrorAction SilentlyContinue | Where-Object { Test-Path (Join-Path $_.FullName "LocalCache\Local\$probe") })
Remove-Item (Join-Path $env:LOCALAPPDATA $probe) -Force -ErrorAction SilentlyContinue
if ($private) {
  Stop-Here "This window belongs to $($private[0].Name), which keeps a private copy of AppData, so nothing installed from here would be real. Run the same line in a normal PowerShell window: press the Windows key, type powershell, press Enter."
}

$settings = @{
  TEMP = "$folder\temp"; TMP = "$folder\temp"; UV_CACHE_DIR = "$folder\uv-cache"; UV_PYTHON_INSTALL_DIR = "$folder\python"; UV_TOOL_DIR = "$folder\uv-tools"; UV_PYTHON_BIN_DIR = "$folder\uv-bin"
  UV_PROJECT_ENVIRONMENT = "$folder\environment"; UV_NO_CONFIG = '1'; UV_PYTHON_INSTALL_REGISTRY = '0'; UV_NO_PROGRESS = '1'; PYTHONUTF8 = '1'; PYTHONDONTWRITEBYTECODE = '1'
  YT2MD_TEST_FOLDER = $folder
}

if ($Part -eq 'prepare') {
  if (Test-Path $folder) {
    if (-not (Test-Path $mark)) { Stop-Here "$folder exists, and this test did not make it. Look at what it is. Nothing was changed." }
    Stop-Here 'An earlier test was not finished. Run this script with finish first, then prepare again.'
  }
  if ((Get-PSDrive -Name $env:SystemDrive.TrimEnd(':')).Free -lt 3GB) { Stop-Here 'At least 3 GB of free disk space is needed. Nothing was changed.' }
  New-Item -ItemType Directory "$folder\temp" | Out-Null
  Set-Content $mark $Version
}
elseif (-not (Test-Path $mark)) { Stop-Here 'Run prepare first.' }
else { $Version = (Get-Content $mark -TotalCount 1).Trim() }

$before = @{}
foreach ($name in $settings.Keys) { $before[$name] = [Environment]::GetEnvironmentVariable($name); Set-Item "env:$name" $settings[$name] }
$here = Get-Location
$code = 1
try {
  if ($Part -eq 'prepare') {
    Write-Host 'FOR TESTING ONLY: yt2md is installed for this test, and removed again by finish.'
    Write-Host 'Getting the code and what the test needs'
    Invoke-WebRequest -UseBasicParsing "https://github.com/$repository/archive/$Version.zip" -OutFile "$folder\code.zip"
    Expand-Archive "$folder\code.zip" "$folder\code"
    Invoke-WebRequest -UseBasicParsing 'https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-pc-windows-msvc.zip' -OutFile "$folder\uv.zip"
    Expand-Archive "$folder\uv.zip" "$folder\uv"
  }
  $uv = (Get-ChildItem "$folder\uv" -Recurse -Filter uv.exe)[0].FullName
  $scripts = (Get-ChildItem "$folder\code" -Directory)[0].FullName + '\cli\tests\windows'
  Set-Location $folder
  # uv writes its progress to the error stream, which the old PowerShell would take for a failure.
  $ErrorActionPreference = 'Continue'
  $more = if ($Part -eq 'prepare') { "https://raw.githubusercontent.com/$repository/$Version", "https://github.com/$repository/archive/$Version.zip#subdirectory=cli" } else { @() }
  & $uv run --quiet --no-project --managed-python --python $python --with pywinpty python "$scripts\full.py" $Part $more
  $code = $LASTEXITCODE
}
catch { Write-Host "`nThe test itself failed: $($_.Exception.Message)" }
finally {
  $ErrorActionPreference = 'Continue'
  Set-Location $here
  foreach ($name in $before.Keys) { [Environment]::SetEnvironmentVariable($name, $before[$name]) }
}

if ($Part -eq 'finish') {
  $workspace = $null
  if (Test-Path "$folder\state.json") { $workspace = (Get-Content "$folder\state.json" -Raw -Encoding UTF8 | ConvertFrom-Json).workspace }
  if (Test-Path "$folder\report.md") { Copy-Item "$folder\report.md" $report -Force }
  if ($workspace) {
    Write-Host "`nNOT FINISHED: the test workspace `"$($workspace.name)`" is still in SurfSense. Open SurfSense, then run finish again."
    exit 1
  }
  if (-not (Test-Path $report)) { Write-Host "`nNOT FINISHED: there is no report. The folder $folder was kept, so the reason can be found."; exit 1 }
  Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -like "$folder\*" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
  for ($i = 0; $i -lt 20 -and (Test-Path $folder); $i++) { Remove-Item -LiteralPath $folder -Recurse -Force -ErrorAction SilentlyContinue; Start-Sleep 1 }
  $gone = -not (Test-Path $folder)
  Add-Content $report "`n---`nThe test's own folder is gone: $gone. Free space now: $([math]::Round((Get-PSDrive -Name $env:SystemDrive.TrimEnd(':')).Free / 1e9, 2)) GB." -Encoding UTF8
  Write-Host "`nThe report is $report"
  Write-Host "The test's own folder is gone: $gone"
}
exit $code
