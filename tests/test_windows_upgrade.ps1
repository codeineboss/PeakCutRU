param([string]$Root = (Join-Path $PSScriptRoot '..'))
$ErrorActionPreference='Stop'
$Root=[IO.Path]::GetFullPath($Root)
. (Join-Path $Root 'tools/ru_common.ps1')
function Check([bool]$Condition,[string]$Name) {if(-not $Condition){throw "FAILED: $Name"};Write-Host "PASS $Name"}
$testRoot=Join-Path ([IO.Path]::GetTempPath()) ('pc-upgrade-test-'+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory $testRoot | Out-Null
try {
    $git=(Get-Command git).Source
    $source=Join-Path $testRoot 'fixture.git';$base='9bfd8818ed2399b580c5a0d499a5288d94afe7b9'
    Invoke-PeakCutChecked $git @('clone','--quiet','--bare','--shared',$Root,$source)
    Invoke-PeakCutChecked $git @('--git-dir',$source,'update-ref','refs/heads/fixture-upstream',$base)
    Invoke-PeakCutChecked $git @('--git-dir',$source,'symbolic-ref','HEAD','refs/heads/fixture-upstream')
    $patch=Join-Path $Root 'peakcut-ru.patch';$previous=Join-Path $Root 'previous-ru.patch';$delta=Join-Path $Root 'upgrade-ru.patch'
    $previous012=Join-Path $Root 'previous-v012-ru.patch';$delta012=Join-Path $Root 'upgrade-v012-ru.patch'
    $previous013=Join-Path $Root 'previous-v013-ru.patch';$delta013=Join-Path $Root 'upgrade-v013-ru.patch'
    $previous020=Join-Path $Root 'previous-v020-ru.patch';$delta020=Join-Path $Root 'upgrade-v020-ru.patch'
    $previous021=Join-Path $Root 'previous-v021-ru.patch';$delta021=Join-Path $Root 'upgrade-v021-ru.patch'
    $previous022=Join-Path $Root 'previous-v022-ru.patch';$delta022=Join-Path $Root 'upgrade-v022-ru.patch'
    $previous030=Join-Path $Root 'previous-v030-ru.patch';$delta030=Join-Path $Root 'upgrade-v030-ru.patch'
    $previous031=Join-Path $Root 'previous-v031-ru.patch';$delta031=Join-Path $Root 'upgrade-v031-ru.patch'
    $previous040=Join-Path $Root 'previous-v040-ru.patch';$delta040=Join-Path $Root 'upgrade-v040-ru.patch'
    $previous050=Join-Path $Root 'previous-v050-ru.patch';$delta050=Join-Path $Root 'upgrade-v050-ru.patch'
    $previous060=Join-Path $Root 'previous-v060-ru.patch';$delta060=Join-Path $Root 'upgrade-v060-ru.patch'
    $previous070=Join-Path $Root 'previous-v070-ru.patch';$delta070=Join-Path $Root 'upgrade-v070-ru.patch'
    $previousPatches=@($previous,$previous012,$previous013,$previous020,$previous021,$previous022,$previous030,$previous031,$previous040,$previous050,$previous060,$previous070);$deltas=@($delta,$delta012,$delta013,$delta020,$delta021,$delta022,$delta030,$delta031,$delta040,$delta050,$delta060,$delta070)
    $fresh=Join-Path $testRoot 'fresh'
    Check ((Initialize-PeakCutCheckout $git $fresh $source $base $patch $previousPatches $deltas) -eq 'applied') 'Fresh installation receives latest full patch'
    Check ((Initialize-PeakCutCheckout $git $fresh $source $base $patch $previousPatches $deltas) -eq 'already-applied') 'Repeated latest installation is idempotent'
    $old=Join-Path $testRoot 'old'
    Initialize-PeakCutCheckout $git $old $source $base $previous | Out-Null
    $personal=Join-Path $old 'README.md';[IO.File]::AppendAllText($personal,"`nMy personal note`n")
    $before=[IO.File]::ReadAllText($personal)
    Check ((Initialize-PeakCutCheckout $git $old $source $base $patch $previousPatches $deltas) -eq 'upgraded') 'Previous frozen build is upgraded without reset'
    Check ([IO.File]::ReadAllText($personal) -eq $before) 'Unrelated personal edit survives upgrade'
    foreach($name in @('ru_common.ps1','start_ru.ps1','install_ru.ps1')) {
        Check ((Get-FileHash (Join-Path $old "tools/$name")).Hash -eq (Get-FileHash (Join-Path $Root "tools/$name")).Hash) "Installed $name matches fixed script"
    }
    Check ((Initialize-PeakCutCheckout $git $old $source $base $patch $previousPatches $deltas) -eq 'already-applied') 'Repeating upgraded installation does not apply twice'
    $from012=Join-Path $testRoot 'from012'
    Initialize-PeakCutCheckout $git $from012 $source $base $previous012 | Out-Null
    Check ((Initialize-PeakCutCheckout $git $from012 $source $base $patch $previousPatches $deltas) -eq 'upgraded') 'Version 0.1.2 upgrades through its matching delta'
    Check ((Get-FileHash (Join-Path $from012 'tests/test_russian_profile.py')).Hash -eq (Get-FileHash (Join-Path $Root 'tests/test_russian_profile.py')).Hash) 'Upgraded test includes database cleanup'
    Check ((Initialize-PeakCutCheckout $git $from012 $source $base $patch $previousPatches $deltas) -eq 'already-applied') 'Repeated 0.1.2 upgrade is idempotent'
    $from013=Join-Path $testRoot 'from013'
    Initialize-PeakCutCheckout $git $from013 $source $base $previous013 | Out-Null
    $data=Join-Path $from013 'data';New-Item -ItemType Directory $data|Out-Null
    [IO.File]::WriteAllText((Join-Path $data 'keep.txt'),'Existing clips and settings fixture')
    Check ((Initialize-PeakCutCheckout $git $from013 $source $base $patch $previousPatches $deltas) -eq 'upgraded') 'Version 0.1.3 receives Reliability update'
    Check ((Get-FileHash (Join-Path $from013 'web/index.html')).Hash -eq (Get-FileHash (Join-Path $Root 'web/index.html')).Hash) 'Updated Russian UI matches release'
    Check ((Get-FileHash (Join-Path $from013 'studio/server.py')).Hash -eq (Get-FileHash (Join-Path $Root 'studio/server.py')).Hash) 'Upgrade installs current download handling'
    Check ([IO.File]::ReadAllText((Join-Path $data 'keep.txt')) -eq 'Existing clips and settings fixture') 'Existing data survives Reliability update'
    Check ((Initialize-PeakCutCheckout $git $from013 $source $base $patch $previousPatches $deltas) -eq 'already-applied') 'Repeated Reliability update is idempotent'
    $from020=Join-Path $testRoot 'from020'
    Initialize-PeakCutCheckout $git $from020 $source $base $previous020 | Out-Null
    Check ((Initialize-PeakCutCheckout $git $from020 $source $base $patch $previousPatches $deltas) -eq 'upgraded') 'Version 0.2.0 receives the reliability update'
    foreach($name in @('studio/facecam.py','studio/server.py','web/index.html')) {
        Check ((Get-FileHash (Join-Path $from020 $name)).Hash -eq (Get-FileHash (Join-Path $Root $name)).Hash) "Upgraded $name matches this release"
    }
    Check ((Initialize-PeakCutCheckout $git $from020 $source $base $patch $previousPatches $deltas) -eq 'already-applied') 'Repeated 0.2.0 upgrade is idempotent'
    $from021=Join-Path $testRoot 'from021'
    Initialize-PeakCutCheckout $git $from021 $source $base $previous021 | Out-Null
    Check ((Initialize-PeakCutCheckout $git $from021 $source $base $patch $previousPatches $deltas) -eq 'upgraded') 'Version 0.2.1 receives notifications, player and ranking fixes'
    foreach($name in @('studio/alerts.py','studio/notices.py','studio/jobs.py','web/index.html')) {
        Check ((Get-FileHash (Join-Path $from021 $name)).Hash -eq (Get-FileHash (Join-Path $Root $name)).Hash) "Upgraded $name matches this release"
    }
    Check ((Initialize-PeakCutCheckout $git $from021 $source $base $patch $previousPatches $deltas) -eq 'already-applied') 'Repeated 0.2.1 upgrade is idempotent'
    $from022=Join-Path $testRoot 'from022'
    Initialize-PeakCutCheckout $git $from022 $source $base $previous022 | Out-Null
    $savedData=Join-Path $from022 'data';New-Item -ItemType Directory $savedData | Out-Null
    $privateFiles=@{'ai.json'='{"models":["gemma3:4b"],"key":"private-fixture"}';'keep.mp4'='existing clip bytes fixture';'creators.json'='[{"name":"saved-streamer"}]'}
    foreach($name in $privateFiles.Keys){[IO.File]::WriteAllText((Join-Path $savedData $name),$privateFiles[$name])}
    [IO.File]::WriteAllText((Join-Path $from022 '.env'),"PEAKCUT_DATA=custom-data`nPEAKCUT_AI_MODELS=gemma3:4b`n")
    $envHash=(Get-FileHash (Join-Path $from022 '.env')).Hash
    Check ((Initialize-PeakCutCheckout $git $from022 $source $base $patch $previousPatches $deltas) -eq 'upgraded') 'Version 0.2.2 receives profile and multimodal selection update'
    foreach($name in @('studio/brain.py','studio/jobs.py','studio/live.py','web/index.html','tools/install_ru.ps1')) {
        Check ((Get-FileHash (Join-Path $from022 $name)).Hash -eq (Get-FileHash (Join-Path $Root $name)).Hash) "Upgraded $name matches this release"
    }
    foreach($name in $privateFiles.Keys){Check ([IO.File]::ReadAllText((Join-Path $savedData $name)) -eq $privateFiles[$name]) "Saved data $name survives 0.2.2 upgrade"}
    Check ((Get-FileHash (Join-Path $from022 '.env')).Hash -eq $envHash) 'Existing environment and model settings survive 0.2.2 upgrade'
    Check ((Initialize-PeakCutCheckout $git $from022 $source $base $patch $previousPatches $deltas) -eq 'already-applied') 'Repeated 0.2.2 upgrade is idempotent'
    $from030=Join-Path $testRoot 'from030'
    Initialize-PeakCutCheckout $git $from030 $source $base $previous030 | Out-Null
    $data030=Join-Path $from030 'data';New-Item -ItemType Directory $data030 | Out-Null
    $saved030=@{
        '.env'="PEAKCUT_DATA=data`nPEAKCUT_LANG=ru`nPEAKCUT_AI_MODELS=gemma3:4b`n";
        'storage.json'='{"data":"data"}';
        'data/ai.json'='{"models":["gemma3:4b"],"key":"private-asr-fixture"}';
        'data/keep.mp4'='existing clip bytes fixture';
        'data/app.db'='existing database bytes fixture';
        'data/creators.json'='[{"name":"saved-streamer"}]'
    }
    foreach($name in $saved030.Keys){[IO.File]::WriteAllText((Join-Path $from030 $name),$saved030[$name])}
    $personal030=Join-Path $from030 'README.md';[IO.File]::AppendAllText($personal030,"`nMy 0.3.0 personal note`n")
    $personalHash030=(Get-FileHash $personal030).Hash
    Check ((Initialize-PeakCutCheckout $git $from030 $source $base $patch $previousPatches $deltas) -eq 'upgraded') 'Version 0.3.0 receives the Russian ASR repair'
    foreach($name in @('studio/transcribe.py','tools/install_ru.ps1')) {
        Check ((Get-FileHash (Join-Path $from030 $name)).Hash -eq (Get-FileHash (Join-Path $Root $name)).Hash) "ASR upgrade installs current $name"
    }
    foreach($name in $saved030.Keys){Check ([IO.File]::ReadAllText((Join-Path $from030 $name)) -eq $saved030[$name]) "Saved $name survives 0.3.0 upgrade"}
    Check ((Get-FileHash $personal030).Hash -eq $personalHash030) 'Unrelated personal edit survives 0.3.0 upgrade'
    Check ((Initialize-PeakCutCheckout $git $from030 $source $base $patch $previousPatches $deltas) -eq 'already-applied') 'Repeated 0.3.0 upgrade is idempotent'
    $edited030=Join-Path $testRoot 'edited030'
    Initialize-PeakCutCheckout $git $edited030 $source $base $previous030 | Out-Null
    [IO.File]::AppendAllText((Join-Path $edited030 'studio/transcribe.py'),"`n# Personal speech customization`n")
    $hashes030=@{};foreach($file in Get-ChildItem -LiteralPath $edited030 -File -Recurse | Where-Object FullName -notmatch '[\\/]\.git[\\/]'){
        $hashes030[$file.FullName]=(Get-FileHash -LiteralPath $file.FullName).Hash
    }
    $refused030=$false;try{Initialize-PeakCutCheckout $git $edited030 $source $base $patch $previousPatches $deltas|Out-Null}catch{$refused030=$true}
    Check $refused030 'Edited 0.3.0 speech implementation is refused without overwriting it'
    $unchanged030=$true;foreach($name in $hashes030.Keys){if((Get-FileHash -LiteralPath $name).Hash -ne $hashes030[$name]){$unchanged030=$false}}
    Check $unchanged030 'Refused ASR upgrade does not partially alter checkout files'
    $from031=Join-Path $testRoot 'from031'
    Initialize-PeakCutCheckout $git $from031 $source $base $previous031 | Out-Null
    foreach($folder in @('data/clips','data/sources','data/ollama')){New-Item -ItemType Directory (Join-Path $from031 $folder) -Force | Out-Null}
    $saved031=@{
        '.env'="PEAKCUT_DATA=data`nPEAKCUT_LANG=ru`nPEAKCUT_AI_MODELS=gemma3:4b`n";
        'storage.json'='{"data":"data"}';
        'data/ai.json'='{"models":["gemma3:4b"],"key":"private-editor-fixture"}';
        'data/creators.json'='[{"name":"saved-streamer","lang":"ru"}]'
    }
    foreach($name in $saved031.Keys){[IO.File]::WriteAllText((Join-Path $from031 $name),$saved031[$name])}
    $binary031=@{
        'data/clips/existing.mp4'=[byte[]]@(0,255,1,128,16,32,64,0);
        'data/sources/original.mp4'=[byte[]]@(255,0,128,127,2,3,5,8,13,21);
        'data/app.db'=[byte[]]@(83,81,76,105,116,101,0,255,128);
        'data/ollama/model-cache'=[byte[]]@(1,2,0,255,128,64)
    }
    $binaryHashes031=@{};foreach($name in $binary031.Keys){
        [IO.File]::WriteAllBytes((Join-Path $from031 $name),$binary031[$name])
        $binaryHashes031[$name]=(Get-FileHash (Join-Path $from031 $name)).Hash
    }
    $personal031=Join-Path $from031 'README.md';[IO.File]::AppendAllText($personal031,"`nMy 0.3.1 personal note`n")
    $personalHash031=(Get-FileHash $personal031).Hash
    Check ((Initialize-PeakCutCheckout $git $from031 $source $base $patch $previousPatches $deltas) -eq 'upgraded') 'Version 0.3.1 receives VOD clips and manual timeline editing'
    foreach($name in @('studio/jobs.py','studio/server.py','web/index.html','tools/install_ru.ps1')) {
        Check ((Get-FileHash (Join-Path $from031 $name)).Hash -eq (Get-FileHash (Join-Path $Root $name)).Hash) "Timeline upgrade installs current $name"
    }
    foreach($name in $saved031.Keys){Check ([IO.File]::ReadAllText((Join-Path $from031 $name)) -eq $saved031[$name]) "Saved $name survives 0.3.1 upgrade"}
    foreach($name in $binaryHashes031.Keys){Check ((Get-FileHash (Join-Path $from031 $name)).Hash -eq $binaryHashes031[$name]) "Existing binary $name survives 0.3.1 upgrade byte for byte"}
    Check ((Get-FileHash $personal031).Hash -eq $personalHash031) 'Unrelated personal edit survives 0.3.1 upgrade'
    Check ((Initialize-PeakCutCheckout $git $from031 $source $base $patch $previousPatches $deltas) -eq 'already-applied') 'Repeated 0.3.1 upgrade is idempotent'
    $edited031=Join-Path $testRoot 'edited031'
    Initialize-PeakCutCheckout $git $edited031 $source $base $previous031 | Out-Null
    foreach($folder in @('data/clips','data/sources','data/ollama')){New-Item -ItemType Directory (Join-Path $edited031 $folder) -Force | Out-Null}
    foreach($name in $saved031.Keys){[IO.File]::WriteAllText((Join-Path $edited031 $name),$saved031[$name])}
    foreach($name in $binary031.Keys){[IO.File]::WriteAllBytes((Join-Path $edited031 $name),$binary031[$name])}
    [IO.File]::AppendAllText((Join-Path $edited031 'studio/jobs.py'),"`n# Personal clip-selection customization`n")
    $hashes031=@{};foreach($file in Get-ChildItem -LiteralPath $edited031 -File -Recurse -Force | Where-Object FullName -notmatch '[\\/]\.git[\\/]'){
        $hashes031[$file.FullName]=(Get-FileHash -LiteralPath $file.FullName).Hash
    }
    $indexEntries031=Assert-PeakCutGit $git @('-C',$edited031,'ls-files','--stage')
    $refused031=$false;try{Initialize-PeakCutCheckout $git $edited031 $source $base $patch $previousPatches $deltas|Out-Null}catch{$refused031=$true}
    Check $refused031 'Edited 0.3.1 clip implementation is refused without overwriting it'
    $afterFiles031=@(Get-ChildItem -LiteralPath $edited031 -File -Recurse -Force | Where-Object FullName -notmatch '[\\/]\.git[\\/]')
    $unchanged031=$afterFiles031.Count -eq $hashes031.Count
    foreach($file in $afterFiles031){if(-not $hashes031.ContainsKey($file.FullName) -or (Get-FileHash -LiteralPath $file.FullName).Hash -ne $hashes031[$file.FullName]){$unchanged031=$false}}
    Check $unchanged031 'Refused timeline upgrade retains every checkout file byte for byte'
    Check ((Assert-PeakCutGit $git @('-C',$edited031,'ls-files','--stage')) -eq $indexEntries031) 'Refused timeline upgrade retains all original staged file contents'
    $from040=Join-Path $testRoot 'from040'
    Initialize-PeakCutCheckout $git $from040 $source $base $previous040 | Out-Null
    foreach($folder in @('data/clips','data/sources','data/ollama')){New-Item -ItemType Directory (Join-Path $from040 $folder) -Force | Out-Null}
    $saved040=@{
        '.env'="PEAKCUT_DATA=data`nPEAKCUT_LANG=ru`nPEAKCUT_AI_MODELS=gemma3:4b`n";
        'storage.json'='{"data":"data"}';
        'data/ai.json'='{"models":["gemma3:4b"],"key":"private-visual-fixture"}';
        'data/creators.json'='[{"name":"saved-streamer","lang":"ru"}]'
    }
    foreach($name in $saved040.Keys){[IO.File]::WriteAllText((Join-Path $from040 $name),$saved040[$name])}
    $binary040=@{
        'data/clips/existing.mp4'=[byte[]]@(0,255,1,128,16,32,64,0);
        'data/sources/original.mp4'=[byte[]]@(255,0,128,127,2,3,5,8,13,21);
        'data/app.db'=[byte[]]@(83,81,76,105,116,101,0,255,128);
        'data/ollama/model-cache'=[byte[]]@(1,2,0,255,128,64)
    }
    $binaryHashes040=@{};foreach($name in $binary040.Keys){
        [IO.File]::WriteAllBytes((Join-Path $from040 $name),$binary040[$name])
        $binaryHashes040[$name]=(Get-FileHash (Join-Path $from040 $name)).Hash
    }
    $personal040=Join-Path $from040 'README.md';[IO.File]::AppendAllText($personal040,"`nMy 0.4.0 personal note`n")
    $personalHash040=(Get-FileHash $personal040).Hash
    Check ((Initialize-PeakCutCheckout $git $from040 $source $base $patch $previousPatches $deltas) -eq 'upgraded') 'Version 0.4.0 receives visual search'
    foreach($name in @('studio/server.py','web/index.html','tools/install_ru.ps1')) {
        Check ((Get-FileHash (Join-Path $from040 $name)).Hash -eq (Get-FileHash (Join-Path $Root $name)).Hash) "Visual search upgrade installs current $name"
    }
    foreach($name in $saved040.Keys){Check ([IO.File]::ReadAllText((Join-Path $from040 $name)) -eq $saved040[$name]) "Saved $name survives 0.4.0 upgrade"}
    foreach($name in $binaryHashes040.Keys){Check ((Get-FileHash (Join-Path $from040 $name)).Hash -eq $binaryHashes040[$name]) "Existing binary $name survives 0.4.0 upgrade byte for byte"}
    Check ((Get-FileHash $personal040).Hash -eq $personalHash040) 'Unrelated personal edit survives 0.4.0 upgrade'
    Check ((Initialize-PeakCutCheckout $git $from040 $source $base $patch $previousPatches $deltas) -eq 'already-applied') 'Repeated 0.4.0 upgrade is idempotent'
    $edited040=Join-Path $testRoot 'edited040'
    Initialize-PeakCutCheckout $git $edited040 $source $base $previous040 | Out-Null
    foreach($folder in @('data/clips','data/sources','data/ollama')){New-Item -ItemType Directory (Join-Path $edited040 $folder) -Force | Out-Null}
    foreach($name in $saved040.Keys){[IO.File]::WriteAllText((Join-Path $edited040 $name),$saved040[$name])}
    foreach($name in $binary040.Keys){[IO.File]::WriteAllBytes((Join-Path $edited040 $name),$binary040[$name])}
    [IO.File]::AppendAllText((Join-Path $edited040 'tools/install_ru.ps1'),"`n# Personal installer customization`n")
    $hashes040=@{};foreach($file in Get-ChildItem -LiteralPath $edited040 -File -Recurse -Force | Where-Object FullName -notmatch '[\\/]\.git[\\/]'){
        $hashes040[$file.FullName]=(Get-FileHash -LiteralPath $file.FullName).Hash
    }
    $indexEntries040=Assert-PeakCutGit $git @('-C',$edited040,'ls-files','--stage')
    $refused040=$false;try{Initialize-PeakCutCheckout $git $edited040 $source $base $patch $previousPatches $deltas|Out-Null}catch{$refused040=$true}
    Check $refused040 'Edited 0.4.0 installer is refused without overwriting it'
    $afterFiles040=@(Get-ChildItem -LiteralPath $edited040 -File -Recurse -Force | Where-Object FullName -notmatch '[\\/]\.git[\\/]')
    $unchanged040=$afterFiles040.Count -eq $hashes040.Count
    foreach($file in $afterFiles040){if(-not $hashes040.ContainsKey($file.FullName) -or (Get-FileHash -LiteralPath $file.FullName).Hash -ne $hashes040[$file.FullName]){$unchanged040=$false}}
    Check $unchanged040 'Refused visual search upgrade retains every checkout file byte for byte'
    Check ((Assert-PeakCutGit $git @('-C',$edited040,'ls-files','--stage')) -eq $indexEntries040) 'Refused visual search upgrade retains all original staged file contents'
    $from050=Join-Path $testRoot 'from050'
    Initialize-PeakCutCheckout $git $from050 $source $base $previous050 | Out-Null
    foreach($folder in @('data/clips','data/sources','data/ollama')){New-Item -ItemType Directory (Join-Path $from050 $folder) -Force | Out-Null}
    $saved050=@{
        '.env'="PEAKCUT_DATA=data`nPEAKCUT_LANG=ru`nPEAKCUT_AI_MODELS=gemma3:4b`n";
        'storage.json'='{"data":"data"}';
        'data/ai.json'='{"models":["gemma3:4b"],"key":"private-timeline-fixture"}';
        'data/creators.json'='[{"name":"saved-streamer","lang":"ru"}]'
    }
    foreach($name in $saved050.Keys){[IO.File]::WriteAllText((Join-Path $from050 $name),$saved050[$name])}
    $binary050=@{
        'data/clips/existing.mp4'=[byte[]]@(0,255,1,128,16,32,64,0);
        'data/sources/original.mp4'=[byte[]]@(255,0,128,127,2,3,5,8,13,21);
        'data/app.db'=[byte[]]@(83,81,76,105,116,101,0,255,128);
        'data/ollama/model-cache'=[byte[]]@(1,2,0,255,128,64)
    }
    $binaryHashes050=@{};foreach($name in $binary050.Keys){
        [IO.File]::WriteAllBytes((Join-Path $from050 $name),$binary050[$name])
        $binaryHashes050[$name]=(Get-FileHash (Join-Path $from050 $name)).Hash
    }
    $personal050=Join-Path $from050 'README.md';[IO.File]::AppendAllText($personal050,"`nMy 0.5.0 personal note`n")
    $personalHash050=(Get-FileHash $personal050).Hash
    Check ((Initialize-PeakCutCheckout $git $from050 $source $base $patch $previousPatches $deltas) -eq 'upgraded') 'Version 0.5.0 receives full-video timeline and clean exports'
    foreach($name in @('studio/server.py','studio/render.py','studio/templates.py','studio/style_preview.py','tests/test_style_previews.py','web/index.html','tools/install_ru.ps1')) {
        Check ((Get-FileHash (Join-Path $from050 $name)).Hash -eq (Get-FileHash (Join-Path $Root $name)).Hash) "Timeline upgrade installs current $name"
    }
    foreach($name in $saved050.Keys){Check ([IO.File]::ReadAllText((Join-Path $from050 $name)) -eq $saved050[$name]) "Saved $name survives 0.5.0 upgrade"}
    foreach($name in $binaryHashes050.Keys){Check ((Get-FileHash (Join-Path $from050 $name)).Hash -eq $binaryHashes050[$name]) "Existing binary $name survives 0.5.0 upgrade byte for byte"}
    Check ((Get-FileHash $personal050).Hash -eq $personalHash050) 'Unrelated personal edit survives 0.5.0 upgrade'
    Check ((Initialize-PeakCutCheckout $git $from050 $source $base $patch $previousPatches $deltas) -eq 'already-applied') 'Repeated 0.5.0 upgrade is idempotent'
    $edited050=Join-Path $testRoot 'edited050'
    Initialize-PeakCutCheckout $git $edited050 $source $base $previous050 | Out-Null
    foreach($folder in @('data/clips','data/sources','data/ollama')){New-Item -ItemType Directory (Join-Path $edited050 $folder) -Force | Out-Null}
    foreach($name in $saved050.Keys){[IO.File]::WriteAllText((Join-Path $edited050 $name),$saved050[$name])}
    foreach($name in $binary050.Keys){[IO.File]::WriteAllBytes((Join-Path $edited050 $name),$binary050[$name])}
    [IO.File]::AppendAllText((Join-Path $edited050 'web/index.html'),"`n<!-- Personal editor customization -->`n")
    $hashes050=@{};foreach($file in Get-ChildItem -LiteralPath $edited050 -File -Recurse -Force | Where-Object FullName -notmatch '[\\/]\.git[\\/]'){
        $hashes050[$file.FullName]=(Get-FileHash -LiteralPath $file.FullName).Hash
    }
    $indexEntries050=Assert-PeakCutGit $git @('-C',$edited050,'ls-files','--stage')
    $refused050=$false;try{Initialize-PeakCutCheckout $git $edited050 $source $base $patch $previousPatches $deltas|Out-Null}catch{$refused050=$true}
    Check $refused050 'Edited 0.5.0 editor is refused without overwriting it'
    $afterFiles050=@(Get-ChildItem -LiteralPath $edited050 -File -Recurse -Force | Where-Object FullName -notmatch '[\\/]\.git[\\/]')
    $unchanged050=$afterFiles050.Count -eq $hashes050.Count
    foreach($file in $afterFiles050){if(-not $hashes050.ContainsKey($file.FullName) -or (Get-FileHash -LiteralPath $file.FullName).Hash -ne $hashes050[$file.FullName]){$unchanged050=$false}}
    Check $unchanged050 'Refused full-video timeline and clean exports upgrade retains every checkout file byte for byte'
    Check ((Assert-PeakCutGit $git @('-C',$edited050,'ls-files','--stage')) -eq $indexEntries050) 'Refused full-video timeline and clean exports upgrade retains all original staged file contents'
    $from060=Join-Path $testRoot 'from060'
    Initialize-PeakCutCheckout $git $from060 $source $base $previous060 | Out-Null
    foreach($folder in @('data/clips','data/sources','data/ollama')){New-Item -ItemType Directory (Join-Path $from060 $folder) -Force | Out-Null}
    $saved060=@{
        '.env'="PEAKCUT_DATA=data`nPEAKCUT_LANG=ru`nPEAKCUT_AI_MODELS=gemma3:4b`n";
        'storage.json'='{"data":"data"}';
        'data/ai.json'='{"models":["gemma3:4b"],"key":"private-styles-fixture"}';
        'data/creators.json'='[{"name":"saved-streamer","lang":"ru"}]'
    }
    foreach($name in $saved060.Keys){[IO.File]::WriteAllText((Join-Path $from060 $name),$saved060[$name])}
    $binary060=@{
        'data/clips/existing.mp4'=[byte[]]@(0,255,1,128,16,32,64,0);
        'data/sources/original.mp4'=[byte[]]@(255,0,128,127,2,3,5,8,13,21);
        'data/app.db'=[byte[]]@(83,81,76,105,116,101,0,255,128);
        'data/ollama/model-cache'=[byte[]]@(1,2,0,255,128,64)
    }
    $binaryHashes060=@{};foreach($name in $binary060.Keys){
        [IO.File]::WriteAllBytes((Join-Path $from060 $name),$binary060[$name])
        $binaryHashes060[$name]=(Get-FileHash (Join-Path $from060 $name)).Hash
    }
    $personal060=Join-Path $from060 'README.md';[IO.File]::AppendAllText($personal060,"`nMy 0.6.0 personal note`n")
    $personalHash060=(Get-FileHash $personal060).Hash
    Check ((Initialize-PeakCutCheckout $git $from060 $source $base $patch $previousPatches $deltas) -eq 'upgraded') 'Version 0.6.0 receives clear style previews and source framing'
    foreach($name in @('studio/server.py','studio/render.py','studio/templates.py','studio/style_preview.py','tests/test_style_previews.py','web/index.html','tools/install_ru.ps1')) {
        Check ((Get-FileHash (Join-Path $from060 $name)).Hash -eq (Get-FileHash (Join-Path $Root $name)).Hash) "Styles upgrade installs current $name"
    }
    foreach($name in $saved060.Keys){Check ([IO.File]::ReadAllText((Join-Path $from060 $name)) -eq $saved060[$name]) "Saved $name survives 0.6.0 upgrade"}
    foreach($name in $binaryHashes060.Keys){Check ((Get-FileHash (Join-Path $from060 $name)).Hash -eq $binaryHashes060[$name]) "Existing binary $name survives 0.6.0 upgrade byte for byte"}
    Check ((Get-FileHash $personal060).Hash -eq $personalHash060) 'Unrelated personal edit survives 0.6.0 upgrade'
    Check ((Initialize-PeakCutCheckout $git $from060 $source $base $patch $previousPatches $deltas) -eq 'already-applied') 'Repeated 0.6.0 upgrade is idempotent'
    $edited060=Join-Path $testRoot 'edited060'
    Initialize-PeakCutCheckout $git $edited060 $source $base $previous060 | Out-Null
    foreach($folder in @('data/clips','data/sources','data/ollama')){New-Item -ItemType Directory (Join-Path $edited060 $folder) -Force | Out-Null}
    foreach($name in $saved060.Keys){[IO.File]::WriteAllText((Join-Path $edited060 $name),$saved060[$name])}
    foreach($name in $binary060.Keys){[IO.File]::WriteAllBytes((Join-Path $edited060 $name),$binary060[$name])}
    [IO.File]::AppendAllText((Join-Path $edited060 'web/index.html'),"`n<!-- Personal style editor customization -->`n")
    $hashes060=@{};foreach($file in Get-ChildItem -LiteralPath $edited060 -File -Recurse -Force | Where-Object FullName -notmatch '[\\/]\.git[\\/]'){
        $hashes060[$file.FullName]=(Get-FileHash -LiteralPath $file.FullName).Hash
    }
    $indexEntries060=Assert-PeakCutGit $git @('-C',$edited060,'ls-files','--stage')
    $refused060=$false;try{Initialize-PeakCutCheckout $git $edited060 $source $base $patch $previousPatches $deltas|Out-Null}catch{$refused060=$true}
    Check $refused060 'Edited 0.6.0 style editor is refused without overwriting it'
    $afterFiles060=@(Get-ChildItem -LiteralPath $edited060 -File -Recurse -Force | Where-Object FullName -notmatch '[\\/]\.git[\\/]')
    $unchanged060=$afterFiles060.Count -eq $hashes060.Count
    foreach($file in $afterFiles060){if(-not $hashes060.ContainsKey($file.FullName) -or (Get-FileHash -LiteralPath $file.FullName).Hash -ne $hashes060[$file.FullName]){$unchanged060=$false}}
    Check $unchanged060 'Refused clear style previews and source framing upgrade retains every checkout file byte for byte'
    Check ((Assert-PeakCutGit $git @('-C',$edited060,'ls-files','--stage')) -eq $indexEntries060) 'Refused clear style previews and source framing upgrade retains all original staged file contents'
    $from070=Join-Path $testRoot 'from070'
    Initialize-PeakCutCheckout $git $from070 $source $base $previous070 | Out-Null
    foreach($folder in @('data/clips','data/sources','data/ollama','data/users/fixture/secrets')){New-Item -ItemType Directory (Join-Path $from070 $folder) -Force | Out-Null}
    $saved070=@{
        'data/users/fixture/secrets/youtube-cookies.txt'='# Netscape HTTP Cookie File: synthetic preservation fixture';
        '.env'="PEAKCUT_DATA=data`nPEAKCUT_LANG=ru`nPEAKCUT_AI_MODELS=gemma3:4b`n";
        'storage.json'='{"data":"data"}';
        'data/ai.json'='{"models":["gemma3:4b"],"key":"private-styles-fixture"}';
        'data/creators.json'='[{"name":"saved-streamer","lang":"ru"}]'
    }
    foreach($name in $saved070.Keys){[IO.File]::WriteAllText((Join-Path $from070 $name),$saved070[$name])}
    $binary070=@{
        'data/clips/existing.mp4'=[byte[]]@(0,255,1,128,16,32,64,0);
        'data/sources/original.mp4'=[byte[]]@(255,0,128,127,2,3,5,8,13,21);
        'data/app.db'=[byte[]]@(83,81,76,105,116,101,0,255,128);
        'data/ollama/model-cache'=[byte[]]@(1,2,0,255,128,64)
    }
    $binaryHashes070=@{};foreach($name in $binary070.Keys){
        [IO.File]::WriteAllBytes((Join-Path $from070 $name),$binary070[$name])
        $binaryHashes070[$name]=(Get-FileHash (Join-Path $from070 $name)).Hash
    }
    $personal070=Join-Path $from070 'README.md';[IO.File]::AppendAllText($personal070,"`nMy 0.7.0 personal note`n")
    $personalHash070=(Get-FileHash $personal070).Hash
    Check ((Initialize-PeakCutCheckout $git $from070 $source $base $patch $previousPatches $deltas) -eq 'upgraded') 'Version 0.7.0 receives YouTube access'
    foreach($name in @('studio/youtube_access.py','studio/media.py','studio/preview.py','studio/safe.py','tests/test_youtube_access.py','studio/server.py','studio/render.py','studio/templates.py','studio/style_preview.py','tests/test_style_previews.py','web/index.html','tools/install_ru.ps1')) {
        Check ((Get-FileHash (Join-Path $from070 $name)).Hash -eq (Get-FileHash (Join-Path $Root $name)).Hash) "Styles upgrade installs current $name"
    }
    foreach($name in $saved070.Keys){Check ([IO.File]::ReadAllText((Join-Path $from070 $name)) -eq $saved070[$name]) "Saved $name survives 0.7.0 upgrade"}
    foreach($name in $binaryHashes070.Keys){Check ((Get-FileHash (Join-Path $from070 $name)).Hash -eq $binaryHashes070[$name]) "Existing binary $name survives 0.7.0 upgrade byte for byte"}
    Check ((Get-FileHash $personal070).Hash -eq $personalHash070) 'Unrelated personal edit survives 0.7.0 upgrade'
    Check ((Initialize-PeakCutCheckout $git $from070 $source $base $patch $previousPatches $deltas) -eq 'already-applied') 'Repeated 0.7.0 upgrade is idempotent'
    $edited070=Join-Path $testRoot 'edited070'
    Initialize-PeakCutCheckout $git $edited070 $source $base $previous070 | Out-Null
    foreach($folder in @('data/clips','data/sources','data/ollama','data/users/fixture/secrets')){New-Item -ItemType Directory (Join-Path $edited070 $folder) -Force | Out-Null}
    foreach($name in $saved070.Keys){[IO.File]::WriteAllText((Join-Path $edited070 $name),$saved070[$name])}
    foreach($name in $binary070.Keys){[IO.File]::WriteAllBytes((Join-Path $edited070 $name),$binary070[$name])}
    [IO.File]::AppendAllText((Join-Path $edited070 'web/index.html'),"`n<!-- Personal style editor customization -->`n")
    $hashes070=@{};foreach($file in Get-ChildItem -LiteralPath $edited070 -File -Recurse -Force | Where-Object FullName -notmatch '[\\/]\.git[\\/]'){
        $hashes070[$file.FullName]=(Get-FileHash -LiteralPath $file.FullName).Hash
    }
    $indexEntries070=Assert-PeakCutGit $git @('-C',$edited070,'ls-files','--stage')
    $refused070=$false;try{Initialize-PeakCutCheckout $git $edited070 $source $base $patch $previousPatches $deltas|Out-Null}catch{$refused070=$true}
    Check $refused070 'Edited 0.7.0 style editor is refused without overwriting it'
    $afterFiles070=@(Get-ChildItem -LiteralPath $edited070 -File -Recurse -Force | Where-Object FullName -notmatch '[\\/]\.git[\\/]')
    $unchanged070=$afterFiles070.Count -eq $hashes070.Count
    foreach($file in $afterFiles070){if(-not $hashes070.ContainsKey($file.FullName) -or (Get-FileHash -LiteralPath $file.FullName).Hash -ne $hashes070[$file.FullName]){$unchanged070=$false}}
    Check $unchanged070 'Refused YouTube access upgrade retains every checkout file byte for byte'
    Check ((Assert-PeakCutGit $git @('-C',$edited070,'ls-files','--stage')) -eq $indexEntries070) 'Refused YouTube access upgrade retains all original staged file contents'
    $edited=Join-Path $testRoot 'edited';Initialize-PeakCutCheckout $git $edited $source $base $previous | Out-Null
    $target=Join-Path $edited 'tools/start_ru.ps1';[IO.File]::AppendAllText($target,"`n# Personal launcher edit`n")
    $hashes=@{};foreach($name in @('ru_common.ps1','start_ru.ps1','install_ru.ps1')){$hashes[$name]=(Get-FileHash (Join-Path $edited "tools/$name")).Hash}
    $refused=$false;try{Initialize-PeakCutCheckout $git $edited $source $base $patch $previousPatches $deltas|Out-Null}catch{$refused=$true}
    Check $refused 'Changed launcher is refused without overwriting it'
    foreach($name in $hashes.Keys){Check ((Get-FileHash (Join-Path $edited "tools/$name")).Hash -eq $hashes[$name]) 'Refused upgrade did not partially alter scripts'}
    Write-Host 'Real Git full-patch and migration tests passed'
} finally {Remove-Item -LiteralPath $testRoot -Recurse -Force}
