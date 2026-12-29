# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
# Turn a raw Film-Map recording (MKV, plus the loopback WAV with -Sound) into the final MP4. The raw files are deleted
# only after the MP4 passed every check: size, length, sound track and a full decode. If anything fails, they stay.
#   .\tools\mapgen\Complete-Take.ps1 -Video take.mkv -OutputPath take.mp4 [-Sound -Wav take.wav] [-Fps 60] [-KeepRaw]
# Film-Map.ps1 calls it; run it by hand to finish a take whose raw files were kept. Needs ffmpeg and ffprobe on PATH.
[CmdletBinding()]
param([Parameter(Mandatory)][string]$Video, [Parameter(Mandatory)][string]$OutputPath,
      [string]$Wav, [switch]$Sound, [ValidateRange(1, 240)][int]$Fps = 60, [switch]$KeepRaw)
$ErrorActionPreference = 'Stop'
$inv = [Globalization.CultureInfo]::InvariantCulture

function Get-Probe([string]$Path) {
    $json = & ffprobe -v error -show_entries 'format=duration,start_time:stream=codec_type,start_time,duration,width,height' -of json $Path
    if ($LASTEXITCODE -ne 0) { throw "cannot read $Path" }
    $json -join "`n" | ConvertFrom-Json
}
function Get-Sec($Value, [string]$What) {
    $n = 0.0
    if (-not [double]::TryParse([string]$Value, [Globalization.NumberStyles]::Float, $inv, [ref]$n)) {
        throw "$What is unknown (recording cut off?)"
    }
    $n
}

if (Test-Path -LiteralPath $OutputPath) { throw "output already exists: $OutputPath" }
$raw = Get-Probe $Video
$v = @($raw.streams | Where-Object codec_type -eq 'video')[0]
if (-not $v) { throw "no video stream in $Video" }
$dur = Get-Sec $raw.format.duration 'recording length'
$inputs = @('-i', $Video)
$encode = @('-map', '0:v:0', '-c:v', 'copy')
if ($Sound) {
    if (-not $Wav -or -not (Test-Path -LiteralPath $Wav) -or -not (Test-Path -LiteralPath "$Wav.json")) {
        throw 'the sound recording (WAV or its .json) is missing'
    }
    # both carry wall-clock times: the video's first frame (stream start_time) and the sound's first sample
    $dur -= Get-Sec $raw.format.start_time 'recording start'
    $off = [double](Get-Content -LiteralPath "$Wav.json" -Raw | ConvertFrom-Json).start_epoch - (Get-Sec $v.start_time 'first frame time')
    Write-Host ("sound starts {0} s after the first frame" -f $off.ToString('N3', $inv))
    # sound that began first: skip its head. A negative -itsoffset with -t would shorten its end by the same amount
    if ($off -lt 0) { $inputs += '-ss', (-$off).ToString('F4', $inv), '-i', $Wav }
    else { $inputs += '-itsoffset', $off.ToString('F4', $inv), '-i', $Wav }
    # the MKV kept the real frame times (variable rate): made steady here, at the take's frame rate
    $encode = @('-map', '0:v:0', '-map', '1:a:0', '-fps_mode', 'cfr', '-r', "$Fps", '-c:v', 'libx264', '-preset', 'veryfast',
                '-crf', '16', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '256k')
}
$target = $dur - 1.0   # drop the last second (the window closing)
if ($target -lt 1) { throw ("recording too short ({0} s)" -f $dur.ToString('N1', $inv)) }

# the MP4 is written under another name, so a file called take-*.mp4 is always a checked one
$part = "$OutputPath.partial.mp4"
& ffmpeg -nostdin -hide_banner -loglevel error -y @inputs -t $target.ToString($inv) @encode -movflags +faststart $part
if ($LASTEXITCODE -ne 0) { throw 'ffmpeg could not write the MP4' }
# ffmpeg also reports success when its input breaks off early: compare the result with the recording
$out = Get-Probe $part
$pic = @($out.streams | Where-Object codec_type -eq 'video')[0]
if (-not $pic -or $pic.width -ne $v.width -or $pic.height -ne $v.height) { throw "the picture in $part is missing or has the wrong size" }
$got = Get-Sec $pic.duration 'MP4 length'
if ([math]::Abs($got - $target) -gt 0.5) {
    throw ("the MP4 has {0} s of picture instead of {1} s" -f $got.ToString('N1', $inv), $target.ToString('N1', $inv))
}
if ($Sound) {
    $snd = @($out.streams | Where-Object codec_type -eq 'audio')[0]
    if (-not $snd -or [math]::Abs((Get-Sec $snd.duration 'sound length') - $target) -gt 1.0) { throw 'the sound track is missing or too short' }
}
& ffmpeg -nostdin -v error -xerror -i $part -map 0 -f null -
if ($LASTEXITCODE -ne 0) { throw "the MP4 does not decode cleanly: $part" }
[IO.File]::Move($part, $OutputPath)
if (-not $KeepRaw) {
    Remove-Item -LiteralPath $Video
    if ($Sound) { Remove-Item -LiteralPath $Wav, "$Wav.json" }
}
Write-Host ("checked: {0} s of video -> {1}" -f $got.ToString('N1', $inv), $OutputPath)
