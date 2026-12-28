# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
"""tools/film_gaps.py: small synthetic films with a known hole."""
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools')
sys.path.insert(0, TOOLS)
import film_gaps as G                                                                              # noqa: E402

MOVE, TONE = 'testsrc2=s=320x180:r=30:d=8', 'sine=f=300:r=48000:d=8'


class Words(unittest.TestCase):
    def test_open_span_runs_to_the_end(self):
        log = 'x silence_start: 1.5\nx silence_end: 2.5 | silence_duration: 1\nx silence_start: 7\n'
        self.assertEqual(G.spans(log, 'silence_start', 'silence_end', 9.0), [(1.5, 2.5), (7.0, 9.0)])

    def test_ok(self):
        ok = G.parse_ok('1-3, 5.5-6')
        self.assertTrue(G.planned(.9, 3.1, ok))
        self.assertFalse(G.planned(2, 5.8, ok))
        for bad in ('3', '4-2', 'a-b'):
            self.assertRaises(ValueError, G.parse_ok, bad)


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'needs FFmpeg')
class Films(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix='gaps-test-')
        cls.addClassCleanup(shutil.rmtree, cls.dir, True)

    def film(self, name, vf='null', af='anull', video=MOVE, extra=()):
        p = os.path.join(self.dir, name + '.mkv')
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', video, '-f', 'lavfi', '-i', TONE, '-vf', vf, '-af', af,
                        *extra, '-c:v', 'ffv1', '-c:a', 'pcm_s16le', p], check=True)
        return p

    def places(self, film, **k):
        return [(p['kind'], round(p['start'], 1), round(p['end'], 1)) for p in G.check(film, **k)['places']]

    def test_clean(self):
        self.assertEqual(self.places(self.film('clean')), [])

    def test_silence(self):
        f = self.film('silence', af="volume=0:enable='between(t,3,5)'")
        self.assertEqual(self.places(f), [('silence', 3.0, 5.0)])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(G.main([f]), 1)
            self.assertEqual(G.main([f, '--ok', '3-5']), 0)

    def test_sound_ends_early(self):
        self.assertEqual(self.places(self.film('short', af='atrim=0:5')), [('silence', 5.0, 8.0)])

    def test_black_once_and_edges(self):
        f = self.film('black', vf="drawbox=c=black:t=fill:enable='between(t,3,5.99)+lt(t,1)'")
        self.assertEqual(self.places(f), [('black', 3.0, 6.0)])

    def test_freeze(self):
        f = self.film('freeze', vf='trim=0:3,tpad=stop_mode=clone:stop_duration=5')
        (kind, a, b), = self.places(f)
        self.assertEqual((kind, b), ('freeze', 8.0))
        self.assertAlmostEqual(a, 3, delta=.15)

    def test_no_sound_track(self):
        p = os.path.join(self.dir, 'mute.mkv')
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', MOVE, '-c:v', 'ffv1', p], check=True)
        r = G.check(p)
        self.assertFalse(r['sound'])
        self.assertEqual(r['places'], [])


if __name__ == '__main__':
    unittest.main()
