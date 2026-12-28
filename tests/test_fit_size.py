# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
"""tools/fit_size.py: copies of a small synthetic film under a size limit."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools')
sys.path.insert(0, TOOLS)
try:
    import numpy  # noqa: F401
except ImportError:
    fit_size = None
else:
    import fit_size


def run(args):
    return subprocess.run([sys.executable, *args], cwd=TOOLS, capture_output=True, text=True, encoding='utf-8',
                          errors='replace')


def encoders():
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        return ''
    return subprocess.run(['ffmpeg', '-v', 'quiet', '-encoders'], capture_output=True, text=True).stdout


HAVE = encoders()


@unittest.skipIf(fit_size is None, 'needs numpy')
@unittest.skipUnless('libx264' in HAVE and 'libx265' in HAVE, 'needs FFmpeg with libx264 and libx265')
class FitSize(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix='film-test-')
        cls.addClassCleanup(shutil.rmtree, cls.dir, True)
        cls.film = os.path.join(cls.dir, 'film.mp4')
        noisy = 'testsrc2=s=480x270:r=30:d=12,noise=alls=12:allf=t'
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', noisy, '-f', 'lavfi', '-i', 'sine=440:d=12',
                        '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '14', '-pix_fmt', 'yuv420p', '-c:a', 'aac',
                        '-shortest', cls.film], check=True)
        cls.mb = os.path.getsize(cls.film) / 1e6

    def fit(self, mb, *extra, name='out.mp4'):
        out = os.path.join(self.dir, name)
        r = run(['fit_size.py', self.film, '--mb', str(mb), '--out', out, '--preset', 'superfast', *extra])
        return r, out

    def test_fills_the_limit_without_breaking_it(self):
        for name, extra, codec in (('a.mp4', (), 'hevc'), ('b.mp4', ('--h264',), 'h264')):
            with self.subTest(codec):
                limit = round(self.mb * (0.12 if codec == 'hevc' else 0.25), 2)
                r, out = self.fit(limit, *extra, name=name)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                size = os.path.getsize(out) / 1e6
                self.assertLessEqual(size, limit, r.stdout)
                self.assertGreater(size, 0.7 * limit, r.stdout)
                v, a = fit_size.probe(out)
                self.assertEqual((v['codec_name'], v['width'], a['codec_name']), (codec, 480, 'aac'))
                self.assertEqual(len(fit_size.packets(out)), len(fit_size.packets(self.film)))
        self.assertEqual([n for n in os.listdir(self.dir) if n.endswith('.work')], [])

    def test_a_tight_limit_makes_the_picture_smaller(self):
        big = os.path.join(self.dir, 'big.mp4')          # five seconds of smooth 720p, room for a tenth of it
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=1280x720:r=30:d=5', '-c:v', 'libx264',
                        '-preset', 'ultrafast', '-crf', '12', '-pix_fmt', 'yuv420p', big], check=True)
        out, limit = os.path.join(self.dir, 'c.mp4'), 0.12
        self.assertGreater(os.path.getsize(big) / 1e6, limit)
        r = run(['fit_size.py', big, '--mb', str(limit), '--out', out, '--preset', 'superfast'])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertLess(fit_size.probe(out)[0]['height'], 720, r.stdout)
        self.assertLessEqual(os.path.getsize(out) / 1e6, limit)

    def test_no_work_when_it_fits_or_when_only_asked(self):
        r, out = self.fit(self.mb + 1, name='d.mp4')
        self.assertEqual(r.returncode, 0)
        self.assertIn('fits already', r.stdout)
        self.assertFalse(os.path.exists(out))
        r, out = self.fit(self.mb * 0.2, '--try', name='e.mp4')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('->', r.stdout)
        self.assertFalse(os.path.exists(out))

    def test_curve(self):
        size = lambda c: 100e6 * 2 ** (-(c - 16) / 6 if c < 22 else -1 - (c - 22) / 2)        # steep above 22 (noise)
        points = [(c, size(c)) for c in (16, 22, 24, 28)]
        for c in (15, 17.5, 23, 27, 29):
            self.assertAlmostEqual(fit_size.solve(points, size(c)), c, delta=0.05)
            self.assertAlmostEqual(fit_size.expected(points, c) / size(c), 1, delta=0.05)
        self.assertAlmostEqual(fit_size.solve([(20, 8e6)], 4e6), 26, delta=0.01)

    def test_refuses_nonsense(self):
        self.assertNotEqual(self.fit(0.01, name='f.mp4')[0].returncode, 0)                    # nothing fits in there
        r = run(['fit_size.py', self.film, '--mb', '0.3', '--out', self.film])
        self.assertNotEqual(r.returncode, 0)             # never over the film itself
        self.assertAlmostEqual(os.path.getsize(self.film) / 1e6, self.mb)


if __name__ == '__main__':
    unittest.main()
