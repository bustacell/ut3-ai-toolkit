---
name: map-gen
description: Build a playable Unreal Tournament 3 map from code with the UT3 AI Toolkit - write the layout as a Python program that emits brushes, lights, items, player starts and path nodes as .t3d, build it in the UT3 editor (geometry, bot paths, baked lighting) without touching the mouse, then check it with a map checker, the atlas floor plan and a short match with bots. Use when the user wants to make or change a UT3 map from code, or asks for a generated UT3 map.
---

# Map generation (UT3 AI Toolkit)

You write a UT3 map as a Python program in `tools/mapgen/`, turn it into `.t3d` text, build it into a `.ut3` and check
it. Read `CLAUDE.md` first. Talk to the user in plain words.

Start from `tools/mapgen/arena.py` (DM-AIFoundry: a two-level hall with a centre platform, balconies, ramps, pillars,
lamps, crates, jump pads, weapons, armour and a path-node grid). `t3d.py` is the library under it: `shell`, `box`, `wedge`, `prism`,
`pyramid`, `stairs`, `light`, `skylight`, `mesh`, `start`, `flag_base`, `weapon`, `item`, `node`, `jump_pad`, `view`, and `Tex` for materials.

## Steps

1. **Layout.** Copy `arena.py` and change it. First `m.shell(...)`, a solid block at least 64 uu bigger than all rooms,
   then `CSG_Subtract` the rooms, then `CSG_Add` what stands in them. Keep track of solid footprints so path nodes land
   on free floor. `start`, `weapon`, `item` and `node` take the floor height and add what the stock maps use. Ramps up
   to about 30 degrees, with open floor in front of the foot.
2. **T3D.** `python tools\mapgen\arena.py output\mapgen\DM-Name.t3d`
3. **Build.** `.\tools\mapgen\Build-Map.ps1 -T3D output\mapgen\DM-Name.t3d -Map DM-Name` (about half a minute). UT3 and
   its editor must be closed. The editor window opens and closes by itself; tell the user before. The map goes to
   `Documents\My Games\Unreal Tournament 3\UTGame\Unpublished\CookedPC\CustomMaps`. `check_map.py` runs at the end:
   fix every PROBLEM, and look at notes about path nodes (often a blocked ramp).
4. **Floor plan.** `python tools\atlas\map_atlas.py "<full path of the .ut3>" --paths` and look at the PNG: items where
   planned, the bot paths joining all levels.
5. **Game run.** `.\tools\mapgen\Play-Map.ps1 -Map DM-Name` opens the game in a window, plays a match with bots and
   writes pictures to `output\mapgen`. Look at them: materials, light, bots on every level. For a view from a chosen
   spot, build a copy under another name with a single player start there: the first picture is taken from it.
6. **Pictures and footage.** Place camera points with `m.view("hall", at, look_at, fov)` (stills) and
   `m.view("fly 0", at, look_at, 95, "ForgeFly")`, `"fly 1"` ... (one flight). Compile the camera mutator once with
   `.\tools\mapgen\Build-ForgeCam.ps1`, then `.\tools\mapgen\Film-Map.ps1 -Map DM-Name -Stills`, `-Fly 420` or
   `-Seconds 60 -Bots 8` (a director follows the bots; `-Skill 7` is Godlike). Videos need ffmpeg 8 or newer. On a slow
   PC a live take misses pictures: `-Speed 0.25` runs the game slower while it is recorded, then speed the take up
   (`ffmpeg -i take.mp4 -vf "setpts=0.25*PTS,fps=60" -an smooth.mp4`).
7. **Sharing.** The `.ut3` file alone is enough. Other players put it in
   `Documents\My Games\Unreal Tournament 3\UTGame\Published\CookedPC\CustomMaps`. Never upload it yourself.

Light makes the map: one lamp per ceiling bay at 0.7 to 1, and strong colours (brightness 3 to 4) at the ends so players
know where they are. Even, bright light everywhere looks flat. A weak sky light (0.05 to 0.15) keeps the corners from going
black, and so do a few wide lights with `shadows=False` at 0.1 to 0.2.

## Capture the flag

Name the map `CTF-Name`. `m.flag_base(0, x, y, floor)` is red, `1` blue; `m.start(x, y, floor, look, team=0)` makes team
starts (8 per side). Path nodes must join both bases; a second way home makes better matches. Play and film it with
`-Game UTGameContent.UTCTFGame_Content`: the plain `UTGame.UTCTFGame` closes the game while the map loads.

## Materials and meshes

Names are `Package.Group.Name`, e.g. `LT_Floors.BSP.Materials.M_LT_Floors_BSP_Organic15b`; the packages are in
`UTGame\CookedPC\Environments` (HU_ human, LT_ Liandri, NEC_ Necris, ASC_ Asian). Names with `BSP` are made for
brushes. `python tools\atlas\ue3dump.py LT_Floors --class Material` lists a package's materials (also `StaticMesh`,
`MaterialInstanceConstant`); a MaterialInstanceConstant needs its class in front:
`MaterialInstanceConstant'Package.Group.Name'`. `Tex(name, tile=512)` repeats every 512 uu (stock maps: 128 to 512). Lamp
materials are sheets with one glowing strip: `band=(u0, u1)` lays just that strip along a face, e.g.
`Tex('ASC_Light.SM.Materials.M_ASC_Light_Sm_Freelight01', tile=256, band=(.08, .21))`. To choose materials by eye, build one
room with a panel of each.

**Your own picture** (a logo): put editor commands in a text file and pass it to `Build-Map.ps1 -Pre commands.txt`; they
run before the import. These make a 512x512 BMP into a material `MyTex.Logo_Mat` that keeps its own colours:

```
SET TextureFactory "Create Material?" True
SET TextureFactory "RGB To Diffuse" False
SET TextureFactory "RGB To Emissive" True
SET TextureFactory "Lighting Model" MLM_Unlit
NEW STANDALONE TextureFactory PACKAGE=MyTex NAME=Logo FILE=C:\pictures\logo.bmp
OBJ SAVEPACKAGE PACKAGE="MyTex" FILE="<your UT3 folder>\UTGame\Unpublished\CookedPC\CustomMaps\MyTex.upk"
```

Only one flag word may follow `NEW`. Lay it on a face once, the right way round, with
`Tex('MyTex.Logo_Mat', fit=1, fitv=1, udir=(0, 1, 0), vdir=(-1, 0, 0))`: `udir` and `vdir` are the world directions of the
picture's right and down, here for a floor seen while looking along +x (Unreal is left-handed: a wrong sign mirrors it).

## Traps

- UT3 levels start empty, not solid. Without the shell there is no floor, and bots get only translocator links.
- `UT3.exe run editor.rebuildmap` builds lighting and paths without a window, but triangles then show the wrong
  material and light. Always use Build All in the editor, as the script does. The map checker does not see this; the
  pictures do.
- A light's component must say `UseDirectLightMap=True`, `CastDynamicShadows=False` and static only, or the light is
  not baked and throws hard black shadows. It must also name the engine's template and take its place in `Components`, or
  the game adds a second lamp of brightness 1 while it loads: maps built before that was known look flat and pale, whatever
  their lamps say. `t3d.py` does both.
- A `CSG_Active` builder brush in the `.t3d` crashes the import. `MAP IMPORT` in a commandlet crashes too.
- A material only sticks when it is loaded before the brush: `t3d.py` puts one actor that refers to all of them first.
- The editor's `MAP EXPORT` closes it with an error, and `OBJ SAVEPACKAGE` writes an empty map. To see the editor's own
  text for something: `ACTOR SELECT ALL`, `EDIT COPY`, then read the clipboard.
- An open editor locks the map file.
- UT3 draws a black window while the PC's screen is switched off. `Play-Map.ps1` keeps the screen on while it runs.
- Paths with spaces break `FILE=`; the build script refuses them.
