param([string]$Executable,[string]$Root)
$ErrorActionPreference='Stop'
$desktop=[Environment]::GetFolderPath('Desktop')
if (-not $desktop) { throw 'Desktop folder is unavailable.' }
$shell=New-Object -ComObject WScript.Shell
$name='PeakCut RU'
$path=Join-Path $desktop ($name+'.lnk')
$i=1
while (Test-Path -LiteralPath $path) {
    $old=$shell.CreateShortcut($path)
    $oldDir=[IO.Path]::GetDirectoryName($old.TargetPath)
    $newDir=[IO.Path]::GetDirectoryName($Executable)
    if ($old.TargetPath -eq $Executable -or ($oldDir -eq $newDir -and [IO.Path]::GetFileName($old.TargetPath) -match '^PeakCutRU-[0-9a-f]{12}\.exe$')) { break }
    $i++; $path=Join-Path $desktop ($name+' ('+$i+').lnk')
}
$link=$shell.CreateShortcut($path)
$link.TargetPath=$Executable
$link.WorkingDirectory=$Root
$link.Description='PeakCut RU: локальные клипы Twitch'
$link.IconLocation=$Executable+',0'
$link.Save()
Write-Output ('Ярлык создан: '+$path)
