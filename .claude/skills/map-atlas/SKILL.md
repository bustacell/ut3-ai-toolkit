---
name: map-atlas
description: Make top-down floor plans (PNG + SVG) of Unreal Tournament 3 maps with the UT3 AI Toolkit - floors from BSP, static mesh collision and terrain, levels, items, spawns, flags, Warfare cores, nodes and links, vehicles, lifts, teleporters, jump pads and bot paths - for one map, a list, or every map of an install, plus website data (catalog.json, per-map JSON, SVGs). Use when the user asks for UT3 map overviews, floor plans, map stats or the map atlas website data.
---

# Map atlas (UT3 AI Toolkit)

Read `CLAUDE.md` and `README.md` first. Everything only reads the game install.

- One or more maps: `python tools\atlas\map_atlas.py DM-Deck WAR-Torlan --paths` (about half a minute for a small map,
  a minute or two for a big one). Custom maps work too when their `.ut3` lies somewhere under `UTGame\CookedPC`.
- Every playable map: `python tools\atlas\map_atlas.py --all` (menu, intro and mission maps are left out; a failing
  map does not stop the batch; results in `output\atlas\_batch.json`). Run it in the background, about 10 to 20
  minutes for the stock maps. `--prefix WAR-` limits it, `--skip-done` continues, `--jobs 4` uses less memory.
- Website data in the UT99 Map Atlas layout: `python tools\atlas\site_export.py output\atlas output\site\map-atlas-ut3`
- What a map contains, as text: `python tools\atlas\ue3dump.py DM-Deck --actors`

Each map gets `output\atlas\<map>\`: `<map>.atlas.json` (all the data, good for questions about distances and items),
and a PNG and SVG per sheet (maps with stacked levels get one sheet per level and one for all).

Look at the PNGs before you report: floors that are scenery or missing floors show at a glance. Notes about parts
that could not be read are in each atlas JSON (`notes`).

What to know when you explain a plan:
- The map does not say which team owns which power core. The plan colours the first one red, the second blue: say
  that it can be the other way round.
- Water has no floor: paths across it look as if they cross nothing.
- A floor is drawn only where a path node or item can see it. A custom map without bot paths therefore shows less.
