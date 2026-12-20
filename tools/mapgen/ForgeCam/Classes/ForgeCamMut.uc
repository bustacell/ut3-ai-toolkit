//=============================================================================
// ForgeCam: pictures, camera flights and bot footage of a map (UT3 AI Toolkit). Build-ForgeCam.ps1 compiles it.
//   DM-Name?Game=UTGame.UTDeathmatch?SpectatorOnly=1?Mutator=ForgeCam.ForgeCamMut?<mode>
// Modes:
//   ?ForgeShots=1      a screenshot from every Note with Tag=ForgeCam (Text "label fov=95"), then quit
//   ?ForgeFly=<uu/s>   a smooth flight through the Notes with Tag=ForgeFly (Text "fly 3"; FOV from the first), then quit
//   ?ForgeFilm=<s>     a director that follows the bots and cuts to the one who fights or carries a flag, then quit
//                      (cuts, kills and the game's speed go to the log as "ForgeFilm ..." lines, film_pick.py reads them)
// ?ForgeSpeed=<0.1..1>: the whole game runs slower by this factor, so a live recording misses nothing.
// ?ForgeMusic=1: leave the map's music on while filming (off by default: cut music sounds broken in a reel).
// ?ForgeSettle=<s>: wait before the start (default 8). ?ForgeDist=<uu>: distance of the bot camera (default 210).
//=============================================================================
class ForgeCamMut extends UTMutator;

var PlayerController PC;
var ForgeCamera Cam;
var array<Note> Views, Path;
var array<float> PathLen;
var float FlySpeed, FilmTime, Settle, Dist, T, Began, CutAt, LostAt, GameRate;
var int Idx;
var bool bRun, bShots, bPosed, bNewShot, bMusic;
var Pawn Who;
var vector CamPos, CamLook;

function InitMutator(string Options, out string ErrorMessage)
{
    Super.InitMutator(Options, ErrorMessage);
    bMusic = class'GameInfo'.static.ParseOption(Options, "ForgeMusic") == "1";
    bShots = class'GameInfo'.static.ParseOption(Options, "ForgeShots") == "1";
    FlySpeed = float(class'GameInfo'.static.ParseOption(Options, "ForgeFly"));
    FilmTime = float(class'GameInfo'.static.ParseOption(Options, "ForgeFilm"));
    Settle = float(class'GameInfo'.static.ParseOption(Options, "ForgeSettle"));
    Dist = float(class'GameInfo'.static.ParseOption(Options, "ForgeDist"));
    GameRate = float(class'GameInfo'.static.ParseOption(Options, "ForgeSpeed"));
    if (Settle <= 0)
        Settle = 8;
    if (Dist <= 0)
        Dist = 210;
    SetTimer(1.0, true, 'Prepare');
}

static function float FovOf(string Text)
{
    local int i;

    i = InStr(Caps(Text), "FOV=");
    return i < 0 ? 90.0 : FClamp(float(Mid(Text, i + 4)), 10, 170);
}

// find the viewer, start the match, take the camera
function Prepare()
{
    local Note N;
    local int i;

    if (PC == None)
        foreach WorldInfo.AllControllers(class'PlayerController', PC)
            break;
    if (PC == None)
        return;
    if (WorldInfo.Game.bWaitingToStartMatch && FilmTime > 0)
        WorldInfo.Game.StartMatch();
    if (FilmTime > 0 && !bMusic)
        PC.SetAudioGroupVolume('Music', 0.0);
    if (PC.myHUD != None)
        PC.myHUD.bShowHUD = false;
    if (Cam == None)
    {
        foreach AllActors(class'Note', N)
        {
            if (N.Tag == 'ForgeCam')
                Views.AddItem(N);
            if (N.Tag == 'ForgeFly')
            {
                for (i = 0; i < Path.Length; i++)
                    if (int(Mid(Path[i].Text, 4)) > int(Mid(N.Text, 4)))
                        break;
                Path.InsertItem(i, N);
            }
        }
        Cam = Spawn(class'ForgeCamera');
        if (FilmTime <= 0 && UTGame(WorldInfo.Game) != None)
            UTGame(WorldInfo.Game).KillBots();           // the game fills the spectator's place with a bot
        if (Path.Length > 0)
            Pose(Path[0].Location, Path[0].Rotation, FovOf(Path[0].Text));
        `log("ForgeCam:" @ Views.Length @ "views," @ Path.Length @ "flight points");
    }
    PC.SetViewTarget(Cam);
    if (GameRate > 0 && GameRate < 1)
        WorldInfo.Game.SetGameSpeed(FMax(0.1, GameRate));
    if (WorldInfo.TimeSeconds < Settle || bRun)
        return;
    bRun = true;
    Began = WorldInfo.TimeSeconds;
    `log("ForgeCam start");
    if (FilmTime > 0)
    {
        Spawn(class'ForgeKills').Listen(self);
        `log("ForgeFilm rate" @ WorldInfo.TimeDilation);     // game seconds per real second
    }
    if (bShots)
        SetTimer(0.7, true, 'NextShot');
}

function Pose(vector L, rotator R, optional float F)
{
    Cam.SetLocation(L);
    Cam.SetRotation(R);
    if (F > 0)
        Cam.FOVAngle = F;
}

function NextShot()
{
    if (Idx >= Views.Length)
    {
        Finish();
        return;
    }
    if (!bPosed)
        Pose(Views[Idx].Location, Views[Idx].Rotation, FovOf(Views[Idx].Text));
    else
    {
        `log("ForgeCam shot" @ Idx @ Views[Idx].Text);
        PC.ConsoleCommand("shot");
        Idx++;
    }
    bPosed = !bPosed;
}

function Finish()
{
    `log("ForgeCam done");
    ClearTimer('NextShot');
    PC.ConsoleCommand("quit");
}

static function vector Curve(vector A, vector B, vector C, vector D, float U)
{
    return 0.5 * (2 * B + (C - A) * U + (2 * A - 5 * B + 4 * C - D) * U * U + (3 * B - A - 3 * C + D) * U * U * U);
}

function Note At(int i)
{
    return Path[Clamp(i, 0, Path.Length - 1)];
}

function Fly(float DeltaTime)
{
    local int i;
    local float D, Total, U;
    local vector L, V;

    if (PathLen.Length == 0)
        for (i = 0; i < Path.Length - 1; i++)
            PathLen[i] = VSize(Path[i + 1].Location - Path[i].Location);
    for (i = 0; i < PathLen.Length; i++)
        Total += PathLen[i];
    T += DeltaTime * FlySpeed * FClamp(FMin(T, Total - T) / (FlySpeed * 1.2) + 0.12, 0.12, 1.0);   // soft start and stop
    D = T;
    if (D >= Total - 4)
    {
        Finish();
        bRun = false;
        return;
    }
    for (i = 0; i < PathLen.Length - 1 && D > PathLen[i]; i++)
        D -= PathLen[i];
    U = FClamp(D / PathLen[i], 0, 1);
    L = Curve(At(i - 1).Location, At(i).Location, At(i + 1).Location, At(i + 2).Location, U);
    V = Curve(vector(At(i - 1).Rotation), vector(At(i).Rotation), vector(At(i + 1).Rotation), vector(At(i + 2).Rotation), U);
    Pose(L, rotator(V));
}

// how much a bot is worth watching right now
function float Worth(UTBot B)
{
    local float W;
    local Pawn P;

    P = B.Pawn;          // on foot or in a vehicle
    if (P == None || P.Health <= 0)
        return -1;
    W = FRand();
    if (B.Enemy != None && B.LineOfSightTo(B.Enemy))
        W += 3 - FMin(2, VSize(B.Enemy.Location - P.Location) / 1200);
    if (UTPlayerReplicationInfo(B.PlayerReplicationInfo) != None && UTPlayerReplicationInfo(B.PlayerReplicationInfo).bHasFlag)
        W += 3;
    if (B.Enemy == None && VSize(P.Velocity) < 60)      // waiting, or parked in a vehicle
        W -= 0.9;
    if (P == Who)
        W -= 1.5;
    return W;
}

function Director(float DeltaTime)
{
    local UTBot B;
    local Pawn Best;
    local float W, Top, K, Away;
    local vector Dir, Want, HitLoc, HitNorm, Head, Aim;

    if (WorldInfo.TimeSeconds - Began > FilmTime)
    {
        Finish();
        bRun = false;
        return;
    }
    if (Who == None || Who.Health <= 0 || Who.bDeleteMe)
    {
        if (LostAt == 0)
            LostAt = WorldInfo.TimeSeconds;
        if (WorldInfo.TimeSeconds - LostAt > 1.1)      // stay on a fallen bot for a moment
            CutAt = 0;
    }
    else if (Who.Controller == None && LostAt == 0)     // the bot changed into or out of a vehicle
        CutAt = 0;
    if (WorldInfo.TimeSeconds > CutAt)
    {
        Top = -1;
        foreach WorldInfo.AllControllers(class'UTBot', B)
        {
            W = Worth(B);
            if (W > Top)
            {
                Top = W;
                Best = B.Pawn;
            }
        }
        if (Best == None)
            return;
        Who = Best;
        LostAt = 0;
        CutAt = WorldInfo.TimeSeconds + 4.5 + 3 * FRand();
        bNewShot = true;
        `log("ForgeFilm cut" @ (WorldInfo.TimeSeconds - Began) @ Who.PlayerReplicationInfo.PlayerName);
    }
    if (Who == None || LostAt > 0)
        return;
    Head = Who.Location + vect(0,0,52);
    Dir = vector(Who.Rotation);
    if (Who.Controller != None && Who.Controller.Enemy != None && Who.Controller.LineOfSightTo(Who.Controller.Enemy))
        Dir = Normal(Who.Controller.Enemy.Location - Who.Location);
    Dir.Z *= 0.35;
    Dir = Normal(Dir);
    Away = Vehicle(Who) != None ? Dist + 2.2 * Who.GetCollisionRadius() : Dist;
    Want = Head - Dir * Away + vect(0,0,38) + (Dir cross vect(0,0,1)) * 46;
    if (Trace(HitLoc, HitNorm, Want, Head, false, vect(14,14,14)) != None)
        Want = HitLoc + HitNorm * 4;
    Aim = Who.Location + vect(0,0,8) + Dir * 300;       // low enough to keep the whole bot in the picture
    K = bNewShot ? 1.0 : FMin(1, DeltaTime * 5.5);
    CamPos += (Want - CamPos) * K;
    CamLook += (Aim - CamLook) * (bNewShot ? 1.0 : FMin(1, DeltaTime * 4));
    if (Trace(HitLoc, HitNorm, CamPos, Head, false, vect(10,10,10)) != None)
        CamPos = HitLoc + HitNorm * 4;
    bNewShot = false;
    Pose(CamPos, rotator(CamLook - CamPos), 92);
}

event Tick(float DeltaTime)
{
    if (!bRun || Cam == None)
        return;
    if (FlySpeed > 0 && Path.Length > 3)
        Fly(DeltaTime);
    else if (FilmTime > 0)
        Director(DeltaTime);
}

defaultproperties
{
}
