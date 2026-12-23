# UT3 AI Toolkit

> **New here? Read [START-HERE.md](START-HERE.md)**: from zero to your first UT3 floor plan in about 15 minutes,
> no coding needed.
>
> **Download:** the [latest release](../../releases/latest) has the whole toolkit as one ZIP (a new one is published
> with every update), or clone the repository.
>
> **Status: early public preview.** The UT3 sister of the UT99, UT2003, UT2004 and UT4 AI Toolkits, built with an AI
> coding agent (Claude Code). Expect rough edges.
>
> **No game content is included.** You need your own copy of Unreal Tournament 3. Maps, static meshes and textures
> are read from *your* install at run time and never redistributed. Unreal Tournament 3 is © Epic Games, Inc. This
> is an unofficial fan project, not affiliated with or endorsed by Epic Games. See [NOTICE.md](NOTICE.md).
>
> **Your install stays untouched** by the map atlas (it only reads).

Tools for Unreal Tournament 3, built the same way as the UT99, UT2003, UT2004 and UT4 AI Toolkits but kept apart
from them (different engine generation, different file formats).

**Status: the map atlas, map generation, map ports from UT2003 and bot films work.** The atlas draws top-down floor plans (PNG + SVG) of every stock UT3 map, Titan Pack
included, with items, spawns, flags, Warfare nodes and links, vehicles, teleporters, jump pads, lifts and the bots'
paths, and exports them as website data.

## Map atlas

```powershell
python -m pip install -r requirements.txt
python tools\start.py --game C:\Games\UT3                  # writes ut3Root into config.json
python tools\atlas\map_atlas.py DM-Deck WAR-Torlan          # output\atlas\<map>\: JSON, SVG and PNG sheets
python tools\atlas\map_atlas.py DM-Deck --paths             # with the bot path network
python tools\atlas\map_atlas.py --all                       # every playable map, custom maps under CookedPC too
python tools\atlas\site_export.py output\atlas output\site\map-atlas-ut3 --toolkit "ut3-ai-toolkit"
```

How it decides what is a floor:

- **Collision, not looks.** Players collide with a static mesh's simplified hulls, or with its triangles when the
  mesh says so. Meshes without collision give no floor. Terrain, BSP and the invisible volumes players walk on count.
- **Seen by somebody.** UT3 maps stand in large backdrops. A floor stays only where a path node or an item has a
  clear line of sight to it, so streets behind a fence are not drawn.

Known limits: most power cores hover over a gap in the plan (their pedestal is part of the core, not of the map),
paths across water have no floor under them, and the map file does not say which team owns which power
core (the plan colours the first one red).

## Maps from code

A Python program describes the map (rooms, ramps, lights, items, bot paths); the UT3 editor builds it, and a checker
compares the result with the program.

```powershell
python tools\mapgen\arena.py output\mapgen\DM-AIFoundry.t3d                              # example: a two-level arena
.\tools\mapgen\Build-Map.ps1 -T3D output\mapgen\DM-AIFoundry.t3d -Map DM-AIFoundry      # about half a minute
.\tools\mapgen\Play-Map.ps1 -Map DM-AIFoundry                                          # a match with bots, pictures
```

The editor window opens for the build and closes again; it is driven without your mouse or keyboard. The map lands in
`Documents\My Games\Unreal Tournament 3\UTGame\Unpublished\CookedPC\CustomMaps`, not in the install. To play it
yourself, start UT3 with `-useunpublished`:

```powershell
UT3.exe "DM-AIFoundry?Game=UTGame.UTDeathmatch?NumPlay=5" -useunpublished
```

To share a map, pass on the one `.ut3` file. Other players put it in
`Documents\My Games\Unreal Tournament 3\UTGame\Published\CookedPC\CustomMaps` (create the folder when it is missing)
and need no extra start option. The file only refers to the game's own materials and models.

`tools\mapgen\t3d.py` has the shapes (boxes, ramps, prisms, pyramids, stairs), lights, stock meshes, items and jump
pads, flag bases and team starts for CTF maps. `Film-Map.ps1` takes pictures from camera points in the map, flies through
it or films a bot match (compile its camera once with `Build-ForgeCam.ps1`). In an agent, `/map-gen` follows the whole way from an idea to a tested map.

## Maps from UT2003

You own both games? Then a UT2003 map can live in UT3: same shapes, same textures, same light, with UT3's weapons, bots
and physics.

```powershell
python tools\start.py --ut2003 C:\Games\UT2003             # once: writes ut2003Root into config.json
.\tools\portmap\Port-Map.ps1 -Map DM-Antalus              # reads it, writes it, builds it: DM-Antalus-2K3
.\tools\mapgen\Play-Map.ps1 -Map DM-Antalus-2K3           # a match with bots, pictures
```

There is no common file format, so nothing is imported. `port_map.py` reads the UT2003 packages and writes UT3 ones:
meshes with every corner in place, textures bit by bit, shaders as material graphs, terrain with its layers and grass,
water, sky, distance fog, and lamps whose strength is solved from the light the old map has stored on its surfaces.
Lifts and doors become movers with real Kismet that bots know how to use. The UT3 editor then builds the level by itself
and a checker looks for anything lost on the way.

What does not come along: adrenaline (UT3 has none), particles, sounds of the place, decals. Bots walk; a jump somebody
set by hand for UT2003's bots has no counterpart. **The maps and textures belong to their makers: a port is for your own
PC, please do not upload it.** In an agent, type `/port-map`.

## Bot film

A director follows the bots, on foot and in vehicles, and cuts to whoever is fighting or carrying the flag; the recorder
films the game window; a picker turns the best moments into a highlight reel.

```powershell
.\tools\mapgen\Build-ForgeCam.ps1                                              # once: compiles the camera
.\tools\mapgen\Film-Map.ps1 -Map DM-Deck -Seconds 120 -Bots 8 -Skill 7 -Sound  # a match, filmed with the game's sound
python tools\mapgen\film_pick.py reel.mp4 take1.mp4 take2.mp4 --seconds 60      # the best moments
```

Needs ffmpeg 8 or newer and `python -m pip install opencv-python soundcard`. Every kill is logged, so the reel prefers
clips with kills on camera. In an agent, type `/bot-film`.

## Looking into a package

```powershell
python tools\atlas\ue3dump.py DM-Deck --summary            # package version, compression, classes
python tools\atlas\ue3dump.py DM-Deck --actors             # spawns, weapons, health, flags, nodes with positions
python -m unittest discover -s tests                       # tests on made-up data, no game needed
```

`ue3pkg.py` reads UE3 packages: the summary, LZO or zlib compressed chunks, names, imports, exports and tagged
properties. `lzo1x.py` is a pure-Python LZO1X decompressor; when `python-lzo` is installed it is used instead.
`ue3geo.py` reads the geometry, `sight.py` does the line-of-sight test, `atlas_read.py` puts a map together.

## Credits

The package reader, the geometry layouts and the LZO decompressor are Python ports of parts of [gmv](https://github.com/shibisty/gmv)
(MIT). See NOTICE and THIRD-PARTY-LICENSES.md. `docs/PARSER-CHOICE.md` explains why gmv and not the other UT3
readers.
