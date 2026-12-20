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
# -Sound: record the game's sound too (loopback of the speakers, loop_rec.py; needs pip install soundcard). Every sound
#   the computer plays is recorded: mute notifications and other programs. -Music keeps the map's music in a bot match.
# -KeepRaw: keep the raw recording (MKV, WAV) too. It is always kept when something went wrong with the take.
# A bot match also writes <take>.cuts.txt: the director's cuts and every kill, which film_pick.py reads.
param([Parameter(Mandatory)][string]$Map, [switch]$Stills, [double]$Fly = 0, [int]$Seconds = 60, [int]$Bots = 8,
      [ValidateRange(0, 7)][int]$Skill = 5, [ValidateRange(0.1, 1)][double]$Speed = 1, [int]$Width = 1760, [int]$Height = 990, [int]$Fps = 60, [double]$Dist = 210,
      [string]$Game = 'UTGame.UTDeathmatch', [string]$Root, [string]$Name, [switch]$Sound, [switch]$Music, [switch]$KeepRaw)
$ErrorActionPreference = 'Stop'
$repo = Split-Path (Split-Path $PSScriptRoot)
if (-not $Root) { $Root = (Get-Content -LiteralPath (Join-Path $repo 'config.json') -Raw | ConvertFrom-Json).ut3Root }
$bin = Join-Path $Root 'Binaries'
if (-not $Stills) { foreach ($c in 'ffmpeg', 'ffprobe') { if (-not (Get-Command $c -ErrorAction SilentlyContinue)) { throw "$c not found on PATH" } } }
if ($Sound) {
    python -c 'import soundcard, numpy' 2>$null
    if ($LASTEXITCODE -ne 0) { throw 'sound needs two Python packages: python -m pip install soundcard numpy' }
}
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
if ($Music) { $url += '?ForgeMusic=1' }
if ($Speed -lt 1) { $url += "`?ForgeSpeed=$($Speed.ToString($inv))" }
[ForgeWin]::ScreenOn($true)
$start = Get-Date
$p = Start-Process -FilePath (Join-Path $bin 'UT3.exe') -WorkingDirectory $bin -PassThru -ArgumentList (
    "$url -useunpublished -windowed -resx=$Width -resy=$Height -nomovie -forcelogflush$(if (-not $Sound) { ' -nosound' })")
$ff = $null; $rec = $null
$trouble = @()   # anything odd: the take is still finished if it can be, but its raw files stay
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
        if (Test-Path -LiteralPath $mp4) { throw "there is a take with this name already: $mp4" }
        $mkv = Join-Path $dest "$Name.mkv"   # recorded as MKV (survives a hard stop), checked and turned into MP4 at the end
        $wav = Join-Path $dest "$Name.wav"
        $stop = Join-Path $dest "$Name.stop"
        if ($Sound) {
            $rec = Start-Process -FilePath python -PassThru -WindowStyle Hidden -ArgumentList (
                "`"$(Join-Path $PSScriptRoot 'loop_rec.py')`"", "`"$wav`"", "`"$stop`"")
        }
        $psi = New-Object Diagnostics.ProcessStartInfo 'ffmpeg'
        $psi.Arguments = "-hide_banner -loglevel error -y -use_wallclock_as_timestamps 1 -f lavfi -i " +
            "`"gfxcapture=hwnd=$([int64]$h):capture_cursor=0:max_framerate=${Fps}:width=${Width}:height=${Height}`" " +
            "-vf hwdownload,format=bgra $(if ($Sound) { '-fps_mode passthrough -copyts' } else { "-fps_mode cfr -r $Fps" }) " +
            "-c:v libx264 -preset superfast -crf 15 -pix_fmt yuv420p `"$mkv`""
        $psi.UseShellExecute = $false; $psi.RedirectStandardInput = $true
        $ff = [Diagnostics.Process]::Start($psi)
        $recStart = Get-Date
    }
    $limit = (Get-Date).AddSeconds($(if ($Stills) { 120 } elseif ($Fly -gt 0) { 180 / $Speed } else { $Seconds / $Speed + 60 }))
    while (-not $p.HasExited -and [ForgeWin]::IsWindowVisible($h) -and (Get-Date) -lt $limit -and
           -not (Select-String -LiteralPath $log -Pattern 'ForgeCam done' -Quiet)) { Start-Sleep -Milliseconds 120 }
    if (-not $Stills) {
        $recWall = ((Get-Date) - $recStart).TotalSeconds
        if ((Get-Date) -ge $limit) { $trouble += 'UT3 did not finish in time (stopped)' }
        if ($ff.HasExited) { $trouble += 'the screen capture stopped before the game did, the take is short' }
    }
} finally {
    if ($rec) {
        Set-Content -LiteralPath $stop -Value 'stop'
        if (-not $rec.WaitForExit(60000)) { Stop-Process -Id $rec.Id -Force; $trouble += 'the sound recorder did not stop' }
        Remove-Item -LiteralPath $stop -ErrorAction SilentlyContinue
    }
    if ($ff) {
        try { $ff.StandardInput.Write('q'); $ff.StandardInput.Flush() } catch { Write-Warning 'the screen capture ended early' }
        if (-not $ff.WaitForExit(60000)) { Stop-Process -Id $ff.Id -Force; $trouble += 'ffmpeg did not finish (stopped)' }
    }
    if (-not $p.WaitForExit(8000)) { Stop-Process -Id $p.Id -Force; [void]$p.WaitForExit(10000) }
    [ForgeWin]::ScreenOn($false)
}
$lines = @(Select-String -LiteralPath $log -Pattern 'Forge(Cam|Film)' | ForEach-Object Line)
if ($Stills -or $Fly -gt 0) { $lines | Select-Object -Last 14 }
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
    $cuts = @($lines | Where-Object { $_ -match 'ForgeFilm ' })
    if ($cuts.Count) { $cuts | Set-Content -Encoding UTF8 -LiteralPath (Join-Path $dest "$Name.cuts.txt") }
    if (-not (Test-Path -LiteralPath $mkv) -or (Get-Item -LiteralPath $mkv).Length -eq 0) {
        throw "ffmpeg wrote no video (gfxcapture needs ffmpeg 8 or newer and an unlocked screen); exit code $($ff.ExitCode)"
    }
    foreach ($t in $trouble) { Write-Warning $t }
    $finish = @{ Video = $mkv; OutputPath = $mp4; Fps = $Fps; KeepRaw = ($KeepRaw -or $trouble.Count -gt 0) }
    if ($Sound) { $finish.Sound = $true; $finish.Wav = $wav }
    try { & (Join-Path $PSScriptRoot 'Complete-Take.ps1') @finish }
    catch { throw "take not finished: $_. The raw recording is kept: $mkv" }
    $dur = [double]::Parse((ffprobe -v error -show_entries format=duration -of csv=p=0 $mp4), $inv)
    if ($trouble.Count) { Write-Warning "check this take; its raw recording is kept: $mkv" }
    elseif ($recWall - $dur -gt 4) { Write-Warning ('the video is {0:N1} s shorter than the recording time: check this take' -f ($recWall - $dur)) }
    if ($Sound) {   # the loopback hears the speakers after their volume setting
        $loud = (ffmpeg -nostdin -hide_banner -i $mp4 -vn -af volumedetect -f null - 2>&1 | Select-String 'max_volume: (-?[\d.]+)').Matches
        $peak = if ($loud) { [double]::Parse($loud[0].Groups[1].Value, $inv) } else { -91 }
        if ($peak -lt -30) { Write-Warning "the sound is very quiet (peak $peak dB): is the speaker volume low or muted?" }
    }
    $kills = @($cuts | Where-Object { $_ -match 'ForgeFilm kill ' })
    if ($Fly -gt 0) { "video {0:N1} s; flight -> {1}" -f $dur, $mp4 }
    else { "video {0:N1} s, {1} cuts, {2} kills ({3} by the bot on camera); take -> {4}" -f $dur,
        @($cuts | Where-Object { $_ -match 'ForgeFilm cut ' }).Count, $kills.Count, @($kills | Where-Object { $_ -match ' killer ' }).Count, $mp4 }
}
