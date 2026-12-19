# Pictures and footage of a map, with the ForgeCam mutator (compile it once: Build-ForgeCam.ps1).
#   .\tools\mapgen\Film-Map.ps1 -Map DM-Name -Stills                a picture from every Note with Tag=ForgeCam
#   .\tools\mapgen\Film-Map.ps1 -Map DM-Name -Fly 420               a camera flight through the Notes with Tag=ForgeFly
#   .\tools\mapgen\Film-Map.ps1 -Map DM-Name -Seconds 90 -Bots 8    a bot match, the camera follows the action
# -Game UTGameContent.UTCTFGame_Content for CTF maps. The game owns the screen while it runs (a window; keep it smaller than the screen) and quits by itself.
# Output: output\mapgen\film\<Map>\. Videos need ffmpeg 8 or newer on PATH (gfxcapture: it records the game window, not the
# screen, so a pop-up on the desktop never gets into a take); they run at real speed.
# -Speed 0.25: the game runs at a quarter of its speed while it is recorded, so every picture is caught even on a slow PC.
#   The take is slow motion; for normal speed: ffmpeg -i take.mp4 -vf "setpts=0.25*PTS,fps=60" -an smooth.mp4
# -Skill 0..7 (7 = Godlike)
param([Parameter(Mandatory)][string]$Map, [switch]$Stills, [double]$Fly = 0, [int]$Seconds = 60, [int]$Bots = 8,
      [ValidateRange(0, 7)][int]$Skill = 5, [ValidateRange(0.1, 1)][double]$Speed = 1, [int]$Width = 1760, [int]$Height = 990, [int]$Fps = 60, [double]$Dist = 210,
      [string]$Game = 'UTGame.UTDeathmatch', [string]$Root, [string]$Name)
$ErrorActionPreference = 'Stop'
$repo = Split-Path (Split-Path $PSScriptRoot)
if (-not $Root) { $Root = (Get-Content -LiteralPath (Join-Path $repo 'config.json') -Raw | ConvertFrom-Json).ut3Root }
$bin = Join-Path $Root 'Binaries'
$user = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'My Games\Unreal Tournament 3\UTGame'
if (Get-Process UT3 -ErrorAction SilentlyContinue) { throw 'UT3 or its editor is running. Close it first.' }
if (-not (Test-Path -LiteralPath (Join-Path $user 'Unpublished\CookedPC\Script\ForgeCam.u'))) { throw 'ForgeCam.u missing: run Build-ForgeCam.ps1' }
if ($Map -notmatch '^[A-Za-z0-9_-]+$') { throw "Map name '$Map': letters, digits, - and _ only" }
if (-not ('ForgeWin' -as [type])) {
    Add-Type @"
using System; using System.Runtime.InteropServices;
public static class ForgeWin {
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("kernel32.dll")] static extern uint SetThreadExecutionState(uint f);
  public static void ScreenOn(bool on) { SetThreadExecutionState(on ? 0x80000003 : 0x80000000); }
}
"@
}
$dest = Join-Path $repo "output\mapgen\film\$Map"
New-Item -ItemType Directory -Force $dest | Out-Null
$inv = [Globalization.CultureInfo]::InvariantCulture
$mode = if ($Stills) { 'ForgeShots=1' } elseif ($Fly -gt 0) { 'ForgeFly=' + $Fly.ToString($inv) } else { "ForgeFilm=$Seconds" }
$play = if ($Stills -or $Fly -gt 0) { 1 } else { $Bots + 1 }
$settle = 12
$url = "$Map`?Game=$Game`?SpectatorOnly=1`?NumPlay=$play`?Difficulty=$Skill`?GoalScore=0`?TimeLimit=0`?" +
       "Mutator=ForgeCam.ForgeCamMut`?ForgeSettle=$settle`?ForgeDist=$($Dist.ToString($inv))`?$mode"
if ($Speed -lt 1) { $url += "`?ForgeSpeed=$($Speed.ToString($inv))" }
[ForgeWin]::ScreenOn($true)
$start = Get-Date
$p = Start-Process -FilePath (Join-Path $bin 'UT3.exe') -WorkingDirectory $bin -PassThru -ArgumentList (
    "$url -useunpublished -windowed -resx=$Width -resy=$Height -nomovie -forcelogflush")
$ff = $null
try {
    $log = Join-Path $user 'Logs\Launch.log'
    $deadline = $start.AddSeconds(150)
    while (-not (Select-String -LiteralPath $log -Pattern 'ForgeCam: \d+ views' -Quiet -ErrorAction SilentlyContinue) -or
           (Get-Item -LiteralPath $log).LastWriteTime -lt $start) {
        if ($p.HasExited -or (Get-Date) -gt $deadline) { throw "UT3 did not start the camera. Log: $log" }
        Start-Sleep -Milliseconds 400
    }
    $p.Refresh(); $h = $p.MainWindowHandle
    [void][ForgeWin]::SetForegroundWindow($h)
    if (-not $Stills) {
        Start-Sleep 3
        if (-not $Name) { $Name = "take-$(Get-Date -Format 'yyyyMMdd-HHmmss')" }
        $mp4 = Join-Path $dest "$Name.mp4"
        $psi = New-Object Diagnostics.ProcessStartInfo 'ffmpeg'
        $psi.Arguments = "-hide_banner -loglevel error -y -use_wallclock_as_timestamps 1 -f lavfi -i " +
            "`"gfxcapture=hwnd=$([int64]$h):capture_cursor=0:max_framerate=${Fps}:width=${Width}:height=${Height}`" " +
            "-vf hwdownload,format=bgra -fps_mode cfr -r $Fps -c:v libx264 -preset superfast -crf 15 -pix_fmt yuv420p `"$mp4`""
        $psi.UseShellExecute = $false; $psi.RedirectStandardInput = $true
        $ff = [Diagnostics.Process]::Start($psi)
        Add-Content -LiteralPath "$mp4.log" -Value ("recording from {0:o}" -f (Get-Date))
    }
    $limit = (Get-Date).AddSeconds($(if ($Stills) { 120 } elseif ($Fly -gt 0) { 180 / $Speed } else { $Seconds / $Speed + 60 }))
    while (-not $p.HasExited -and [ForgeWin]::IsWindowVisible($h) -and (Get-Date) -lt $limit -and
           -not (Select-String -LiteralPath $log -Pattern 'ForgeCam done' -Quiet)) { Start-Sleep -Milliseconds 120 }
} finally {
    if ($ff) {
        try { $ff.StandardInput.Write('q'); $ff.StandardInput.Flush() } catch { Write-Warning 'the screen capture ended early' }
        if (-not $ff.WaitForExit(60000)) { Stop-Process -Id $ff.Id -Force }
    }
    if (-not $p.WaitForExit(8000)) { Stop-Process -Id $p.Id -Force; [void]$p.WaitForExit(10000) }
    [ForgeWin]::ScreenOn($false)
}
$lines = @(Select-String -LiteralPath $log -Pattern 'Forge(Cam|Film)' | ForEach-Object Line)
$lines | Select-Object -Last 14
if ($Stills) {
    $bmp = @(Get-ChildItem (Join-Path $user 'ScreenShots'), (Join-Path $Root 'UTGame\ScreenShots') -File -ErrorAction SilentlyContinue |
             Where-Object LastWriteTime -gt $start | Sort-Object LastWriteTime)
    $labels = @($lines | Where-Object { $_ -match 'ForgeCam shot \d+ (\S+)' } | ForEach-Object { [void]($_ -match 'shot (\d+) (\S+)'); "$($matches[1])-$($matches[2])" })
    for ($i = 0; $i -lt [math]::Min($bmp.Count, $labels.Count); $i++) {
        $to = Join-Path $dest "$($labels[$i]).png"
        ffmpeg -hide_banner -loglevel error -y -i $bmp[$i].FullName $to
        $to
    }
    if ($bmp.Count -ne $labels.Count) { Write-Warning "$($labels.Count) pictures asked, $($bmp.Count) found" }
} else {
    $lines | Set-Content -LiteralPath "$mp4.log"
    $mp4
}
