param([string]$InstallPath = '', [string]$PackagePath = $PSScriptRoot,
      [switch]$SkipBenchmark, [switch]$NoStart, [string]$ResultPath = '')
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT' -or -not [Environment]::Is64BitOperatingSystem) { throw 'Windows x64 is required.' }
. (Join-Path $PSScriptRoot 'ru_common.ps1')
$repository = 'https://github.com/haziqahmedqasmi/PeakCut.git'
$baseCommit = '9bfd8818ed2399b580c5a0d499a5288d94afe7b9'
$patchFile = Join-Path $PackagePath 'peakcut-ru.patch'
$manifestFile = Join-Path $PackagePath 'manifest.json'
$manifest = Read-PeakCutJson $manifestFile
if (-not $manifest -or $manifest.base_commit -ne $baseCommit -or $manifest.repository -ne $repository -or
    -not (Test-Path -LiteralPath $patchFile -PathType Leaf)) { throw 'Extract the full verified package: patch and manifest are missing or invalid.' }
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $patchFile).Hash.ToLowerInvariant() -ne $manifest.patch_sha256) { throw 'Patch checksum mismatch. No projects were changed.' }
$previousPatch = Join-Path $PackagePath 'previous-ru.patch'
$upgradePatch = Join-Path $PackagePath 'upgrade-ru.patch'
$previousV012 = Join-Path $PackagePath 'previous-v012-ru.patch'
$upgradeV012 = Join-Path $PackagePath 'upgrade-v012-ru.patch'
$previousV013 = Join-Path $PackagePath 'previous-v013-ru.patch'
$upgradeV013 = Join-Path $PackagePath 'upgrade-v013-ru.patch'
$previousV020 = Join-Path $PackagePath 'previous-v020-ru.patch'
$upgradeV020 = Join-Path $PackagePath 'upgrade-v020-ru.patch'
$previousV021 = Join-Path $PackagePath 'previous-v021-ru.patch'
$upgradeV021 = Join-Path $PackagePath 'upgrade-v021-ru.patch'
$previousV022 = Join-Path $PackagePath 'previous-v022-ru.patch'
$upgradeV022 = Join-Path $PackagePath 'upgrade-v022-ru.patch'
$previousV030 = Join-Path $PackagePath 'previous-v030-ru.patch'
$upgradeV030 = Join-Path $PackagePath 'upgrade-v030-ru.patch'
$previousV031 = Join-Path $PackagePath 'previous-v031-ru.patch'
$upgradeV031 = Join-Path $PackagePath 'upgrade-v031-ru.patch'
$previousV040 = Join-Path $PackagePath 'previous-v040-ru.patch'
$upgradeV040 = Join-Path $PackagePath 'upgrade-v040-ru.patch'
$previousV050 = Join-Path $PackagePath 'previous-v050-ru.patch'
$upgradeV050 = Join-Path $PackagePath 'upgrade-v050-ru.patch'
$previousV060 = Join-Path $PackagePath 'previous-v060-ru.patch'
$upgradeV060 = Join-Path $PackagePath 'upgrade-v060-ru.patch'
$previousV070 = Join-Path $PackagePath 'previous-v070-ru.patch'
$upgradeV070 = Join-Path $PackagePath 'upgrade-v070-ru.patch'
$previousPatches = @($previousPatch,$previousV012,$previousV013,$previousV020,$previousV021,$previousV022,$previousV030,$previousV031,$previousV040,$previousV050,$previousV060,$previousV070)
$upgradePatches = @($upgradePatch,$upgradeV012,$upgradeV013,$upgradeV020,$upgradeV021,$upgradeV022,$upgradeV030,$upgradeV031,$upgradeV040,$upgradeV050,$upgradeV060,$upgradeV070)
foreach ($entry in @(@($previousPatch,$manifest.previous_patch_sha256),@($upgradePatch,$manifest.upgrade_patch_sha256),
    @($previousV012,$manifest.previous_v012_sha256),@($upgradeV012,$manifest.upgrade_v012_sha256),
    @($previousV013,$manifest.previous_v013_sha256),@($upgradeV013,$manifest.upgrade_v013_sha256),
    @($previousV020,$manifest.previous_v020_sha256),@($upgradeV020,$manifest.upgrade_v020_sha256),
    @($previousV021,$manifest.previous_v021_sha256),@($upgradeV021,$manifest.upgrade_v021_sha256),
    @($previousV022,$manifest.previous_v022_sha256),@($upgradeV022,$manifest.upgrade_v022_sha256),
    @($previousV030,$manifest.previous_v030_sha256),@($upgradeV030,$manifest.upgrade_v030_sha256),
    @($previousV031,$manifest.previous_v031_sha256),@($upgradeV031,$manifest.upgrade_v031_sha256),
    @($previousV040,$manifest.previous_v040_sha256),@($upgradeV040,$manifest.upgrade_v040_sha256),
    @($previousV050,$manifest.previous_v050_sha256),@($upgradeV050,$manifest.upgrade_v050_sha256),
    @($previousV060,$manifest.previous_v060_sha256),@($upgradeV060,$manifest.upgrade_v060_sha256),
    @($previousV070,$manifest.previous_v070_sha256),@($upgradeV070,$manifest.upgrade_v070_sha256))) {
    if (-not (Test-Path -LiteralPath $entry[0] -PathType Leaf) -or
        (Get-FileHash -Algorithm SHA256 -LiteralPath $entry[0]).Hash.ToLowerInvariant() -ne $entry[1]) {
        throw 'Upgrade package checksum mismatch. Existing projects were retained.'
    }
}
$os = Get-CimInstance Win32_OperatingSystem
if ([int]$os.BuildNumber -lt 19045) { throw 'Ollama requires Windows 10 22H2 (build 19045) or newer.' }
$drives = @(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | Select-Object DeviceID, Size, FreeSpace)
$cpu = @(Get-CimInstance Win32_Processor | Select-Object Name, NumberOfCores, NumberOfLogicalProcessors)
$gpu = @(Get-CimInstance Win32_VideoController | Select-Object Name, DriverVersion, AdapterRAM)
$hardware = [ordered]@{Windows=$os.Caption; Version=$os.Version; Build=$os.BuildNumber;
    CPU=$cpu; RAMBytes=[long](Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory; GPU=$gpu;
    Drives=$drives; VRAMNote='CIM AdapterRAM is a legacy field and may be truncated. Use dxdiag / NVIDIA below.'}
$dx = Join-Path ([IO.Path]::GetTempPath()) ('peakcut-dxdiag-' + [guid]::NewGuid().ToString('N') + '.xml')
try {
    Start-Process dxdiag.exe -ArgumentList @('/whql:off', '/x', ('"' + $dx + '"')) -Wait
    if (Test-Path $dx) {
        [xml]$dxdoc = Get-Content -Raw $dx
        $hardware.DedicatedVRAM = @($dxdoc.DxDiag.DisplayDevices.DisplayDevice | Select-Object CardName, DedicatedMemory, SharedMemory)
    }
} catch { Write-Warning 'dxdiag did not report dedicated VRAM; it remains unverified.' }
finally { if (Test-Path $dx) { Remove-Item $dx } }
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    $hardware.Nvidia = @(& nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader)
}
$hardware | ConvertTo-Json -Depth 5 | Write-Host

$owned = @(); $unavailable = @()
foreach ($candidate in @('D:\PeakCutRU','C:\PeakCutRU')) {
    $marker = Read-PeakCutJson ($candidate + '.install.json')
    if (Test-PeakCutInstallMarker $marker $candidate $repository $baseCommit) { $owned += $candidate }
    elseif (Test-Path -LiteralPath $candidate) { $unavailable += $candidate }
}
if (-not $InstallPath) { $InstallPath = Select-PeakCutInstallPath $drives $owned $unavailable }
$InstallPath = [IO.Path]::GetFullPath($InstallPath).TrimEnd('\')
if ($InstallPath.Length -gt 60) { throw 'Choose a short path such as D:\PeakCutRU.' }
$markerFile = $InstallPath + '.install.json'
$marker = Read-PeakCutJson $markerFile
$isOwned = Test-PeakCutInstallMarker $marker $InstallPath $repository $baseCommit
if ((Test-Path -LiteralPath $InstallPath) -and -not $isOwned) { throw 'This folder belongs to another installation or project. It was not changed.' }
$driveName = [IO.Path]::GetPathRoot($InstallPath).TrimEnd('\')
$disk = @($drives | Where-Object DeviceID -eq $driveName)
$minimum = if ($isOwned) { 3GB } else { 20GB }
if (-not $disk.Count -or [long]$disk[0].FreeSpace -lt $minimum) { throw 'The selected disk has insufficient free space. No model download started.' }
$installationLock = Enter-PeakCutMutex $InstallPath 'installation'
$applicationLock = $null
try {
    # Backend changes require a closed application; never alter its files while recording.
    try { $applicationLock = Enter-PeakCutMutex $InstallPath 'application' }
    catch { throw 'Close PeakCut in Settings > App before updating. Stop recordings first; then retry. Existing files were retained.' }
    if (-not $isOwned) {
        $toolsRoot = $InstallPath + '-Tools-' + [guid]::NewGuid().ToString('N').Substring(0,8)
        $marker = @{schema=1; root=$InstallPath; repository=$repository; base_commit=$baseCommit; tools=$toolsRoot}
        Write-PeakCutUtf8 $markerFile ($marker | ConvertTo-Json)
    }
    $toolsRoot = [string]$marker.tools
    if (-not $toolsRoot -or -not (Get-PeakCutPathKey $toolsRoot).StartsWith((Get-PeakCutPathKey $InstallPath) + '-TOOLS-')) {
        throw 'The installation marker has an unexpected dependency folder. It was retained for review.'
    }
    New-Item -ItemType Directory -Force $toolsRoot | Out-Null
    $env:TEMP = Join-Path $toolsRoot 'tmp'; $env:TMP = $env:TEMP
    New-Item -ItemType Directory -Force $env:TEMP | Out-Null
    Add-PeakCutToolPaths $toolsRoot
    function Install-PeakCutTool([string]$Command, [string]$Package, [string]$Folder) {
        if (Get-Command $Command -ErrorAction SilentlyContinue) { return }
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { throw 'Install Microsoft App Installer / winget, then retry this owned installation.' }
        $destination = Join-Path $toolsRoot $Folder
        & winget install --id $Package --exact --source winget --architecture x64 --location $destination --accept-package-agreements --accept-source-agreements --disable-interactivity
        if ($LASTEXITCODE -ne 0) { throw "Installation of $Package failed. Existing projects and this installation were retained." }
        Add-PeakCutToolPaths $toolsRoot
        if (-not (Get-Command $Command -ErrorAction SilentlyContinue)) { throw "$Command installed but is not available. Open a new PowerShell and retry." }
    }
    Install-PeakCutTool 'git' 'Git.Git' 'Git'
    Invoke-PeakCutChecked 'git' @('--version')
    Initialize-PeakCutCheckout (Get-Command git).Source $InstallPath $repository $baseCommit $patchFile $previousPatches $upgradePatches | Out-Null
    $dataPath = Join-Path $InstallPath 'data'
    $env:PEAKCUT_DATA = $dataPath
    $env:OLLAMA_MODELS = Join-Path $dataPath 'ollama'
    # The Ollama installer may autostart its desktop app: do not make it claim our dedicated port.
    Remove-Item Env:OLLAMA_HOST -ErrorAction SilentlyContinue
    $env:OLLAMA_NO_CLOUD = '1'
    if (-not (Find-PeakCutPython312)) {
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { throw 'winget is required for Python 3.12 x64.' }
        & winget install --id Python.Python.3.12 --exact --source winget --architecture x64 --location (Join-Path $toolsRoot 'Python') --accept-package-agreements --accept-source-agreements --disable-interactivity
        if ($LASTEXITCODE -ne 0) { throw 'Python installation failed; existing files were retained.' }
        Add-PeakCutToolPaths $toolsRoot
        if (-not (Find-PeakCutPython312)) { throw 'Python 3.12 x64 was not found after installation. Open a new PowerShell and retry.' }
    }
    Install-PeakCutTool 'ffmpeg' 'Gyan.FFmpeg' 'FFmpeg'
    if (-not (Get-Command ffprobe -ErrorAction SilentlyContinue)) { throw 'FFmpeg must include ffprobe.' }
    Install-PeakCutTool 'ollama' 'Ollama.Ollama' 'Ollama'
    Invoke-PeakCutChecked 'ffmpeg' @('-version')
    Invoke-PeakCutChecked 'ffprobe' @('-version')
    $diag = Join-Path $dataPath 'diagnostics'
    New-Item -ItemType Directory -Force $diag | Out-Null
    Write-PeakCutUtf8 (Join-Path $diag 'hardware.json') ($hardware | ConvertTo-Json -Depth 6)
    $dotenv = Join-Path $InstallPath '.env'
    if (-not (Test-Path -LiteralPath $dotenv)) {
        $lines = @('PEAKCUT_PROFILE=ru','PEAKCUT_HOST=127.0.0.1','PEAKCUT_UPDATE_CHECK=0',
            'PEAKCUT_AI_PROVIDER=ollama','PEAKCUT_AI_MODELS=qwen3.5:4b,gemma3:4b','PEAKCUT_VISION_MODEL=qwen3.5:4b','PEAKCUT_VISION_JUDGE_MODEL=qwen3.5:4b',
            'PEAKCUT_VISION_SEQUENCE=1','PEAKCUT_VISION_SEQUENCE_TIMEOUT=240',
            'PEAKCUT_AI_BASE_URL=http://127.0.0.1:11435/v1',
            ('PEAKCUT_DATA=' + $dataPath),('PEAKCUT_TOOLS_DIR=' + $toolsRoot),'PEAKCUT_LIVE_AI_TIMEOUT=180')
        Write-PeakCutUtf8 $dotenv (($lines -join [Environment]::NewLine) + [Environment]::NewLine)
    }
    # Honor a user's chosen data path in an existing .env; other process overrides remain explicit.
    Remove-Item Env:PEAKCUT_DATA -ErrorAction SilentlyContinue
    $env:PEAKCUT_TOOLS_DIR = $toolsRoot
    $launch = Join-Path $InstallPath 'tools\start_ru.ps1'
    $launchArgs = @('-NoLogo','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',$launch,'-Setup')
    if ($SkipBenchmark) { $launchArgs += '-SkipBenchmark' }
    if ($NoStart) { $launchArgs += '-SetupOnly' }
    Write-Host "Preparing $InstallPath. No changes are pushed or published."
    Exit-PeakCutMutex $applicationLock; $applicationLock = $null
    & powershell @launchArgs
    if ($LASTEXITCODE -ne 0) { throw 'Setup stopped. Retry this installer or tools/start_ru.ps1 -Setup; no existing files were deleted.' }
    if ($ResultPath) {
        Write-PeakCutUtf8 $ResultPath (@{schema=1;root=$InstallPath;tools=$toolsRoot;repository=$repository;base_commit=$baseCommit} | ConvertTo-Json)
    }
} finally { Exit-PeakCutMutex $applicationLock; Exit-PeakCutMutex $installationLock }
