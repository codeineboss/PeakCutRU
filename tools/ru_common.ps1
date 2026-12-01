# Shared by the Windows installer and launcher. No commands run when this file is dot-sourced.
function Get-PeakCutPathKey([string]$Path) {
    return $Path.Replace('/', '\').TrimEnd('\').ToUpperInvariant()
}

function Write-PeakCutUtf8([string]$Path, [string]$Text) {
    [IO.File]::WriteAllText($Path, $Text, (New-Object Text.UTF8Encoding($false)))
}

function Read-PeakCutEnvironment([string]$Path) {
    # Only launcher settings are imported. Secrets and arbitrary shell expressions are never evaluated.
    $allowed = @('PEAKCUT_DATA', 'PEAKCUT_MODELS', 'PEAKCUT_PORT', 'PEAKCUT_AI_MODELS',
        'PEAKCUT_LIVE_AI_TIMEOUT', 'PEAKCUT_ASR_THREADS', 'PEAKCUT_ASR_COPIES',
        'PEAKCUT_ASR_PROVIDER', 'PEAKCUT_AI_MAX_TOKENS', 'PEAKCUT_FFMPEG_DIR',
        'PEAKCUT_TOOLS_DIR', 'OLLAMA_CONTEXT_LENGTH')
    $values = @{}
    if (Test-Path -LiteralPath $Path -PathType Leaf) {
        foreach ($line in [IO.File]::ReadAllLines($Path, [Text.Encoding]::UTF8)) {
            if ($line.Trim() -match '^([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$') {
                $key = $Matches[1]
                if ($allowed -contains $key) {
                    $value = $Matches[2].Trim()
                    if ($value.Length -ge 2 -and (($value.StartsWith('"') -and $value.EndsWith('"')) -or
                        ($value.StartsWith("'") -and $value.EndsWith("'")))) {
                        $value = $value.Substring(1, $value.Length - 2)
                    }
                    $values[$key] = $value
                }
            }
        }
    }
    return $values
}

function Import-PeakCutEnvironment([hashtable]$Values) {
    foreach ($key in $Values.Keys) {
        if ([string]::IsNullOrWhiteSpace([Environment]::GetEnvironmentVariable($key, 'Process'))) {
            [Environment]::SetEnvironmentVariable($key, $Values[$key], 'Process')
        }
    }
}

function Set-PeakCutDefault([string]$Name, [string]$Value) {
    if ([string]::IsNullOrWhiteSpace([Environment]::GetEnvironmentVariable($Name, 'Process'))) {
        [Environment]::SetEnvironmentVariable($Name, $Value, 'Process')
    }
}

function Get-PeakCutAbsolutePath([string]$Path, [string]$Root) {
    if (-not [IO.Path]::IsPathRooted($Path)) { $Path = Join-Path $Root $Path }
    return [IO.Path]::GetFullPath($Path).TrimEnd([IO.Path]::DirectorySeparatorChar)
}

function Select-PeakCutInstallPath($Drives, [string[]]$OwnedPaths = @(), [string[]]$UnavailablePaths = @()) {
    $candidates = @('D:\PeakCutRU', 'C:\PeakCutRU')
    foreach ($candidate in $candidates) {
        if ($OwnedPaths -contains $candidate) { return $candidate }
    }
    foreach ($candidate in $candidates) {
        $disk = @($Drives | Where-Object DeviceID -eq $candidate.Substring(0, 2))
        if ($disk.Count -and [long]$disk[0].FreeSpace -ge 20GB -and $UnavailablePaths -notcontains $candidate) {
            return $candidate
        }
    }
    throw 'No new D:\PeakCutRU or C:\PeakCutRU folder has 20 GiB free. Existing folders were not changed.'
}

function Read-PeakCutJson([string]$Path) {
    try {
        if (Test-Path -LiteralPath $Path -PathType Leaf) {
            return ([IO.File]::ReadAllText($Path, [Text.Encoding]::UTF8) | ConvertFrom-Json)
        }
    } catch { }
    return $null
}

function Test-PeakCutInstallMarker($Marker, [string]$Root, [string]$Repository, [string]$BaseCommit) {
    return $null -ne $Marker -and $Marker.schema -eq 1 -and
        (Get-PeakCutPathKey ([string]$Marker.root)) -eq (Get-PeakCutPathKey $Root) -and
        $Marker.repository -eq $Repository -and $Marker.base_commit -eq $BaseCommit
}

function Enter-PeakCutMutex([string]$Root, [string]$Kind) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try { $hash = [BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes((Get-PeakCutPathKey $Root)))).Replace('-', '').Substring(0, 24) }
    finally { $sha.Dispose() }
    $lock = New-Object Threading.Mutex($false, "Local\PeakCutRU-$Kind-$hash")
    try { $taken = $lock.WaitOne(0) }
    catch [Threading.AbandonedMutexException] { $taken = $true }
    if (-not $taken) { $lock.Dispose(); throw "PeakCut $Kind is already running for this folder." }
    return $lock
}

function Exit-PeakCutMutex($Lock) {
    if ($Lock) { $Lock.ReleaseMutex(); $Lock.Dispose() }
}

function Invoke-PeakCutChecked([string]$Program, [string[]]$CommandArgs) {
    & $Program @CommandArgs
    if ($LASTEXITCODE -ne 0) { throw "$([IO.Path]::GetFileName($Program)) exited with code $LASTEXITCODE." }
}

function Invoke-PeakCutGit([string]$Git, [string[]]$CommandArgs) {
    $before = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        $output = @(& $Git @CommandArgs 2>&1)
        $code = $LASTEXITCODE
    } finally { $ErrorActionPreference = $before }
    return @{Code = $code; Text = ($output | Out-String).Trim()}
}

function Assert-PeakCutGit([string]$Git, [string[]]$CommandArgs) {
    $result = Invoke-PeakCutGit $Git $CommandArgs
    if ($result.Code -ne 0) { throw "Git failed: $($CommandArgs[0]). Existing files were retained." }
    return $result.Text
}

function Initialize-PeakCutCheckout([string]$Git, [string]$Root, [string]$Repository,
    [string]$BaseCommit, [string]$Patch, [string[]]$PreviousPatch = @(), [string[]]$UpgradePatch = @()) {
    if (-not (Test-Path -LiteralPath (Join-Path $Root '.git'))) {
        if ((Test-Path -LiteralPath $Root) -and @(Get-ChildItem -LiteralPath $Root -Force).Count) {
            throw 'The owned installation folder is incomplete and not empty. Inspect it before retrying; nothing was deleted.'
        }
        Assert-PeakCutGit $Git @('clone', '--config', 'core.autocrlf=false', '--', $Repository, $Root) | Out-Null
    }
    $top = Assert-PeakCutGit $Git @('-C', $Root, 'rev-parse', '--show-toplevel')
    if ((Get-PeakCutPathKey $top) -ne (Get-PeakCutPathKey $Root)) { throw 'This is not the intended repository folder.' }
    $origin = Assert-PeakCutGit $Git @('-C', $Root, 'remote', 'get-url', 'origin')
    if ($origin.TrimEnd('/').ToLowerInvariant() -ne $Repository.TrimEnd('/').ToLowerInvariant()) {
        throw 'The existing origin is different. No checkout or patch was changed.'
    }
    $head = Assert-PeakCutGit $Git @('-C', $Root, 'rev-parse', 'HEAD')
    $branch = Assert-PeakCutGit $Git @('-C', $Root, 'branch', '--show-current')
    $status = Assert-PeakCutGit $Git @('-C', $Root, 'status', '--porcelain')
    if ($head -ne $BaseCommit -or $branch -ne 'peakcut-ru') {
        if ($status -or $branch -eq 'peakcut-ru') {
            throw 'The owned checkout has another commit or local edits. It was not reset. Use a new folder or review it manually.'
        }
        $exists = Invoke-PeakCutGit $Git @('-C', $Root, 'show-ref', '--verify', '--quiet', 'refs/heads/peakcut-ru')
        if ($exists.Code -eq 0) {
            Assert-PeakCutGit $Git @('-C', $Root, 'switch', 'peakcut-ru') | Out-Null
            $head = Assert-PeakCutGit $Git @('-C', $Root, 'rev-parse', 'HEAD')
            if ($head -ne $BaseCommit) { throw 'The existing peakcut-ru branch has another commit; it was retained.' }
        } else {
            Assert-PeakCutGit $Git @('-C', $Root, 'switch', '-c', 'peakcut-ru', $BaseCommit) | Out-Null
        }
    }
    $already = Invoke-PeakCutGit $Git @('-C', $Root, 'apply', '--reverse', '--check', $Patch)
    if ($already.Code -eq 0) { return 'already-applied' }
    if ($PreviousPatch.Count -ne $UpgradePatch.Count) { throw 'Invalid upgrade package.' }
    for ($migration = 0; $migration -lt $PreviousPatch.Count; $migration++) {
        $legacy = Invoke-PeakCutGit $Git @('-C', $Root, 'apply', '--reverse', '--check', $PreviousPatch[$migration])
        if ($legacy.Code -eq 0) {
            # Check both worktree and index before atomic application; never reset local edits.
            Assert-PeakCutGit $Git @('-C', $Root, 'apply', '--check', '--index', $UpgradePatch[$migration]) | Out-Null
            Assert-PeakCutGit $Git @('-C', $Root, 'apply', '--index', $UpgradePatch[$migration]) | Out-Null
            Assert-PeakCutGit $Git @('-C', $Root, 'apply', '--reverse', '--check', $Patch) | Out-Null
            return 'upgraded'
        }
    }
    if ((Assert-PeakCutGit $Git @('-C', $Root, 'status', '--porcelain'))) {
        throw 'The patch is partial or the files were edited. Existing edits were preserved; no patch was reapplied.'
    }
    Assert-PeakCutGit $Git @('-C', $Root, 'apply', '--check', $Patch) | Out-Null
    Assert-PeakCutGit $Git @('-C', $Root, 'apply', '--index', $Patch) | Out-Null
    return 'applied'
}

function Add-PeakCutToolPaths([string]$ToolsRoot = '') {
    $extra = @()
    if ($ToolsRoot -and (Test-Path -LiteralPath $ToolsRoot -PathType Container)) {
        # Search only this installer's dedicated dependency folder, never the whole user's drive.
        foreach ($name in @('git.exe', 'python.exe', 'ffmpeg.exe', 'ffprobe.exe', 'ollama.exe')) {
            $extra += @(Get-ChildItem -LiteralPath $ToolsRoot -Filter $name -File -Recurse -ErrorAction SilentlyContinue |
                Where-Object FullName -notmatch '\\(\.venv|site-packages)\\' | ForEach-Object DirectoryName)
        }
    }
    foreach ($known in @("$env:LOCALAPPDATA\Programs\Ollama", "$env:LOCALAPPDATA\Programs\Python\Launcher",
        "$env:ProgramFiles\Git\cmd", "$env:LOCALAPPDATA\Microsoft\WinGet\Links")) {
        if (Test-Path -LiteralPath $known) { $extra += $known }
    }
    # Keep PATH supplied by the user as well as changes just registered by winget.
    $parts = @($extra) + @($env:Path -split ';') + @(
        [Environment]::GetEnvironmentVariable('Path', 'User') -split ';') + @(
        [Environment]::GetEnvironmentVariable('Path', 'Machine') -split ';')
    $env:Path = (($parts | Where-Object { -not [string]::IsNullOrWhiteSpace($_) } | Select-Object -Unique) -join ';')
}

function Find-PeakCutPython312 {
    $candidates = @()
    $launcher = Get-Command py -ErrorAction SilentlyContinue
    if ($launcher) { $candidates += @{Program=$launcher.Source; Prefix=@('-3.12-64')} }
    foreach ($name in @('python3.12', 'python')) {
        $command = Get-Command $name -ErrorAction SilentlyContinue
        if ($command -and $command.Source -notmatch '[\\/]WindowsApps[\\/]') {
            $candidates += @{Program=$command.Source; Prefix=@()}
        }
    }
    foreach ($candidate in $candidates) {
        $before = $ErrorActionPreference
        try {
            $ErrorActionPreference = 'Continue'
            $argsForPython = @($candidate.Prefix) + @('-c', "import sys,struct; assert sys.version_info[:2]==(3,12) and struct.calcsize('P')==8; print('PEAKCUT_PY312_X64')")
            $reply = @(& $candidate.Program @argsForPython 2>$null)
            if ($LASTEXITCODE -eq 0 -and $reply -contains 'PEAKCUT_PY312_X64') { return $candidate }
        } finally { $ErrorActionPreference = $before }
    }
    return $null
}

function Test-PeakCutRuntimeOwner($Marker, $ProcessInfo, [int[]]$ListenerIds,
    [string]$Models, [string]$Executable, [int]$Port) {
    if (-not $Marker -or -not $ProcessInfo) { return $false }
    return $Marker.schema -eq 1 -and [int]$Marker.port -eq $Port -and
        [int]$Marker.process_id -eq [int]$ProcessInfo.process_id -and
        [string]$Marker.started_ticks -eq [string]$ProcessInfo.started_ticks -and
        (Get-PeakCutPathKey ([string]$Marker.models)) -eq (Get-PeakCutPathKey $Models) -and
        (Get-PeakCutPathKey ([string]$Marker.executable)) -eq (Get-PeakCutPathKey $Executable) -and
        (Get-PeakCutPathKey ([string]$ProcessInfo.executable)) -eq (Get-PeakCutPathKey $Executable) -and
        @($ListenerIds | Where-Object { $_ -ne $ProcessInfo.process_id }).Count -eq 0
}

function Get-PeakCutProcessInfo([int]$ProcessId) {
    try {
        $p = Get-Process -Id $ProcessId -ErrorAction Stop
        return @{process_id=$p.Id; started_ticks=[string]$p.StartTime.ToUniversalTime().Ticks; executable=$p.Path}
    } catch { return $null }
}

function Get-PeakCutListenerIds([int]$Port) {
    return @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique)
}

function Resolve-PeakCutExecutable([string]$Path) {
    for ($i = 0; $i -lt 8; $i++) {
        $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop
        if ($item.PSIsContainer) { throw 'The Ollama executable is a directory.' }
        $target = @($item.Target)[0]
        if (-not $target -or -not ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { return $item.FullName }
        $Path = [string]$target
        if (-not [IO.Path]::IsPathRooted($Path)) { $Path = Join-Path $item.DirectoryName $Path }
    }
    throw 'The Ollama executable link could not be resolved.'
}

function Select-PeakCutOllamaPort([int]$PreferredPort, [int]$AvoidPort = 0) {
    if ($PreferredPort -lt 1024 -or $PreferredPort -gt 65535) { throw 'Invalid dedicated Ollama port.' }
    for ($candidate = $PreferredPort; $candidate -le [Math]::Min(65535, $PreferredPort + 64); $candidate++) {
        if ($candidate -ne $AvoidPort -and @(Get-PeakCutListenerIds $candidate).Count -eq 0) { return $candidate }
    }
    throw 'No free dedicated Ollama port was found. Existing processes were retained.'
}

function Update-PeakCutManagedAIAddress([string]$DataRoot, [int[]]$OldPorts, [int]$NewPort) {
    $path = Join-Path $DataRoot 'ai.json'
    $saved = Read-PeakCutJson $path
    if (-not $saved -or $saved.provider -ne 'ollama') { return }
    $address = ([string]$saved.base_url).TrimEnd('/').ToLowerInvariant()
    $managed = @($OldPorts | Where-Object { $_ -ge 11435 -and $_ -le 11499 } | ForEach-Object {
        "http://127.0.0.1:$_/v1"; "http://localhost:$_/v1"
    })
    $next = "http://127.0.0.1:$NewPort/v1"
    if ($managed -contains $address -and $address -ne $next) {
        $saved.base_url = $next
        $temporary = $path + '.' + [guid]::NewGuid().ToString('N') + '.tmp'
        try {
            Write-PeakCutUtf8 $temporary ($saved | ConvertTo-Json -Depth 30)
            [IO.File]::Replace($temporary, $path, [NullString]::Value)
        } finally { if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary } }
    }
}

function Start-PeakCutOllama([string]$DataRoot, [string]$Executable, [int]$Port = 11435, [int]$AvoidPort = 0) {
    $Executable = Resolve-PeakCutExecutable $Executable
    $models = Join-Path $DataRoot 'ollama'
    $env:OLLAMA_MODELS = $models
    $env:OLLAMA_NO_CLOUD = '1'
    $env:OLLAMA_NUM_PARALLEL = '1'
    $env:OLLAMA_MAX_LOADED_MODELS = '1'
    Set-PeakCutDefault 'OLLAMA_MAX_QUEUE' '4'
    Set-PeakCutDefault 'OLLAMA_CONTEXT_LENGTH' '4096'
    $markerFile = Join-Path $DataRoot 'ollama-runtime.json'
    $lock = Enter-PeakCutMutex $DataRoot 'ollama-start'
    $startedHere = $false
    $info = $null
    try {
        New-Item -ItemType Directory -Force $models, (Join-Path $DataRoot 'logs') | Out-Null
        $marker = Read-PeakCutJson $markerFile
        $owned = $false
        $savedPort = 0; $savedProcess = 0
        if ($marker -and [int]::TryParse([string]$marker.port, [ref]$savedPort) -and
            [int]::TryParse([string]$marker.process_id, [ref]$savedProcess) -and
            $savedPort -ge 1024 -and $savedPort -le 65535 -and $savedPort -ne $AvoidPort) {
            $info = Get-PeakCutProcessInfo $savedProcess
            $listeners = @(Get-PeakCutListenerIds $savedPort)
            # Resolve older markers written using a WinGet link, but still require the exact process identity.
            $comparison = $marker | Select-Object *
            try { $comparison.executable = Resolve-PeakCutExecutable ([string]$marker.executable) } catch { }
            $owned = Test-PeakCutRuntimeOwner $comparison $info $listeners $models $Executable $savedPort
            if ($owned) { $Port = $savedPort; $marker = $comparison }
        }
        if (-not $owned) {
            $Port = Select-PeakCutOllamaPort $Port $AvoidPort
        }
        $env:OLLAMA_HOST = "127.0.0.1:$Port"
        if (-not $owned) {
            $stamp = [DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
            $outLog = Join-Path $DataRoot "logs\ollama-$stamp.out.log"
            $errorLog = Join-Path $DataRoot "logs\ollama-$stamp.err.log"
            $child = Start-Process -FilePath $Executable -ArgumentList 'serve' -WindowStyle Hidden -PassThru `
                -RedirectStandardOutput $outLog -RedirectStandardError $errorLog
            $info = Get-PeakCutProcessInfo $child.Id
            if (-not $info) { throw 'Dedicated Ollama exited before startup. See the new log in data/logs.' }
            $startedHere = $true
            $marker = @{schema=1; process_id=$info.process_id; started_ticks=$info.started_ticks;
                executable=$Executable; models=$models; port=$Port}
            Write-PeakCutUtf8 $markerFile ($marker | ConvertTo-Json)
        }
        $ready = $false
        for ($i = 0; $i -lt 60; $i++) {
            $current = Get-PeakCutProcessInfo ([int]$info.process_id)
            $listeners = @(Get-PeakCutListenerIds $Port)
            if (-not (Test-PeakCutRuntimeOwner $marker $current $listeners $models $Executable $Port)) {
                throw 'Dedicated Ollama exited or the listening process changed. No unrelated process was stopped.'
            }
            if ($listeners.Count) {
                try {
                    $tags = Invoke-RestMethod "http://127.0.0.1:$Port/api/tags" -TimeoutSec 2
                    if ($null -ne $tags.models) { $ready = $true; break }
                } catch { }
            }
            Start-Sleep -Seconds 1
        }
        if (-not $ready) { throw 'Dedicated Ollama did not answer within 60 seconds. See data/logs/ollama-*.err.log.' }
        Write-Host "Dedicated Ollama ready on 127.0.0.1:$Port"
        return $Port
    } catch {
        if ($startedHere) {
            $current = Get-PeakCutProcessInfo ([int]$info.process_id)
            if (Test-PeakCutRuntimeOwner $marker $current @() $models $Executable $Port) {
                Stop-Process -Id $info.process_id -ErrorAction SilentlyContinue
            }
        }
        throw
    } finally { Exit-PeakCutMutex $lock }
}
