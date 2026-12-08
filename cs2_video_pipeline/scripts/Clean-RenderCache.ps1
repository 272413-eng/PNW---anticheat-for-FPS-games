param(
 [ValidateSet('Plan','Apply')] [string]$Action='Plan',
 [string]$ClientRoot=(Join-Path $PSScriptRoot '../data/cs2-archive/1.39.8.3'),
 [switch]$DiscardUnencoded
)
$ErrorActionPreference='Stop'
$cleanupProject=Split-Path -Parent $PSScriptRoot
$cleanupArguments=@('-m','pnw.render_cleanup',$Action.ToLowerInvariant(),'--client-root',$ClientRoot)
if ($DiscardUnencoded) { $cleanupArguments+='--discard-unencoded' }
Push-Location -LiteralPath $cleanupProject
try { & (Join-Path $cleanupProject '.venv/Scripts/python.exe') @cleanupArguments; $cleanupExitCode=$LASTEXITCODE }
finally { Pop-Location }
exit $cleanupExitCode
