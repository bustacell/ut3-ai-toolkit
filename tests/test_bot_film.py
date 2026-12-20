"""Tests for the bot film: the mutator's log lines are what the picker reads, and the docs name real options.

    python -m unittest discover -s tests -v
"""
import os
import re
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAPGEN = os.path.join(ROOT, 'tools', 'mapgen')
sys.path.insert(0, MAPGEN)
try:
    import film_pick
except ImportError:
    film_pick = None


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8-sig') as f:
        return f.read()


class BotFilmTest(unittest.TestCase):
    @unittest.skipUnless(film_pick, 'needs numpy and opencv-python')
    def test_log(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'a.cuts.txt')
            with open(p, 'w', encoding='utf-8') as f:
                f.write('ScriptLog: ForgeFilm rate 0.5500\nScriptLog: ForgeFilm cut 0.0177 Mihr\n'
                        'ScriptLog: ForgeFilm kill 2.0991 killer Mihr > Loque\nScriptLog: ForgeFilm kill 3.5 off A > B\n')
            self.assertEqual(film_pick.read_log(p), ([0.0177], [(2.0991, 'killer')], 0.55))

    def test_mutator_writes_every_line_the_picker_reads(self):
        uc = read('tools', 'mapgen', 'ForgeCam', 'Classes', 'ForgeCamMut.uc') + \
            read('tools', 'mapgen', 'ForgeCam', 'Classes', 'ForgeKills.uc')
        for key in ('rate', 'cut', 'kill'):
            self.assertIn(f'`log("ForgeFilm {key}" @', uc)

    def test_documented_options_exist(self):
        params = set(re.findall(r'\$(\w+)', read('tools', 'mapgen', 'Film-Map.ps1').split('param(')[1].split('$ErrorAction')[0]))
        for doc in (('README.md',), ('.claude', 'skills', 'bot-film', 'SKILL.md')):
            for line in re.findall(r'Film-Map\.ps1 (-[^`#\n]*)', read(*doc)):
                for opt in re.findall(r'(?<!\S)-([A-Z]\w+)', line):
                    self.assertIn(opt, params)

    def test_codex_skill_matches(self):
        head = [read(d, 'skills', 'bot-film', 'SKILL.md').split('---')[1] for d in ('.claude', '.agents')]
        self.assertEqual(*head)


if __name__ == '__main__':
    unittest.main()
