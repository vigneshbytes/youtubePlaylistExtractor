# Installs yt2md on Windows 10 and 11, in its own folder, without admin rights.
#   powershell -ExecutionPolicy Bypass -c "irm https://vigneshbytes.github.io/youtubePlaylistExtractor/install.ps1 | iex"
# Running it again repairs or updates. Remove it with: yt2md uninstall
#
# YT2MD_HOME      another folder for the tool
# YT2MD_NO_START  set to anything: does not offer to start at the end

# Everything is a function called on the last line, so half a download runs nothing.
function Install-Yt2md {
  $ErrorActionPreference = 'Stop'
  $ProgressPreference = 'SilentlyContinue'  # the old PowerShell downloads far slower with it
  [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
  $uvVersion = '0.14.0'
  $source = if ($env:YT2MD_SOURCE) { $env:YT2MD_SOURCE } else { 'https://github.com/vigneshbytes/youtubePlaylistExtractor/archive/refs/heads/main.zip#subdirectory=cli' }

  Write-Host 'Checking your computer'
  if ($PSVersionTable.PSVersion.Major -ge 6 -and -not $IsWindows) { throw 'This installer is for Windows. On Mac and Linux, use the other line from the guide.' }
  $chip = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
  if ($chip -notin 'AMD64', 'ARM64') { throw "yt2md needs 64-bit Windows. This one is $chip." }
  if ([Environment]::OSVersion.Version.Major -lt 10) { throw 'yt2md needs Windows 10 or 11.' }
  if (([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host '  Note: administrator rights are not needed. Installing for this user only.'
  }

  $folder = if ($env:YT2MD_HOME) { $env:YT2MD_HOME } else { Join-Path $env:LOCALAPPDATA 'yt2md' }
  # Uninstalling empties this folder. So it must not be one that somebody already uses for other things.
  if ($env:YT2MD_HOME -and (Test-Path $folder) -and -not (Test-Path (Join-Path $folder 'yt2md-home')) -and (Get-ChildItem $folder -Force | Where-Object { $_.Name -notin 'runs', 'raw' })) {
    throw "There are already other things in $folder. Set YT2MD_HOME to a new folder. Nothing was changed."
  }
  # An uninstall a moment ago may still be deleting its last files, and would take the new ones as well.
  for ($i = 0; $i -lt 90 -and (Get-ChildItem $env:TEMP -Filter 'yt2md-remove-*.cmd' -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -gt (Get-Date).AddMinutes(-3) }); $i++) { Start-Sleep 1 }
  try { New-Item -ItemType Directory -Force -Path (Join-Path $folder 'logs') | Out-Null }
  catch { throw "Cannot write to $folder. Set YT2MD_HOME to another folder and try again." }
  $drive = Get-PSDrive -Name (Split-Path -Qualifier (Resolve-Path $folder).Path).TrimEnd(':') -ErrorAction SilentlyContinue
  if ($drive -and $drive.Free -lt 1GB) { throw "At least 1 GB of free disk space is needed. Only $([int]($drive.Free / 1MB)) MB is free." }
  [IO.File]::WriteAllText((Join-Path $folder 'yt2md-home'), "The yt2md installer made this folder.`n")
  $log = Join-Path $folder 'logs\install.log'
  Set-Content -Path $log -Value ''

  # Windows locks the files of an open yt2md. Finding that out halfway would leave a broken one behind.
  if (Get-Process | Where-Object { $_.Path -like "$folder\*" }) { throw 'yt2md is open. Close its window, then paste the same line again. Nothing was changed.' }

  $uv = Join-Path $folder 'uv\uv.exe'
  $have = if (Test-Path $uv) { Invoke-Quietly $log { & $uv --version } } else { $null }
  if ("$have" -notlike "*$uvVersion*") {
    Write-Host "Getting the installer's helper (uv)"
    Get-Uv $uvVersion $chip $uv $log
  }

  Write-Host 'Installing Python, yt-dlp and youtube-transcript-api. This takes a minute or two'
  $settings = @{
    UV_TOOL_DIR = Join-Path $folder 'tools'; UV_TOOL_BIN_DIR = Join-Path $folder 'bin'; UV_PYTHON_INSTALL_DIR = Join-Path $folder 'python'
    UV_CACHE_DIR = Join-Path $folder 'cache\uv'; UV_NO_CONFIG = '1'; UV_LINK_MODE = 'copy'
  }
  try {
    foreach ($name in $settings.Keys) { Set-Item "env:$name" $settings[$name] }
    # Windows 11 on ARM runs the 64-bit Intel build, the one that is tested everywhere.
    Invoke-Quietly $log { & $uv tool install --managed-python --python cpython-3.13-windows-x86_64-none --force --reinstall --refresh "yt2md @ $source" } | Out-Null
    $code = $global:LASTEXITCODE
  }
  finally { foreach ($name in $settings.Keys) { Remove-Item "env:$name" -ErrorAction SilentlyContinue } }
  $command = Join-Path $folder 'bin\yt2md.exe'
  if ($code -ne 0 -or -not (Test-Path $command)) { throw (Explain $log) }
  Remove-Item -Recurse -Force (Join-Path $folder 'cache\uv') -ErrorAction SilentlyContinue
  [IO.File]::WriteAllText((Join-Path $folder 'source'), "$source`n")

  Write-Host ''
  & $command doctor --setup
  Write-Host ''
  Write-Host 'Next time: double-click yt2md on your desktop, or open a NEW terminal window and type: yt2md'
  Write-Host ''
  if (-not $env:YT2MD_NO_START -and [Environment]::UserInteractive -and -not [Console]::IsInputRedirected) {
    $answer = Read-Host 'Start now? Press Enter, or N to finish'
    if ($answer -notlike 'n*') { & $command }
  }
}

# One program, straight from its makers, and only when its fingerprint is right. To change the version, change both fingerprints.
function Get-Uv($version, $chip, $uv, $log) {
  $build = if ($chip -eq 'ARM64') { 'aarch64' } else { 'x86_64' }
  $right = @{
    x86_64  = '4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f'
    aarch64 = '8499027486706f43a068b484e8ff22cc2eafe84d9207da46de848832544ff404'
  }[$build]
  $zip = "$uv.zip"
  New-Item -ItemType Directory -Force -Path (Split-Path $uv) | Out-Null
  for ($try = 1; $true; $try++) {
    try { Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/astral-sh/uv/releases/download/$version/uv-$build-pc-windows-msvc.zip" -OutFile $zip; break }
    catch { Add-Content $log "$_"; if ($try -ge 3) { throw (Explain $log) }; Start-Sleep 3 }
  }
  $file = [IO.File]::OpenRead($zip)
  try { $is = [BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($file)) -replace '-' } finally { $file.Dispose() }
  if ($is -ne $right) { Remove-Item $zip; throw 'The download was changed or damaged on its way, so it was not used. Try again, or try another network.' }
  Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
  $packed = [IO.Compression.ZipFile]::OpenRead($zip)
  try { [IO.Compression.ZipFileExtensions]::ExtractToFile($packed.GetEntry('uv.exe'), $uv, $true) } finally { $packed.Dispose() }
  Remove-Item $zip
}

# Programs that write to the error stream must not look like failures to the old PowerShell.
function Invoke-Quietly($log, [scriptblock]$work) {
  $ErrorActionPreference = 'Continue'
  $said = & $work 2>&1 | ForEach-Object { "$_" }
  $said | Out-File -FilePath $log -Append -Encoding utf8
  return ($said -join "`n")
}

function Explain($log) {
  $text = Get-Content $log -Raw
  if ($text -match 'being used by another process|os error 32|os error 5|Access is denied') { return 'yt2md seems to be open. Close it, then paste the same line again.' }
  if ($text -match 'certificate|TLS|SSL') { return 'A secure connection was refused. A company network or antivirus may be in the way. Try another network, then paste the same line again.' }
  if ($text -match 'os error 112|not enough space') { return 'The disk is full. Free some space, then paste the same line again.' }
  if ($text -match 'dns|resolve|connect|timed out|timeout|error sending request|network') { return 'The download stopped. Check the internet connection, then paste the same line again.' }
  $last = (Get-Content $log | Where-Object { $_.Trim() } | Select-Object -Last 5) -join "`n"
  return "The installation did not finish:`n$last`nThe full log is $log"
}

try { Install-Yt2md } catch { Write-Host "`n$($_.Exception.Message)" -ForegroundColor Red; $global:LASTEXITCODE = 1; if ($env:CI) { exit 1 } }
