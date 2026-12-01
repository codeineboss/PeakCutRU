param([string]$Installer,[string]$ResultFile)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false)
& $Installer -NoStart -ResultPath $ResultFile
