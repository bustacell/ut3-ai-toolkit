# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
"""Highlight reel from bot-match takes (Film-Map.ps1): find the director's hard cuts, score every shot frame by frame
and cut the best window of the best shots into one reel.

    python tools/mapgen/film_pick.py out_reel.mp4 take1.mp4 [take2.mp4 ...] [--seconds 70] [--clip 4.5] [--kill 0.6]

Shots: the director's log (<take>.cuts.txt, game seconds) is matched to the hard cuts seen in the video (game time
runs 1.1x faster than real time in UT2003 and UT2004, the offset is found by search); without a log, detected cuts are used.
A log line "ForgeFilm rate <n>" (UT3) says how many game seconds pass in one second of video, slow takes included.
Score per frame (on a 320x180 copy): detail (edge density) + action (bright saturated pixels: muzzle flashes, shock
beams, explosions, blood) + motion inside the shot, minus "wall": the share of the frame that is blurry (low
Laplacian), which is what a wall or pillar right in front of the camera looks like. Windows where a wall fills much
of the frame are dropped.
Kills: when the log lists them ("ForgeFilm kill", newer ForgeCam) and could be matched to the video, every kill made
by the bot on camera adds --kill to a window's score and its death a third of that, so fights win over pretty walks
and double kills over single ones. Kills away from the camera count nothing. --kill 0 judges by the picture only.
Writes the reel (1920x1080, 60 fps, short fades) and <reel>_sheet.png with the middle frame of every clip.
The reel has the game's sound when every picked take has it.
"""
import argparse
import json
import os
import subprocess
import sys

import cv2
import numpy as np

GAME_SPEED = 1.1     # game seconds per real second in UT2003 and UT2004; a "ForgeFilm rate" line in the log overrides it


def analyse(path):
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise SystemExit(f'cannot open {path}')
    fps = cap.get(cv2.CAP_PROP_FPS) or 60
    prev = None
    rows = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        small = cv2.resize(frame, (320, 180), interpolation=cv2.INTER_AREA)
        g = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
        edges = cv2.Canny(g, 60, 140)
        detail = edges.mean() / 255
        action = ((hsv[..., 1] > 150) & (hsv[..., 2] > 150)).mean()
        # blurry cells (6x8 grid): a wall close to the camera is magnified texture with little fine detail
        lap = np.abs(cv2.Laplacian(g, cv2.CV_16S, ksize=3)).astype(np.float32)
        cells = lap.reshape(6, 30, 8, 40).mean(axis=(1, 3))
        wall = float((cells < 10).mean())
        diff = float(np.abs(g.astype(np.int16) - prev).mean()) if prev is not None else 0.0
        prev = g.astype(np.int16)
        rows.append((detail, action, diff, wall))
    cap.release()
    if not rows:
        raise SystemExit(f'no readable picture in {path}')
    return fps, np.array(rows)


def shots(diffs, fps, cut=28.0):
    """Frame indices where a hard cut happens (big frame difference)."""
    idx = [i for i in range(1, len(diffs)) if diffs[i] > cut and diffs[i] > 2.5 * np.median(diffs[max(0, i - 30):i] + 1)]
    bounds = []
    last = None
    for i in idx:
        if last is None or i - last > fps * 0.5:
            bounds.append(i)
            last = i
    return bounds


def read_log(path):
    """(cut times, [(kill time, 'killer' | 'victim')], game speed) from a .cuts.txt: seconds since rolling, kills on
    camera only."""
    with open(path, 'rb') as fh:
        raw = fh.read()
    # PowerShell writes UTF-8 (with or without BOM), or UTF-16 when the log was redirected with ">"
    enc = 'utf-16' if raw[:2] in (b'\xff\xfe', b'\xfe\xff') else 'utf-8-sig'
    cuts, kills, rate = [], [], GAME_SPEED
    for line in raw.decode(enc, errors='replace').splitlines():
        for key in ('cut', 'kill', 'rate'):
            _, found, rest = line.partition(f'ForgeFilm {key} ')
            part = rest.split()
            if not found or not part:
                continue
            try:
                t = float(part[0])
            except ValueError:
                continue
            if key == 'rate':
                rate = t if t > 0 else rate
            elif key == 'cut':
                cuts.append(t)
            elif len(part) > 1 and part[1] in ('killer', 'victim'):
                kills.append((t, part[1]))
    return cuts, kills, rate


def kill_bonus(kills, frames, fps, n, weight):
    """Bonus for the n-frame window starting at each frame: the kills it shows, with 0.5 s before and after them."""
    hit = np.zeros(frames + 1)
    for f, who in kills:
        if 0 <= f < frames:
            hit[f] += weight if who == 'killer' else weight / 3
    total = np.concatenate([[0], np.cumsum(hit)])
    a = np.arange(max(0, frames - n + 1))
    pad = min(int(0.5 * fps), (n - 1) // 2)
    return total[a + n - pad] - total[a + pad]


def log_cuts(take, diff, fps):
    """(shot starts, kills) as frame indices from the director's log, aligned to the video; None without a usable log."""
    path = os.path.splitext(take)[0] + '.cuts.txt'
    if not os.path.exists(path):
        return None
    times, kills, rate = read_log(path)
    if len(times) < 3:
        return None
    times = np.array(times) / rate
    # how much a frame stands out from its neighbours: a cut is one such frame, fast motion is many in a row
    r = 8
    near = np.lib.stride_tricks.sliding_window_view(np.pad(diff, r, mode='edge'), 2 * r + 1)
    jump = np.clip(diff - np.median(near, axis=1), 0, 30)
    # older ForgeCam logs cut their times down to 0.1 s: the real cut is up to that much later
    tenths = np.allclose(times * rate * 10, np.round(times * rate * 10), atol=0.01)
    reach = int(np.ceil((0.1 if tenths else 0.02) * fps)) + 1
    best = np.max([np.concatenate([jump[k:], np.zeros(k)]) for k in range(reach + 1)], axis=0)
    # the recorder drops the last second of a take: a cut made there is in the log but not in the video
    last = len(diff) / fps - times.max() + 3
    if last <= 0:
        return None
    offs = np.arange(0, last, 1 / fps)
    at = ((times[None, :] + offs[:, None]) * fps).astype(int)
    seen = at < len(diff)
    enough = seen.sum(axis=1) >= max(3, 0.7 * len(times))
    if not enough.any():
        return None
    offs, at, seen = offs[enough], at[enough], seen[enough]
    fit = np.where(seen, best[np.minimum(at, len(diff) - 1)], 0).sum(axis=1) / seen.sum(axis=1)
    k = int(fit.argmax())
    here = at[k][seen[k]]
    off, hits = offs[k], int((best[here] > 8).sum())
    other = fit[np.abs(offs - off) > 0.3]
    # sure only when most cuts are there and no other offset does nearly as well
    sure = hits >= 0.6 * len(here) and (not other.size or fit[k] > 1.15 * other.max())
    print(f'  log: {len(times)} cuts, {hits} matched (offset {off:.2f} s)' +
          ('' if sure else ': not certain, using the cuts seen in the picture and no kills'))
    if not sure:
        return None
    late = np.array([int(jump[f:f + reach + 1].argmax()) for f in here])
    starts = [int(f) for f in here + late]
    off += late[best[here] > 8].min() / fps     # the search stops at the earliest fitting offset
    return starts, [(int(round((t / rate + off) * fps)), who) for t, who in kills]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('takes', nargs='+')
    ap.add_argument('--seconds', type=float, default=70)
    ap.add_argument('--clip', type=float, default=4.5)
    ap.add_argument('--maxwall', type=float, default=0.20)
    ap.add_argument('--kill', type=float, default=0.6, help='score bonus per kill on camera (0: off)')
    a = ap.parse_args()
    if a.seconds <= 0 or a.clip <= 0:
        ap.error('--seconds and --clip must be above 0')

    cands = []
    for t in a.takes:
        fps, m = analyse(t)
        detail, action, diff, wall = m.T
        motion = np.where(diff > 28, 0, diff)          # motion inside a shot, not the cut itself
        score = 4 * detail + 25 * action + 0.08 * motion - 3.0 * wall
        b, kills = log_cuts(t, diff, fps) or (shots(diff, fps), [])
        b = [x for x in b if 0 <= x < len(m)]
        if not b:
            continue
        b = b + [len(m)]
        for s0, s1 in zip(b[:-1], b[1:]):
            s0 += int(0.25 * fps)                         # skip the first instant after a cut
            s1 -= int(0.25 * fps)
            n = int(a.clip * fps)
            if s1 - s0 < int(2.2 * fps):
                continue
            n = max(1, min(n, s1 - s0))
            cs = np.convolve(score[s0:s1], np.ones(n) / n, mode='valid')
            here = [(f - s0, who) for f, who in kills if s0 <= f < s1]
            cs = cs + kill_bonus(here, s1 - s0, fps, n, a.kill)
            k = int(cs.argmax())
            w = wall[s0 + k:s0 + k + n]
            if (w > 0.4).mean() > a.maxwall:
                continue
            cands.append((float(cs[k]), t, (s0 + k) / fps, n / fps, float(w.mean())))
        print(f'{os.path.basename(t)}: {len(b) - 1} shots, {sum(w == "killer" for _, w in kills)} kills on camera')
    cands.sort(reverse=True)
    pick, total = [], 0.0
    for c in cands:
        if total >= a.seconds:
            break
        pick.append(c)
        total += c[3]
    if not pick:
        raise SystemExit('no usable clips: record longer takes, or allow more wall with --maxwall')
    order = {t: i for i, t in enumerate(a.takes)}
    pick.sort(key=lambda c: (order[c[1]], c[2]))
    print(f'{len(pick)} clips, {total:.1f} s of {len(cands)} candidate shots')
    for sc, t, st, du, wl in pick:
        print(f'  {os.path.basename(t)} {st:7.2f} +{du:.2f}  score {sc:.3f} wall {wl:.2f}')

    # render: trim, scale to 1080p, concat, short fades at both ends
    # the game's sound comes along when every take has a sound track (Film-Map.ps1 -Sound)
    def has_audio(t):
        r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a', '-show_entries', 'stream=index',
                            '-of', 'csv=p=0', t], capture_output=True, text=True)
        return bool(r.stdout.strip())
    sound = all(has_audio(t) for t in {c[1] for c in pick})
    inputs, parts = [], []
    for i, (sc, t, st, du, wl) in enumerate(pick):
        inputs += ['-ss', f'{st:.3f}', '-t', f'{du:.3f}', '-i', t]
        parts.append(f'[{i}:v]scale=1920:1080:flags=lanczos,fps=60,setsar=1,setpts=PTS-STARTPTS[v{i}]')
        if sound:   # 20 ms fades: no clicks at the cuts
            parts.append(f'[{i}:a]aresample=48000,atrim=0:{du:.3f},asetpts=PTS-STARTPTS,'
                         f'afade=t=in:d=0.02,afade=t=out:st={max(0, du - 0.02):.3f}:d=0.02[a{i}]')
    seq = ''.join(f'[v{i}][a{i}]' if sound else f'[v{i}]' for i in range(len(pick)))
    chain = ';'.join(parts) + ';' + seq + f'concat=n={len(pick)}:v=1:a={int(sound)}' + \
        ('[cv][ca];[cv]' if sound else ',') + \
        f'fade=t=in:d=0.4,fade=t=out:st={total - 0.6:.2f}:d=0.6[out]'
    maps = ['-map', '[out]'] + (['-map', '[ca]', '-c:a', 'aac', '-b:a', '256k'] if sound else [])
    cmd = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y'] + inputs + \
          ['-filter_complex', chain] + maps + ['-c:v', 'libx264', '-preset', 'slow', '-crf', '17',
           '-pix_fmt', 'yuv420p', '-movflags', '+faststart', a.out]
    subprocess.run(cmd, check=True)

    # contact sheet: middle frame of each clip
    thumbs = []
    for sc, t, st, du, wl in pick:
        cap = cv2.VideoCapture(t)
        cap.set(cv2.CAP_PROP_POS_MSEC, (st + du / 2) * 1000)
        ok, f = cap.read()
        cap.release()
        if ok:
            thumbs.append(cv2.resize(f, (384, 216)))
    if thumbs:
        cols = 5
        while len(thumbs) % cols:
            thumbs.append(np.zeros_like(thumbs[0]))
        sheet = np.vstack([np.hstack(thumbs[r:r + cols]) for r in range(0, len(thumbs), cols)])
        cv2.imwrite(os.path.splitext(a.out)[0] + '_sheet.png', sheet)
    # clip list: where each clip starts in the reel and where it came from
    clips, at = [], 0.0
    for sc, t, st, du, wl in pick:
        clips.append({'reel_start': round(at, 3), 'seconds': round(du, 3), 'take': os.path.basename(t),
                      'take_start': round(st, 3), 'score': round(sc, 4)})
        at += du
    with open(os.path.splitext(a.out)[0] + '.clips.json', 'w') as fh:
        json.dump({'sound': sound, 'clips': clips}, fh, indent=1)
    print('reel ->', a.out, '(with game sound)' if sound else '(no sound)')


if __name__ == '__main__':
    sys.exit(main())
