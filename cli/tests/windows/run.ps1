# Tests yt2md on this Windows computer once, then removes every trace of the test.
#
#   powershell -ExecutionPolicy Bypass -File run.ps1
#
# Everything the test needs, its own Python included, goes into one folder: %USERPROFILE%\yt2md-test.
# yt2md itself is installed where it always goes, used, and uninstalled. No administrator rights.
# Opens no personal files, takes no pictures, touches no clipboard, and masks the names of user and computer.
# To find leftovers it compares the names of what lies in the home, AppData, Temp and desktop folders before
# and after, and shows only new names that look like its own.
param([int]$Videos = 3, [string]$Version = 'local-extraction')

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$folder = Join-Path $env:USERPROFILE 'yt2md-test'
$tool = Join-Path $env:LOCALAPPDATA 'yt2md'
$repository = 'https://github.com/vigneshbytes/youtubePlaylistExtractor'

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if ($admin -and -not $env:CI) { throw 'Start this from a normal window, not one opened as administrator.' }
if (Test-Path $tool) { throw 'yt2md is already installed here. Nothing was changed. Ask its owner before going on.' }
if (Test-Path $folder) { throw "$folder already exists. Nothing was changed. Look at what it is before going on." }
$free = (Get-PSDrive -Name $env:SystemDrive.TrimEnd(':')).Free
if ($free -lt 3GB) { throw 'At least 3 GB of free disk space is needed. Nothing was changed.' }

function Stop-Ours {
  # Only programs that run from the two folders of this test.
  Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -like "$folder\*" -or $_.ExecutablePath -like "$tool\*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

$here = Get-Location
$before = @{}
$good = $true
try {
  New-Item -ItemType Directory "$folder\temp", "$folder\work" | Out-Null
  $settings = @{
    TEMP = "$folder\temp"; TMP = "$folder\temp"; UV_CACHE_DIR = "$folder\uv-cache"; UV_PYTHON_INSTALL_DIR = "$folder\python"; UV_TOOL_DIR = "$folder\uv-tools"
    UV_PYTHON_BIN_DIR = "$folder\uv-bin"; UV_PROJECT_ENVIRONMENT = "$folder\environment"; UV_NO_CONFIG = '1'; UV_PYTHON_INSTALL_REGISTRY = '0'
    PYTHONUTF8 = '1'; PYTHONDONTWRITEBYTECODE = '1'; UV_NO_PROGRESS = '1'
  }
  foreach ($name in $settings.Keys) { $before[$name] = [Environment]::GetEnvironmentVariable($name); Set-Item "env:$name" $settings[$name] }

  Write-Host 'Getting the code and what the test needs'
  Invoke-WebRequest -UseBasicParsing "$repository/archive/$Version.zip" -OutFile "$folder\code.zip"
  Expand-Archive "$folder\code.zip" "$folder\code"
  $code = (Get-ChildItem "$folder\code" -Directory)[0].FullName
  Invoke-WebRequest -UseBasicParsing 'https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-pc-windows-msvc.zip' -OutFile "$folder\uv.zip"
  Expand-Archive "$folder\uv.zip" "$folder\uv"
  $uv = (Get-ChildItem "$folder\uv" -Recurse -Filter uv.exe)[0].FullName
  $python = 'cpython-3.13-windows-x86_64-none'

  # uv writes its progress to the error stream, which the old PowerShell would take for a failure.
  $ErrorActionPreference = 'Continue'
  Write-Host "`nPart 1: the tool's own tests (about 2 minutes)`n"
  Set-Location "$code\cli"
  & $uv run --quiet --managed-python --python $python pytest -q -rs -p no:cacheprovider
  if ($LASTEXITCODE) { $good = $false }

  Write-Host "`nPart 2: installing, using and removing yt2md as a person does (10 to 20 minutes, with long pauses on purpose)`n"
  Set-Location "$folder\work"
  & $uv run --quiet --no-project --managed-python --python $python --with pywinpty python "$code\cli\tests\windows\pc.py" `
    "https://raw.githubusercontent.com/vigneshbytes/youtubePlaylistExtractor/$Version" "$repository/archive/$Version.zip#subdirectory=cli" --videos $Videos
  if ($LASTEXITCODE) { $good = $false }
}
catch { $good = $false; Write-Host "`nThe test itself failed: $($_.Exception.Message)" }
finally {
  $ErrorActionPreference = 'Continue'
  Write-Host "`nClearing up`n"
  Set-Location $here
  foreach ($name in $before.Keys) { [Environment]::SetEnvironmentVariable($name, $before[$name]) }
  if (Test-Path "$tool\bin\yt2md.exe") { & "$tool\bin\yt2md.exe" uninstall --yes }
  Stop-Ours
  for ($i = 0; $i -lt 20 -and ((Test-Path $folder) -or (Test-Path $tool)); $i++) {
    # Only these two, which did not exist before.
    foreach ($made in $folder, $tool) { if (Test-Path $made) { Remove-Item -LiteralPath $made -Recurse -Force -ErrorAction SilentlyContinue } }
    Start-Sleep 1
  }
  $running = @(Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -like "$folder\*" -or $_.ExecutablePath -like "$tool\*" }).Count
  $links = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs') | Where-Object { $_ -and (Test-Path "$_\yt2md.lnk") }).Count
  $inPath = [Environment]::GetEnvironmentVariable('Path', 'User') -like '*yt2md*'
  Write-Host "Test folder gone: $(-not (Test-Path $folder))"
  Write-Host "Tool folder gone: $(-not (Test-Path $tool))"
  Write-Host "Shortcuts left: $links"
  Write-Host "Still in PATH: $inPath"
  Write-Host "Programs still running: $running"
  $clean = -not (Test-Path $folder) -and -not (Test-Path $tool) -and -not $links -and -not $inPath -and -not $running
  Write-Host "`nRESULT: tests $(if ($good) { 'passed' } else { 'FAILED' }), computer $(if ($clean) { 'clean' } else { 'NOT CLEAN' })"
}
if (-not $good -or -not $clean) { exit 1 }
