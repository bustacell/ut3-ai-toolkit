# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
"""tools/subtitle_preview.py: a film with lettering low in the picture, and one with the lettering higher up."""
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
import subtitle_preview as P                                                                       # noqa: E402

SRT = '\ufeff1\r\n00:00:00,200 --> 00:00:01,000\r\n<i>First</i> line of two\r\nand the second one\r\n\r\n2\r\n00:00:01,200 --> 00:00:01,900\r\nShort.\r\n'


class Words(unittest.TestCase):
    def test_cues(self):
        self.assertEqual(P.cues(SRT), [(1, .2, 1.0, 'First line of two\nand the second one'), (2, 1.2, 1.9, 'Short.')])
        self.assertEqual(P.cues('1\n01:02:03.5 --> 01:02:04.25\nx')[0][1:3], (3723.5, 3724.25))

    def test_place(self):
        f = P.font(23)
        two, one = P.boxes((540, 960), 'aaa\nbbb', f), P.boxes((540, 960), 'bbb', f)
        self.assertEqual(two[1], one[0])                        # the last line always stands at the bottom
        self.assertGreater(two[0][1], 540 * .84)                # the promise of the guide: the lowest 16 %
        self.assertAlmostEqual((one[0][0] + one[0][2]) / 2, 480, delta=1)


@unittest.skipUnless(shutil.which('ffmpeg'), 'needs FFmpeg')
class Films(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='subs-test-')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.srt = os.path.join(self.dir, 'f.srt')
        with open(self.srt, 'w', encoding='utf-8', newline='') as f:
            f.write(SRT)

    def film(self, y):
        """a drifting soft background with a white word at height y"""
        back = cv2.resize(np.random.default_rng(3).integers(40, 110, (14, 30, 3), np.uint8), (1100, 540), interpolation=cv2.INTER_CUBIC)
        for i in range(50):
            a = back[:, i * 2:i * 2 + 960].copy()
            cv2.putText(a, 'COMPUTER', (370, y), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (255, 255, 255), 3, cv2.LINE_AA)
            cv2.imwrite(os.path.join(self.dir, f'{i:04d}.png'), a)
        p = os.path.join(self.dir, f'{y}.mkv')
        subprocess.run(['ffmpeg', '-v', 'error', '-framerate', '25', '-i', os.path.join(self.dir, '%04d.png'), '-c:v', 'ffv1', p], check=True)
        return p

    def run_it(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as o:
            code = P.main(list(args))
        return code, o.getvalue()

    def test_low_lettering_is_marked(self):
        film = self.film(515)
        code, text = self.run_it(film, self.srt)
        self.assertEqual((code, text.count('LOOK')), (1, 2), text)
        self.assertEqual(cv2.imread(os.path.join(self.dir, '515.subtitles.jpg')).shape, (270, 1920, 3))
        self.assertEqual(self.run_it(film, self.srt, '--ok', '1,2')[0], 0)

    def test_high_lettering_is_fine(self):
        code, text = self.run_it(self.film(430), self.srt)
        self.assertEqual(code, 0, text)

    def test_subtitle_after_the_end(self):
        with open(self.srt, 'a', encoding='utf-8', newline='') as f:
            f.write('\r\n3\r\n00:01:00,000 --> 00:01:02,000\r\nToo late.\r\n')
        code, text = self.run_it(self.film(430), self.srt)
        self.assertEqual(code, 1)
        self.assertIn('after the end of the film: subtitle(s) 3', text)


if __name__ == '__main__':
    unittest.main()
