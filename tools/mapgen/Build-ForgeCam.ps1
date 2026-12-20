# Compile the ForgeCam mutator (pictures, flights and bot footage of a map) into your own UT3 folder:
# Documents\My Games\Unreal Tournament 3\UTGame\Unpublished\CookedPC\Script\ForgeCam.u. Nothing in the install changes.
#   .\tools\mapgen\Build-ForgeCam.ps1
# UT3's compiler reads the package list from UTEditor.ini, so "ModPackages=ForgeCam" is added there for the run and the
# file is put back afterwards.
param([string]$Root)
$ErrorActionPreference = 'Stop'
$repo = Split-Path (Split-Path $PSScriptRoot)
if (-not $Root) { $Root = (Get-Content -LiteralPath (Join-Path $repo 'config.json') -Raw | ConvertFrom-Json).ut3Root }
$bin = Join-Path $Root 'Binaries'
if (Get-Process UT3 -ErrorAction SilentlyContinue) { throw 'UT3 or its editor is running. Close it first.' }
$user = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'My Games\Unreal Tournament 3\UTGame'
$src = Join-Path $user 'Src\ForgeCam'
$ini = Join-Path $user 'Config\UTEditor.ini'
$u = Join-Path $user 'Unpublished\CookedPC\Script\ForgeCam.u'
New-Item -ItemType Directory -Force (Join-Path $src 'Classes'), (Split-Path $u) | Out-Null
Copy-Item -Force (Join-Path $PSScriptRoot 'ForgeCam\Classes\*.uc') (Join-Path $src 'Classes')
if (Test-Path -LiteralPath $u) { Remove-Item -LiteralPath $u }
$before = [IO.File]::ReadAllBytes($ini)
try {
    $text = Get-Content -LiteralPath $ini | Where-Object { $_ -notmatch '^ModPackages=ForgeCam\s*$' } | ForEach-Object {
        $_; if ($_ -match '^\[ModPackages\]') { 'ModPackages=ForgeCam' } }
    Set-Content -LiteralPath $ini -Value $text
    $p = Start-Process -FilePath (Join-Path $bin 'UT3.exe') -ArgumentList 'make -useunpublished -unattended -forcelogflush -auto' -WorkingDirectory $bin -PassThru
    # the compiler window stays open when it is done: the finished .u or the result line is the sign to close it
    $log = Join-Path $user 'Logs\Launch.log'
    $began = Get-Date
    $deadline = (Get-Date).AddSeconds(240)
    while (-not $p.HasExited -and (Get-Date) -lt $deadline -and -not (Test-Path -LiteralPath $u) -and
           -not ((Get-Item -LiteralPath $log -ErrorAction SilentlyContinue).LastWriteTime -gt $began -and
                 (Select-String -LiteralPath $log -Pattern 'Failure - \d+ error' -Quiet -ErrorAction SilentlyContinue))) { Start-Sleep 1 }
    Start-Sleep 4
    if (-not $p.HasExited) { Stop-Process -Id $p.Id -Force; [void]$p.WaitForExit(10000) }
} finally { [IO.File]::WriteAllBytes($ini, $before) }
Get-ChildItem (Join-Path $user 'Logs') -Filter '*.log' | Sort-Object LastWriteTime | Select-Object -Last 1 | Get-Content |
    Select-String -Pattern '\.uc\(\d+\)|Success -|Failure -' | Select-Object -Last 15 | ForEach-Object Line
if (-not (Test-Path -LiteralPath $u)) { throw 'ForgeCam.u was not built, see the lines above' }
"built $u"
