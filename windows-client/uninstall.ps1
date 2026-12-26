# Removes the program, shortcut, startup entry and local data.
# Use "Uninstall from this laptop" in the app first: that also removes the laptop from the account.
$ErrorActionPreference = 'SilentlyContinue'
Get-Process RemoteDesktopClient | Stop-Process -Force
Remove-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name RemoteDesktopClient
Remove-Item (Join-Path ([Environment]::GetFolderPath('Programs')) 'Remote Desktop.lnk')
Remove-Item (Join-Path $env:LOCALAPPDATA 'Programs\RemoteDesktopClient') -Recurse -Force
Remove-Item (Join-Path $env:LOCALAPPDATA 'RemoteDesktopClient') -Recurse -Force
Write-Host "Removed."
