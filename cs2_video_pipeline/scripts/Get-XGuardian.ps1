[CmdletBinding()]
param(
    [ValidateSet('Plan','Run','Resume','Status','Stop')]
    [string]$Action = 'Plan',
    [ValidateRange(0,300)]
    [double]$MaxDownloadGB,
    [switch]$Background
)

$ErrorActionPreference = 'Stop'
$projectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$pythonPath = Join-Path $projectRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw 'Brak srodowiska Python. Wykonaj instrukcje instalacji z docs/xguardian-c-300gb.md.'
}
$arguments = @('-u','-m','pnw.xguardian_bounded',$Action.ToLowerInvariant())
if ($PSBoundParameters.ContainsKey('MaxDownloadGB')) {
    $arguments += @('--max-download-gb',$MaxDownloadGB.ToString([System.Globalization.CultureInfo]::InvariantCulture))
}
if ($Background) {
    if ($Action -notin @('Run','Resume')) { throw '-Background dotyczy tylko Run i Resume.' }
    $outputRoot = Join-Path $projectRoot 'XGuardian-300GB'
    New-Item -ItemType Directory -Path $outputRoot -Force | Out-Null
    $worker = Start-Process -FilePath $pythonPath -ArgumentList $arguments -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $outputRoot 'worker.stdout.log') -RedirectStandardError (Join-Path $outputRoot 'worker.stderr.log') -PassThru
    Write-Output "Uruchomiono w tle, PID startowy: $($worker.Id). Sprawdz stan przez -Action Status."
} else {
    Push-Location $projectRoot
    try { & $pythonPath @arguments; $resultCode = $LASTEXITCODE }
    finally { Pop-Location }
    if ($resultCode -ne 0) {
        Write-Output "Kod zakonczenia: $resultCode. Kod 2 oznacza zatrzymanie na limicie, zadanie Stop albo material wymagajacy przegladu. Sprawdz -Action Status."
    }
    exit $resultCode
}
