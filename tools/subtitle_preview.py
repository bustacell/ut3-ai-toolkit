# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
r"""What do the subtitles cover? Shows the film with its subtitles laid over it, one picture per subtitle.

  python tools\subtitle_preview.py FILM.mp4 FILM.srt [--out OUT.jpg] [--ok 3,17] [--columns 4]

Players draw subtitles at the bottom in the middle. Titles, names and votes that stand there disappear under them, and
nobody notices, because the film was always watched without. This draws every subtitle about the size and place
YouTube does (white on a dark box; the player's own settings can differ) in the middle of its time, and marks those
with lettering or other fine detail below them in red: LOOK. Look at the whole sheet all the same, it is only a hint.

Move the lettering up, not the subtitles: YouTube ignores positions in an .srt. With two lines, the lowest
16 % of the picture have to stay free in the middle; a small note in a corner is fine.
Exit code 0: nothing marked. 1: marked subtitles that are not in --ok (their numbers), or an error. 2: wrong command line.
Needs FFmpeg, opencv-python, numpy and Pillow.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

SIZE, LINE, FOOT = .043, .058, .028                 # letter size, line height, space below: shares of the picture height
DETAIL = .035                                      # share of hard edges behind a subtitle that counts as lettering


def cues(text):
    """-> [(number, start, end, text)]"""
    out = []
    t = r'(\d+):(\d\d):(\d\d)[,.](\d{1,3})'
    for block in re.split(r'\n\s*\n', text.replace('\r', '').lstrip('\ufeff').strip()):
        m = re.search(t + r'\s*-->\s*' + t + r'[^\n]*\n(.*)', block, re.S)
        if m:
            v = [int(x.ljust(3, '0')) if i % 4 == 3 else int(x) for i, x in enumerate(m.groups()[:8])]
            a, b = (x[0] * 3600 + x[1] * 60 + x[2] + x[3] / 1000 for x in (v[:4], v[4:]))
            out.append((len(out) + 1, a, b, re.sub(r'<[^>]+>|\{[^}]*\}', '', m.group(9)).strip()))
    return out


def still(film, t, width=960):
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-ss', f'{t:.3f}', '-i', film, '-map', '0:v:0', '-frames:v', '1', '-vf',
                          f'scale={width}:-2:flags=area', '-f', 'image2pipe', '-c:v', 'bmp', '-'], capture_output=True).stdout
    return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR) if raw else None


def font(px):
    for name in ('arial.ttf', 'DejaVuSans.ttf', 'LiberationSans-Regular.ttf'):
        try:
            return ImageFont.truetype(name, px)
        except OSError:
            pass
    return ImageFont.load_default(px)


def boxes(shape, text, f):
    """-> [(left, top, right, bottom, line)] in pixels"""
    h, w = shape[:2]
    lines = text.split('\n')
    out = []
    for i, line in enumerate(lines):
        wide = f.getlength(line) + .5 * LINE * h
        bottom = h * (1 - FOOT) - (len(lines) - 1 - i) * LINE * h
        out.append((int((w - wide) / 2), int(bottom - LINE * h), int((w + wide) / 2), int(bottom), line))
    return out


def edges(im):
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32)
    return np.maximum(abs(cv2.Sobel(g, cv2.CV_32F, 1, 0)), abs(cv2.Sobel(g, cv2.CV_32F, 0, 1))) / 4 > 45


def detail(ims, rects):
    """share of hard edges behind the subtitle that stay in place: lettering stands still, the scene behind it rarely does"""
    e = np.logical_and.reduce([edges(im) for im in ims])
    h, w = e.shape
    worst = 0.0
    for a, b, c, d, _ in rects:
        part = e[max(0, b):d, max(0, a):min(w, c)]
        step = max(1, d - b) * 2                               # a name is short: look at pieces, not at the whole line
        for x in range(0, max(1, part.shape[1] - step // 2), step // 2):
            worst = max(worst, float(part[:, x:x + step].mean()))
    return worst


def draw(im, rects, f):
    p = Image.fromarray(im[..., ::-1]).convert('RGBA')
    o = Image.new('RGBA', p.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(o)
    for a, b, c, e, line in rects:
        d.rectangle((a, b, c, e), fill=(8, 8, 8, 150))
        d.text(((a + c) / 2, (b + e) / 2), line, font=f, fill=(255, 255, 255, 255), anchor='mm')
    return np.array(Image.alpha_composite(p, o).convert('RGB'))[..., ::-1].copy()


def main(argv=None):
    ap = argparse.ArgumentParser(description='Shows every subtitle over the film and marks those that cover lettering.')
    ap.add_argument('film')
    ap.add_argument('srt')
    ap.add_argument('--out', help='the sheet (default: FILM.subtitles.jpg)')
    ap.add_argument('--ok', default='', help='numbers of marked subtitles that are fine, comma-separated')
    ap.add_argument('--columns', type=int, default=4)
    a = ap.parse_args(argv)
    if not re.fullmatch(r'[\d,\s]*', a.ok):
        ap.error('--ok wants numbers of subtitles, such as 3,17')
    ok = {int(x) for x in re.findall(r'\d+', a.ok)}
    for p in (a.film, a.srt):
        if not os.path.isfile(p):
            ap.error(f'{p} does not exist')
    if not shutil.which('ffmpeg'):
        raise SystemExit('FFmpeg is not on the PATH')
    with open(a.srt, encoding='utf-8-sig') as f:
        C = cues(f.read())
    if not C:
        raise SystemExit(f'no subtitles in {a.srt}')
    with ThreadPoolExecutor(4) as ex:
        jobs = [(k, (c[1] + c[2]) / 2 + d * min(.5, .35 * (c[2] - c[1]))) for k, c in enumerate(C) for d in (-1, 0, 1)]
        got = list(ex.map(lambda j: still(a.film, j[1]), jobs))
    ims = [got[k * 3 + 1] for k in range(len(C))]
    near = {c[0]: [x for x in got[k * 3:k * 3 + 3] if x is not None] for k, c in enumerate(C)}
    late = [c[0] for c, im in zip(C, ims) if im is None]
    have = [(c, im) for c, im in zip(C, ims) if im is not None]
    if not have:
        raise SystemExit(f'no picture from {a.film}')
    f = font(round(SIZE * have[0][1].shape[0]))
    tiles, marked = [], []
    for (n, s, e, text), im in have:
        rects = boxes(im.shape, text, f)
        v = detail(near[n], rects)
        t = draw(im, rects, f)
        bad = v > DETAIL
        if bad and n not in ok:
            marked.append(n)
            print(f'LOOK  subtitle {n} at {s:.1f} s covers fine detail ({v * 100:.0f} %): {" ".join(text.split())}')
        t = cv2.resize(t, (480, round(480 * im.shape[0] / im.shape[1])), interpolation=cv2.INTER_AREA)
        cv2.rectangle(t, (0, 0), (t.shape[1] - 1, t.shape[0] - 1), (40, 40, 230) if n in marked else (60, 60, 60), 5 if n in marked else 1)
        cv2.rectangle(t, (5, 5), (110, 28), (0, 0, 0), -1)
        cv2.putText(t, f'{n}  {int(s // 60)}:{s % 60:04.1f}', (10, 22), cv2.FONT_HERSHEY_SIMPLEX, .5, (255, 255, 255), 1, cv2.LINE_AA)
        tiles.append(t)
    tiles += [np.zeros_like(tiles[0])] * (-len(tiles) % a.columns)
    out = a.out or os.path.splitext(a.film)[0] + '.subtitles.jpg'
    if not cv2.imwrite(out, np.vstack([np.hstack(tiles[k:k + a.columns]) for k in range(0, len(tiles), a.columns)]), [cv2.IMWRITE_JPEG_QUALITY, 86]):
        raise SystemExit(f'cannot write {out}')
    if late:
        print(f'after the end of the film: subtitle(s) {", ".join(map(str, late))}')
    print(f'{len(C)} subtitles, {len(marked)} marked -> {out}')
    return 1 if marked or late else 0


if __name__ == '__main__':
    sys.exit(main())
