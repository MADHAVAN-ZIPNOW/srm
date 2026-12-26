# Installs for the current user only; no administrator rights needed.
# Put this file next to RemoteDesktopClient.exe and run it.
$ErrorActionPreference = 'Stop'
$source = Join-Path $PSScriptRoot 'RemoteDesktopClient.exe'
if (-not (Test-Path $source)) { $source = Join-Path $PSScriptRoot 'dist\RemoteDesktopClient.exe' }
$folder = Join-Path $env:LOCALAPPDATA 'Programs\RemoteDesktopClient'
New-Item -ItemType Directory -Force $folder | Out-Null
Copy-Item $source $folder -Force

$link = (New-Object -ComObject WScript.Shell).CreateShortcut(
    (Join-Path ([Environment]::GetFolderPath('Programs')) 'Remote Desktop.lnk'))
$link.TargetPath = Join-Path $folder 'RemoteDesktopClient.exe'
$link.Save()

Write-Host "Installed. Open 'Remote Desktop' from the Start menu."
