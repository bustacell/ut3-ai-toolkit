<!-- Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync. -->
# Camera shot files (`*.shot.json`)

Every tool of the UT AI toolkits that makes or plays a camera move reads and writes the same small format, so a
move made by one tool can be played by another: a stored map path flown in the game, the same move in Blender over
an exported map, a hand-made path checked for clearance.

A shot is one continuous camera move (no cut). A film is several shots, one file each.

```json
{"format": "ut-shot", "version": 1,
 "game": "ut99", "map": "CityIntro", "name": "Path_shot01",
 "fps": 60,
 "source": "campaths.py",
 "frames": [
  {"p": [-2366.5, 2439.4, -536.5], "at": [-2347.6, 3039.1, -536.5], "fov": 83.6, "roll": 0.0},
  ...
 ]}
```

| Field | Meaning |
|---|---|
| `game`, `map` | the game and map the coordinates belong to |
| `fps` | frames are evenly spaced, `1/fps` seconds apart |
| `p` | camera position in Unreal units, the map's own world coordinates (X forward, Y right, Z up) |
| `at` | a point the camera looks at; only the direction from `p` counts |
| `fov` | horizontal field of view in degrees, like the game's FOV setting |
| `roll` | degrees, optional (default 0) |

Any other top-level key is a free-form note (for example `source`, `start`). Frames rather than spline keys,
because every tool can play them back exactly and nothing depends on one tool's curve.

## Tools

```
python tools\shotfile.py info SHOT.shot.json
python tools\shotfile.py convert IN OUT [--fps 30] [--kdt 0.05] [--map NAME]
python tools\shotfile.py smooth VIEWS.txt OUT.shot.json --seconds 10 [--fps 30] [--map NAME]
python tools\shotfile.py plan SHOT.shot.json OUTDIR              (UT99: in-game capture plan)
blender -b -P tools\shot_camera.py -- SHOT.shot.json --scene MAP.gltf --out DIR [--every 60 | --video]
```

`smooth` makes a calm camera move from a few viewpoints you chose: a text file with one `p=x,y,z at=x,y,z fov=F` line
each. The camera flies a curve through all of them at an even speed, with a slow start and end.

`convert` reads and writes `*.shot.json`, `*.frames.json` (a list of frames, or `{"fps": .., "frames": [..]}`) and
key files (`*.keys.txt`, `*.ddpath.txt`: one `p=x,y,z at=x,y,z fov=F roll=R` line every `--kdt` seconds). In the
UT99 toolkit `campaths.py`, `flythrough.py` and `cam_path.py` write shot files, and `plan` turns any shot into a
plan for `Render-Flythrough.ps1`.

`shot_camera.py` animates a Blender camera along a shot over a map exported with `tools\unrealizer.py`. Unrealizer's
glTF uses 1 uu = 0.01 m; in Blender a game position (X, Y, Z) is at (X, -Y, Z) × 0.01, and the camera follows the same
mapping, so it lines up with the exported map.
