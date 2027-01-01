# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
r"""One file format for camera shots, shared by every tool of the UT AI toolkits that makes or plays a camera move.

A shot is one continuous camera move (no cut), stored as <name>.shot.json:

  {"format": "ut-shot", "version": 1,
   "game": "ut99", "map": "CityIntro", "name": "intro_01",   # game and map the coordinates belong to
   "fps": 60,                                                # frames are evenly spaced, 1/fps seconds apart
   "frames": [{"p": [x, y, z], "at": [x, y, z], "fov": 90.0, "roll": 0.0}, ...],
   "source": "campaths.py", ...}                            # any further keys are free-form notes

  p     camera position in Unreal units, the game's own world coordinates (X forward, Y right, Z up)
  at    a point the camera looks at (any distance along the view direction; only the direction counts)
  fov   horizontal field of view in degrees, as the game's FOV setting
  roll  degrees, positive = the picture turns clockwise (UE roll); optional, default 0

Frames rather than spline keys, because every tool can play them back exactly and nothing depends on one
tool's curve; use resample() for another frame rate. A whole film is several shots (one file each).

  python tools\shotfile.py info SHOT.shot.json
  python tools\shotfile.py convert IN OUT [--fps 60] [--kdt 0.05] [--map NAME]
      IN/OUT by name: *.shot.json, *.frames.json (list of {p, at, fov[, roll]}), *.keys.txt or *.ddpath.txt
      (one "p=x,y,z at=x,y,z fov=F roll=R" line every --kdt seconds, the UT99 DDCam/DDFly key format)
  python tools\shotfile.py smooth KEYS.txt OUT.shot.json --seconds 10 [--fps 30] [--map NAME]
      a calm camera move through a few viewpoints you chose: one "p=x,y,z at=x,y,z fov=F roll=R" line each (fov and
      roll can be left out). Even speed along a curve through all of them, slow start and slow end (--no-ease: even)
  python tools\shotfile.py plan SHOT.shot.json OUTDIR [--kdt 0.05]
      route.json + flight.keys.txt for the UT99 in-game capture (Render-Flythrough.ps1 -Plan OUTDIR)

In Blender, tools\shot_camera.py turns a shot into an animated camera over a map exported with
tools\unrealizer.py (Unrealizer glTF: 1 uu = 0.01 m, Blender position = (X, -Y, Z) * 0.01).
"""
import argparse, json, math, os, re, sys

FORMAT, VERSION = 'ut-shot', 1
KEY_RE = re.compile(r'p=([-\d.e]+),([-\d.e]+),([-\d.e]+)\s+at=([-\d.e]+),([-\d.e]+),([-\d.e]+)'
                    r'(?:\s+fov=([-\d.e]+))?(?:\s+roll=([-\d.e]+))?')


def frame(p, at, fov=90.0, roll=0.0):
    return {'p': [float(v) for v in p], 'at': [float(v) for v in at], 'fov': float(fov), 'roll': float(roll)}


def new(frames, fps, game=None, map=None, name=None, **notes):
    shot = {'format': FORMAT, 'version': VERSION, 'game': game, 'map': map, 'name': name, 'fps': float(fps)}
    shot.update(notes)
    shot['frames'] = [frame(f['p'], f['at'], f.get('fov', 90.0), f.get('roll', 0.0)) for f in frames]
    return shot


def problems(shot):
    """Everything wrong with a shot, as readable lines (empty = valid)."""
    out = []
    if shot.get('format') != FORMAT:
        out.append(f'format is {shot.get("format")!r}, not {FORMAT!r}')
    if shot.get('version') != VERSION:
        out.append(f'version {shot.get("version")!r} (this reader knows {VERSION})')
    if not isinstance(shot.get('fps'), (int, float)) or shot['fps'] <= 0:
        out.append('fps must be a positive number')
    fr = shot.get('frames')
    if not isinstance(fr, list) or not fr:
        return out + ['frames must be a non-empty list']
    for i, f in enumerate(fr):
        try:
            p, at = [float(v) for v in f['p']], [float(v) for v in f['at']]
            if len(p) != 3 or len(at) != 3:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            out.append(f'frame {i}: p and at must be [x, y, z]')
            continue
        if p == at:
            out.append(f'frame {i}: at equals p (no view direction)')
        if not 1 <= float(f.get('fov', 90)) <= 170:
            out.append(f'frame {i}: fov {f.get("fov")} outside 1..170')
        if len(out) > 20:
            out.append('...')
            break
    return out


def load(path):
    with open(path, encoding='utf-8') as f:
        shot = json.load(f)
    bad = problems(shot)
    if bad:
        raise ValueError(f'{path}: ' + '; '.join(bad))
    return shot


def save(shot, path):
    bad = problems(shot)
    if bad:
        raise ValueError('; '.join(bad))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    head = {k: v for k, v in shot.items() if k != 'frames'}
    with open(path, 'w', encoding='utf-8', newline='\n') as f:  # one frame per line: diffable, still plain JSON
        f.write(json.dumps(head, indent=1)[:-2] + ',\n "frames": [\n')
        f.write(',\n'.join('  ' + json.dumps(_round(fr), separators=(',', ':')) for fr in shot['frames']))
        f.write('\n ]\n}\n')


def _round(f):
    return {'p': [round(v, 3) for v in f['p']], 'at': [round(v, 3) for v in f['at']],
            'fov': round(f.get('fov', 90.0), 4), 'roll': round(f.get('roll', 0.0), 4)}


def duration(shot):
    return (len(shot['frames']) - 1) / shot['fps']


def _lerp(a, b, u):
    return [x + (y - x) * u for x, y in zip(a, b)]


def sample(shot, t):
    """The camera at time t (seconds), interpolated between frames; the gaze turns along the shorter arc."""
    fr, fps = shot['frames'], shot['fps']
    x = min(max(t * fps, 0.0), len(fr) - 1)
    i = min(int(x), len(fr) - 2) if len(fr) > 1 else 0
    if len(fr) == 1:
        return dict(fr[0])
    u = x - i
    a, b = fr[i], fr[i + 1]
    p = _lerp(a['p'], b['p'], u)
    da = [q - r for q, r in zip(a['at'], a['p'])]
    db = [q - r for q, r in zip(b['at'], b['p'])]
    d = _slerp(da, db, u)
    return {'p': p, 'at': [p[k] + d[k] for k in range(3)],
            'fov': a.get('fov', 90.0) + (b.get('fov', 90.0) - a.get('fov', 90.0)) * u,
            'roll': a.get('roll', 0.0) + (b.get('roll', 0.0) - a.get('roll', 0.0)) * u}


def _slerp(a, b, u):
    la, lb = math.sqrt(sum(v * v for v in a)), math.sqrt(sum(v * v for v in b))
    if la == 0 or lb == 0:
        return _lerp(a, b, u)
    na, nb = [v / la for v in a], [v / lb for v in b]
    dot = max(-1.0, min(1.0, sum(x * y for x, y in zip(na, nb))))
    w = math.acos(dot)
    ln = la + (lb - la) * u
    if w < 1e-6:
        return [v * ln for v in _lerp(na, nb, u)]
    s = math.sin(w)
    k1, k2 = math.sin((1 - u) * w) / s, math.sin(u * w) / s
    return [(k1 * x + k2 * y) * ln for x, y in zip(na, nb)]


def resample(shot, fps):
    n = int(round(duration(shot) * fps)) + 1
    out = dict(shot)
    out['fps'] = float(fps)
    out['frames'] = [sample(shot, i / fps) for i in range(n)]
    return out


def _curve(a, b, c, d, u):
    return [.5 * (2 * q + (r - p) * u + (2 * p - 5 * q + 4 * r - s) * u * u + (3 * q - p - 3 * r + s) * u ** 3)
            for p, q, r, s in zip(a, b, c, d)]


def smooth(views, seconds, fps, ease=True, **meta):
    """A camera move through a few viewpoints (frames): a Catmull-Rom curve, flown at even speed, eased at both ends."""
    if len(views) < 2:
        raise ValueError('a camera move needs at least two viewpoints')
    if seconds <= 0 or fps <= 0:
        raise ValueError('seconds and fps must be positive')
    rows = []
    for v in views:                                              # place, direction, lens and roll travel together
        d = [q - p for p, q in zip(v['p'], v['at'])]
        n = math.sqrt(sum(x * x for x in d))
        if not n:
            raise ValueError('a viewpoint looks at its own place (p equals at)')
        rows.append(v['p'] + [x / n for x in d] + [v.get('fov', 90.0), v.get('roll', 0.0)])
    mirror = lambda a, b: [2 * x - y for x, y in zip(a, b)]                                        # noqa: E731
    rows = [mirror(rows[0], rows[1])] + rows + [mirror(rows[-1], rows[-2])]
    fine, run, step = [], [0.0], 64
    for i in range(len(views) - 1):
        fine += [_curve(*rows[i:i + 4], k / step) for k in range(step)]
    fine.append(rows[-2])
    for a, b in zip(fine, fine[1:]):                             # a turn on the spot counts as way too: 1 degree = 4 units
        move = math.dist(a[:3], b[:3])
        turn = math.degrees(math.dist(a[3:6], b[3:6]))
        run.append(run[-1] + move + 4 * turn + abs(a[6] - b[6]) + abs(a[7] - b[7]))
    n, out, j = round(seconds * fps) + 1, [], 0
    for i in range(n):
        u = i / max(1, n - 1)
        if ease:
            e = .2                                               # share of the time for speeding up, and for slowing down
            u = (u * u / (2 * e) if u < e else u - e / 2 if u < 1 - e else 1 - e - (1 - u) ** 2 / (2 * e)) / (1 - e)
        s = u * run[-1]
        while j < len(run) - 2 and run[j + 1] < s:
            j += 1
        k = (s - run[j]) / (run[j + 1] - run[j]) if run[j + 1] > run[j] else 0.0
        v = _lerp(fine[j], fine[j + 1], min(1.0, max(0.0, k)))
        out.append(frame(v[:3], [p + 1000 * d for p, d in zip(v[:3], v[3:6])], v[6], v[7]))
    return new(out, fps, **meta)


# ---------- other formats ----------

def to_keys(shot, kdt):
    """'p=x,y,z at=x,y,z fov=F roll=R' lines, one every kdt seconds (UT99 DDCam ddpath / DDFly flight keys)."""
    n = int(math.floor(duration(shot) / kdt + 1e-9)) + 1
    lines = []
    for i in range(n):
        f = sample(shot, i * kdt)
        lines.append('p={:.1f},{:.1f},{:.1f} at={:.1f},{:.1f},{:.1f} fov={:.2f} roll={:.2f}'.format(
            *f['p'], *f['at'], f['fov'], f['roll']))
    return lines


def from_keys(lines, kdt, **meta):
    frames = []
    for line in lines:
        line = line.strip()
        if not line or line == 'ddpath clear':
            continue
        m = KEY_RE.search(line)
        if not m:
            raise ValueError(f'key line not understood: {line}')
        g = m.groups()
        frames.append(frame(g[0:3], g[3:6], g[6] or 90.0, g[7] or 0.0))
    return new(frames, 1.0 / kdt, **meta)


def from_frames(frames, fps, **meta):
    return new(frames, fps, **meta)


def read_any(path, fps=60.0, kdt=0.05, **meta):
    low = path.lower()
    if low.endswith('.shot.json'):
        return load(path)
    if low.endswith('.json'):
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        frames = data['frames'] if isinstance(data, dict) else data
        fps = data.get('fps', fps) if isinstance(data, dict) else fps
        meta.setdefault('name', os.path.basename(path).split('.')[0])
        return from_frames(frames, fps, **meta)
    with open(path, encoding='utf-8') as f:
        meta.setdefault('name', os.path.basename(path).split('.')[0])
        return from_keys(f.read().splitlines(), kdt, **meta)


def write_any(shot, path, kdt=0.05):
    low = path.lower()
    if low.endswith('.shot.json'):
        save(shot, path)
    elif low.endswith('.json'):
        with open(path, 'w', encoding='utf-8') as f:
            json.dump([_round(fr) for fr in shot['frames']], f)
    else:
        lines = to_keys(shot, kdt)
        if low.endswith('.ddpath.txt'):
            lines = ['ddpath clear'] + ['ddpath add ' + l for l in lines]
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write('\n'.join(lines) + '\n')


def plan(shot, outdir, kdt=0.05):
    """route.json + flight.keys.txt for the UT99 in-game capture (Render-Flythrough.ps1 -Plan outdir)."""
    if not shot.get('map'):
        raise ValueError('the shot names no map; set "map" first (convert --map NAME)')
    keys = to_keys(shot, kdt)
    if len(keys) > 2048:
        kdt = math.ceil(duration(shot) / 2047 * 1000) / 1000
        keys = to_keys(shot, kdt)
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, 'flight.keys.txt'), 'w', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join(keys) + '\n')
    with open(os.path.join(outdir, 'route.json'), 'w', encoding='utf-8') as f:
        json.dump({'map': shot['map'], 'kdt': kdt, 'fps': shot['fps'], 'seconds': duration(shot), 'keys': len(keys),
                   'source': 'shotfile.py', 'shot': shot.get('name')}, f, indent=1)
    return kdt, len(keys)


def main(argv=None):
    ap = argparse.ArgumentParser(description='Camera shot files: info, convert, smooth, plan.')
    sp = ap.add_subparsers(dest='cmd', required=True)
    p = sp.add_parser('info')
    p.add_argument('shot')
    p = sp.add_parser('convert')
    p.add_argument('src')
    p.add_argument('dst')
    p.add_argument('--fps', type=float, help='frame rate of the output .shot.json/.frames.json (resamples)')
    p.add_argument('--kdt', type=float, default=0.05, help='seconds between keys of a keys.txt input or output')
    p.add_argument('--map')
    p.add_argument('--game')
    p = sp.add_parser('smooth')
    p.add_argument('src')
    p.add_argument('dst')
    p.add_argument('--seconds', type=float, required=True)
    p.add_argument('--fps', type=float, default=30.0)
    p.add_argument('--no-ease', action='store_true', help='even speed from the first picture to the last')
    p.add_argument('--map')
    p.add_argument('--game')
    p = sp.add_parser('plan')
    p.add_argument('shot')
    p.add_argument('outdir')
    p.add_argument('--kdt', type=float, default=0.05)
    a = ap.parse_args(argv)
    if a.cmd == 'info':
        s = load(a.shot)
        print(f'{s.get("name")}: {s.get("game")} {s.get("map")}, {len(s["frames"])} frames at {s["fps"]:g} fps = '
              f'{duration(s):.2f} s, fov {min(f["fov"] for f in s["frames"]):.1f}-{max(f["fov"] for f in s["frames"]):.1f}')
        return 0
    if a.cmd == 'convert':
        meta = {k: v for k, v in (('map', a.map), ('game', a.game)) if v}
        s = read_any(a.src, kdt=a.kdt, **meta)
        s.update(meta)
        if a.fps and a.fps != s['fps']:
            s = resample(s, a.fps)
        write_any(s, a.dst, kdt=a.kdt)
        print(f'{a.dst}: {len(s["frames"])} frames, {duration(s):.2f} s')
        return 0
    if a.cmd == 'smooth':
        meta = {k: v for k, v in (('map', a.map), ('game', a.game)) if v}
        name = re.sub(r'\.shot\.json$', '', os.path.basename(a.dst))
        try:
            s = smooth(read_any(a.src)['frames'], a.seconds, a.fps, not a.no_ease, name=name, source='shotfile.py smooth', **meta)
        except ValueError as e:
            raise SystemExit(str(e))
        save(s, a.dst)
        print(f'{a.dst}: {len(s["frames"])} frames, {duration(s):.2f} s')
        return 0
    kdt, n = plan(load(a.shot), a.outdir, a.kdt)
    print(f'{a.outdir}: {n} keys every {kdt:g} s; capture with Render-Flythrough.ps1 -Plan {a.outdir}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
