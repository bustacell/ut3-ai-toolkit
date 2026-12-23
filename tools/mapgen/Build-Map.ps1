# Build a .t3d into a playable UT3 map (.ut3): geometry, baked lighting, bot paths.
#   .\Build-Map.ps1 -T3D output\mapgen\DM-AIFoundry.t3d -Map DM-AIFoundry
# The UT3 editor opens, imports the .t3d, runs Build All (geometry, bot paths, baked lighting) and saves the map; then
# check_map.py compares the result with the .t3d. The script types into the editor's command box and picks its menu
# entries with window messages: no mouse, no keyboard focus.
# Not used: `UT3.exe run editor.rebuildmap`. It needs no window, but the map it saves draws triangles with the wrong
# material and light.
# -Pre, -Post: text files with editor commands to run before the import and between the import and the build.
# The map goes to your own UT3 folder (Documents\My Games\Unreal Tournament 3\UTGame\Unpublished), not into the install.
# A map of the same name there is kept as output\mapgen\<Map>.previous.ut3.
param([Parameter(Mandatory)][string]$T3D, [Parameter(Mandatory)][string]$Map, [string]$Root, [string]$Pre, [string]$Post, [string]$Report)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'UedWin.ps1')
$repo = Split-Path (Split-Path $PSScriptRoot)
if (-not $Root) { $Root = (Get-Content -LiteralPath (Join-Path $repo 'config.json') -Raw | ConvertFrom-Json).ut3Root }
$bin = Join-Path $Root 'Binaries'
$exe = Join-Path $bin 'UT3.exe'
if (-not (Test-Path -LiteralPath $exe)) { throw "UT3.exe not found in $bin (config.json ut3Root)" }
if (Get-Process UT3 -ErrorAction SilentlyContinue) { throw 'UT3 or its editor is running. Save your work and close it first.' }
if ($Map -notmatch '^[A-Za-z0-9_-]+$') { throw "Map name '$Map': letters, digits, - and _ only" }
$t3dFull = (Resolve-Path -LiteralPath $T3D).Path
if ($t3dFull -match '\s') { throw "The .t3d path must not contain spaces (FILE= stops at the first one): $t3dFull" }

$user = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'My Games\Unreal Tournament 3\UTGame'
$log = Join-Path $user 'Logs\Launch.log'
$maps = Join-Path $user 'Unpublished\CookedPC\CustomMaps'
$out = Join-Path $maps "$Map.ut3"
$work = Join-Path $repo 'output\mapgen'
New-Item -ItemType Directory -Force $maps, $work | Out-Null
if (Test-Path -LiteralPath $out) { Move-Item -LiteralPath $out -Destination (Join-Path $work "$Map.previous.ut3") -Force }

function Wait-For([scriptblock]$Test, [int]$Seconds, [string]$What) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        if ($p.HasExited) { throw "The UT3 editor closed while waiting for $What. Log: $log" }
        $r = & $Test
        if ($r) { return $r }
        Start-Sleep 1
    }
    throw "No $What after $Seconds s. Log: $log"
}

Write-Host 'Starting the UT3 editor (its window opens for about a minute and closes again)...'
$p = Start-Process -FilePath $exe -ArgumentList 'editor -useunpublished -forcelogflush' -WorkingDirectory $bin -PassThru
try {
    [UedWin]::Watch($p.Id, $log)
    [void](Wait-For { Get-UedControls $p.Id | Where-Object { $_.Class -eq '#32770' -and $_.Text -eq 'Tip of the Day' } |
                             Select-Object -First 1 } 120 'editor window')
    Start-Sleep 2
    Invoke-UedButton $p.Id 'Tip of the Day' 'OK'
    if ($Pre) { foreach ($c in (Get-Content -LiteralPath $Pre)) { if ($c.Trim()) { Send-UedCommand $p.Id $c.Trim() } } }
    Write-Host "Importing $t3dFull..."
    Send-UedCommand $p.Id "MAP IMPORT FILE=$t3dFull"
    if ($p.HasExited) { throw "The UT3 editor crashed during the import. Log: $log" }
    if ($Post) { foreach ($c in (Get-Content -LiteralPath $Post)) { if ($c.Trim()) { Send-UedCommand $p.Id $c.Trim() } } }

    $frame = Get-UedControls $p.Id | Where-Object { $_.Parent -eq 0 -and $_.Text -like 'Unreal Editor*' } | Select-Object -First 1
    Write-Host 'Building geometry, bot paths and lighting...'
    [void][UedWin]::SendMessage([IntPtr]$frame.H, 0x111, [IntPtr]6252, [IntPtr]::Zero)     # menu Build > Build All
    if ($p.HasExited) { throw "The UT3 editor crashed during the build. Log: $log" }
    Start-Sleep 1
    Invoke-UedButton $p.Id 'Map Check' 'Close'
    # menu File > Save As; the command box has no working way to save a map
    [void][UedWin]::PostMessage([IntPtr]$frame.H, 0x111, [IntPtr]6013, [IntPtr]::Zero)
    $dlg = Wait-For { Get-UedControls $p.Id | Where-Object { $_.Class -eq '#32770' -and $_.Text -eq 'Save As' } |
                      Select-Object -First 1 } 30 'Save As dialog'
    Start-Sleep 1
    $edit = [UedWin]::Kids([IntPtr]$dlg.H) | Where-Object {
        [UedWin]::Cls($_) -eq 'Edit' -and [UedWin]::Cls([UedWin]::GetParent($_)) -eq 'ComboBox' } | Select-Object -First 1
    [void][UedWin]::SendMessage($edit, 0x000C, [IntPtr]::Zero, $out)
    [void][UedWin]::PostMessage([IntPtr]$dlg.H, 0x111, [IntPtr]1, [IntPtr]::Zero)
    [void](Wait-For { (Test-Path -LiteralPath $out) -and (Get-Item -LiteralPath $out).Length -gt 0 } 60 'saved map')
    Start-Sleep 2
} finally {
    # the map is saved (or the build failed): nothing in this editor is worth keeping, and it locks the map file
    if (-not $p.HasExited) { Stop-Process -Id $p.Id -Force; [void]$p.WaitForExit(10000) }
}

Copy-Item -LiteralPath $log -Destination (Join-Path $work "$Map.build.log") -Force     # the next start of UT3 overwrites it
Select-String -LiteralPath $log -Pattern '^(Error|Critical):' | Select-Object -Last 8 | ForEach-Object Line
& python (Join-Path $PSScriptRoot 'check_map.py') $out $t3dFull @($Report | Where-Object { $_ })
$bad = $LASTEXITCODE
$broken = Select-String -LiteralPath $log -Pattern 'Failed to compile Material (\S+) for platform PC-D3D-SM3' |
    ForEach-Object { $_.Matches[0].Groups[1].Value } | Sort-Object -Unique
if ($broken) { "  PROBLEM: UT3 cannot compile these materials and shows a checkerboard instead: $($broken -join ', ')"; $bad = 1 }
"saved $out ($([math]::Round((Get-Item -LiteralPath $out).Length / 1KB)) KB)"
exit $bad
