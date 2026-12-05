param([string]$Root = (Join-Path $PSScriptRoot '..'))
$ErrorActionPreference = 'Stop'
function Check([bool]$Condition, [string]$Name) {
    if (-not $Condition) { throw "FAILED: $Name" }
    Write-Host "PASS $Name"
}

# Exercise the launcher's actual optional-model block without installing software.
$tokens = $null; $errors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile((Join-Path $Root 'tools/start_ru.ps1'), [ref]$tokens, [ref]$errors)
Check ($errors.Count -eq 0) 'The launcher parses without errors'
$block = $ast.Find({ param($node)
    $node -is [Management.Automation.Language.TryStatementAst] -and
    $node.Body.Statements[0] -is [Management.Automation.Language.AssignmentStatementAst] -and
    $node.Body.Statements[0].Left.Extent.Text -eq '$visionModel'
}, $true)
Check ($null -ne $block) 'The optional image-model setup block is present'
$setup = [scriptblock]::Create($block.Extent.Text)
$ollamaExecutable = 'fixture-ollama'
$saved = $null; $rejectPull = $false; $pulls = @(); $warnings = @()
function Read-PeakCutJson($Path) { return $script:saved }
function Invoke-PeakCutChecked($Program, $CommandArgs) {
    $script:pulls += ,@($Program, @($CommandArgs))
    if ($script:rejectPull) { throw 'Unsupported architecture; private diagnostic must not appear in warning' }
}
function Write-Warning($Message) { $script:warnings += [string]$Message }
$oldData = $env:PEAKCUT_DATA; $oldModel = $env:PEAKCUT_VISION_MODEL
try {
    $env:PEAKCUT_DATA = 'fixture-data'; $env:PEAKCUT_VISION_MODEL = 'qwen3.5:0.8b'
    . $setup
    Check ($pulls.Count -eq 1 -and $pulls[0][1][1] -eq 'qwen3.5:0.8b' -and $warnings.Count -eq 0) 'The configured local image model is installed'
    $pulls = @(); $warnings = @(); $rejectPull = $true
    . $setup
    $continued = $true
    Check ($continued -and $pulls.Count -eq 1 -and $warnings.Count -eq 1) 'An old Ollama image-model failure allows speech setup to continue'
    Check ($warnings[0] -match 'Обновите Ollama' -and $warnings[0] -notmatch 'private diagnostic') 'The warning gives a fix without copying private diagnostics'
    Check ($env:PEAKCUT_VISION_MODEL -eq 'qwen3.5:0.8b') 'A failed image install does not silently change the selected model'
    $pulls = @(); $warnings = @(); $rejectPull = $false; $saved = @{vision_model='qwen3-vl:2b'}
    . $setup
    Check ($pulls.Count -eq 1 -and $pulls[0][1][1] -eq 'qwen3-vl:2b') 'A saved image model takes priority over the default'
    $pulls = @(); $warnings = @(); $saved = @{vision_model='gemma3:4b'}
    . $setup
    Check ($pulls.Count -eq 0 -and $warnings.Count -eq 0) 'Gemma is not pulled twice when it is also the image choice'
    foreach ($invalid in @('qwen:cloud', 'qwen:cloud-q8', 'library/cloud/model', 'bad model')) {
        $pulls = @(); $warnings = @(); $saved = @{vision_model=$invalid}
        . $setup
        Check ($pulls.Count -eq 0 -and $warnings.Count -eq 1) "Invalid or cloud image choice is skipped safely: $invalid"
    }
} finally {
    $env:PEAKCUT_DATA = $oldData; $env:PEAKCUT_VISION_MODEL = $oldModel
}

# The pinned text recommendation is optional on older Ollama; Gemma was pulled first.
$textBlock = $ast.Find({ param($node)
    $node -is [Management.Automation.Language.TryStatementAst] -and
    $node.Body.Statements[0] -is [Management.Automation.Language.AssignmentStatementAst] -and
    $node.Body.Statements[0].Left.Extent.Text -eq '$textModel'
}, $true)
Check ($null -ne $textBlock) 'The optional recommended text-model setup block is present'
$textSetup = [scriptblock]::Create($textBlock.Extent.Text)
$pulls = @(); $warnings = @(); $rejectPull = $false
. $textSetup
Check ($pulls.Count -eq 1 -and $pulls[0][1][1] -eq 'qwen3.5:4b') 'Setup pulls the pinned Qwen 4B text model'
$pulls = @(); $warnings = @(); $rejectPull = $true
. $textSetup
Check ($pulls.Count -eq 1 -and $warnings.Count -eq 1 -and $warnings[0] -match 'Обновите Ollama' -and $warnings[0] -notmatch 'private diagnostic') 'An unsupported text model gives an actionable warning and allows fallback setup'
$launcher = [IO.File]::ReadAllText((Join-Path $Root 'tools/start_ru.ps1'))
Check ($launcher.IndexOf("@('pull', 'gemma3:4b')") -lt $textBlock.Extent.StartOffset) 'The mandatory Gemma fallback is installed before optional Qwen'
