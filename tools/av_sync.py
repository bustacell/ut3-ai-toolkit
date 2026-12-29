# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
r"""Does every hit sound when it is seen? Measures the offset between sound and picture of a film in milliseconds.

  python tools\av_sync.py FILM.mp4                                   one offset for the whole film, found by itself
  python tools\av_sync.py FILM.mp4 --at 12.4,30.2,41.75              the moments you name (seconds in the film)
  python tools\av_sync.py FILM.mp4 --at EVENTS.json                  [12.4, ...] or [{"name": "rocket", "t": 12.4}, ...]
  options: --audio EFFECTS.wav  --early 40  --late 60  --window 0.15  --json OUT.json

Use the first form on game footage (a capture program can record the sound late, always by the same amount) and on a
film full of shots; use the second form after laying sounds by hand (skits, slow motion, animated shorts), with the
times from your cue list. It finds what a plan hides: an effect file that starts with 80 ms of silence, a time
measured from the start of the swing and not from the impact, a shot that was re-cut by three frames.

Method, per moment: the picture event is the largest sudden change (a flash, a blast, a jolt: at least three times what
was usual just before, and no cut), the sound event is the steepest rise of the level, both within --window seconds of
the named time; of rises that are nearly as steep the one closest to the picture event. The offset is sound minus
picture, plus = the sound is late. Without --at the sudden changes of the whole film are laid over the bangs in the
sound; the shift at which most of them meet is the offset, if at least half of them do and far more than by chance.

Limits used: at most 40 ms early or 60 ms late, the tolerance European broadcasters ask of a finished programme
(EBU R 37). People start to notice at about 45 ms early or 125 ms late (ITU-R BT.1359): light is faster than sound, so
a late sound is natural and an early one looks wrong.
Exit code: 0 in time, 1 outside the limits, 2 nothing to measure (that is no pass: name some moments with --at).

Limits of the method: the picture is only as exact as one frame (17 ms at 60 fps, 33 ms at 30 fps). Something that lands
or closes while the camera moves has no clear frame: the tool says so, look at those yourself. In a mix with loud music
the steepest rise can be a drum: give the effects alone with --audio (the file must start with the film).
"""
import argparse
import json
import math
import os
import shutil
import subprocess
import sys

import numpy as np

SR = 48000
MS = SR // 1000
SIZE = 320, 180                                          # pictures are compared at this size (portrait: turned)
EARLY, LATE, WINDOW = 40, 60, 0.15
REACH = 400                                              # largest common offset that is searched (ms)
BANG = 0.8                                               # a bang gets louder by this part of the loudness around it
SURE = 4.5                                               # sigmas above chance. A film with its own sound: 5 to 12 and
                                                         # two thirds of the hits; with another film's: 2 to 4, a third


def probe(path):
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries',
                        'stream=codec_type,width,height,r_frame_rate,start_time:format=duration', '-of', 'json', path],
                       capture_output=True, text=True)
    d = json.loads(r.stdout or '{}')
    v, a = ([s for s in d.get('streams', []) if s['codec_type'] == k] for k in ('video', 'audio'))
    num = lambda s: float(s) if s not in (None, 'N/A') else 0.0
    if v:
        p, q = v[0]['r_frame_rate'].split('/')
        v[0]['fps'] = float(p) / float(q)
    return v[0] if v else None, a[0] if a else None, num(d.get('format', {}).get('duration')), num


def levels(path, start_time=0.0):
    """Level (RMS over 5 ms) of the sound, one value per millisecond of the film."""
    r = subprocess.run(['ffmpeg', '-v', 'error', '-i', path, '-map', '0:a:0', '-ac', '1', '-ar', str(SR), '-f', 'f32le',
                        '-'], capture_output=True)
    x = np.frombuffer(r.stdout, np.float32)
    if len(x) < SR // 10:
        raise SystemExit(f'SYNC: no sound in {path} {r.stderr.decode(errors="replace").strip()[-200:]}')
    lead = round(start_time * SR)                        # the sound track may start a little after the picture
    x = np.concatenate([np.zeros(lead, np.float32), x]) if lead > 0 else x[-lead:]
    p = (x[:len(x) // MS * MS].reshape(-1, MS).astype(np.float64) ** 2).mean(1)
    return np.sqrt(np.convolve(p, np.ones(5) / 5, 'same'))


def rises(e):
    """How much louder it is 10 ms after every millisecond than 10 ms before it."""
    r = np.zeros_like(e)
    r[10:-10] = e[20:] - e[:-20]
    return np.maximum(r, 0)


def onset(e, r, a, b, near=None):
    """Millisecond at which the steepest rise between a and b passes half its height. With near: of all rises at least
    0.6 times as steep the one closest to that millisecond, so a drum beside the hit does not win by a hair."""
    a, b = max(a, 10), min(b, len(e) - 11)
    if b <= a:
        return None
    i = a + int(np.argmax(r[a:b]))
    if r[i] <= 1e-4:                                     # -80 dB: silence
        return None
    if near is not None:
        strong = [j for j in range(a, b) if r[j] >= 0.6 * r[i] and r[j] == r[max(j - 15, a):min(j + 16, b)].max()]
        i = min(strong, key=lambda j: abs(j - near))
    s = e[i - 10:i + 11]
    lo, hi = s[0], s.max()
    return i - 10 + int(np.argmax(s >= (lo + hi) / 2))


def edges(g):
    """Outlines of a grey picture, small: they stay when the light flashes and change when the shot is cut."""
    g = g[:g.shape[0] // 4 * 4, :g.shape[1] // 4 * 4]
    g = g.reshape(g.shape[0] // 4, 4, -1, 4).mean((1, 3))
    d = np.hypot(np.diff(g, axis=0)[:, :-1], np.diff(g, axis=1)[:-1])
    d = d - d.mean()
    return (d / (np.linalg.norm(d) + 1e-3)).astype(np.float32)


def changes(path, v, start=0.0, seconds=None):
    """(first frame, change of every frame to the one before it, outlines of every frame) of a part of the film."""
    w, h = SIZE if v['width'] >= v['height'] else SIZE[::-1]
    fps, first = v['fps'], max(0, round(start * v['fps']))
    cmd = ['ffmpeg', '-v', 'error'] + (['-ss', f'{(first - 0.25) / fps:.5f}'] if first else [])
    cmd += ['-i', path, '-map', '0:v:0'] + (['-frames:v', str(math.ceil(seconds * fps))] if seconds else [])
    cmd += ['-vf', f'scale={w}:{h}:flags=area', '-pix_fmt', 'gray', '-f', 'rawvideo', '-']
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    diff, outline, last = [0.0], [], None
    while len(b := p.stdout.read(w * h)) == w * h:
        g = np.frombuffer(b, np.uint8).reshape(h, w).astype(np.float32)
        if last is not None:
            diff.append(float(np.abs(g - last).mean()))
        outline.append(edges(g))
        last = g
    p.stdout.close()
    p.wait()
    return first, np.array(diff[:len(outline)]), outline


def is_cut(outline, i):
    """Is frame i the first one of another shot? In a hit most outlines stay (likeness 0.3 to 1), in a cut none do."""
    return float((outline[i - 1] * outline[i]).sum()) < 0.3


def jumps(diff, outline, fps):
    """{frame: size} of the sudden changes: a flash, a blast, a jolt. The change must be at least three times what was
    usual in the quarter second before and come at once; a camera move or a cut does not count. "Usual" is the upper
    quartile: in footage with doubled frames every other change is zero."""
    out, k = {}, max(3, round(fps / 4))
    for i in range(5, len(diff)):
        usual = float(np.percentile(diff[max(i - k, 1):i], 75))
        top = float(diff[i:i + 3].max()) - usual
        if top >= max(2 * usual, 1.5) and diff[i] - diff[i - 1] >= 0.45 * top and not is_cut(outline, i):
            if not any(j in out for j in (i - 1, i - 2)):                                     # one hit, one frame
                out[i] = top
    return out


def at_moments(path, v, e, moments, window):
    rows, r = [], rises(e)
    for name, t in moments:
        first, diff, outline = changes(path, v, t - window - 0.3, 2 * window + 0.4)
        inside = {i: s for i, s in jumps(diff, outline, v['fps']).items() if abs((first + i) / v['fps'] - t) <= window}
        i = max(inside, key=inside.get) if inside else None
        pic = None if i is None else (first + i) / v['fps'] + v['start']
        s = onset(e, r, round((t - window) * 1000), round((t + window) * 1000), None if i is None else pic * 1000)
        rows.append(dict(name=name, plan=t, picture=pic, sound=None if s is None else s / 1000,
                         offset=None if None in (pic, s) else round(s - pic * 1000)))
    return rows


def common_offset(path, v, e):
    """The shift at which most sudden changes meet a bang -> dict(offset or None, hits, fit, chance, events)"""
    _, diff, outline = changes(path, v)
    found = jumps(diff, outline, v['fps'])
    hit = {i: i / v['fps'] + v['start'] for i in sorted(found, key=found.get, reverse=True)[:200]}
    hit = {i: t for i, t in hit.items() if round(t * 1000) < len(e)}
    res = dict(offset=None, hits=len(hit), fit=0, chance=0.0, events=[])
    if len(hit) < 5:
        return res
    r = rises(e)
    loud = np.convolve(e, np.ones(1001) / 1001, 'same') + 1e-3                                # of the second around it
    bang = np.pad(r / loud >= BANG, REACH + 15)
    bang = np.lib.stride_tricks.sliding_window_view(bang, 31).any(1)                          # one within 15 ms
    met = np.sum([bang[round(t * 1000):][:2 * REACH + 1] for t in hit.values()], axis=0)      # per shift
    n, chance = len(hit), float(met.mean()) / len(hit)
    best = int(np.argmax(np.convolve(met, np.ones(9), 'same')))
    sigma = (met[best] - n * chance) / math.sqrt(n * chance * (1 - chance) + 1e-6)
    res.update(fit=int(met[best]), chance=round(n * chance, 1))
    rows = []
    for i, t in sorted(hit.items()):
        c = round(t * 1000) + best - REACH
        s = onset(e, r, c - 40, c + 41, c)
        if s is not None:
            rows.append(dict(name='', plan=None, picture=round(t, 3), sound=s / 1000, offset=round(s - t * 1000),
                             size=found[i]))
    if met[best] >= n / 2 and sigma >= SURE and rows:
        res.update(offset=round(float(np.median([q['offset'] for q in rows]))),
                   events=sorted(sorted(rows, key=lambda q: -q.pop('size'))[:12], key=lambda q: q['picture']))
    return res


def read_moments(text):
    if os.path.isfile(text):
        with open(text, encoding='utf-8-sig') as f:
            d = json.load(f)
    else:
        d = [float(s) for s in text.replace(';', ',').split(',') if s.strip()]
    return [(str(m.get('name', '')), float(m['t'])) if isinstance(m, dict) else ('', float(m)) for m in d]


def check(film, at=None, audio=None, early=EARLY, late=LATE, window=WINDOW):
    """Measure a film -> dict(offset, ok, events). ok is None when nothing could be measured."""
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        raise SystemExit('SYNC: FFmpeg and ffprobe not found')
    v, a, _, num = probe(film)
    if not v:
        raise SystemExit(f'SYNC: no picture in {film}')
    v['start'] = num(v.get('start_time'))
    e = levels(audio) if audio else levels(film, num(a.get('start_time')) if a else 0.0)
    if at:
        rows = at_moments(film, v, e, at, window)
        good = [r['offset'] for r in rows if r['offset'] is not None]
        res = dict(offset=round(float(np.median(good))) if good else None, events=rows,
                   ok=all(-early <= o <= late for o in good) if good else None)
    else:
        res = common_offset(film, v, e)
        res['ok'] = None if res['offset'] is None else -early <= res['offset'] <= late
    return dict(film=os.path.basename(film), limits=[-early, late], **res)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('film')
    ap.add_argument('--at', help='seconds, comma separated, or a JSON file')
    ap.add_argument('--audio', help='measure this sound instead of the one in the film')
    ap.add_argument('--early', type=float, default=EARLY, help='how much too early a sound may be (ms)')
    ap.add_argument('--late', type=float, default=LATE, help='how much too late a sound may be (ms)')
    ap.add_argument('--window', type=float, default=WINDOW, help='search this far around a named moment (s)')
    ap.add_argument('--json', help='write the result here, too')
    a = ap.parse_args()
    r = check(a.film, read_moments(a.at) if a.at else None, a.audio, a.early, a.late, a.window)
    print(f'{r["film"]}: ' + (f'{len(r["events"])} moments' if a.at else
                              f'{r["hits"]} sudden changes, {r["fit"]} meet a bang at the best shift '
                              f'({r["chance"]:g} would by chance)'))
    for m in r['events']:
        show = lambda s: '   none ' if s is None else f'{s:8.3f}'
        out = m['offset'] is not None and not -a.early <= m['offset'] <= a.late
        print(f'  picture {show(m["picture"])}  sound {show(m["sound"])}  '
              + ('nothing to compare' if m['offset'] is None else f'{m["offset"]:+4d} ms')
              + ('  OUTSIDE' if out and a.at else '') + (f'  {m["name"]}' if m['name'] else ''))
    if a.json:
        with open(a.json, 'w', encoding='utf-8') as f:
            json.dump(r, f, indent=1)
    if r['ok'] is None:
        print('NOTHING TO MEASURE: ' + ('no sound or no visible change at these moments' if a.at else
                                        'picture and sound share no clear rhythm; name some moments with --at'))
        return 2
    o = r['offset']
    side = f'{abs(o)} ms ' + ('late' if o > 0 else 'early') if o else 'exactly in time'
    print(f'  the sound is {side} (the middle of all)')
    blind = sum(m['offset'] is None for m in r['events'])
    if blind:
        print(f'  NOT MEASURED: {blind} of {len(r["events"])} moments, look at those yourself')
    print('PASS' if r['ok'] else f'FAIL: allowed are {a.early:g} ms early to {a.late:g} ms late')
    return 0 if r['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
