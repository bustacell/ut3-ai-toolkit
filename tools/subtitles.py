# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
r"""Subtitles for a narrated film: the text comes from the script, the times from what is really said.

  python tools\subtitles.py SCRIPT.txt OUT.srt --audio VOICE.wav
  python tools\subtitles.py LINES.json OUT.srt

SCRIPT.txt   what the narrator says, one line of the script per line, in order. VOICE.wav (or any file FFmpeg can read)
             starts together with the film; the voice alone works best, the finished film usually works too
LINES.json   [{"text": "...", "audio": "line01.wav", "at": 9.3}, ...]: one recording per line; `at` is the second of the
             film at which the recording starts. Relative paths count from the JSON file

Speech recognition (faster-whisper) gives every spoken word a time, and those words are matched with the script. So the
subtitles keep the script's spelling and names, and the same run checks the recording: it lists every place where
something else was heard. Names and numbers are often only heard wrongly; listen to the rest, because a voice generator
does swallow or change words. Directions in square brackets ([whispers]) are not shown.

A cue is one sentence, or a few short ones, at most --width characters on each of two lines. Long sentences break at a
comma or a pause near the middle. Cues stay a little after the last word, at least a second, and never overlap.

The recognised words are kept next to the output (OUT.words.json) and used again while the recording and the settings
are the same, so a changed script or cut costs nothing.
Exit code 0: written. 1: written, but a cue has no spoken word (its time is guessed), or an error. 2: wrong command line.
Needs FFmpeg, numpy and `pip install faster-whisper` (the first run downloads the model, about 500 MB for small).
"""
import argparse
import difflib
import json
import os
import re
import subprocess
import sys

HOLD, LEAST, SPACE, FAST = .45, 1.0, .04, 20       # stays after the last word, shortest cue, space between (s); letters/s


def clean(text):
    return re.sub(r'\s+', ' ', re.sub(r'\[[^\]]*\]', ' ', text)).strip()


def norm(word):
    return re.sub(r"[^\w']", '', word.lower().replace('\u2019', "'")).strip("'_")


def tokens(text):
    return [n for n in map(norm, re.split(r'\s+|\.\.\.|[\u2026\u2013\u2014-]', text)) if n]


def split_cues(text, width=44):
    """one line of the script -> texts that fit two lines of about `width` characters"""
    out = []
    for s in filter(None, re.split(r'(?<=[.?!\u2026])["\u201d\u2019)]*\s+(?=["\u201c\u2018\u00bf\u00a1(]*[^\W\d_a-z])', clean(text))):
        while len(s) > 2 * width - 4:
            stops = [m.end() for m in re.finditer(r'[,;:\u2026\u2013\u2014]\s|\.\.\.\s|\s-\s', s) if 16 < m.end() < min(len(s) - 11, 2 * width - 3)]
            i = min(stops, key=lambda q: abs(q - len(s) / 2)) if stops else s.rfind(' ', 0, min(len(s) // 2 + 8, 2 * width - 4)) + 1
            if i <= 0:
                break                                  # one endless word: leave it alone
            out.append((s[:i].strip(), False))
            s = s[i:].strip()
        out.append((s, True))
    cues = []
    for s, _ in out:
        if cues and len(cues[-1]) + len(s) < width:
            cues[-1] += ' ' + s
        else:
            cues.append(s)
    return cues


def two_lines(text, width=44):
    if len(text) <= width or ' ' not in text:
        return text
    i = min((m.start() for m in re.finditer(' ', text)), key=lambda q: abs(q - len(text) / 2))
    return text[:i] + '\n' + text[i + 1:]


def match(cues, words):
    """cues: texts; words: [(word, start, end)] in film time -> ([(start, end) or None], [(script, heard)] differences)"""
    script, owner = [], []
    for i, c in enumerate(cues):
        for t in tokens(c):
            script.append(t)
            owner.append(i)
    heard = [(t, a, b) for w, a, b in words for t in tokens(w)]
    times, other = [None] * len(cues), []
    for op, a, b, c, d in difflib.SequenceMatcher(None, script, [h[0] for h in heard], False).get_opcodes():
        if op != 'equal':
            other.append((' '.join(script[a:b]), ' '.join(h[0] for h in heard[c:d])))
            if op != 'replace' or b - a != d - c:
                continue                               # same number of words: heard differently, but the times are good
        for k in range(b - a):
            i, (_, s, e) = owner[a + k], heard[c + k]
            times[i] = (min(times[i][0], s), max(times[i][1], e)) if times[i] else (s, e)
    return times, other


def settle(cues):
    """[[start or None, end or None, text]] -> times filled in, held a little, without overlaps; -> number guessed"""
    guessed = 0
    for i, c in enumerate(cues):
        if c[0] is None:
            guessed += 1
            before = cues[i - 1][1] if i else 0.0
            j = next((k for k in range(i + 1, len(cues)) if cues[k][0] is not None), None)
            need = [max(LEAST, len(x[2]) / 15) for x in cues[i:j]]
            room = cues[j][0] - before if j is not None else sum(need)
            c[0] = before + SPACE
            c[1] = before + max(.3, min(need[0], room * need[0] / sum(need)))
    for a, b in zip(cues, cues[1:] + [[float('inf')] * 3]):
        a[1] = max(a[0] + .2, min(max(a[1] + HOLD, a[0] + LEAST), b[0] - SPACE))
    return guessed


def stamp(t):
    ms = round(t * 1000)
    return f'{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}'


def srt(cues, width=44):
    return ''.join(f'{i}\n{stamp(a)} --> {stamp(b)}\n{two_lines(x, width)}\n\n' for i, (a, b, x) in enumerate(cues, 1))


def recognise(files, model, language, store):
    """-> {file: [[word, start, end]]}, remembered in `store`"""
    old = {}
    if os.path.exists(store):
        with open(store, encoding='utf-8') as f:
            old = json.load(f)
    out, engine = {}, None
    for p in files:
        st = os.stat(p)
        key = f'{os.path.abspath(p)}|{st.st_size}|{st.st_mtime_ns}|{model}|{language}'
        if key not in old:
            if engine is None:
                try:
                    import numpy as np
                    from faster_whisper import WhisperModel
                except ImportError:
                    raise SystemExit('speech recognition is missing: pip install faster-whisper numpy')
                engine = WhisperModel(model, compute_type='int8')
            raw = subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-i', p, '-vn', '-ac', '1', '-ar', '16000', '-f', 'f32le', '-'], capture_output=True)
            if raw.returncode or not raw.stdout:
                raise SystemExit(f'no sound in {p}: ' + raw.stderr.decode('utf-8', 'replace')[-300:])
            parts, _ = engine.transcribe(np.frombuffer(raw.stdout, np.float32), language=language, word_timestamps=True, beam_size=3)
            old[key] = [[w.word.strip(), round(float(w.start), 3), round(float(w.end), 3)] for s in parts for w in s.words]
        out[p] = old[key]
    with open(store, 'w', encoding='utf-8') as f:
        json.dump(old, f, ensure_ascii=False)
    return out


def build(jobs, width=44):
    """jobs: [(texts, words in film time)] -> (cues, differences, guessed)"""
    cues, other = [], []
    for texts, words in jobs:
        c = [x for t in texts for x in split_cues(t, width)]
        times, diff = match(c, words)
        cues += [[*(t or (None, None)), x] for t, x in zip(times, c)]
        other += diff
    return cues, other, settle(cues)


def main(argv=None):
    ap = argparse.ArgumentParser(description='Subtitles from the script, timed by the recorded voice.')
    ap.add_argument('script', help='SCRIPT.txt with --audio, or LINES.json')
    ap.add_argument('out')
    ap.add_argument('--audio', help='the voice (or the film) for a text script')
    ap.add_argument('--model', default='small', help='faster-whisper model (small; small.en is a little better for English)')
    ap.add_argument('--language', default='en')
    ap.add_argument('--width', type=int, default=44, help='letters per line')
    a = ap.parse_args(argv)
    lines = a.script.lower().endswith('.json')
    if lines == bool(a.audio):
        ap.error('give --audio with a text script, and no --audio with LINES.json')
    with open(a.script, encoding='utf-8-sig') as f:
        data = json.load(f) if lines else [x for x in f.read().splitlines() if clean(x)]
    if not data:
        ap.error(f'{a.script} is empty')
    store = os.path.splitext(a.out)[0] + '.words.json'
    if lines:
        data = sorted(data, key=lambda d: d['at'])
        base = os.path.dirname(os.path.abspath(a.script))
        files = [os.path.join(base, d['audio']) for d in data]
        W = recognise(files, a.model, a.language, store)
        jobs = [([d['text']], [(w, s + d['at'], e + d['at']) for w, s, e in W[p]]) for d, p in zip(data, files)]
    else:
        jobs = [(data, recognise([a.audio], a.model, a.language, store)[a.audio])]
    cues, other, guessed = build(jobs, a.width)
    with open(a.out, 'w', encoding='utf-8', newline='\n') as f:
        f.write(srt(cues, a.width))
    print(f'{len(cues)} subtitles -> {a.out}')
    for s, h in other:
        print(f'  script: {s or "(nothing)"}  |  heard: {h or "(nothing)"}')
    for s, e, x in cues:
        if len(x) / (e - s) > FAST:
            print(f'  fast to read ({len(x) / (e - s):.0f} letters/s) at {s:.1f} s: {x}')
    if guessed:
        print(f'{guessed} subtitle(s) without a spoken word: their times are guessed. Is that line in the recording?')
    return 1 if guessed else 0


if __name__ == '__main__':
    sys.exit(main())
