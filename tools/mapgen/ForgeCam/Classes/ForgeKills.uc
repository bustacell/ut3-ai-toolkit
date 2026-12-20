//=============================================================================
// ForgeKills: writes every kill of a filmed match into the log, on the same clock as the director's cuts:
//   ForgeFilm kill <seconds since rolling> <killer|victim|off> <killer name> > <victim name>
// killer / victim: the bot on camera made the kill / died; off: it happened away from the camera. film_pick.py
// prefers clips with kills on camera. Only listens: scores and rules stay as they are. Suicides, falls and team
// kills are left out. Spawned by ForgeCamMut when a film starts rolling.
//=============================================================================
class ForgeKills extends GameRules;

var ForgeCamMut Cam;

function Listen(ForgeCamMut M)
{
    Cam = M;
    if (WorldInfo.Game.GameRulesModifiers == None)
        WorldInfo.Game.GameRulesModifiers = self;
    else
        WorldInfo.Game.GameRulesModifiers.AddGameRules(self);
}

function ScoreKill(Controller Killer, Controller Killed)
{
    local string OnCamera;

    if (Cam != None && Cam.bRun && Killer != None && Killed != None && Killer != Killed
        && Killer.PlayerReplicationInfo != None && Killed.PlayerReplicationInfo != None
        && (Killer.PlayerReplicationInfo.Team == None
            || Killer.PlayerReplicationInfo.Team != Killed.PlayerReplicationInfo.Team))
    {
        OnCamera = "off";
        if (Cam.Who != None && Killer.Pawn == Cam.Who)
            OnCamera = "killer";
        else if (Cam.Who != None && (Killed.Pawn == Cam.Who || Cam.Who.Controller == Killed))
            OnCamera = "victim";
        `log("ForgeFilm kill" @ (WorldInfo.TimeSeconds - Cam.Began) @ OnCamera
            @ Killer.PlayerReplicationInfo.PlayerName @ ">" @ Killed.PlayerReplicationInfo.PlayerName);
    }
    Super.ScoreKill(Killer, Killed);
}

defaultproperties
{
}
