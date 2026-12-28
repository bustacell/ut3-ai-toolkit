# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
r"""Holes in a finished film: silence, black pictures and frozen pictures nobody planned.

  python tools\film_gaps.py FILM.mp4 [--ok 210-214,247-252] [--silence 1.0] [--black 0.5] [--freeze 2.0] [--json OUT]

A score that is timed backwards from the ending leaves a hole when the opening changes its length; a missing piece
leaves black; a dropped render stands still. None of that shows in stills or in the average loudness, so this lists
every place with its time:
  silence   the sound stays below --silence-db (-55 dB) for at least --silence seconds. A sound track that ends before
            the picture counts as silence up to the end
  black     at least 98 % of the picture is black for --black seconds. A fade of up to 1.5 s at the very start or end
            is normal and not listed
  freeze    nothing moves for --freeze seconds (title cards do that on purpose; black parts are not listed twice)
It also prints the loudness and the true peak, for information.

Look at every place it names. What is meant to be there goes into --ok as FROM-TO in seconds (a place passes when it
lies inside such a span, give or take 0.25 s), so the next run is quiet unless something new turns up. Never shorten the
output with head or tail: the line you cut off is the one you needed.

Exit code 0: no holes, or only planned ones. 1: something to look at, or an error. 2: wrong command line.
Limits: film grain or a moving vignette hides a freeze; it finds a dead sound track, not a missing effect under music.
Needs FFmpeg. Black and freeze decode the whole picture: for a long 4K film a small copy with the same cut
(tools\fit_size.py) gives the same answer sooner; run the sound part on the real file with --only sound.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys

EDGE, SLACK = 1.5, 0.25              # normal fade at either end; tolerance around --ok spans (s)


def ffmpeg(args):
    p = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', '-nostdin', *args, '-f', 'null', '-'],
                       capture_output=True, text=True, encoding='utf-8', errors='replace')
    if p.returncode:
        raise SystemExit('ffmpeg failed:\n' + p.stderr[-800:])
    return p.stderr


def probe(film):
    """-> (length of the picture, length of the sound or None), in seconds"""
    p = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type,start_time,duration:stream_tags=DURATION:format=duration',
                        '-of', 'json', film], capture_output=True, text=True, encoding='utf-8', errors='replace')
    if p.returncode:
        raise SystemExit(f'cannot read {film}: {p.stderr.strip()}')
    j = json.loads(p.stdout)
    whole = float(j['format'].get('duration') or 0)

    def end(kind):
        for s in j.get('streams', []):
            if s['codec_type'] == kind:
                if s.get('duration'):
                    return float(s['duration']) + float(s.get('start_time') or 0)
                tag = s.get('tags', {}).get('DURATION')            # Matroska keeps the end of each stream in a tag
                return sum(float(x) * k for x, k in zip(tag.split(':'), (3600, 60, 1))) if tag else whole
        return None
    if end('video') is None:
        raise SystemExit(f'{film} has no picture')
    return end('video'), end('audio')


def spans(log, start, stop, end):
    """pairs of filter messages -> [(from, to)]; a span that is still open when the film ends runs to the end"""
    out, a = [], None
    for m in re.finditer(rf'({start}|{stop}): *(-?[\d.]+)', log):
        if m[1] == start:
            a = max(0.0, float(m[2]))
        elif a is not None:
            out.append((a, float(m[2])))
            a = None
    if a is not None:
        out.append((a, end))
    return out


def sound(film, length, sound_end, db, least):
    if sound_end is None:
        return [], None
    log = ffmpeg(['-i', film, '-vn', '-af', f'silencedetect=n={db}dB:d={min(least, .5)},ebur128=peak=true:framelog=quiet'])
    s = spans(log, 'silence_start', 'silence_end', sound_end)
    if length - sound_end > .05:                                   # the sound stops before the picture
        if s and s[-1][1] >= sound_end - .1:
            s[-1] = (s[-1][0], length)
        else:
            s.append((sound_end, length))
    tail = log[log.rfind('Summary:'):]
    i, p = re.search(r'I: +(-?[\d.]+|-inf) LUFS', tail), re.search(r'Peak: +(-?[\d.]+|-inf) dBFS', tail)
    return [('silence', a, min(b, length)) for a, b in s if b - a >= least], (i and i[1], p and p[1])


def picture(film, length, black, freeze):
    log = ffmpeg(['-i', film, '-an', '-vf',
                  f'scale=320:-2:flags=area,format=yuv420p,blackdetect=d={min(black, .1)}:pix_th=0.06:pic_th=0.98,'
                  f'freezedetect=n=0.0003:d={freeze}'])
    dark = [(float(a), float(b)) for a, b in re.findall(r'black_start:([\d.]+) black_end:([\d.]+)', log)]
    out = []
    for a, b in dark:
        edge = a < .1 or b > length - .1
        if b - a >= black and not (edge and b - a <= EDGE):
            out.append(('black', a, b))
    for a, b in spans(log, 'freeze_start', 'freeze_end', length):
        covered = sum(max(0, min(b, d) - max(a, c)) for c, d in dark)
        if covered < .8 * (b - a):
            out.append(('freeze', a, b))
    return out


def parse_ok(text):
    out = []
    for part in filter(None, (text or '').replace(' ', '').split(',')):
        m = re.fullmatch(r'([\d.]+)-([\d.]+)', part)
        if not m or float(m[2]) <= float(m[1]):
            raise ValueError(f'--ok wants FROM-TO in seconds, not {part!r}')
        out.append((float(m[1]), float(m[2])))
    return out


def planned(a, b, ok):
    return any(a >= x - SLACK and b <= y + SLACK for x, y in ok)


def clock(t):
    return f'{int(t // 60)}:{t % 60:05.2f}'


def check(film, ok=(), silence=1.0, silence_db=-55.0, black=.5, freeze=2.0, only=None):
    """-> dict(places=[dict(kind, start, end, planned)], loudness, peak, length, sound)"""
    length, sound_end = probe(film)
    places, level = [], None
    if only != 'picture':
        places, level = sound(film, length, sound_end, silence_db, silence)
    if only != 'sound':
        places = places + picture(film, length, black, freeze)
    places.sort(key=lambda p: p[1])
    return dict(length=length, sound=sound_end is not None, loudness=level and level[0], peak=level and level[1],
                places=[dict(kind=k, start=round(a, 3), end=round(b, 3), planned=planned(a, b, ok)) for k, a, b in places])


def main(argv=None):
    ap = argparse.ArgumentParser(description='Lists silence, black and frozen pictures in a finished film.')
    ap.add_argument('film')
    ap.add_argument('--ok', default='', help='planned places, FROM-TO in seconds, comma-separated')
    ap.add_argument('--silence', type=float, default=1.0, help='shortest silence to list (s)')
    ap.add_argument('--silence-db', type=float, default=-55.0)
    ap.add_argument('--black', type=float, default=.5, help='shortest black part to list (s)')
    ap.add_argument('--freeze', type=float, default=2.0, help='shortest standing picture to list (s)')
    ap.add_argument('--only', choices=('sound', 'picture'))
    ap.add_argument('--json')
    a = ap.parse_args(argv)
    try:
        ok = parse_ok(a.ok)
    except ValueError as e:
        ap.error(str(e))
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        raise SystemExit('FFmpeg (ffmpeg and ffprobe) is not on the PATH')
    r = check(a.film, ok, a.silence, a.silence_db, a.black, a.freeze, a.only)
    if a.only != 'picture':
        print(f"loudness {r['loudness']} LUFS, true peak {r['peak']} dBFS" if r['sound'] else 'the film has no sound track')
    for p in r['places']:
        print(f"{p['kind']:8}{clock(p['start']):>9} to {clock(p['end']):>8}  {p['end'] - p['start']:6.2f} s"
              + ('  planned' if p['planned'] else '  LOOK'))
    if a.json:
        with open(a.json, 'w', encoding='utf-8') as f:
            json.dump(r, f, indent=1)
    new = [p for p in r['places'] if not p['planned']]
    if new:
        print(f'{len(new)} place(s) to look at. Planned ones go into --ok, for example --ok '
              + ','.join(f"{p['start']:.1f}-{p['end']:.1f}" for p in new))
    else:
        print('no holes' if not r['places'] else 'only planned places')
    return 1 if new else 0


if __name__ == '__main__':
    sys.exit(main())
