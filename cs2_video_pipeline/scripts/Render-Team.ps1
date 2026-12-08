[CmdletBinding()]
param(
 [ValidateSet('Plan','Package','Initialize','Calibrate','Run','Resume','Status','Stop','Cleanup','Report')]
 [string]$Action='Plan',
 [ValidateRange(5,10)] [int]$BenchmarkCount=5,
 [string]$SteamUser,
 [ValidateSet('szymon','kacper','julia','mateusz')] [string]$Name,
 [switch]$Background,
 [switch]$Apply,
 [switch]$DiscardUnencoded
)
$ErrorActionPreference='Stop'
$workerRoot=Split-Path -Parent $PSScriptRoot
$assignment=Join-Path $workerRoot 'worker.json'
if (Test-Path -LiteralPath $assignment) {
 $assigned=Get-Content -LiteralPath $assignment -Raw -Encoding UTF8 | ConvertFrom-Json
 if ($assigned.name -and $Name -ne $assigned.name) { throw "Ta paczka jest dla $($assigned.name). Podaj -Name $($assigned.name)." }
}
$workerPython=Join-Path $workerRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $workerPython)) {
 if ($Action -ne 'Initialize') { throw 'Najpierw wykonaj -Action Initialize.' }
 $runtime=Get-Command py.exe -ErrorAction SilentlyContinue
 $pythonCommand=$null
 if ($runtime) {
  $candidate=& $runtime.Source -3.11 -c "import sys;print(sys.executable)" 2>$null
  if ($LASTEXITCODE -eq 0) { $pythonCommand=$candidate.Trim() }
 }
 if ($pythonCommand) { & $pythonCommand -m venv (Join-Path $workerRoot '.venv') }
 else {
  $runtime=Get-Command python.exe -ErrorAction SilentlyContinue
  if ($runtime) {
   $version=& $runtime.Source -c "import sys;print('.'.join(map(str,sys.version_info[:2])))" 2>$null
   if ($LASTEXITCODE -ne 0 -or $version -ne '3.11') { throw 'Wykryto inna wersje Python. Zainstaluj Python 3.11 lub udostepnij py -3.11.' }
   & $runtime.Source -m venv (Join-Path $workerRoot '.venv')
  }
  else {
   $installer=Join-Path $workerRoot 'python-installer.exe'
   Invoke-WebRequest -Uri 'https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe' -OutFile $installer -UseBasicParsing
   $signature=Get-AuthenticodeSignature -LiteralPath $installer
   if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'Python Software Foundation') { throw 'Nieprawidlowy podpis instalatora Python.' }
   $runtimeFolder=Join-Path $workerRoot 'runtime'
   $setup=Start-Process -FilePath $installer -ArgumentList @('/quiet','InstallAllUsers=0','PrependPath=0','Include_launcher=0','Include_test=0',('TargetDir="'+$runtimeFolder+'"')) -WindowStyle Hidden -Wait -PassThru
   if ($setup.ExitCode -notin @(0,3010)) { throw 'Instalacja Python nie powiodla sie.' }
   & (Join-Path $runtimeFolder 'python.exe') -m venv (Join-Path $workerRoot '.venv')
  }
 }
 if (-not (Test-Path -LiteralPath $workerPython)) { throw 'Nie udalo sie utworzyc srodowiska Python 3.11.' }
}
if ($Action -eq 'Initialize') {
 & $workerPython -m pip install -r (Join-Path $workerRoot 'requirements.lock.txt')
 if ($LASTEXITCODE) { throw 'Nie udalo sie zainstalowac zaleznosci.' }
}
$workerArguments=@('-u','-m','pnw.render_team',$Action.ToLowerInvariant(),'--root',$workerRoot,'--benchmark-count',[string]$BenchmarkCount)
if ($SteamUser) { $workerArguments+=@('--steam-user',$SteamUser) }
if ($Name) { $workerArguments+=@('--name',$Name.ToLowerInvariant()) }
if ($Background) { $workerArguments+='--background' }
if ($Apply) { $workerArguments+='--apply' }
if ($DiscardUnencoded) { $workerArguments+='--discard-unencoded' }
Push-Location -LiteralPath $workerRoot
try { & $workerPython @workerArguments; $workerExitCode=$LASTEXITCODE }
finally { Pop-Location }
exit $workerExitCode
