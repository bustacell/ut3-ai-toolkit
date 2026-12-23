# Port a UT2003 map to UT3: read it from your own UT2003, write the level and its packages, let the UT3 editor build it.
#   .\tools\portmap\Port-Map.ps1 -Map DM-Antalus
# The result is DM-Antalus-2K3 in your own UT3 folder (Documents\My Games\Unreal Tournament 3\UTGame\Unpublished), next to
# three packages with the textures, materials and meshes. Nothing in UT2003 or in the UT3 install is changed. Play it with
#   .\tools\mapgen\Play-Map.ps1 -Map DM-Antalus-2K3
# The packages hold the original artwork: keep the result on your own machine, do not publish it.
# -Relief 0..1: surface relief guessed from the brightness of the original textures (0 = flat, as in UT2003)
# -Draft: coarse shadows, for quick test builds
# -Stage shapes: only the shapes in clay, for a look at the raw geometry
param([Parameter(Mandatory)][string]$Map, [string]$Ut2003, [ValidateRange(0, 1)][double]$Relief = 0.6,
      [ValidateSet('full', 'shapes')][string]$Stage = 'full', [string]$Views, [string]$Root, [switch]$Draft, [switch]$NoBuild)
$ErrorActionPreference = 'Stop'
$repo = Split-Path (Split-Path $PSScriptRoot)
$cfg = Get-Content -LiteralPath (Join-Path $repo 'config.json') -Raw | ConvertFrom-Json
if (-not $Ut2003) { $Ut2003 = $cfg.ut2003Root }
if (-not $Ut2003 -or -not (Test-Path -LiteralPath (Join-Path $Ut2003 'Maps'))) { throw 'UT2003 not found: set ut2003Root in config.json or pass -Ut2003' }
if (Get-Process UT3 -ErrorAction SilentlyContinue) { throw 'UT3 or its editor is running. Save your work and close it first.' }
$out = Join-Path $repo 'output\portmap'
$arg = @((Join-Path $PSScriptRoot 'port_map.py'), $Map, '--ut2003', $Ut2003, '--out', $out, '--stage', $Stage,
         '--relief', $Relief.ToString([Globalization.CultureInfo]::InvariantCulture))
if ($Draft) { $arg += '--draft' }
if ($Views) { $arg += '--views', (Resolve-Path -LiteralPath $Views).Path }
& python @arg
if ($LASTEXITCODE -ne 0) { throw "port_map.py failed for $Map" }
$name = "$Map-2K3"
$dir = Join-Path $out $name
$maps = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'My Games\Unreal Tournament 3\UTGame\Unpublished\CookedPC\CustomMaps'
New-Item -ItemType Directory -Force $maps | Out-Null
$info = Get-Content -LiteralPath (Join-Path $dir 'report.json') -Raw | ConvertFrom-Json
foreach ($k in $info.packages) { Copy-Item -LiteralPath (Join-Path $dir "$k.upk") -Destination $maps -Force }
if ($NoBuild) { return }
# post.txt moves the meshes and materials to new packages once the editor has finished them, see port_map.py
$post = Join-Path $dir 'post.txt'
$done = foreach ($k in $info.finished) { Join-Path $maps "$k.upk" }
foreach ($f in $done) {
    if (Test-Path -LiteralPath $f) { Remove-Item -LiteralPath $f }
    Add-Content -LiteralPath $post -Encoding Ascii -Value "OBJ SAVEPACKAGE PACKAGE=`"$([IO.Path]::GetFileNameWithoutExtension($f))`" FILE=`"$f`""
}
& (Join-Path $PSScriptRoot '..\mapgen\Build-Map.ps1') -T3D (Join-Path $dir "$name.t3d") -Map $name -Root $Root -Post $post -Report (Join-Path $dir 'report.json')
$bad = $LASTEXITCODE
# lifts and doors: the editor cannot import their Kismet, so it is added to the map it has saved
& python (Join-Path $PSScriptRoot 'kismet.py') (Join-Path $maps "$name.ut3") (Join-Path $dir 'finish.json')
if ($LASTEXITCODE -ne 0) { Write-Warning 'the moving parts could not be wired up, they will stand still'; $bad = 1 }
foreach ($f in $done) { if (-not (Test-Path -LiteralPath $f)) { Write-Warning "the editor did not save $f, the map will not show right"; $bad = 1 } }
foreach ($k in $info.raw) { Remove-Item -LiteralPath (Join-Path $maps "$k.upk") }
exit $bad
