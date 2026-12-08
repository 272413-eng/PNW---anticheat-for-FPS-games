[CmdletBinding()]
param(
 [Parameter(Mandatory=$true)]
 [ValidateSet('szymon','kacper','julia','mateusz')] [string]$Name,
 [ValidateSet('Start','Initialize','Calibrate','Run','Resume','Status','Stop','Report','VerifyPackage')]
 [string]$Action='Start',
 [string]$SteamUser
)
$ErrorActionPreference='Stop'
$packageRoot=$PSScriptRoot
if ((Split-Path -Leaf $packageRoot) -eq 'scripts') { $packageRoot=Split-Path -Parent $packageRoot }
$assignmentFile=Join-Path $packageRoot 'worker.json'
if (-not (Test-Path -LiteralPath $assignmentFile)) { throw 'Brak worker.json. Rozpakuj kompletna paczke dla swojej osoby.' }
$assignment=Get-Content -LiteralPath $assignmentFile -Raw -Encoding UTF8 | ConvertFrom-Json
$Name=$Name.ToLowerInvariant()
if ($assignment.name -ne $Name) { throw "Paczka jest dla $($assignment.name), a podano $Name. Uzyj wlasciwego ZIP i -Name." }
if ([System.IO.Path]::GetPathRoot($packageRoot) -ne 'C:\') { throw 'Rozpakuj paczke na dysku C, np. C:\PNW-Worker.' }

function Get-PackageSha256([string]$File) {
 $stream=[System.IO.File]::OpenRead($File)
 $hasher=[System.Security.Cryptography.SHA256]::Create()
 try { return ([BitConverter]::ToString($hasher.ComputeHash($stream))).Replace('-','').ToLowerInvariant() }
 finally { $hasher.Dispose(); $stream.Dispose() }
}

function Test-PackageContents {
 $inventoryFile=Join-Path $packageRoot 'PACKAGE-CONTENTS.json'
 if (-not (Test-Path -LiteralPath $inventoryFile)) { throw 'Brak PACKAGE-CONTENTS.json; nie jest to kompletna paczka wydania.' }
 $inventory=Get-Content -LiteralPath $inventoryFile -Raw -Encoding UTF8 | ConvertFrom-Json
 foreach ($item in $inventory.files) {
  $file=[System.IO.Path]::GetFullPath((Join-Path $packageRoot $item.path))
  if (-not $file.StartsWith($packageRoot.TrimEnd('\')+'\',[StringComparison]::OrdinalIgnoreCase)) { throw 'Nieprawidlowa sciezka w spisie paczki.' }
  if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Brak pliku: $($item.path)" }
  if ((Get-Item -LiteralPath $file).Length -ne $item.bytes -or (Get-PackageSha256 $file) -ne $item.sha256) { throw "Zmieniony plik: $($item.path). Rozpakuj oryginalny ZIP ponownie w pustym katalogu." }
 }
 Write-Host "Paczka ${Name}: pliki i sumy SHA256 poprawne."
}

function Invoke-WorkerStep([string]$Step,[switch]$InBackground) {
 $arguments=@('-NoProfile','-File',(Join-Path $packageRoot 'scripts\Render-Team.ps1'),'-Action',$Step,'-Name',$Name)
 if ($SteamUser -and $Step -eq 'Initialize') { $arguments+=@('-SteamUser',$SteamUser) }
 if ($InBackground) { $arguments+='-Background' }
 & powershell.exe @arguments
 if ($LASTEXITCODE -ne 0) { throw "Etap $Step nie powiodl sie (kod $LASTEXITCODE). Zachowaj katalog i przeczytaj README.md oraz state/*.log." }
}

if ($Action -eq 'VerifyPackage') { Test-PackageContents; exit 0 }
if ($Action -in @('Start','Resume')) {
 if ($Action -eq 'Start' -and (Test-Path -LiteralPath (Join-Path $packageRoot 'STOP.request'))) { throw 'Kolejka zostala zatrzymana. Aby swiadomie wznowic, uzyj -Action Resume.' }
 Test-PackageContents
 if ($Action -eq 'Start') {
  Invoke-WorkerStep 'Initialize'
  Invoke-WorkerStep 'Calibrate'
 }
 Invoke-WorkerStep $(if ($Action -eq 'Resume') {'Resume'} else {'Run'}) -InBackground
 Write-Host "Kolejka uruchomiona. Status: .\Start-Worker.ps1 -Name $Name -Action Status"
} elseif ($Action -eq 'Run') {
 Invoke-WorkerStep 'Run' -InBackground
} else {
 Invoke-WorkerStep $Action
}
