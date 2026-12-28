# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
"""tools/flash_check.py: the flash rule of WCAG 2.2 on synthetic pictures. 256 x 144 pixels are exactly one per cell."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools')
sys.path.insert(0, TOOLS)
try:
    import cv2
    import numpy as np
except ImportError:                                      # numpy or opencv-python missing
    cv2 = None
else:
    import flash_check

W, H = 256, 144


def run(args):
    return subprocess.run([sys.executable, *args], cwd=TOOLS, capture_output=True, text=True, encoding='utf-8',
                          errors='replace')


def tempdir(test):
    d = tempfile.mkdtemp(prefix='film-test-')
    test.addCleanup(shutil.rmtree, d, True)
    return d


def flashes(hz, a, b, fps=30, seconds=2.0):
    """Hard switch between two pictures, hz full changes (there and back) a second."""
    return [a if (i * hz / fps) % 1 < 0.5 else b for i in range(round(fps * seconds))]


def grey(v):
    return np.full((H, W, 3), v, np.uint8)


def split(mask, a, b):
    """a where mask is true, b elsewhere."""
    im = grey(b)
    im[mask] = a
    return im


@unittest.skipIf(cv2 is None, 'needs numpy and opencv-python')
class FlashCheck(unittest.TestCase):
    def worst(self, frames, fps=30):
        rows = flash_check.measure(frames, fps)
        self.assertEqual(len(rows), len(frames))
        return max(r[0] for r in rows), max(r[2] for r in rows)

    def test_whole_picture(self):
        for fps in (24000 / 1001, 30, 60):
            for hz in (3, 4, 5):
                with self.subTest(fps=fps, hz=hz):
                    self.assertEqual(self.worst(flashes(hz, grey(40), grey(220), fps), fps)[0], hz)

    def test_flash_with_a_fade(self):
        glow = [grey(int(60 + 180 * 0.8 ** ((i * 5 / 60) % 1 * 12))) for i in range(120)]     # five blasts a second
        self.assertEqual(self.worst(glow, 60)[0], 5)

    def test_small_or_weak_or_very_bright_does_not_count(self):
        y, x = np.mgrid[:H, :W]
        spot = (x < 38) & (y < 38)                       # 38 x 38 cells = 26 % of a field (85 x 64 cells)
        self.assertEqual(self.worst(flashes(6, grey(40), split(spot, 220, 40)))[0], 6)
        spot = (x < 34) & (y < 34)                       # 21 %
        self.assertEqual(self.worst(flashes(6, grey(40), split(spot, 220, 40)))[0], 0)
        self.assertEqual(self.worst(flashes(6, grey(120), grey(140)))[0], 0)                  # 0.19 -> 0.26 in light
        self.assertEqual(self.worst(flashes(6, grey(232), grey(255)))[0], 0)                  # 0.81 -> 1.00

    def test_places_that_flash_in_turns_do_not_cancel_out(self):
        y, x = np.mgrid[:H, :W]
        for name, m in (('halves', x < W // 2), ('chequers', (x // 32 + y // 32) % 2 == 0)):
            with self.subTest(name):
                self.assertEqual(self.worst(flashes(5, split(m, 220, 40), split(m, 40, 220)))[0], 5)

    def test_fine_pattern_and_moving_debris_are_no_flash(self):
        y, x = np.mgrid[:2 * H, :2 * W]
        fine = [np.where(((x + y) % 2 == k)[..., None], np.uint8(220), np.uint8(40)).repeat(3, 2) for k in (0, 1)]
        self.assertEqual(self.worst(flashes(5, *fine))[0], 0)                                 # averages out in a cell
        rng = np.random.default_rng(1)
        at, speed = rng.uniform(0, (W, H), (260, 2)), rng.uniform(-4, 4, (260, 2))
        debris = []
        for i in range(90):
            im = grey(40)
            for px, py in ((at + speed * i) % (W, H)).astype(int):
                im[py:py + 10, px:px + 10] = 200
            debris.append(im)
        self.assertLessEqual(self.worst(debris, 60)[0], 1)                                    # 8 without that rule

    def test_red_is_judged_by_its_colour(self):
        red, same = np.zeros((H, W, 3), np.uint8), grey(78)                                   # both 0.076 of full white
        red[..., 2] = 160
        self.assertEqual(self.worst(flashes(5, red, same)), (0, 5))
        self.assertEqual(self.worst(flashes(2, red, same)), (0, 2))
        blue = np.zeros((H, W, 3), np.uint8)
        blue[..., 0] = 230
        self.assertEqual(self.worst(flashes(5, blue, same)), (0, 0))

    def test_ranges(self):
        n = [0] * 40 + [4] * 5 + [0] * 10 + [5] + [0] * 60 + [4]
        got = [(round(a, 2), round(b, 2), m, f) for a, b, m, f in flash_check.ranges(n, 30)]
        self.assertEqual(got, [(0.37, 1.87, 5, 55), (2.9, 3.9, 4, 116)])                      # the first two overlap
        self.assertEqual(flash_check.ranges([3] * 90, 30), [])

    def test_folder_and_exit_code(self):
        d = tempdir(self)
        calm = [grey(40)] * 15
        for i, im in enumerate(calm + flashes(5, grey(220), grey(40), seconds=1) + calm):
            cv2.imwrite(os.path.join(d, f'f{i:04d}.png'), im)
        out = os.path.join(tempdir(self), 'r.json')
        r = run(['flash_check.py', d, '--fps', '30', '--json', out])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('TOO MANY', r.stdout)
        with open(out, encoding='utf-8') as f:
            res = json.load(f)
        self.assertEqual((res['ok'], res['general']['worst'], res['frames']), (False, 5, 60))
        self.assertLess(res['general']['above'][0]['start'], 0.6)
        r = run(['flash_check.py', d, '--fps', '30', '--to', '0.5'])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(run(['flash_check.py', tempdir(self)]).returncode, 1)                # empty: no pass

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'needs FFmpeg')
    def test_film(self):
        film = os.path.join(tempdir(self), 'flash.mp4')
        cmd = ['ffmpeg', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{W}x{H}', '-r', '30', '-i', '-',
               '-pix_fmt', 'yuv420p', film]
        subprocess.run(cmd, input=b''.join(im.tobytes() for im in flashes(5, grey(40), grey(220))), check=True)
        r = run(['flash_check.py', film])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('5 in the worst second', r.stdout)
        self.assertEqual(run(['flash_check.py', film, '--from', '0', '--to', '0.5']).returncode, 0)
        with self.assertRaises(SystemExit):              # brightness of HDR pictures means something else
            next(flash_check.film_frames(film, {'width': W, 'height': H, 'color_transfer': 'smpte2084'}))


if __name__ == '__main__':
    unittest.main()
