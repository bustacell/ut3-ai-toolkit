# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
"""tools/frame_check.py: a drifting scene with known short faults."""
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import cv2
import numpy as np

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools')
sys.path.insert(0, TOOLS)
import frame_check as F                                                                            # noqa: E402


def scene(seed, n, size=(90, 160)):
    """a soft random picture that drifts slowly"""
    big = cv2.resize(np.random.default_rng(seed).integers(40, 220, (12, 30, 3), np.uint8), (size[1] + 80, size[0]), interpolation=cv2.INTER_CUBIC)
    return [big[:, i // 2:i // 2 + size[1]].copy() for i in range(n)]


def kinds(frames):
    return [(p[0], *p[4]) for p in F.find(iter(frames))[0]]


class Faults(unittest.TestCase):
    def test_calm_scene_and_cut(self):
        self.assertEqual(kinds(scene(1, 40) + scene(2, 40)), [])

    def test_black_quarter(self):
        a = scene(1, 40)
        a[20][45:, 80:] = 0
        self.assertEqual(kinds(a), [('blink black', 20, 20)])

    def test_two_wrong_pictures(self):
        a = scene(1, 40)
        a[20][20:70, 60:110] = a[21][20:70, 60:110] = 250
        self.assertEqual(kinds(a), [('blink', 20, 21)])

    def test_shot_that_settles_late(self):
        b = scene(2, 40)
        for f in b[:2]:
            f[20:70, 60:110] = 250
        self.assertEqual(kinds(scene(1, 40) + b), [('start', 40, 41)])

    def test_shot_that_ends_wrong(self):
        a = scene(1, 40)
        a[39][20:70, 60:110] = 250
        self.assertEqual(kinds(a + scene(2, 40)), [('end', 39, 39)])

    def test_fade_through_black_is_no_fault(self):
        a = scene(1, 60)
        for i, f in enumerate(a):
            f[:] = f * min(1, abs(i - 30) / 6)
        self.assertEqual(kinds(a), [])

    def test_hits_close_together_are_one_place(self):
        a = scene(1, 60)
        for i, v in ((20, 200), (24, 255)):
            a[i][20:70, 60:110] = v
        self.assertEqual(len(kinds(a)), 1)

    def test_something_that_stays_is_no_fault(self):
        a = scene(1, 60)
        for f in a[30:]:
            f[20:70, 60:110] = 250
        self.assertEqual(kinds(a), [])


class Command(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='frames-test-')
        self.addCleanup(shutil.rmtree, self.dir, True)
        a = scene(1, 40)
        a[20][45:, 80:] = 0
        for i, f in enumerate(a):
            cv2.imwrite(os.path.join(self.dir, f'{i:04d}.png'), f)

    def run_it(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as o:
            code = F.main(list(args))
        return code, o.getvalue()

    def test_folder_sheet_and_ok(self):
        s = os.path.join(self.dir, 'sheet.jpeg.jpg')
        code, text = self.run_it(self.dir, '--sheet', s)
        self.assertEqual(code, 1)
        self.assertIn('picture 20', text)
        self.assertEqual(cv2.imread(s).shape, (270, 1440, 3))
        os.remove(s)
        self.assertEqual(self.run_it(self.dir, '--ok', '0.6-0.7')[0], 0)
        self.assertEqual(self.run_it(self.dir, '--ok', '1.6-1.7')[0], 1)

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'needs FFmpeg')
    def test_film(self):
        film, s = os.path.join(self.dir, 'f.mkv'), os.path.join(self.dir, 'sheet.jpg')
        subprocess.run(['ffmpeg', '-v', 'error', '-framerate', '25', '-i', os.path.join(self.dir, '%04d.png'), '-c:v', 'ffv1', film], check=True)
        code, text = self.run_it(film, '--sheet', s)
        self.assertEqual(code, 1)
        self.assertIn('25 per second', text)
        self.assertIn('blink black  picture 20', text)
        middle = cv2.imread(s)[135:, 480 + 240:960]
        self.assertLess(middle.mean(), 12)                      # the faulty picture itself stands in the middle

    def test_wrong_command_line(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertRaises(SystemExit, F.main, [self.dir, '--ok', '5'])
            self.assertRaises(SystemExit, F.main, [os.path.join(self.dir, 'none')])


if __name__ == '__main__':
    unittest.main()
