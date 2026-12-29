# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
"""tools/av_sync.py: a small synthetic film with flashes, cuts, a camera move and bangs at known times."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools')
sys.path.insert(0, TOOLS)
try:
    import numpy as np
except ImportError:
    np = None
else:
    import av_sync

W, H, FPS, SECONDS = 320, 180, 60, 14
FLASH = [1.0, 2.35, 3.1, 4.8, 6.05, 7.4, 9.0, 10.15, 11.9, 13.0]              # exactly on a frame of 60 fps
CUTS = [2.0, 5.5, 8.2, 11.0]


def run(args):
    return subprocess.run([sys.executable, *args], cwd=TOOLS, capture_output=True, text=True, encoding='utf-8',
                          errors='replace')


def wall(seed):
    size = 14 + 5 * seed                                 # other blocks in every shot, or a cut keeps the outlines
    blocks = np.random.default_rng(seed).integers(30, 150, (H // size + 1, 3 * W // size + 1))
    return np.kron(blocks, np.ones((size, size)))[:H, :3 * W].astype(np.uint8)


def picture():
    """A camera that glides over a wall of blocks at 30 steps a second (every frame twice, as in many captures),
    another wall after every cut, a light that flashes and fades."""
    walls = [wall(s) for s in range(len(CUTS) + 1)]
    for i in range(FPS * SECONDS):
        t = i / FPS
        g = walls[sum(t >= c - 1e-6 for c in CUTS)][:, (i // 2) % (2 * W):][:, :W].astype(np.float32)
        glow = sum(90 * np.exp(-(t - f) / 0.1) for f in FLASH if t >= f - 1e-6)
        yield np.clip(g + glow, 0, 255).astype(np.uint8).tobytes()


def sound(path, shifts, seconds=SECONDS):
    """Quiet noise with a bang per flash; shifts: seconds each bang comes late."""
    rng = np.random.default_rng(7)
    x = rng.normal(0, 0.003, 48000 * seconds)
    for f, s in zip(FLASH, shifts):
        a = round((f + s) * 48000)
        n = min(12000, len(x) - a)
        x[a:a + n] += rng.normal(0, 0.25, n) * np.exp(-np.arange(n) / 2400)
    with wave.open(path, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype('<i2').tobytes())
    return path


@unittest.skipIf(np is None, 'needs numpy')
class Curves(unittest.TestCase):
    def test_onset_is_the_start_of_the_bang(self):
        e = np.full(1000, 0.01)
        e[400:] += 0.5 * np.exp(-np.arange(600) / 80)
        r = av_sync.rises(e)
        self.assertAlmostEqual(av_sync.onset(e, r, 250, 550), 400, delta=3)
        self.assertIsNone(av_sync.onset(e, r, 100, 300))                                 # nothing gets louder there
        e[300:320] += 0.35                               # a drum just before: weaker, but not by much
        r = av_sync.rises(e)
        self.assertAlmostEqual(av_sync.onset(e, r, 250, 550), 400, delta=3)
        self.assertAlmostEqual(av_sync.onset(e, r, 250, 550, near=310), 300, delta=3)

    def test_steepest_rise_at_the_edge(self):
        e = np.full(400, .01)
        r = np.zeros(400)
        r[199], r[205] = .5, .9                                                                  # goes on past the window
        self.assertIsNotNone(av_sync.onset(e, r, 100, 200, near=150))

    def test_a_flash_is_a_jump_a_cut_and_a_camera_move_are_not(self):
        frames = [np.frombuffer(b, np.uint8).reshape(H, W).astype(np.float32) for b in picture()][:240]
        diff = np.array([0.0] + [np.abs(b - a).mean() for a, b in zip(frames, frames[1:])])
        got = av_sync.jumps(diff, [av_sync.edges(g) for g in frames], FPS)
        self.assertEqual(sorted(got), [round(f * FPS) for f in FLASH if f < 4])


@unittest.skipIf(np is None, 'needs numpy')
@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'needs FFmpeg')
class Films(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix='film-test-')
        cls.addClassCleanup(shutil.rmtree, cls.dir, True)
        cls.silent = os.path.join(cls.dir, 'silent.mp4')
        cmd = ['ffmpeg', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'gray', '-s', f'{W}x{H}', '-r', str(FPS),
               '-i', '-', '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '18', '-pix_fmt', 'yuv420p', cls.silent]
        subprocess.run(cmd, input=b''.join(picture()), check=True)

    def film(self, name, shifts):
        wav, out = sound(os.path.join(self.dir, name + '.wav'), shifts), os.path.join(self.dir, name + '.mp4')
        cmd = ['ffmpeg', '-v', 'error', '-y', '-i', self.silent, '-i', wav, '-c:v', 'copy', '-c:a', 'aac', out]
        subprocess.run(cmd, check=True)
        return out

    def result(self, *args):
        out = os.path.join(self.dir, 'r.json')
        r = run(['av_sync.py', *args, '--json', out])
        with open(out, encoding='utf-8') as f:
            return r.returncode, json.load(f), r.stdout + r.stderr

    def test_offset_of_the_whole_film(self):
        for ms, code in ((0, 0), (110, 1), (-70, 1)):
            with self.subTest(ms=ms):
                got, d, text = self.result(self.film(f'all{ms}', [ms / 1000] * len(FLASH)))
                self.assertAlmostEqual(d['offset'], ms, delta=8)
                self.assertEqual(got, code, text)

    def test_named_moments(self):
        shifts = [0.0] * len(FLASH)
        shifts[3] = 0.09                                 # one bang laid 90 ms too late
        film, cues = self.film('one', shifts), os.path.join(self.dir, 'cues.json')
        with open(cues, 'w', encoding='utf-8') as f:
            json.dump([dict(name='door', t=2.35), dict(name='rocket', t=4.8), 7.42, dict(name='still', t=8.6)], f)
        code, d, text = self.result(film, '--at', cues)
        self.assertEqual(code, 1, text)
        off = [m['offset'] for m in d['events']]
        self.assertAlmostEqual(off[0], 0, delta=6)
        self.assertAlmostEqual(off[1], 90, delta=6)
        self.assertAlmostEqual(off[2], 0, delta=6)
        self.assertIsNone(off[3])
        self.assertRegex(text, r'\+\d+ ms  OUTSIDE  rocket')
        self.assertIn('NOT MEASURED: 1 of 4', text)
        code, _, text = self.result(film, '--at', '2.35,7.42')
        self.assertEqual(code, 0, text)
        self.assertEqual(run(['av_sync.py', film, '--at', '8.6']).returncode, 2)

    def test_other_sound(self):
        late = sound(os.path.join(self.dir, 'late.wav'), [0.1] * len(FLASH))
        code, d, text = self.result(self.film('fine', [0] * len(FLASH)), '--audio', late)
        self.assertEqual(code, 1, text)
        self.assertAlmostEqual(d['offset'], 100, delta=8)
        other = sound(os.path.join(self.dir, 'other.wav'), np.random.default_rng(3).uniform(-0.9, 0.9, len(FLASH)))
        self.assertEqual(run(['av_sync.py', self.silent, '--audio', other]).returncode, 2)    # fits nothing
        self.assertNotEqual(run(['av_sync.py', self.silent]).returncode, 0)                   # no sound at all


if __name__ == '__main__':
    unittest.main()
