# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
r"""The best copy of a film that stays under a file size limit (chat apps, e-mail, file hosts, app uploads).

  python tools\fit_size.py FILM.mp4 --mb 400                 -> FILM_400mb.mp4
  python tools\fit_size.py FILM.mp4 --mb 10 --h264           plays on everything, a little coarser at the same size
  options: --out FILE.mp4  --height 1080  --audio 128  --preset slow  --try (only predict, write nothing)

Guessing the quality number and encoding again until the file fits costs hours for a 4K film. This encodes about a
tenth of the film twice (short stretches spread over all of it), predicts the size of the whole and then encodes once.

- Picture: H.265 with 10 bits, constant quality. A 4K film with much fine detail came out 2.7 dB better than with H.264
  at the same size. Some browsers and chat previews cannot show H.265: take --h264 when in doubt.
- When the limit is so tight that the picture would fall apart (quality number above 28, H.264 26), the picture gets
  smaller: a clean 1080p beats a smeared 4K. --height fixes it by hand (the short side: 1080 for a 1080 x 1920 Short).
- Sound: copied when it takes less than a tenth of the space, else AAC.
- 1 MB counts as 1,000,000 bytes, the stricter of the two readings.

Method: every stretch is compared with the bytes the same stretch takes in the source. Hard pictures are expensive in
both, so ten stretches predict the whole within a few percent; leaving out one stretch after the other gives the range
that is printed. The result replaces nothing until it is complete: number of frames, full decode, size. If it is over
the limit after all, it is encoded once more with a higher number.

For YouTube upload the big master instead: YouTube encodes it again anyway.
Needs FFmpeg with libx265 (or libx264) and numpy.
"""
import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import time

import numpy as np

GOP = 3                                                  # seconds between key frames, and length of a test stretch
HEIGHTS = 2160, 1440, 1080, 720, 540, 360                # the short side of the picture
BEST, WORST = 16, {'hevc': 28, 'h264': 26}               # better is invisible; above, a smaller picture looks better
HALF = 6.0                                               # the size halves with about six steps of the quality number


def say(*a):
    print(*a, flush=True)


def ffmpeg(args):
    r = subprocess.run(['ffmpeg', '-hide_banner', '-v', 'error', '-y', *args], capture_output=True, text=True,
                       encoding='utf-8', errors='replace')
    if r.returncode:
        raise SystemExit(f'FIT: FFmpeg failed: {r.stderr.strip()[-400:]}')
    return r.stderr


def probe(path):
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type,codec_name,width,height,'
                        'r_frame_rate,bit_rate:format=duration', '-of', 'json', path], capture_output=True, text=True)
    d = json.loads(r.stdout or '{}')
    v, a = (next((s for s in d.get('streams', []) if s['codec_type'] == k), None) for k in ('video', 'audio'))
    if not v:
        raise SystemExit(f'FIT: no picture in {path}: {r.stderr.strip()[-200:]}')
    p, q = v['r_frame_rate'].split('/')
    v['fps'] = float(p) / float(q)
    return v, a


def packets(path):
    """Bytes of every picture, in the order they are shown."""
    r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'packet=pts,size', '-of',
                        'csv=p=0', path], capture_output=True, text=True)
    rows = [s.split(',')[:2] for s in r.stdout.split() if not s.startswith('N/A')]
    return np.array([int(b) for a, b in sorted((int(a), int(b)) for a, b in rows)], np.int64)


def coder(kind, crf, preset, gop):
    """Encoder settings. aq-mode 3 gives dark areas their share, or skies and smoke fall into blocks."""
    key = ['-g', str(gop), '-forced-idr', '1']
    if kind == 'hevc':
        return ['-c:v', 'libx265', '-preset', preset, '-crf', f'{crf:.1f}', '-pix_fmt', 'yuv420p10le', '-tag:v', 'hvc1',
                *key, '-x265-params', 'aq-mode=3:deblock=-1,-1:log-level=error']
    return ['-c:v', 'libx264', '-preset', preset, '-crf', f'{crf:.1f}', '-pix_fmt', 'yuv420p', '-profile:v', 'high',
            *key, '-x264-params', 'aq-mode=3:deblock=-1,-1']


def scaled(v, short):
    """Scale filter for a picture whose short side becomes short (none if it stays as it is)."""
    if short >= min(v['width'], v['height']):
        return 'null'
    return f'scale=-2:{short}:flags=lanczos' if v['width'] >= v['height'] else f'scale={short}:-2:flags=lanczos'


class Sampler:
    """Predicts the size of the whole film from short stretches."""

    def __init__(self, src, v, sizes, kind, preset, work):
        self.src, self.v, self.sizes, self.kind, self.preset, self.work = src, v, sizes, kind, preset, work
        n = len(sizes)
        self.gop = min(round(GOP * v['fps']), n)
        count = max(min(max(6, min(12, round(n / v['fps'] / 24))), int(0.4 * n / self.gop)), 1)
        self.at = [int((i + 0.5) * n / count - self.gop / 2) for i in range(count)]

    def predict(self, short, crf):
        """-> (bytes of the picture, lowest, highest prediction with one stretch left out)"""
        inputs, chain, fps = [], [], self.v['fps']
        for i, a in enumerate(self.at):
            inputs += ['-ss', f'{max(a - 0.25, 0) / fps:.5f}', '-t', f'{(self.gop + 4) / fps:.5f}', '-i', self.src]
            chain.append(f'[{i}:v:0]trim=end_frame={self.gop},setpts=PTS-STARTPTS[p{i}]')
        chain.append(''.join(f'[p{i}]' for i in range(len(self.at)))
                     + f'concat=n={len(self.at)}:v=1:a=0,{scaled(self.v, short)}[v]')
        out = os.path.join(self.work, 'sample.mp4')
        ffmpeg([*inputs, '-filter_complex', ';'.join(chain), '-map', '[v]', '-force_key_frames',
                f'expr:eq(mod(n,{self.gop}),0)', *coder(self.kind, crf, self.preset, self.gop), out])
        got = packets(out)
        os.remove(out)
        here = np.array([got[i * self.gop:(i + 1) * self.gop].sum() for i in range(len(self.at))], float)
        there = np.array([self.sizes[a:a + self.gop].sum() for a in self.at], float)
        whole = float(self.sizes.sum())
        if len(self.at) == 1:                            # a very short film: no range to be had, leave some room
            one = here[0] / there[0] * whole
            return one, one * 0.9, one * 1.1
        less = (here.sum() - here) / (there.sum() - there) * whole
        return here.sum() / there.sum() * whole, float(less.min()), float(less.max())


def pace(p, q):
    """Steps in log2 of the size per step of the quality number between two measured points."""
    return min(max(math.log2(p[1] / q[1]) / (q[0] - p[0]) if p[1] > q[1] else 0, 1 / 12), 1)


def solve(points, aim):
    """Quality number for aim bytes from measured (number, bytes): straight lines between them in log2 of the size."""
    pts = sorted(points)
    if len(pts) == 1:
        return pts[0][0] + HALF * math.log2(pts[0][1] / aim)
    p, q = next(((p, q) for p, q in zip(pts, pts[1:]) if p[1] >= aim >= q[1]),
                (pts[0], pts[1]) if aim > pts[0][1] else (pts[-2], pts[-1]))                  # outside: go on straight
    near = min(p, q, key=lambda x: abs(math.log2(x[1] / aim)))
    return near[0] + math.log2(near[1] / aim) / pace(p, q)


def expected(points, crf):
    """Bytes for a quality number: solve() the other way round."""
    pts = sorted(points, key=lambda p: abs(p[0] - crf))[:2]
    rate = pace(*sorted(pts)) if len(pts) == 2 else 1 / HALF
    return pts[0][1] * 2 ** ((pts[0][0] - crf) * rate)


def choose(s, room, v, kind, height=None):
    """Quality number and picture size that fill room bytes -> (short side, number, measured points)"""
    full = min(v['width'], v['height'])
    sides = [height] if height else [full] + [h for h in HEIGHTS if h < full]
    side, top = sides[0], WORST[kind]
    crf = 22 - HALF * math.log2(room * 8 / (v['width'] * v['height'] * len(s.sizes) * (side / full) ** 2) / 0.05)
    step = lambda h: HALF * 0.8 * math.log2((h / side) ** 2)
    while crf > top + 2 and side != sides[-1]:           # far too tight: don't even try the big picture
        smaller = sides[sides.index(side) + 1]
        crf, side = crf + step(smaller), smaller
    points, tries = [], 0
    while True:
        crf, tries = min(max(crf, BEST), top + 10), tries + 1
        size, lo, hi = s.predict(side, crf)
        say(f'  {side}p at quality {crf:.1f}: {size / 1e6:.1f} MB ({lo / 1e6:.1f} to {hi / 1e6:.1f})')
        points.append((crf, size))
        aim = room * 0.98 * size / hi                    # so that the upper end of the range still fits
        want = min(max(solve(points, aim), BEST), top + 10)
        if want > top and side != sides[-1] and (len(points) > 1 or want > top + 2):
            smaller = sides[sides.index(side) + 1]
            say(f'  {side}p would need quality {want:.0f}, too coarse: trying {smaller}p')
            crf, side, points = want + step(smaller), smaller, []
        elif abs(want - crf) < 0.8 or tries >= 6:
            return side, want, points
        else:
            crf = want


def verify(path, frames, limit):
    """Problems of a finished copy (empty = fine)."""
    out = []
    n = len(packets(path))
    if n != frames:
        out.append(f'{n} frames instead of {frames}')
    r = subprocess.run(['ffmpeg', '-v', 'error', '-i', path, '-f', 'null', '-'], capture_output=True, text=True)
    if r.returncode or r.stderr.strip():
        out.append('does not decode: ' + r.stderr.strip()[-200:])
    if os.path.getsize(path) > limit:
        out.append('too big')
    return out


def fit(src, mb, out=None, kind='hevc', height=None, audio=None, preset='medium', only_try=False):
    """-> path of the copy (src itself when it fits already, None with only_try)"""
    limit = int(mb * 1e6)
    if os.path.getsize(src) <= limit:
        say(f'{os.path.basename(src)} has {os.path.getsize(src) / 1e6:.1f} MB and fits already.')
        return src
    out = out or f'{os.path.splitext(src)[0]}_{mb:g}mb.mp4'
    if os.path.exists(out) and os.path.samefile(out, src):
        raise SystemExit('FIT: the copy would replace the film; choose another --out')
    v, a = probe(src)
    sizes = packets(src)
    if not len(sizes):
        raise SystemExit(f'FIT: cannot read the pictures of {src}')
    seconds = len(sizes) / v['fps']
    sound, voice = 0.0, ['-an']
    if a:
        most = limit * 8 / seconds / 1000 / 10           # a tenth of the space, in kbit/s
        have = float(a.get('bit_rate') or 1e9) / 1000
        if not audio and a['codec_name'] == 'aac' and have <= most:
            sound, voice = have, ['-c:a', 'copy']
        else:
            sound = audio or min(max(most, 48), 256)
            voice = ['-c:a', 'aac', '-b:a', f'{sound:.0f}k']
    room = limit - sound * 1000 / 8 * seconds * 1.02 - 20 * len(sizes) - 20000                # sound and MP4 tables
    if room < 5000 * seconds:
        raise SystemExit(f'FIT: {mb:g} MB is too little for {seconds:.0f} s of film')
    say(f'{os.path.basename(src)}: {v["width"]}x{v["height"]}, {v["fps"]:.4g} fps, {seconds:.1f} s, '
        f'{os.path.getsize(src) / 1e6:.1f} MB -> at most {mb:g} MB')
    work = out + '.work'
    os.makedirs(work, exist_ok=True)
    try:
        s = Sampler(src, v, sizes, kind, preset, work)
        side, crf, points = choose(s, room, v, kind, height)
        total = (expected(points, crf) + sound * 125 * seconds) / 1e6
        say(f'  -> {side}p, quality {crf:.1f}, about {total:.0f} MB' if total >= 20 else
            f'  -> {side}p, quality {crf:.1f}, about {total:.1f} MB')
        if only_try:
            return None
        part = os.path.join(work, 'copy.mp4')
        for attempt in range(3):
            t = time.time()
            ffmpeg(['-i', src, '-map', '0:v:0', '-map', '0:a:0?', '-vf', scaled(v, side),
                    *coder(kind, crf, preset, s.gop), *voice, '-movflags', '+faststart', part])
            size = os.path.getsize(part)
            say(f'  encoded in {time.time() - t:.0f} s: {size / 1e6:.1f} MB')
            wrong = verify(part, len(sizes), limit)
            if not wrong:
                os.replace(part, out)
                say(f'OK {out}: {size / 1e6:.1f} of {mb:g} MB, {len(sizes)} frames, decodes without errors')
                return out
            if wrong != ['too big']:
                break
            picture = size - (limit - room)
            off = picture / expected(points, crf)        # the stretches were this much easier than the film
            points = [(c, b * off) for c, b in points] + [(crf, picture)]
            crf = max(solve(points, room * 0.97), crf + 0.3)
            say(f'  too big, once more with quality {crf:.1f}')
        raise SystemExit('FIT: ' + '; '.join(wrong))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('film')
    ap.add_argument('--mb', type=float, required=True, help='the limit in megabytes')
    ap.add_argument('--out')
    ap.add_argument('--h264', action='store_true', help='H.264 instead of H.265')
    ap.add_argument('--height', type=int, help='short side of the picture, e.g. 1080')
    ap.add_argument('--audio', type=int, help='kbit/s of the sound')
    ap.add_argument('--preset', default='medium', help='encoder preset: slower = smaller (medium)')
    ap.add_argument('--try', dest='only_try', action='store_true', help='only predict')
    a = ap.parse_args()
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        raise SystemExit('FIT: FFmpeg and ffprobe not found')
    if not os.path.isfile(a.film):
        raise SystemExit(f'FIT: {a.film} not found')
    fit(a.film, a.mb, a.out, 'h264' if a.h264 else 'hevc', a.height, a.audio, a.preset, a.only_try)
    return 0


if __name__ == '__main__':
    sys.exit(main())
