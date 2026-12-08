param(
    [ValidateSet('Plan','Run','Resume','Fetch','Render','Status','Stop','Verify')]
    [string]$Action = 'Plan',
    [switch]$Background,
    [switch]$PrepareOnly,
    [ValidateRange(10,45)] [int]$ProbeSeconds
)
$ErrorActionPreference = 'Stop'
$pilotProject = Split-Path -Parent $PSScriptRoot
$pilotPython = Join-Path $pilotProject '.venv/Scripts/python.exe'
$pilotArguments = @('-u','-m','pnw.xguardian_pilot',$Action.ToLowerInvariant())
if ($Background) { $pilotArguments += '--background' }
if ($PrepareOnly) { $pilotArguments += '--prepare-only' }
if ($PSBoundParameters.ContainsKey('ProbeSeconds')) { $pilotArguments += @('--probe-seconds',[string]$ProbeSeconds) }
Push-Location -LiteralPath $pilotProject
try { & $pilotPython @pilotArguments; $pilotExitCode = $LASTEXITCODE }
finally { Pop-Location }
exit $pilotExitCode
