# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
"""tools/subtitles.py: splitting, matching and timing (no speech recognition needed)."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools')
sys.path.insert(0, TOOLS)
import subtitles as S                                                                              # noqa: E402


def say(text, t=0.0, step=.4):
    return [(w, t + i * step, t + i * step + .3) for i, w in enumerate(text.split())]


class Split(unittest.TestCase):
    def test_sentences_and_directions(self):
        self.assertEqual(S.split_cues('[sighs] Fair enough. It is not even mine.'), ['Fair enough. It is not even mine.'])
        self.assertEqual(S.split_cues('The first sentence is long enough. The second one is as well.'),
                         ['The first sentence is long enough.', 'The second one is as well.'])

    def test_long_sentence_breaks_at_a_comma_and_loses_nothing(self):
        t = 'Need you to explain all the duplicate areas you warp to, if you fall off the map leading up to the town, in this old game.'
        c = S.split_cues(t)
        self.assertEqual(' '.join(c), t)
        self.assertTrue(c[0].endswith(','))
        self.assertTrue(all(len(x) <= 84 for x in c))

    def test_no_comma_and_endless_word(self):
        t = 'word ' * 60
        c = S.split_cues(t)
        self.assertEqual(' '.join(c), t.strip())
        self.assertTrue(all(len(x) <= 84 for x in c))
        self.assertEqual(S.split_cues('x' * 200), ['x' * 200])

    def test_two_lines(self):
        self.assertEqual(S.two_lines('short'), 'short')
        self.assertEqual(S.two_lines('a' * 30 + ' ' + 'b' * 30), 'a' * 30 + '\n' + 'b' * 30)


class Match(unittest.TestCase):
    def test_script_spelling_with_heard_times(self):
        times, other = S.match(['Welcome to Na Pali.', 'Mind the edge.'], say('welcome to Napali mind the edge', 5))
        self.assertAlmostEqual(times[0][0], 5)
        self.assertAlmostEqual(times[1][0], 6.2)
        self.assertEqual(other, [('na pali', 'napali')])

    def test_missing_line_is_guessed_between_its_neighbours(self):
        cues, _, guessed = S.build([(['One two three.'], say('one two three', 1)), (['Never recorded.'], []), (['Four five six.'], say('four five six', 8))])
        self.assertEqual(guessed, 1)
        self.assertTrue(cues[0][1] <= cues[1][0] < cues[1][1] <= cues[2][0])

    def test_never_overlaps(self):
        text = ['This is one sentence of a script. Here comes the next sentence of it. And there is a third sentence, too.']
        cues, other, guessed = S.build([(text, say(text[0], 2, .12))])
        self.assertEqual((other, guessed, len(cues)), ([], 0, 3))
        self.assertTrue(all(a[1] < b[0] for a, b in zip(cues, cues[1:])))

    def test_stamp_rounds_into_the_next_second(self):
        self.assertEqual(S.stamp(59.9996), '00:01:00,000')


class Program(unittest.TestCase):
    def test_lines_json(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, 'lines.json'), 'w', encoding='utf-8') as f:
                json.dump([dict(text='Second line here.', audio='b.wav', at=10), dict(text='First line here.', audio='a.wav', at=2)], f)
            words = {os.path.join(d, 'a.wav'): say('first line here'), os.path.join(d, 'b.wav'): say('second line here', .5)}
            out = os.path.join(d, 'o.srt')
            with mock.patch.object(S, 'recognise', return_value=words), mock.patch('builtins.print'):
                self.assertEqual(S.main([os.path.join(d, 'lines.json'), out]), 0)
            with open(out, encoding='utf-8') as f:
                t = f.read()
            self.assertIn('1\n00:00:02,000 --> ', t)
            self.assertIn('2\n00:00:10,500 --> ', t)


if __name__ == '__main__':
    unittest.main()
