# FOR TESTING ONLY. This does not leave yt2md on the computer: it removes an earlier one, and at the end the new one, too.
# To install yt2md for use, take the line from the README instead.
#
# The complete test of yt2md on your own Windows computer, with the real YouTube and the real SurfSense.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File full.ps1 look        shows what prepare would remove. Changes nothing
#   ...                                                          prepare     5 minutes
#   ...                                                          test       10 to 25 minutes, SurfSense open. Add -Only daily for YouTube and SurfSense as in daily use, 20 minutes. Also -Only visit (only YouTube, 12 minutes), -Only youtube, -Only surfsense
#   ...                                                          closed     asks you to close SurfSense and open it again
#   ...                                                          finish     removes everything, writes the report
#
# prepare looks for an earlier yt2md, copies its saved progress to a safe place, removes it and installs the new one.
# Removing means: %LOCALAPPDATA%\yt2md, two shortcuts named yt2md, and one entry in your PATH. In that folder is a private
# copy of Python that only yt2md uses. Your own Python and all other programs are somewhere else. They are never changed,
# and finish compares them with how they were before. If something unexpected is in the folder, nothing is removed.
# finish removes the new one, too. What stays is the report, %USERPROFILE%\yt2md-test-report.md, and the copy, if one was made.
# A report of an earlier test is not touched: then the new one gets the time in its name.
# Everything the test itself needs is in one folder, %USERPROFILE%\yt2md-test. No administrator rights.
# In SurfSense it uses a workspace of its own, which it deletes again. It opens no personal files, takes no pictures, and
# masks the names of user and computer. If something breaks off in the middle, finish can always be run.
param([Parameter(Mandatory)][ValidateSet('look', 'prepare', 'test', 'closed', 'finish')][string]$Part, [string]$Version = 'main',
  [ValidateSet('all', 'daily', 'visit', 'youtube', 'surfsense')][string]$Only = 'all')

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

if ($Part -eq 'look') {
  $tool = Join-Path $env:LOCALAPPDATA 'yt2md'
  Write-Host 'WOULD BE REMOVED by prepare, and nothing else:'
  if (Test-Path $tool) {
    Write-Host "  the folder of yt2md, $tool, with these things in it:"
    Get-ChildItem -LiteralPath $tool -Force | ForEach-Object { Write-Host "    $($_.Name)" }
    Write-Host '    (python in there is a private copy that only yt2md uses. runs, raw and memory.json are copied to a safe place first.)'
  }
  $shell = New-Object -ComObject WScript.Shell
  foreach ($place in [Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs')) {
    $link = Join-Path $place 'yt2md.lnk'
    if ((Test-Path -LiteralPath $link) -and $shell.CreateShortcut($link).TargetPath -like "$tool\*") { Write-Host "  the shortcut $link" }
  }
  if (([Environment]::GetEnvironmentVariable('Path', 'User') -split ';' | ForEach-Object { $_.TrimEnd('\') }) -contains "$tool\bin") { Write-Host "  the entry $tool\bin in your PATH. The other entries stay" }
  Write-Host '  (Nothing is listed above? Then there is no earlier yt2md.)'
  Write-Host 'STAYS AS IT IS, among all other things:'
  foreach ($name in 'python', 'py', 'pip', 'uv', 'yt-dlp', 'deno', 'node', 'git') { Get-Command $name -All -CommandType Application -ErrorAction SilentlyContinue | ForEach-Object { Write-Host "  $($_.Source)" } }
  Write-Host 'Nothing was changed.'
  exit 0
}

$settings = @{
  TEMP = "$folder\temp"; TMP = "$folder\temp"; UV_CACHE_DIR = "$folder\uv-cache"; UV_PYTHON_INSTALL_DIR = "$folder\python"; UV_TOOL_DIR = "$folder\uv-tools"; UV_PYTHON_BIN_DIR = "$folder\uv-bin"
  UV_PROJECT_ENVIRONMENT = "$folder\environment"; UV_NO_CONFIG = '1'; UV_PYTHON_INSTALL_REGISTRY = '0'; UV_NO_PROGRESS = '1'; PYTHONUTF8 = '1'; PYTHONDONTWRITEBYTECODE = '1'
  YT2MD_TEST_FOLDER = $folder; YT2MD_TEST_ONLY = $Only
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
  # Chosen once, so running finish again does not make a second one.
  if (Test-Path "$folder\report-name") { $report = (Get-Content "$folder\report-name" -TotalCount 1 -Encoding UTF8).Trim() }
  else {
    if (Test-Path $report) { $report = $report -replace '\.md$', "-$(Get-Date -Format 'yyyyMMdd-HHmmss').md" }
    if (Test-Path $folder) { Set-Content "$folder\report-name" $report -Encoding UTF8 }
  }
  # When prepare stopped before it changed anything, there is nothing to report.
  $began = (Test-Path "$folder\state.json") -and (Get-Content "$folder\state.json" -Raw) -match '"installed"'
  if ($began -and (Test-Path "$folder\report.md")) { Copy-Item "$folder\report.md" $report -Force }
  # Without state.json, prepare did not get as far as changing anything.
  if ((Test-Path "$folder\state.json") -and -not (Test-Path "$folder\complete")) {
    $why = if (Test-Path "$folder\unfinished") { Get-Content "$folder\unfinished" -Raw } else { 'see above' }
    Write-Host "`nNOT FINISHED: $why, then run finish again."
    exit 1
  }
  Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -like "$folder\*" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
  # The first way never follows a link to another place. The second is for files the first one leaves.
  for ($i = 0; $i -lt 20 -and (Test-Path $folder); $i++) {
    try { [IO.Directory]::Delete($folder, $true) } catch { Remove-Item -LiteralPath $folder -Recurse -Force -ErrorAction SilentlyContinue }
    Start-Sleep 1
  }
  $gone = -not (Test-Path $folder)
  if ($began -and (Test-Path $report)) {
    Add-Content $report "`n---`nThe test's own folder is gone: $gone. Free space now: $([math]::Round((Get-PSDrive -Name $env:SystemDrive.TrimEnd(':')).Free / 1e9, 2)) GB." -Encoding UTF8
    Write-Host "`nThe report is $report"
  }
  Write-Host "The test's own folder is gone: $gone"
}
exit $code
