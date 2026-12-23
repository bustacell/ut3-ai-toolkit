# UT3 AI Toolkit

Sister project of the UT99, UT2003, UT2004 and UT4 AI Toolkits, for Unreal Tournament 3 (Unreal Engine 3, package
version 512, cooked and LZO-compressed maps in `UTGame\CookedPC\Maps`). Never mix code or data of the other toolkits
into this repo, and never point it at their repos. Ports from them are copied and adapted here.

- Game install: `config.json` `ut3Root` (gitignored). The atlas only reads game files; never change stock files or
  the game's ini files. Generated maps go to the user's own UT3 documents folder, never into the install.
- Privacy: `.githooks\pre-commit` runs `tools\check_private.py` (enable with `git config core.hooksPath .githooks`).
  Nothing personal in Git; never bypass the hook.
- Skills: `.claude\skills\start` (first steps), `map-atlas`, `map-gen`, `port-map` and `bot-film`; `.agents\skills` points Codex to them, keep both in sync.
- Map atlas: `tools\atlas\map_atlas.py` (batch) runs `atlas_read.py` (map to JSON; uses `ue3pkg.py`, `ue3geo.py`,
  `sight.py`, `levels.py`, `map_info.py`), then `atlas_draw.py`; `site_export.py` writes the website data.
- `levels.py`, `atlas_draw.py`, `site_export.py` and the other files whose first line says "Shared file" come from
  the toolkit core: change them there and sync, never here. `atlas_read.py` and `map_atlas.py` are UT3's own.
- Map generation: a program like `tools\mapgen\arena.py` writes a `.t3d` with `t3d.py`; `Build-Map.ps1` builds it in
  the UT3 editor and runs `check_map.py`; `Play-Map.ps1` plays it with bots and takes pictures. Format and editor
  traps are in `.claude\skills\map-gen\SKILL.md`.
- Map ports: `tools\portmap\Port-Map.ps1` reads a UT2003 map (`ut2003Root`), writes UT3 packages and a `.t3d` without the
  editor, builds with `Build-Map.ps1` and adds the Kismet of lifts and doors to the saved map. How and why is in
  `.claude\skills\port-map\SKILL.md`. A ported map holds other people's artwork: never commit, publish or upload one.
- Bot film: `Film-Map.ps1` records a match directed by the ForgeCam mutator (`Build-ForgeCam.ps1` after each change of its
  `.uc` files), `film_pick.py` cuts the reel. `film_pick.py`, `loop_rec.py` and `Complete-Take.ps1` are shared files.
- Check after a change to the reader: path nodes and the points between them should have floor beneath. Exceptions
  are water (also nodes about 50 uu above its surface), low gravity, moving bridges, vehicle spawns in the air and
  power cores.
- Traps of UT3 maps:
  - The level's BSP Model is the one the Level object refers to, not the biggest one inside it.
  - kDOP triangles are stored clockwise seen from outside; hulls and boxes are wound by `outward()`.
  - `NavReference` (ReachSpec ends) calls its field `Nav`, `ActorReference` calls it `Actor`.
  - Blocking volumes are walked on (ramps over stairs). A volume can have several convex parts: judge each part, or
    a door frame becomes a wall.
  - BSP surfaces that are only invisible still carry players.
  - Titles and player counts are in the Config `.ini` and the `.int` files, not in the map.
- Third-party code: `ue3pkg.py`, `lzo1x.py` and the layouts in `ue3geo.py` come from gmv (MIT). Keep the credit in NOTICE and
  THIRD-PARTY-LICENSES. Never copy code from GPL projects (Unrealizer) or projects without a license (ext-mv).
- Trap: our LZO module is `lzo1x.py`, not `lzo.py`: the optional `python-lzo` package is imported as `lzo`, and a
  module of the same name next to the scripts shadows it.
- UT3 export table (version 512 < 543) still has the component map (count + 12 bytes each) after SerialOffset.
