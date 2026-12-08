param([string]$Bind='127.0.0.1',[ValidateRange(1024,65535)][int]$Port=8765)
$teamProject=Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $teamProject
& (Join-Path $teamProject '.venv/Scripts/python.exe') -m pnw.team_server --directory (Join-Path $teamProject 'team-release') --bind $Bind --port $Port
exit $LASTEXITCODE
