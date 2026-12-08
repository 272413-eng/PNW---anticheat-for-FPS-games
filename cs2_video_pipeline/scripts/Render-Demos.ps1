param(
    [ValidateSet('Plan','Run','Status','Verify','Cleanup','GrantStatus','GrantRun','GrantStop','GrantReport','GrantPackage')]
    [string]$Action = 'Plan',
    [string[]]$InputPath,
    [string]$Config,
    [ValidateSet('1280x720','1920x1080')] [string]$Resolution,
    [ValidateSet(30,60)] [int]$Fps,
    [switch]$Background,
    [switch]$Download,
    [switch]$PrepareOnly,
    [switch]$Deep,
    [ValidateRange(10,45)]
    [int]$ProbeSeconds,
    [string]$SteamUser,
    [string]$ClientRoot,
    [switch]$Apply,
    [switch]$DiscardUnencoded
)
$ErrorActionPreference = 'Stop'
$pipelineRoot = Split-Path -Parent $PSScriptRoot
$pipelinePython = Join-Path $pipelineRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pipelinePython)) {
    throw 'Brak środowiska Python w .venv. Instrukcja: docs/render-pipeline.md'
}
if (($Resolution -or $Fps) -and $Action -notin @('Plan','Run')) {
    throw 'Parametry nagrywania dotycza tylko Plan i Run.'
}
if ($Action.StartsWith('Grant')) {
    $grantArguments=@('-NoProfile','-File',(Join-Path $PSScriptRoot 'Render-Grant.ps1'),'-Action',$Action.Substring(5))
    if ($Background) { $grantArguments+='-Background' }
    & powershell.exe @grantArguments
    exit $LASTEXITCODE
}
if ($Action -eq 'Cleanup') {
    if (-not $ClientRoot) { throw 'Dla Cleanup podaj -ClientRoot archiwalnej gry. Domyslnie jest to tylko plan; -Apply usuwa zakwalifikowane klatki.' }
    $cleanupArguments=@('-m','pnw.render_cleanup',$(if ($Apply) {'apply'} else {'plan'}),'--client-root',$ClientRoot)
    if ($DiscardUnencoded) { $cleanupArguments+='--discard-unencoded' }
    Push-Location -LiteralPath $pipelineRoot
    try { & $pipelinePython @cleanupArguments; $cleanupCode=$LASTEXITCODE }
    finally { Pop-Location }
    exit $cleanupCode
}
if ($Action -ne 'Status' -and -not $InputPath) {
    throw 'Podaj -InputPath z plikiem DEM lub katalogiem. Dla Verify podaj katalog wynikowy.'
}
$pipelineArguments = @('-m', 'pnw.render_pipeline', $Action.ToLower())
if ($Resolution) { $pipelineArguments += @('--resolution', $Resolution) }
if ($Fps) { $pipelineArguments += @('--fps', [string]$Fps) }
if ($Config) { $pipelineArguments += @('--config', (Resolve-Path -LiteralPath $Config).Path) }
if ($Background) { $pipelineArguments += '--background' }
if ($Download) { $pipelineArguments += '--download' }
if ($PrepareOnly) { $pipelineArguments += '--prepare-only' }
if ($Deep) { $pipelineArguments += '--deep' }
if ($PSBoundParameters.ContainsKey('ProbeSeconds')) { $pipelineArguments += @('--probe-seconds', [string]$ProbeSeconds) }
if ($SteamUser) { $pipelineArguments += @('--steam-user', $SteamUser) }
foreach ($pipelineInput in $InputPath) {
    $pipelineArguments += (Resolve-Path -LiteralPath $pipelineInput).Path
}
Push-Location -LiteralPath $pipelineRoot
try {
    & $pipelinePython @pipelineArguments
    $pipelineExitCode = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $pipelineExitCode
