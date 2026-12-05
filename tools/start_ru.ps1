param([switch]$Setup, [switch]$SetupOnly, [switch]$SkipBrowser, [switch]$SkipBenchmark)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT' -or -not [Environment]::Is64BitOperatingSystem) {
    throw 'This launcher is for Windows x64. On Linux use the project Python environment directly.'
}
if ($SetupOnly -and -not $Setup) { throw '-SetupOnly must be used with -Setup.' }
. (Join-Path $PSScriptRoot 'ru_common.ps1')
$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
Set-Location -LiteralPath $root
# Process environment wins over .env, just as in studio/config.py. Do this before setting defaults.
Import-PeakCutEnvironment (Read-PeakCutEnvironment (Join-Path $root '.env'))
Set-PeakCutDefault 'PEAKCUT_DATA' (Join-Path $root 'data')
$env:PEAKCUT_DATA = Get-PeakCutAbsolutePath $env:PEAKCUT_DATA $root
if ($env:PEAKCUT_MODELS) { $env:PEAKCUT_MODELS = Get-PeakCutAbsolutePath $env:PEAKCUT_MODELS $root }
Set-PeakCutDefault 'PEAKCUT_AI_MODELS' 'qwen3.5:4b,gemma3:4b'
Set-PeakCutDefault 'PEAKCUT_PORT' '8765'
Set-PeakCutDefault 'PEAKCUT_LIVE_AI_TIMEOUT' '180'
Set-PeakCutDefault 'PEAKCUT_VISION_MODEL' 'qwen3.5:0.8b'
$portNumber = 0
if (-not [int]::TryParse($env:PEAKCUT_PORT, [ref]$portNumber) -or $portNumber -lt 1024 -or $portNumber -gt 65535 -or $portNumber -eq 11435) {
    throw 'PEAKCUT_PORT must be a free port between 1024 and 65535, other than dedicated Ollama port 11435.'
}
# These are the local RU launcher's guarantees, rather than optional connection defaults.
$env:PEAKCUT_PROFILE = 'ru'
$env:PEAKCUT_HOST = '127.0.0.1'
$env:PEAKCUT_PUBLIC_URL = "http://127.0.0.1:$portNumber"
$env:PEAKCUT_UPDATE_CHECK = '0'
$env:PEAKCUT_ACCOUNTS = '0'
$env:PEAKCUT_AI_PROVIDER = 'ollama'

$env:PIP_CACHE_DIR = Join-Path $env:PEAKCUT_DATA 'pip-cache'
$env:TEMP = Join-Path $env:PEAKCUT_DATA 'tmp'
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force $env:TEMP | Out-Null
Add-PeakCutToolPaths $env:PEAKCUT_TOOLS_DIR
if ($env:PEAKCUT_FFMPEG_DIR) { $env:Path = $env:PEAKCUT_FFMPEG_DIR + ';' + $env:Path }
$applicationLock = Enter-PeakCutMutex $root 'application'
$browserJob = $null
try {
    if (@(Get-PeakCutListenerIds $portNumber).Count) {
        throw "Port $portNumber is already in use. No existing application was stopped."
    }
    foreach ($program in @('ffmpeg', 'ffprobe', 'ollama')) {
        if (-not (Get-Command $program -ErrorAction SilentlyContinue)) {
            throw "$program is missing. Run Install-PeakCutRU.ps1 from the complete package."
        }
    }
    Invoke-PeakCutChecked 'ffmpeg' @('-version')
    Invoke-PeakCutChecked 'ffprobe' @('-version')
    $python = Join-Path $root '.venv\Scripts\python.exe'
    if ($Setup -and -not (Test-Path -LiteralPath $python -PathType Leaf)) {
        if (Test-Path -LiteralPath (Join-Path $root '.venv')) {
            throw 'An incomplete .venv already exists. It was retained. Review or rename it before retrying.'
        }
        $creator = Find-PeakCutPython312
        if (-not $creator) { throw 'Python 3.12 x64 is missing. Run the installer first.' }
        $makeArgs = @($creator.Prefix) + @('-m', 'venv', '.venv')
        Invoke-PeakCutChecked $creator.Program $makeArgs
    }
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Run this script once with -Setup.' }
    Invoke-PeakCutChecked $python @('-c', "import sys,struct; assert sys.version_info[:2]==(3,12) and struct.calcsize('P')==8, 'Existing .venv must use Python 3.12 x64; it was not replaced'")
    $ollamaExecutable = (Get-Command ollama).Source
    $oldPorts = @(11435)
    $oldRuntime = Read-PeakCutJson (Join-Path $env:PEAKCUT_DATA 'ollama-runtime.json')
    $oldPort = 0
    if ($oldRuntime -and [int]::TryParse([string]$oldRuntime.port, [ref]$oldPort) -and
        (Get-PeakCutPathKey ([string]$oldRuntime.models)) -eq (Get-PeakCutPathKey (Join-Path $env:PEAKCUT_DATA 'ollama'))) { $oldPorts += $oldPort }
    $managedPort = Start-PeakCutOllama $env:PEAKCUT_DATA $ollamaExecutable -AvoidPort $portNumber
    $env:PEAKCUT_AI_BASE_URL = "http://127.0.0.1:$managedPort/v1"
    Update-PeakCutManagedAIAddress $env:PEAKCUT_DATA $oldPorts $managedPort
    if ($Setup) {
        Invoke-PeakCutChecked $python @('-m', 'pip', 'install', '--disable-pip-version-check', '-r', 'requirements.txt')
        # Pull is idempotent: an already-present model is verified instead of downloaded again.
        Invoke-PeakCutChecked $ollamaExecutable @('pull', 'gemma3:4b')
        try {
            $textModel = 'qwen3.5:4b'
            Invoke-PeakCutChecked $ollamaExecutable @('pull', $textModel)
        } catch {
            Write-Warning 'Qwen3.5 4B пока недоступна. Gemma установлена как запасная модель. Обновите Ollama и повторите установку; сохранённый выбор модели не меняется.'
        }
        try {
            $visionModel = [string]$env:PEAKCUT_VISION_MODEL
            $savedAI = Read-PeakCutJson (Join-Path $env:PEAKCUT_DATA 'ai.json')
            if ($savedAI -and $savedAI.vision_model) { $visionModel = [string]$savedAI.vision_model }
            if ($visionModel -notmatch '^[a-zA-Z0-9_][\w.\-:/@]{0,119}$' -or $visionModel -match '(?i)(^|[:/@-])cloud($|[:/@.\-])') {
                throw 'Choose a local Ollama vision model in AI settings.'
            }
            if ($visionModel -ne 'gemma3:4b') { Invoke-PeakCutChecked $ollamaExecutable @('pull', $visionModel) }
        } catch {
            Write-Warning 'Модель для изображения пока недоступна. Обработка речи продолжится через выбранную текстовую модель. Обновите Ollama и повторите установку или выберите установленную локальную модель в настройках ИИ.'
        }
        Invoke-PeakCutChecked $python @('-m', 'studio.fetch_model', 'ru')
        Invoke-PeakCutChecked $python @('-c', "from studio import fetch_model; assert fetch_model.DEFAULT == 'ru'; assert fetch_model.ready('ru'); print('Russian speech model ready')")
        if (-not $SkipBenchmark) { Invoke-PeakCutChecked $python @('tools/benchmark_ru.py', '--pull') }
    }
    # Benchmarks only report alternatives. Dashboard settings and existing .env choices still win.
    if ($SetupOnly) {
        Write-Host "Setup complete. Data: $env:PEAKCUT_DATA. Gemma is available on 127.0.0.1:$managedPort."
        return
    }
    $url = "http://localhost:$portNumber"
    if (-not $SkipBrowser) {
        $browserJob = Start-Job -ArgumentList $url -ScriptBlock {
            param($address)
            for ($i = 0; $i -lt 90; $i++) {
                try {
                    $health = Invoke-RestMethod "$address/healthz" -TimeoutSec 2
                    if ($health.ok -eq $true) { Start-Process "$address/app"; break }
                } catch { }
                Start-Sleep -Seconds 1
            }
        }
    }
    Write-Host "Open $url/app. Keep this window open while PeakCut records."
    Write-Host "Default model: $env:PEAKCUT_AI_MODELS. Your saved choice on the AI page has priority."
    Invoke-PeakCutChecked $python @('-m', 'studio.server')
} finally {
    if ($browserJob) { Stop-Job $browserJob -ErrorAction SilentlyContinue; Remove-Job $browserJob -Force -ErrorAction SilentlyContinue }
    Exit-PeakCutMutex $applicationLock
}
