# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
r"""Flash safety of a finished film: does a large part of the picture flash more than three times a second?

  python tools\flash_check.py FILM.mp4|FRAMES_DIR [--from S] [--to S] [--fps 60] [--json OUT.json]

Fast flashing over a large area can trigger seizures in people with photosensitive epilepsy, and gives others a
headache. Frag movies are made of it: muzzle flashes, shock combos, white kill flashes on the beat, cuts between a dark
and a bright shot. Run this on the finished cut; it names the seconds to tone down.

The rule is the one of the web accessibility standard (WCAG 2.2, success criterion 2.3.1), which comes from the rules
for television:
  general flash  a place gets at least 10 % of full white brighter and then darker again (or the other way round), and
                 its darker state is below 80 % (measured in light, not in pixel values)
  red flash      a place changes to a saturated red (red is at least 80 % of its light) and back, with a clear change
                 of colour (more than 0.2 in the CIE 1976 u'v' diagram). Red is judged on its own: it needs no change
                 of brightness
  area           a flash counts when at least a quarter of a 10-degree field of view does it together. On a screen of
                 1024 x 768 that field is 341 x 256 pixels; the film is measured as if it filled such a screen, and the
                 field may lie anywhere in the picture
  limit          more than three flashes within one second at the same place fail

Method: every frame becomes a small picture in linear light (4 screen pixels, 0.12 degrees, per cell, so finer balanced
patterns average out, as the standard allows). Every cell remembers its last high and low and reports a swing when it
has moved by the threshold. A swing is dropped when, within half a field around it, more than a quarter of the swings of
that frame go the other way: flying debris or a turning object make as many places darker as brighter, a flash changes
them in one direction. Swings that cover a quarter of a field in one single frame always count (cuts, a checkerboard
that turns inside out). What a quarter of a field shares within 1/30 s is one rise or one fall; a place is over the
limit when it gets a fourth rise or a fourth fall within one second.

Exit code 1 when the limit is broken. Fixes that keep the effect: fewer flashes (three in a second still read as
"many"), a smaller or darker flash, a slower fade instead of a hard on/off, a longer first and last flash.
Needs FFmpeg for films, opencv-python and numpy. A folder is read in name order (png/jpg) at --fps.

Limits: standard dynamic range only. It counts per place, so two halves of the picture that flash in turns are judged
one by one. Smoke that boils, columns and lamp posts that race past the lens can break the limit without a lamp going on
or off: the eye gets the same flicker, so look at the seconds it names. It doesn't look for standing stripes and other
regular patterns, which can also be a problem. It measures the web standard; it is not a medical opinion and no
certificate for a broadcaster, who will ask for a licensed analyser.
"""
import argparse
import json
import math
import os
import shutil
import subprocess
import sys
from collections import deque

import cv2
import numpy as np

SCREEN, FIELD, CELL = (1024, 768), (341, 256), 4         # reference screen, 10-degree field, screen pixels per cell
STEP, DARK, SHARE, LIMIT = 0.10, 0.80, 0.25, 3
RED, RED_STEP = 0.80, 0.20
GLARE = 0.005                                            # light every screen adds: near-black has no colour to speak of
TOGETHER = 1 / 30                                        # swings this close belong together (s): the shortest span that
                                                         # still counted every known flash laid over real stills
FIELD_CELLS = tuple(round(f / CELL) for f in FIELD)
NEAR, ONE_WAY = tuple(round(f / 2) for f in FIELD_CELLS), 3    # half a field; this many times more one way
XYZ = np.array([[0.4124564, 0.3575761, 0.1804375],         # linear sRGB -> CIE XYZ
                [0.2126729, 0.7151522, 0.0721750],
                [0.0193339, 0.1191920, 0.9503041]])
_v = np.arange(256) / 255
LINEAR = np.where(_v <= 0.04045, _v / 12.92, ((_v + 0.055) / 1.055) ** 2.4).astype(np.float32)


def cells(w, h):
    """Size of the small picture for a film of w x h that fills the reference screen."""
    s = min(SCREEN[0] / w, SCREEN[1] / h) / CELL
    return max(8, round(w * s)), max(8, round(h * s))


class Swings:
    """Ups and downs of every cell's brightness. Per cell they alternate by construction: up, down, up, ..."""

    def __init__(self, first):
        self.hi, self.lo = first.copy(), first.copy()
        self.dir = np.zeros(first.shape, np.int8)

    def step(self, v):
        np.maximum(self.hi, v, out=self.hi)
        np.minimum(self.lo, v, out=self.lo)
        down = (self.dir >= 0) & (self.hi - v >= STEP - 1e-4) & (v < DARK)
        up = (self.dir <= 0) & (v - self.lo >= STEP - 1e-4) & (self.lo < DARK) & ~down
        np.copyto(self.lo, v, where=down)                # the low after this fall starts here
        np.copyto(self.hi, v, where=up)
        self.dir[down], self.dir[up] = -1, 1
        return up, down


class RedSwings:
    """Changes of every cell to a saturated red and away from it."""

    def __init__(self, first):
        self.uv = None
        u, v, red = self.colour(first)
        self.uv, self.isred, self.dist = [u, v], red, self.from_red(u, v)

    @staticmethod
    def from_red(u, v):
        return np.hypot(u - 0.4507, v - 0.5229)          # distance to the pure red of sRGB in the u'v' diagram

    @staticmethod
    def colour(lin):
        """u', v' and "is a saturated red" of linear BGR light."""
        rgb = lin[..., ::-1] + GLARE
        x, y, z = (cv2.transform(rgb, XYZ[i:i + 1]) for i in range(3))
        d = x + 15 * y + 3 * z
        return 4 * x / d, 9 * y / d, rgb[..., 0] / rgb.sum(2) >= RED

    def step(self, lin):
        u, v, red = self.colour(lin)
        far = np.hypot(u - self.uv[0], v - self.uv[1]) > RED_STEP
        to, away = far & ~self.isred & red, far & self.isred & ~red
        d = self.from_red(u, v)
        new = to | away | (self.isred & (d < self.dist)) | (~self.isred & (d > self.dist))   # follow the extreme
        for ref, cur in ((self.uv[0], u), (self.uv[1], v), (self.dist, d)):
            np.copyto(ref, cur, where=new)
        self.isred ^= to | away
        return to, away


def one_way(a, b):
    """The cells of a (say: just got brighter) with few cells of b (just got darker) around them."""
    if not a.any() or not b.any():
        return a
    na, nb = (cv2.boxFilter(m.astype(np.float32), -1, NEAR, borderType=cv2.BORDER_CONSTANT) for m in (a, b))
    return a & (na >= ONE_WAY * nb - 1e-6)


class Counter:
    """Flashes per cell within the last second, counting only swings that SHARE of a field makes together."""

    def __init__(self, shape, fps):
        self.k = FIELD_CELLS
        self.anchor = self.k[0] // 2, self.k[1] // 2
        self.back = self.k[0] - 1 - self.anchor[0], self.k[1] - 1 - self.anchor[1]
        self.recent = deque(maxlen=max(1, round(fps * TOGETHER)))
        self.kept = deque([None] * max(1, math.ceil(fps - 1e-6)))
        self.count = np.zeros(shape, np.uint8)
        self.need = SHARE * self.k[0] * self.k[1]

    def share(self, mask, back=False):
        """Part of the field around every cell (field = k cells) for which mask is true; outside the picture: false."""
        return cv2.boxFilter(mask.astype(np.float32), -1, self.k, anchor=self.back if back else self.anchor,
                             borderType=cv2.BORDER_CONSTANT)

    def step(self, swing, every):
        """One frame. swing: the cells that changed, without mere motion; every: with it. A change that hits SHARE of a
        field in this very frame is no motion, whatever its pattern."""
        if np.count_nonzero(every) >= self.need:
            field = self.share(every) >= SHARE - 1e-6
            if field.any():
                swing = swing | (every & (self.share(field, back=True) > 1e-6))
        old = self.kept.popleft()
        if old is not None:
            self.count -= old
        keep = np.zeros_like(self.count)
        self.recent.append(swing)
        self.kept.append(keep)
        now = np.logical_or.reduce(self.recent)
        if np.count_nonzero(now) >= self.need:
            field = self.share(now) >= SHARE - 1e-6
            if field.any():
                near = self.share(field, back=True) > 1e-6                # every cell inside such a field
                for i, m in enumerate(reversed(self.recent)):             # also the ones that swung a moment earlier
                    k = self.kept[-1 - i]
                    add = (m & near).astype(np.uint8) & ~k                # k holds 0 or 1: each swing counts once
                    k |= add
                    self.count += add
        return self.worst()

    def worst(self):
        """(flashes in the last second that SHARE of some field has seen, where that field is: 0..1, 0..1)"""
        n, at = 0, (0.5, 0.5)
        while n < int(self.count.max(initial=0)):
            s = self.share(self.count > n)
            i = int(s.argmax())
            if s.flat[i] < SHARE - 1e-6:
                break
            n += 1
            at = ((i % s.shape[1] + 0.5) / s.shape[1], (i // s.shape[1] + 0.5) / s.shape[0])
        return n, at


def measure(frames, fps):
    """frames: BGR uint8 pictures of one size -> [(general flashes, where, red flashes, where)] per frame, each for
    the second that ends there."""
    out, swings = [], None
    for im in frames:
        if swings is None:
            size = cells(im.shape[1], im.shape[0])
        lin = cv2.resize(cv2.LUT(im, LINEAR), size, interpolation=cv2.INTER_AREA)
        lum = cv2.transform(lin, np.array([[0.0722, 0.7152, 0.2126]]))
        if swings is None:
            swings, reds = Swings(lum), RedSwings(lin)
            count = [Counter(lum.shape, fps) for _ in range(4)]           # up, down, to red, away from red
        row = []
        for a, b, (s, z) in ((count[0], count[1], swings.step(lum)), (count[2], count[3], reds.step(lin))):
            row += max(a.step(one_way(s, z), s), b.step(one_way(z, s), z), key=lambda r: r[0])
        out.append(tuple(row))
    return out


def ranges(counts, fps, limit=LIMIT, t0=0.0):
    """[(from, to, most flashes a second, frame of the worst)] in seconds for every stretch above the limit."""
    out, span = [], math.ceil(fps - 1e-6)
    for i, n in enumerate(counts):
        if n <= limit:
            continue
        a, b = max(0, i - span + 1), i
        if out and a <= out[-1][1] + 1:
            out[-1][1] = b
            if n > out[-1][2]:
                out[-1][2:] = [n, i]
        else:
            out.append([a, b, n, i])
    return [(t0 + a / fps, t0 + (b + 1) / fps, n, i) for a, b, n, i in out]


def probe(path):
    r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                        'stream=width,height,r_frame_rate,color_space,color_transfer', '-of', 'json', path],
                       capture_output=True, text=True)
    s = (json.loads(r.stdout or '{}').get('streams') or [None])[0]
    if not s:
        raise SystemExit(f'FLASH: no picture in {path}: {r.stderr.strip()[-200:]}')
    a, b = s['r_frame_rate'].split('/')
    return s, float(a) / float(b)


def film_frames(path, info, start=0.0, end=None):
    """Decoded frames of a film, twice the size of the cells (the average is then taken in linear light)."""
    w, h = (2 * v for v in cells(info['width'], info['height']))
    if info.get('color_transfer') in ('smpte2084', 'arib-std-b67'):
        raise SystemExit('FLASH: this film is HDR; measure its standard version')
    scale = f'scale={w}:{h}:flags=area'
    if info.get('color_space') in (None, 'unknown') and info['height'] >= 720:
        scale += ':in_color_matrix=bt709'                # players read untagged HD as BT.709, FFmpeg as BT.601
    cmd = ['ffmpeg', '-v', 'error'] + (['-ss', str(start)] if start else []) + (['-to', str(end)] if end else [])
    cmd += ['-i', path, '-map', '0:v:0', '-vf', scale + ',format=bgr24', '-f', 'rawvideo', '-']
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    try:
        while len(b := p.stdout.read(w * h * 3)) == w * h * 3:
            yield np.frombuffer(b, np.uint8).reshape(h, w, 3)
        if p.wait():
            print(f'FLASH: FFmpeg reported an error while reading {path}', file=sys.stderr)
    finally:
        if p.poll() is None:                             # the caller stopped before the end
            p.kill()
        p.stdout.close()
        p.wait()


def folder_frames(folder, start=0.0, end=None, fps=60.0):
    names = sorted(n for n in os.listdir(folder) if n.lower().endswith(('.png', '.jpg', '.jpeg')))
    names = names[round(start * fps):round(end * fps) if end else None]
    if not names:
        raise SystemExit(f'FLASH: no png or jpg frames in {folder}')
    for n in names:
        im = cv2.imread(os.path.join(folder, n), cv2.IMREAD_COLOR)
        if im is None:
            raise SystemExit(f'FLASH: cannot read frame {n} in {folder}')
        w, h = (2 * v for v in cells(im.shape[1], im.shape[0]))
        yield cv2.resize(im, (w, h), interpolation=cv2.INTER_AREA) if im.shape[1] > w else im


def check(src, start=0.0, end=None, fps=60.0):
    """Measure a film or a folder of frames -> dict with the worst second and the stretches above the limit."""
    if os.path.isdir(src):
        rows = measure(folder_frames(src, start, end, fps), fps)
    else:
        if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
            raise SystemExit('FLASH: FFmpeg and ffprobe not found')
        info, fps = probe(src)
        rows = measure(film_frames(src, info, start, end), fps)
    if not rows:
        raise SystemExit(f'FLASH: no frames in {src}')
    res = dict(source=os.path.basename(src), frames=len(rows), fps=round(fps, 3), seconds=round(len(rows) / fps, 3))
    for kind, k in (('general', 0), ('red', 2)):
        n = [r[k] for r in rows]
        i = int(np.argmax(n))
        res[kind] = dict(worst=n[i], at=round(start + i / fps, 2), where=[round(p, 2) for p in rows[i][k + 1]],
                         above=[dict(start=round(a, 2), end=round(b, 2), worst=m, frame=f,
                                     where=[round(p, 2) for p in rows[f][k + 1]])
                                for a, b, m, f in ranges(n, fps, t0=start)])
    res['ok'] = not (res['general']['above'] or res['red']['above'])
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('src')
    ap.add_argument('--from', dest='start', type=float, default=0.0)
    ap.add_argument('--to', dest='end', type=float)
    ap.add_argument('--fps', type=float, default=60.0, help='frame rate of a frames folder')
    ap.add_argument('--json', help='write the result here, too')
    a = ap.parse_args()
    r = check(a.src, a.start, a.end, a.fps)
    print(f'{r["source"]}: {r["frames"]} frames at {r["fps"]:g} fps, {r["seconds"]:.1f} s')
    for kind in ('general', 'red'):
        k = r[kind]
        print(f'  {kind} flashes: {k["worst"]} in the worst second (limit {LIMIT})'
              + (f', the second that ends at {k["at"]:.2f} s' if k['worst'] else ''))
        for s in k['above']:
            print(f'    TOO MANY {s["start"]:.2f}-{s["end"]:.2f} s: up to {s["worst"]} a second, around '
                  f'{s["where"][0] * 100:.0f} % from the left, {s["where"][1] * 100:.0f} % from the top')
    print('PASS' if r['ok'] else 'FAIL: tone down the seconds above, then run this again')
    if a.json:
        with open(a.json, 'w', encoding='utf-8') as f:
            json.dump(r, f, indent=1)
    return 0 if r['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
