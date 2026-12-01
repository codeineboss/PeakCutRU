param([string]$CommonPath = (Join-Path $PSScriptRoot '..\tools\ru_common.ps1'))
$ErrorActionPreference='Stop'
. $CommonPath
function Check([bool]$Condition,[string]$Name) {if(-not $Condition){throw "FAILED: $Name"};Write-Host "PASS $Name"}
$root=Join-Path ([IO.Path]::GetTempPath()) ('pc-ollama-test-'+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory $root | Out-Null
try {
    $executable=Join-Path $root 'ollama.exe';Write-PeakCutUtf8 $executable 'fixture'
    $script:busy=@{11435=91};$script:processes=@{};$script:starts=0;$script:stops=@();$script:newProcess=200
    # Named mutexes are a Windows boundary; Linux sandbox shared memory is unavailable.
    function Enter-PeakCutMutex($Root,$Kind) {return [pscustomobject]@{kind=$Kind}}
    function Exit-PeakCutMutex($Lock) { }
    function Get-PeakCutListenerIds([int]$Port) {if($script:busy.ContainsKey($Port)){return $script:busy[$Port]};return @()}
    function Get-PeakCutProcessInfo([int]$ProcessId) {return $script:processes[$ProcessId]}
    function Start-Process($FilePath,$ArgumentList,$WindowStyle,[switch]$PassThru,$RedirectStandardOutput,$RedirectStandardError) {
        $script:starts++;$script:newProcess++;$selected=[int]($env:OLLAMA_HOST.Split(':')[-1])
        $script:processes[$script:newProcess]=@{process_id=$script:newProcess;started_ticks="time-$script:newProcess";executable=$FilePath}
        $script:busy[$selected]=$script:newProcess
        return [pscustomobject]@{Id=$script:newProcess}
    }
    function Invoke-RestMethod($Uri,$TimeoutSec) {return @{models=@()}}
    function Stop-Process([int]$Id) {$script:stops+=,$Id}
    $selected=Start-PeakCutOllama $root $executable
    Check ($selected -eq 11436) 'Unknown listener on 11435 is skipped'
    Check ($script:busy[11435] -eq 91 -and $script:stops.Count -eq 0) 'Foreign listener was neither adopted nor stopped'
    Check ($env:OLLAMA_MODELS -eq (Join-Path $root 'ollama')) 'Model storage stays in this installation'
    $marker=Read-PeakCutJson (Join-Path $root 'ollama-runtime.json')
    Check ($marker.port -eq 11436) 'Chosen port is persisted'
    $script:busy.Remove(11435)
    $before=$script:starts;$selected=Start-PeakCutOllama $root $executable
    Check ($selected -eq 11436 -and $script:starts -eq $before) 'Owned persisted port is reused even after preferred port becomes free'
    $script:busy[11435]=91
    $selected=Start-PeakCutOllama $root $executable -AvoidPort 11436
    Check ($selected -eq 11437) 'Application port is excluded from allocation'
    $marker=Read-PeakCutJson (Join-Path $root 'ollama-runtime.json')
    $script:processes[[int]$marker.process_id].started_ticks='reused-process-id'
    $selected=Start-PeakCutOllama $root $executable
    Check ($selected -eq 11438 -and $script:stops.Count -eq 0) 'PID reuse does not authorize adopting or stopping an existing listener'
    $alias=Join-Path $root 'ollama-link.exe'
    New-Item -ItemType SymbolicLink -Path $alias -Target $executable | Out-Null
    Check ((Resolve-PeakCutExecutable $alias) -eq $executable) 'Executable link resolves to the actual binary'
    $marker=Read-PeakCutJson (Join-Path $root 'ollama-runtime.json');$marker.executable=$alias
    Write-PeakCutUtf8 (Join-Path $root 'ollama-runtime.json') ($marker|ConvertTo-Json)
    $before=$script:starts;$selected=Start-PeakCutOllama $root $alias
    Check ($selected -eq 11438 -and $script:starts -eq $before) 'Older link-based owner marker is recognized with strict PID and start-time checks'
    $ai=Join-Path $root 'ai.json'
    Write-PeakCutUtf8 $ai (@{provider='ollama';models=@('gemma3:4b');base_url='http://127.0.0.1:11435/v1';key='FAKE-PRIVATE';extra='keep'}|ConvertTo-Json)
    Update-PeakCutManagedAIAddress $root @(11435,11436) 11438
    $saved=Read-PeakCutJson $ai
    Check ($saved.base_url -eq 'http://127.0.0.1:11438/v1' -and $saved.models[0] -eq 'gemma3:4b' -and $saved.key -eq 'FAKE-PRIVATE' -and $saved.extra -eq 'keep') 'Saved managed AI address moves while models, key and other fields are preserved'
    foreach($address in @('http://127.0.0.1:11434/v1','https://other.example/v1','http://127.0.0.1:11440/v1')) {
        Write-PeakCutUtf8 $ai (@{provider='ollama';models=@('custom');base_url=$address}|ConvertTo-Json)
        Update-PeakCutManagedAIAddress $root @(11435) 11438
        Check ((Read-PeakCutJson $ai).base_url -eq $address) 'Unrelated AI endpoint is preserved'
    }
    for($n=11435;$n -le 11499;$n++){$script:busy[$n]=91}
    $refused=$false;try{Start-PeakCutOllama $root $executable -AvoidPort 11438|Out-Null}catch{$refused=$true}
    Check ($refused -and $script:stops.Count -eq 0) 'Exhausted port range fails without stopping existing processes'
    Write-Host 'Ollama conflict/reuse/settings tests passed (process and network boundaries mocked)'
} finally {Remove-Item -LiteralPath $root -Recurse -Force}
