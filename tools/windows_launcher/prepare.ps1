param([string]$Installer,[string]$ResultFile,[string]$InstallRoot='', [switch]$UpdateOnly)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false)
if ($UpdateOnly) { & $Installer -NoStart -ResultPath $ResultFile -InstallPath $InstallRoot -UpdateOnly }
else { & $Installer -NoStart -ResultPath $ResultFile }
