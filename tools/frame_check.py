# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
r"""Faults that last only one to three pictures, which stills and a normal viewing miss.

  python tools\frame_check.py FILM.mp4|FRAMES_DIR [--sheet OUT.jpg] [--ok 12.3-12.5,40-41] [--fps 30]

A black quarter where one piece of a picture was not ready, the camera inside a player for a moment, two pictures of the
wrong scene, a shot that starts before everybody stands in place. Nobody sees what it was, but everybody sees that
something was wrong. It lists (faults close together as one place):
  blink   one to three pictures differ from the one before and the one after, while those two agree with each other.
          "black" behind it: a part of the picture is suddenly black
  start   a shot changes abruptly within its first three pictures and is steady after that
  end     the same, in the last three pictures before a cut

It cannot know what was meant: a muzzle flash, a shot flying past the lens or a fast runner are listed too. So make the
--sheet (before | fault | after, one row per place), look at it, and name the good ones with --ok FROM-TO in seconds.
Exit code 0: nothing left to look at. 1: places to look at, or an error. 2: wrong command line.

Run it on the recorded pictures of every shot before the edit: there it costs a minute, after the edit a new render.
A folder is read in name order (png/jpg) at --fps. Needs FFmpeg for films, opencv-python and numpy. Small faults
(a flickering edge, a few pixels) are below its resolution.
"""
import argparse
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from film_gaps import clock, parse_ok                                                              # noqa: E402

W, CELL, LONGEST = 160, 10, 3                    # width of the small picture, pixels per cell, longest fault (pictures)
STEP, CALM = 30.0, 8.0                           # mean difference in a cell that counts (0..255); steady: below this or a fifth of the jump
WIDE, NEAR = .06, 9                              # share of the cells a fault of two or three pictures must fill; pictures between two places
CUT, BLACK = .45, .02                            # share of cells that change at a cut; share of the picture going black


def pictures(folder):
    return [os.path.join(folder, f) for f in sorted(os.listdir(folder)) if f.lower().endswith(('.png', '.jpg', '.jpeg'))]


def probe(film):
    r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height,r_frame_rate',
                        '-of', 'csv=p=0', film], capture_output=True, text=True)
    try:
        w, h, rate = r.stdout.strip().strip(',').split(',')[:3]
        a, b = rate.split('/')
        return int(w), int(h), float(a) / float(b)
    except (ValueError, ZeroDivisionError):
        raise SystemExit(f'no picture in {film}: {r.stderr.strip()[-200:]}')


def small(w, h):
    return W, max(CELL * 2, round(W * h / w / CELL) * CELL)


def read(source, fps):
    """-> (pictures per second, generator of small BGR pictures)"""
    if os.path.isdir(source):
        files = pictures(source)
        if not files:
            raise SystemExit(f'no pictures in {source}')
        first = cv2.imread(files[0])
        size = small(first.shape[1], first.shape[0])

        def load(p):
            a = cv2.imread(p, cv2.IMREAD_REDUCED_COLOR_4 if first.shape[1] >= W * 8 else cv2.IMREAD_COLOR)
            if a is None:
                raise SystemExit(f'cannot read {p}')
            return cv2.resize(a, size, interpolation=cv2.INTER_AREA)

        def run():
            with ThreadPoolExecutor(6) as ex:
                for k in range(0, len(files), 48):               # not all at once: a long shot would fill the memory
                    yield from ex.map(load, files[k:k + 48])
        return fps, run()
    w, h, rate = probe(source)
    size = small(w, h)

    def stream():
        p = subprocess.Popen(['ffmpeg', '-v', 'error', '-nostdin', '-i', source, '-map', '0:v:0', '-fps_mode', 'passthrough',
                              '-vf', f'scale={size[0]}:{size[1]}:flags=area', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-'],
                             stdout=subprocess.PIPE)
        n = size[0] * size[1] * 3
        while len(b := p.stdout.read(n)) == n:
            yield np.frombuffer(b, np.uint8).reshape(size[1], size[0], 3)
        p.stdout.close()
        if p.wait():
            raise SystemExit(f'FFmpeg stopped while reading {source}')
    return rate, stream()


def change(a, b):
    """mean difference of two small pictures, per cell"""
    d = cv2.absdiff(a, b).astype(np.float32).mean(2)
    return d.reshape(d.shape[0] // CELL, CELL, d.shape[1] // CELL, CELL).mean((1, 3))


def dark(a):
    return a.max(2) < 5


def find(frames):
    """small pictures -> ([(kind, first, last, strength, (first, last) of the worst)], number of pictures); from 0"""
    last, steps, out, n = {}, [], [], 0                          # steps[i]: change from picture i to i + 1
    for n, f in enumerate(frames, 1):
        i = n - 1
        last[i] = f
        last.pop(i - LONGEST - 2, None)
        if i:
            steps.append(change(last[i - 1], f))
        for k in range(1, LONGEST + 1):
            a = i - k - 1
            if a < 0:
                break
            calm = change(last[a], f)
            odd = np.min([np.minimum(change(last[m], last[a]), change(last[m], f)) for m in range(a + 1, i)], 0) - calm
            black = min(float((dark(last[m]) & ~dark(last[a]) & ~dark(f)).mean()) for m in range(a + 1, i))
            strong = float(odd.max())
            if black > BLACK and strong > STEP:
                out.append(('blink black', a + 1, i - 1, strong))
            elif strong > STEP and (k == 1 or (odd > STEP).mean() > WIDE):
                out.append(('blink', a + 1, i - 1, strong))
    top = [float(s.max()) for s in steps]
    cuts = [i for i, s in enumerate(steps) if (s > STEP / 2).mean() > CUT]      # cut between i and i + 1
    for c in cuts:
        for side, one in (('start', 1), ('end', -1)):
            line = [c + one * j for j in range(1, 2 * LONGEST + 1)]
            if not all(0 <= q < len(steps) and q not in cuts for q in line):
                continue
            jump = [j for j, q in enumerate(line[:LONGEST]) if top[q] > STEP]
            if jump and max(top[q] for q in line[jump[-1] + 1:]) < max(CALM, top[line[jump[-1]]] / 5):
                j = jump[-1] + 1
                out.append((side, c + 1, c + j, top[line[jump[-1]]]) if one > 0 else (side, c - j + 1, c, top[line[jump[-1]]]))
    places = []                                                  # hits close together are one place, named after the worst
    for p in sorted(out, key=lambda p: p[1:3]):
        if places and p[1] - places[-1][2] <= NEAR and not any(places[-1][2] <= c < p[1] for c in cuts):
            q = places[-1]
            worst = max(p, (q[0], *q[4], q[3]), key=lambda x: ('black' in x[0], x[0] != 'blink', x[3], x[1] - x[2]))
            places[-1] = (worst[0], q[1], max(q[2], p[2]), worst[3], worst[1:3])
        else:
            places.append((*p, p[1:3]))
    return places, n


def grab(source, numbers, width=480):
    """-> {number: picture}"""
    numbers = sorted(set(numbers))
    if os.path.isdir(source):
        files = pictures(source)
        out = {i: cv2.imread(files[i]) for i in numbers}
    else:
        w, h, _ = probe(source)
        size = (width, round(width * h / w / 2) * 2)
        pick = '+'.join(f'eq(n\\,{i})' for i in numbers)
        raw = subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-i', source, '-map', '0:v:0', '-vf',
                              f"select='{pick}',scale={size[0]}:{size[1]}:flags=area", '-fps_mode', 'passthrough', '-f', 'rawvideo',
                              '-pix_fmt', 'bgr24', '-'], capture_output=True).stdout
        a = np.frombuffer(raw, np.uint8)
        out = dict(zip(numbers, a[:len(a) // (size[0] * size[1] * 3) * size[0] * size[1] * 3].reshape(-1, size[1], size[0], 3)))
    return {i: cv2.resize(a, (width, round(width * a.shape[0] / a.shape[1])), interpolation=cv2.INTER_AREA) for i, a in out.items()}


def sheet(source, places, fps, total, path):
    want = [(max(0, a - 1), (a + b) // 2, min(total - 1, b + 1)) for *_, (a, b) in places]
    got = grab(source, [i for w in want for i in w])
    rows = []
    for w, (kind, _, _, _, (a, b)) in zip(want, places):
        row = np.hstack([got[i] for i in w])
        cv2.rectangle(row, (0, 0), (330, 30), (0, 0, 0), -1)
        cv2.putText(row, f'{clock(a / fps)}  {kind}  picture {a}' + (f'-{b}' if b > a else ''), (8, 21), cv2.FONT_HERSHEY_SIMPLEX, .5,
                    (255, 255, 255), 1, cv2.LINE_AA)
        rows.append(row)
    if not cv2.imwrite(path, np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 88]):
        raise SystemExit(f'cannot write {path}')


def main(argv=None):
    ap = argparse.ArgumentParser(description='Lists faults that last one to three pictures.')
    ap.add_argument('source', help='a film, or a folder of pictures')
    ap.add_argument('--sheet', help='picture with before | fault | after for every place')
    ap.add_argument('--ok', default='', help='places that are meant like that, FROM-TO in seconds, comma-separated')
    ap.add_argument('--fps', type=float, default=30.0, help='pictures per second of a folder')
    ap.add_argument('--top', type=int, default=40, help='at most this many rows on the sheet, the strongest ones')
    a = ap.parse_args(argv)
    try:
        ok = parse_ok(a.ok)
    except ValueError as e:
        ap.error(str(e))
    if not os.path.exists(a.source):
        ap.error(f'{a.source} does not exist')
    if not os.path.isdir(a.source) and not (shutil.which('ffmpeg') and shutil.which('ffprobe')):
        raise SystemExit('FFmpeg (ffmpeg and ffprobe) is not on the PATH')
    fps, frames = read(a.source, a.fps)
    places, total = find(frames)
    if total < 3:
        raise SystemExit(f'only {total} picture(s) in {a.source}')
    new = [p for p in places if not any(x - 1e-6 <= p[1] / fps and p[2] / fps <= y + 1e-6 for x, y in ok)]
    print(f'{total} pictures at {fps:g} per second')
    for p in places:
        kind, x, y, s, _ = p
        print(f'{clock(x / fps):>9}  {kind:12} picture {x}' + (f'-{y}' if y > x else '') + f'  strength {s:.0f}' + ('' if p in new else '  planned'))
    if a.sheet and new:
        show = sorted(sorted(new, key=lambda p: ('black' not in p[0], -p[3]))[:a.top], key=lambda p: p[1])
        sheet(a.source, show, fps, total, a.sheet)
        print(f'{len(show)} row(s) -> {a.sheet}')
    if new:
        print(f'{len(new)} place(s) to look at: a flash or a fast runner is fine, a broken picture is not')
    else:
        print('no short faults' if not places else 'only planned places')
    return 1 if new else 0


if __name__ == '__main__':
    sys.exit(main())
