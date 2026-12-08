param(
    [ValidateSet('Run','Status','Stop','Report','Package')]
    [string]$Action='Status',
    [switch]$Background,
    [ValidateRange(1,5)]
    [int]$Games=5,
    [ValidateRange(0.1,12)]
    [double]$Hours=6
)
$ErrorActionPreference='Stop'
$grantRoot=Split-Path -Parent $PSScriptRoot
$grantPython=Join-Path $grantRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $grantPython)) { throw 'Brak .venv; instalacja: README.md' }
$grantOutput=Join-Path $grantRoot 'data\grant-comparison'
if ($Action -eq 'Report') { $grantArgs=@('-m','pnw.grant_report','export') }
elseif ($Action -eq 'Package') { $grantArgs=@('-m','pnw.grant_report','package') }
else { $grantArgs=@('-u','-m','pnw.overnight',$Action.ToLower()) }
if ($Action -eq 'Run') {
    $grantState=Join-Path $grantOutput 'state.json'
    if (Test-Path -LiteralPath $grantState) {
        $grantSaved=Get-Content -LiteralPath $grantState -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($grantSaved.status -eq 'rendering') {
            $grantActive=Get-CimInstance Win32_Process -Filter "ProcessId = $($grantSaved.pid)"
            if ($grantActive -and $grantActive.CommandLine -match 'pnw\.overnight') { throw 'Ta kolejka juz dziala. Uzyj Status; nie uruchomiono drugiej kopii.' }
        }
    }
    $grantArgs+=@('--max-games',[string]$Games,'--hours',$Hours.ToString([Globalization.CultureInfo]::InvariantCulture))
}
Push-Location -LiteralPath $grantRoot
try {
    if ($Background) {
        if ($Action -ne 'Run') { throw '-Background jest dostepne tylko dla Run.' }
        New-Item -ItemType Directory -Force -Path $grantOutput | Out-Null
        $grantProcess=Start-Process -FilePath $grantPython -ArgumentList $grantArgs -WorkingDirectory $grantRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $grantOutput 'worker.stdout.log') -RedirectStandardError (Join-Path $grantOutput 'worker.stderr.log') -PassThru
        Write-Host "Uruchomiono proces $($grantProcess.Id). Status: .\scripts\Render-Grant.ps1 -Action Status"
        exit 0
    }
    & $grantPython @grantArgs
    $grantExit=$LASTEXITCODE
} finally { Pop-Location }
exit $grantExit
