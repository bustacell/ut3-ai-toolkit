# Play a generated map for a moment with bots and take pictures of the game window.
#   .\Play-Map.ps1 -Map DM-AIFoundry [-Bots 4] [-Shots 6] [-Every 5] [-KeepOpen]
# Pictures: output\mapgen\<Map>-<n>.png. The first one is the waiting screen, the others are from the running match.
# The game opens in a window; the match is started with a click sent to that window only. UT3 draws nothing while the
# screen is switched off, so the script asks Windows to keep it on until it ends.
param([Parameter(Mandatory)][string]$Map, [string]$Root, [string]$Game = 'UTGame.UTDeathmatch', [int]$Bots = 4,
      [int]$Shots = 6, [int]$Every = 5, [switch]$KeepOpen)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'UedWin.ps1')
Add-Type -AssemblyName System.Drawing
if (-not ('UtShot' -as [type])) {
    Add-Type @"
using System; using System.Runtime.InteropServices;
public static class UtShot {
  public struct R { public int L, T, Rt, B; }
  [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr h, out R r);
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr dc, uint f);
  [DllImport("kernel32.dll")] static extern uint SetThreadExecutionState(uint f);
  public static void ScreenOn(bool on) { SetThreadExecutionState(on ? 0x80000003 : 0x80000000); }
}
"@
}
$repo = Split-Path (Split-Path $PSScriptRoot)
if (-not $Root) { $Root = (Get-Content -LiteralPath (Join-Path $repo 'config.json') -Raw | ConvertFrom-Json).ut3Root }
$bin = Join-Path $Root 'Binaries'
$exe = Join-Path $bin 'UT3.exe'
if (-not (Test-Path -LiteralPath $exe)) { throw "UT3.exe not found in $bin (config.json ut3Root)" }
if (Get-Process UT3 -ErrorAction SilentlyContinue) { throw 'UT3 or its editor is running. Close it first.' }
if ($Map -notmatch '^[A-Za-z0-9_-]+$') { throw "Map name '$Map': letters, digits, - and _ only" }
$work = Join-Path $repo 'output\mapgen'
New-Item -ItemType Directory -Force $work | Out-Null

function Save-Shot([IntPtr]$Window, [string]$File) {
    $r = New-Object UtShot+R
    [void][UtShot]::GetClientRect($Window, [ref]$r)
    $b = New-Object Drawing.Bitmap $r.Rt, $r.B
    $g = [Drawing.Graphics]::FromImage($b)
    $dc = $g.GetHdc()
    [void][UtShot]::PrintWindow($Window, $dc, 3)      # client area only, drawn by the compositor
    $g.ReleaseHdc($dc); $g.Dispose()
    $b.Save($File); $b.Dispose()
    $File
}

[UtShot]::ScreenOn($true)
$p = Start-Process -FilePath $exe -WorkingDirectory $bin -PassThru -ArgumentList (
    "$Map`?Game=$Game`?NumPlay=$($Bots + 1) -useunpublished -windowed -resx=1280 -resy=720 -nomovie -forcelogflush")
try {
    Start-Sleep 22
    $p.Refresh()
    if ($p.HasExited) { throw 'UT3 closed while loading the map, see Logs\Launch.log in your UT3 documents folder' }
    $h = $p.MainWindowHandle
    for ($i = 1; $i -le $Shots; $i++) {
        if ($i -gt 1) { Start-Sleep $Every }
        if ($p.HasExited) { throw 'UT3 closed during the match' }
        Save-Shot $h (Join-Path $work "$Map-$i.png")
        # fire: starts the match, and brings the player back after a death
        $at = [IntPtr]((360 -shl 16) -bor 640)
        foreach ($n in 1..2) {
            [void][UedWin]::PostMessage($h, 0x201, [IntPtr]1, $at); Start-Sleep -Milliseconds 150
            [void][UedWin]::PostMessage($h, 0x202, [IntPtr]::Zero, $at); Start-Sleep -Milliseconds 600
        }
    }
} finally {
    [UtShot]::ScreenOn($false)
    if (-not $KeepOpen -and -not $p.HasExited) { Stop-Process -Id $p.Id -Force; [void]$p.WaitForExit(10000) }
}
