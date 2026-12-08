[CmdletBinding()]
param(
 [Parameter(Mandatory=$true)] [ValidateSet('person01','person02','person03','person04')] [string]$WorkerId,
 [Parameter(Mandatory=$true)] [string]$Source,
 [string]$Destination='C:\PNW-Worker'
)
$ErrorActionPreference='Stop'
$packageRoot=[System.IO.Path]::GetFullPath($Destination)
if (Test-Path -LiteralPath (Join-Path $packageRoot 'worker.json')) { throw 'Pakiet juz istnieje. Uzyj jego Render-Team.ps1 albo innego pustego katalogu.' }
New-Item -ItemType Directory -Path $packageRoot -Force | Out-Null
if ((Get-ChildItem -LiteralPath $packageRoot -Force | Measure-Object).Count -gt 0) { throw 'Katalog docelowy musi byc pusty.' }
$releaseUri=$Source.TrimEnd('/')+'/release.json'
$release=Invoke-RestMethod -Uri $releaseUri
$entry=@($release.packages | Where-Object { $_.worker_id -eq $WorkerId })
if ($entry.Count -ne 1 -or $entry[0].file -ne ($WorkerId+'.zip')) { throw 'Nieprawidlowy manifest pakietu.' }
$packageFile=Join-Path $packageRoot ($WorkerId+'.zip')
Invoke-WebRequest -Uri ($Source.TrimEnd('/')+'/'+$entry[0].file) -OutFile $packageFile -UseBasicParsing
if ((Get-Item -LiteralPath $packageFile).Length -ne $entry[0].bytes -or (Get-FileHash -LiteralPath $packageFile -Algorithm SHA256).Hash.ToLowerInvariant() -ne $entry[0].sha256) { throw 'Suma kontrolna pakietu jest nieprawidlowa.' }
Expand-Archive -LiteralPath $packageFile -DestinationPath $packageRoot
$assigned=Get-Content -LiteralPath (Join-Path $packageRoot 'worker.json') -Raw | ConvertFrom-Json
if ($assigned.worker_id -ne $WorkerId) { throw 'Pakiet jest przypisany do innej osoby.' }
Write-Output ('Pobrano '+$WorkerId+'. Nastepny krok: '+(Join-Path $packageRoot 'scripts/Render-Team.ps1')+' -Action Initialize -SteamUser TWOJ_LOGIN')
