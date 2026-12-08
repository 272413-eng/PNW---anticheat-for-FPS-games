[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string]$InputPath,
    [int]$EndTick,
    [ValidateRange(0,2147483647)] [int]$StartTick = 0,
    [ValidateRange(800,2147483647)] [int]$Width = 1280,
    [ValidateRange(600,2147483647)] [int]$Height = 720,
    [ValidateRange(1,2147483647)] [int]$Fps = 30,
    [ValidatePattern('^[0-9]{17}$')] [string]$PlayerSteamId,
    [string]$OutputDirectory = (Join-Path $PSScriptRoot '../data/clips'),
    [switch]$Plan
)
$ErrorActionPreference = 'Stop'
$demo = Get-Item -LiteralPath $InputPath
if ($demo.PSIsContainer -or $demo.Extension -ine '.dem') { throw 'InputPath must be a DEM file.' }
if (-not $PSBoundParameters.ContainsKey('EndTick')) {
    $projectRoot = Split-Path -Parent $PSScriptRoot
    $python = Join-Path $projectRoot '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $python)) { throw 'Set EndTick or install the module Python environment to read the full DEM duration.' }
    Push-Location -LiteralPath $projectRoot
    try {
        $stop = & $python -c "import sys; from pnw.demo_framing import inspect_demo; print(inspect_demo(sys.argv[1])['file_info']['playback_ticks'])" $demo.FullName
        if ($LASTEXITCODE -ne 0) { throw 'Could not read the final DEM tick. Check the source or specify EndTick for a known range.' }
        $EndTick = [int]$stop
    } finally { Pop-Location }
}
if ($EndTick -le $StartTick) { throw 'EndTick must be greater than StartTick.' }
if (($Width % 2) -or ($Height % 2)) { throw 'H.264 output requires even width and height.' }
$outputRoot = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDirectory)
$view = if ($PlayerSteamId) { $PlayerSteamId } else { 'observer' }
$digest = (Get-FileHash -LiteralPath $demo.FullName -Algorithm SHA256).Hash.Substring(0,12)
$name = "$($demo.BaseName)_$($digest)_$($StartTick)-$($EndTick)_$($view)_$($Width)x$($Height)_$($Fps)fps"
$target = Join-Path $outputRoot $name
$videoArgs = @('video', $demo.FullName, "$StartTick", "$EndTick",
    '--width', "$Width", '--height', "$Height", '--framerate', "$Fps",
    '--recording-system', 'CS', '--recording-output', 'video',
    '--encoder-software', 'FFmpeg', '--ffmpeg-video-container', 'mp4',
    '--ffmpeg-video-codec', 'libx264', '--no-show-x-ray', '--output', $target,
    '--output-file-name', 'clip')
if ($PlayerSteamId) { $videoArgs += @('--focus-player', $PlayerSteamId) }
if ($Plan) {
    [pscustomobject]@{ analyze = @('analyze', $demo.FullName); video = $videoArgs; output = $target } | ConvertTo-Json
    return
}
$csdm = Get-Command csdm -ErrorAction Stop
& $csdm analyze $demo.FullName
if ($LASTEXITCODE -ne 0) { throw "CS:DM analyze exited with $LASTEXITCODE." }
[IO.Directory]::CreateDirectory($outputRoot) | Out-Null
# Each run owns its directory. Keep partial results and prevent accidental overwrites.
New-Item -ItemType Directory -Path $target -ErrorAction Stop | Out-Null
& $csdm @videoArgs
if ($LASTEXITCODE -ne 0) { throw "CS:DM video exited with $LASTEXITCODE. Inspect $target." }
$movies = @(Get-ChildItem -LiteralPath $target -Filter '*.mp4' -Recurse -File | Where-Object Length -gt 0)
if ($movies.Count -ne 1) { throw "Expected one MP4 in $target, found $($movies.Count)." }
$movies[0].FullName
