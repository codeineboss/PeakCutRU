param([string]$CommonPath = (Join-Path $PSScriptRoot '..\tools\ru_common.ps1'))
$ErrorActionPreference='Stop'
. $CommonPath
function Check([bool]$Condition,[string]$Name) { if (-not $Condition) { throw "FAILED: $Name" }; Write-Output "PASS $Name" }
$taskTestRoot=Join-Path ([IO.Path]::GetTempPath()) ('pc-windows-tools-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory $taskTestRoot | Out-Null
$originalPath=$env:Path
try {
    Check ((Get-PeakCutPathKey 'd:/PeakCutRU/') -eq 'D:\PEAKCUTRU') 'Windows path comparison normalizes case and separators'
    $drives=@([pscustomobject]@{DeviceID='D:';FreeSpace=30GB},[pscustomobject]@{DeviceID='C:';FreeSpace=40GB})
    Check ((Select-PeakCutInstallPath $drives) -eq 'D:\PeakCutRU') 'Prefer D with sufficient space'
    Check ((Select-PeakCutInstallPath $drives @() @('D:\PeakCutRU')) -eq 'C:\PeakCutRU') 'Existing unowned D project is preserved'
    $drives[0].FreeSpace=5GB
    Check ((Select-PeakCutInstallPath $drives) -eq 'C:\PeakCutRU') 'Fall back to C when D is small'
    Check ((Select-PeakCutInstallPath $drives @('D:\PeakCutRU')) -eq 'D:\PeakCutRU') 'Owned installation can resume'
    $file=Join-Path $taskTestRoot '.env'
    Write-PeakCutUtf8 $file ('PEAKCUT_DATA="D:\Данные клипов"' + "`n" + 'TELEGRAM_TOKEN=FAKE' + "`n" + 'PEAKCUT_PORT=8766' + "`n" + 'ARBITRARY=$(throw ''must not execute'')')
    $values=Read-PeakCutEnvironment $file
    Check ($values.PEAKCUT_DATA -eq 'D:\Данные клипов') 'UTF-8 data path roundtrips without evaluation'
    Check (-not $values.ContainsKey('TELEGRAM_TOKEN') -and -not $values.ContainsKey('ARBITRARY')) 'Only launcher settings are imported'
    $previousPort=$env:PEAKCUT_PORT
    try { $env:PEAKCUT_PORT='8777'; Import-PeakCutEnvironment $values; Check ($env:PEAKCUT_PORT -eq '8777') 'Explicit process settings win over .env' }
    finally { if ($null -eq $previousPort) {Remove-Item Env:PEAKCUT_PORT -ErrorAction SilentlyContinue} else {$env:PEAKCUT_PORT=$previousPort} }
    $marker=@{schema=1;root='D:\PeakCutRU';repository='test';base_commit='abc'}
    Check (Test-PeakCutInstallMarker $marker 'd:\peakcutru' 'test' 'abc') 'Matching installation marker'
    Check (-not (Test-PeakCutInstallMarker $marker 'C:\PeakCutRU' 'test' 'abc')) 'Foreign installation marker is refused'
    $marker=@{schema=1;port=11435;process_id=10;started_ticks='100';models='D:\Models';executable='D:\Ollama\ollama.exe'}
    $info=@{process_id=10;started_ticks='100';executable='D:\Ollama\ollama.exe'}
    Check (Test-PeakCutRuntimeOwner $marker $info @(10) 'D:\Models' 'D:\Ollama\ollama.exe' 11435) 'Owned Ollama listener accepted'
    Check (-not (Test-PeakCutRuntimeOwner $marker $info @(11) 'D:\Models' 'D:\Ollama\ollama.exe' 11435)) 'Foreign listener not reused or killed'
    $info.started_ticks='200'
    Check (-not (Test-PeakCutRuntimeOwner $marker $info @(10) 'D:\Models' 'D:\Ollama\ollama.exe' 11435)) 'PID reuse rejected'
    $info.started_ticks='100'
    Check (-not (Test-PeakCutRuntimeOwner $marker $info @(10) 'C:\Other' 'D:\Ollama\ollama.exe' 11435)) 'Different model directory rejected'

    # Real local Git exercises apply, retry, and preserving an edited checkout without network.
    $git=(Get-Command git).Source
    $source=Join-Path $taskTestRoot 'source'; $checkout=Join-Path $taskTestRoot 'checkout'
    Invoke-PeakCutChecked $git @('init','--quiet',$source)
    Write-PeakCutUtf8 (Join-Path $source 'example.txt') "before`n"
    Invoke-PeakCutChecked $git @('-C',$source,'add','example.txt')
    Invoke-PeakCutChecked $git @('-C',$source,'-c','user.name=Test','-c','user.email=test@example.invalid','commit','--quiet','-m','fixture')
    $base=Assert-PeakCutGit $git @('-C',$source,'rev-parse','HEAD')
    $patch=Join-Path $taskTestRoot 'change.patch'
    Write-PeakCutUtf8 $patch "diff --git a/example.txt b/example.txt`n--- a/example.txt`n+++ b/example.txt`n@@ -1 +1 @@`n-before`n+after`n"
    Check ((Initialize-PeakCutCheckout $git $checkout $source $base $patch) -eq 'applied') 'Real clean checkout receives patch'
    Check ((Initialize-PeakCutCheckout $git $checkout $source $base $patch) -eq 'already-applied') 'Retry does not apply patch twice'
    Write-PeakCutUtf8 (Join-Path $checkout 'example.txt') "personal changes`n"
    $refused=$false
    try { Initialize-PeakCutCheckout $git $checkout $source $base $patch | Out-Null } catch { $refused=$true }
    Check $refused 'Edited checkout is refused without reset'
    Check ([IO.File]::ReadAllText((Join-Path $checkout 'example.txt')) -eq "personal changes`n") 'Local edits are preserved'
    Write-Output 'Windows helper tests passed (pure logic and local Git; Windows installation not executed)'
} finally { $env:Path=$originalPath; Remove-Item -LiteralPath $taskTestRoot -Recurse -Force }
