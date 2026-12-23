---
name: port-map
description: Port an Unreal Tournament 2003 map to Unreal Tournament 3 with the UT3 AI Toolkit - read the .ut2 from the user's own UT2003, rebuild its shapes, materials, ground, water, sky, fog, light, lifts, items and bot paths as UT3 packages and a level, let the UT3 editor build it, check it and play it with bots. Use when the user wants a UT2003 map in UT3, asks whether maps can be moved to Unreal Engine 3, or wants to repair or compare a ported map.
---

# Port a UT2003 map to UT3 (UT3 AI Toolkit)

Needs the user's own UT2003 and UT3. Both installs are only read. The result is a new map `<Name>-2K3` in the user's UT3
documents folder. Read `CLAUDE.md` first and talk to the user in plain words.

**The original map and its textures belong to Epic Games or the map's author. A port is for the user's own machine: never
upload or share it, and say so once.** A map the user made themselves is theirs to share.

## Steps

1. **Set up.** `ut2003Root` in `config.json` (the folder with `Maps`, `Textures` and `StaticMeshes`).
2. **Port and build.** `.\tools\portmap\Port-Map.ps1 -Map DM-Antalus` (5 to 40 seconds of reading, then the UT3 editor opens,
   builds and closes by itself, 2 to 10 minutes; tell the user before). UT3 and its editor must be closed. `-Draft` builds
   with coarse shadows in half the time: use it until the map is right. `-NoBuild` only writes the files.
3. **Read the report.** It lists what was rebuilt and what was left out, how well the lamps match the original light
   ("typical error"), and the map check. Fix every PROBLEM. Notes are for the user: "in the original only with a jump" are
   spots UT3's bots will not go to by themselves, because UT3 looks for walks between path nodes, not for jumps.
4. **Look.** `.\tools\mapgen\Play-Map.ps1 -Map DM-Antalus-2K3` plays it with bots and takes pictures. Compare with the
   original from the same spots before you say it is right.

## What it does

| UT2003 | UT3 |
| --- | --- |
| level surfaces (BSP) | static meshes, cut into tiles, with the exact corners and texture positions |
| static meshes | the same meshes with their corners and texture layers; their simple collision shapes as well |
| textures | copied bit by bit (DXT) or decoded (palette, RGBA) |
| shaders, combiners, panners, scalers, oscillators, environment maps, final blends | material graphs built from the same steps |
| terrain | meshes with all layers blended by their masks, quads that were cut out stay cut out |
| grass and other plants of a terrain layer | plant meshes with the ground's light in them |
| water sheets | moving water with the sky in it |
| models that wear a second texture (`UV2Texture`) | the same three ways: a pattern on top, baked light, or a whole new skin |
| sky room | the same shapes around the map, grown to horizon size, with the light of the sky room's own lamps in them |
| fog | computed in every material, zone by zone: UT2003's fog ends at a distance, UT3's never does |
| lamps and sun | their colour and size, their strength solved from the light the original map has stored on its surfaces |
| lifts, doors, looping and spinning parts | movers with real Kismet and Matinee, with stops for bots |
| weapons, ammo, health, armour, double damage, flags, jump pads, teleporters | UT3's own, in the same places |
| path nodes, doors on the way | path nodes; UT3 finds the links itself |
| volumes that block, hurt, kill, lift or hold water | the same volumes; shapes with dents are cut into pieces or become invisible walls |

Left out, and named in the report: adrenaline (UT3 has none), glows around lamps, smoke and other particles, sounds of
the place, decals. Bots cross gaps only where UT3's own path builder finds a way.

## Traps, all found the hard way

- **Twice the sun.** A light in a `.t3d` must name its template and replace the right entry of `Components`, or the game
  adds a second sun and sky light of brightness 1 while it loads. `t3d.py` does that.
- **Black or missing meshes.** The game does not finish raw packages, only the editor does. The meshes and materials are
  written to `_RawMesh` and `_RawMat`, the editor renames them into new packages (`OBJ RENAME`, `OBJ SAVEPACKAGE`, see `post.txt`).
- **Names that end in a number.** `Wall_7` is the text `Wall` with the number 8 behind it. `Upk.fname` splits it.
- **A grey checkerboard** is a material UT3 could not compile. The build says which. `PixelDepth` does not work on solid
  materials; the distance comes from `ScreenPosition`, output A.
- **Red and blue swapped.** Colours in UT2003's properties are stored blue first, stored light and corner colours red first.
- **Too dark, too grey, too hazy.** UT2003 adds colours up as they are on screen, UT3 adds light and turns the sum into screen
  colours at the end. Where many lamps, a haze or thin clouds overlap the two differ. The port gives its level a tone curve
  (`TONE` in `materials.py`, Scene_MidTones in the level's post process settings, set by `kismet.py`) and mixes everything
  with the exponent 2.2 / TONE. A higher TONE is closer to UT2003, but darkens UT3's own weapons and players.
- **The light law.** Stored light = 1.57 x brightness/255 x colour x (1-(d/r)^2)^2 x cos, shown as texture x 2 x (stored +
  ambient). The colour comes from the engine's own hue table, not from standard HSV (that one turns warm lamps yellow), and
  ambient light follows a curve: b = 1.4 x brightness/255, then b x 0.7/(0.01 + sqrt b). Spot lamps fall off with the square
  of (cos - s)/(1 - s), s = 1 - cone/256.
- **Floors too bright, stairs flat.** UT3 bakes light along three slanted directions, so a lamp that only grazes a wall still
  gives it more than half of its light. In UT2003 it fades to nothing. One strength per lamp cannot please floor and wall at
  once, so the port uses UT3's light channels: floors, ceilings, the four wall sides and three groups of models each get
  their own strength of the lamps that matter to them (`lightfit.py`). `shadows.py` works out which spots a lamp cannot see.
  The report says how close it gets ("typical error", most maps 10 to 20 %). Copies of lamps count as "lamps for some things only".
- **Black players.** UT2003 never lets a player get darker than a fixed level, UT3 does. The port adds a weak sky light that
  shines on players only (`PLAYERS`).
- **White or black lifts.** UT3 bakes no light on things that move (they stay black), and a light environment gives them all
  lamps at once (they burn out). So a moving part gets a mesh of its own that brings its light along, corner by corner: what
  UT2003 stored for it, or else its strongest lamps (`rest_light`).
- **Coloured soup.** 29 of Epic's own maps are repaired by UT2003's engine while they load (`UGameEngine::FixUpLevel`, the log
  says "Fixing up DM-Curse3"). Mostly it pushes the fog away from the eye. The numbers in those map files are not what the
  game shows: `ENGINE_FOG` in `port_map.py` has the real ones, read out of the running game.
- **Black stones.** A model with many small faces needs a bigger light map than its size suggests: a face without a pixel of
  its own stays black. `meshes.unwrap` gives every face at least two pixels and lets the map grow.
- **Bots stuck at doors.** A door is not a floor: its path node belongs on the ground below, not on a ledge of the door. The
  editor also pushes path nodes out of closed doors, up to a height no bot reaches. The doors are saved without collision
  and `kismet.py` makes them solid after the paths are built. UT3's own door markers made bots wait for ever.
- **Invisible walls.** UT3's volumes cannot have dents. Given one, UT3 fills the dent or drops the collision altogether,
  without a word. 15 of Epic's maps have such volumes (floors smoothed for walking, lava around islands): `solids.py`
  finds them; blocking ones become unseen meshes with the exact faces, the others are cut into pieces without dents.
- **Path nodes in the air** (48 or 96 units too high) mean that something solid is where the node stands. Ask the game with
  a trace from the node downwards: it names what is there.
- **Ghosts.** What a mapper deleted can still be in the map file, marked `bDeleteMe`: 485 lamps and 48 player starts in
  DM-DE-Grendelkeep, something in more than 40 stock maps. The game never shows them, so the port must not bring them back.
- **Volumes that were switched off** (no collision, or not for players) are still in the map files. They must stay off.
- **A grey plane in the teleporter.** UT3's teleporter shows one; UT2003's is invisible and as wide as its cylinder says.
- **Mountains in the middle of the map.** A model of the sky room can have its pivot outside of it. What counts is where its
  corners are.
- **Shine in the dark.** The Specular part of a UT2003 shader is lit by the lamps like the colour itself. It does not glow.
- **Holes in the floor.** The first three corners of a surface can lie on one line. Take the normal from all corners.
- **A sky that glows, or a black one.** Surfaces in the sky room without the Unlit flag are lit by lamps in there. Without
  any lamp the room is as bright as its textures, and clouds that only darken (Modulate) take no light at all.
- **A purple lamp.** A ColorModifier inside a shader does nothing in UT2003, whatever its name says.
- **One ground texture over everything.** UT2003 does not draw a terrain layer (after the first) that has no mask.
- **Mirrored or half-size ground textures.** Each terrain layer stores its texture matrix. Use that, not `UScale`.
- **A lift bots do not see.** The mover needs `bCollideActors` and `bBlockActors`, or its `LiftCenter` falls through to the
  floor below while the paths are built. The editor cannot import Kismet from text: `kismet.py` adds it to the saved map.
- **Files that grow.** Light maps and textures in a map store their own file position. When something is added in front,
  every one of those numbers has to move too (`kismet.py`).

## Files

`port_map.py` (the level), `ue2src.py` (reads UT2003 packages), `materials.py`, `meshes.py`, `solids.py` (volumes),
`lightfit.py` and `shadows.py` (strength of the lamps),
`upk.py` (writes UE3 packages), `kismet.py` (tone curve, moving parts, doors), `Port-Map.ps1` (all steps). Everything goes to `output\portmap\<Name>-2K3`.
