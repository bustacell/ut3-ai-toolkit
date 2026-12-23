"""Tests for map generation (t3d.py, arena.py, check_map.py); no game or editor needed.

    python -m unittest discover -s tests -v
"""
import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools', 'mapgen'))
import arena  # noqa: E402
import check_map  # noqa: E402
import t3d  # noqa: E402


def text_of(m):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'x.t3d')
        m.write(p)
        with open(p) as f:
            return f.read()


def vec(line):
    return [float(v) for v in line.split()[1].split(',')]


def room():
    m = t3d.Map('Room')
    m.shell((-640, -640, -128), (640, 640, 640))
    m.box('CSG_Subtract', (-512, -512, 0), (512, 512, 512), t3d.Tex('A.B.C', tile=256))
    return m


class Library(unittest.TestCase):
    def test_shell_comes_first(self):
        with self.assertRaises(ValueError):
            t3d.Map('x').box('CSG_Subtract', (0, 0, 0), (1, 1, 1), 'A.B')
        with self.assertRaises(ValueError):
            room().shell((0, 0, 0), (1, 1, 1))

    def test_no_builder_brush(self):
        self.assertNotIn('CSG_Active', text_of(room()))
        with self.assertRaises(ValueError):
            room().box('CSG_Active', (0, 0, 0), (1, 1, 1), 'A.B')

    def test_materials_are_loaded_before_the_brushes(self):
        m = room()
        m.box('CSG_Add', (0, 0, 0), (64, 64, 64), "MaterialInstanceConstant'P.G.MI'")
        s = text_of(m)
        for ref in ("Material'A.B.C'", "MaterialInstanceConstant'P.G.MI'", f"Material'{t3d.HIDDEN}'"):
            self.assertLess(s.index(ref), s.index('Class=Brush'))
        self.assertIn('Texture=P.G.MI ', s)

    def test_tile_size(self):
        u = [vec(x) for x in text_of(room()).splitlines() if 'TextureU' in x]
        self.assertAlmostEqual(max(abs(c) for c in u[-1]), 0.5)      # 128 / 256

    def test_normals_point_out_of_the_brush(self):
        s = text_of(room())
        for poly in re.findall(r'Begin Polygon.*?End Polygon', s, re.S):
            n = vec(re.search(r'Normal .*', poly).group())
            v = vec(re.search(r'Vertex .*', poly).group())
            centre = (0, 0, 256)
            self.assertGreater(sum(a * (b - c) for a, b, c in zip(n, v, centre)), 0)

    def test_lights_are_baked(self):
        m = room()
        m.light((0, 0, 100))
        m.skylight((0, 0, 200))
        s = text_of(m)
        self.assertEqual(s.count('UseDirectLightMap=True'), 2)
        # the light replaces the one of its template, or the game adds a second one of brightness 1
        self.assertIn("      Brightness=2.0000\n", s)          # plans count half: see light_scale
        self.assertIn("Components(2)=PointLightComponent'PointLightComponent_0'", s)
        self.assertIn("ObjectArchetype=SkyLightComponent'Engine.Default__SkyLight:SkyLightComponent0'", s)


    def test_ctf_actors(self):
        m = room()
        for team in (0, 1):
            m.flag_base(team, 300 * (2 * team - 1), 0, 0)
            m.start(200 * (2 * team - 1), 100, 0, team=team)
        c = check_map.t3d_actors(text_of(m))
        self.assertEqual((c['UTCTFRedFlagBase'], c['UTCTFBlueFlagBase'], c['UTTeamPlayerStart'], c['PlayerStart']), (1, 1, 2, 0))

    def test_view_looks_at_its_target(self):
        m = room()
        m.view('fly 0', (0, 0, 100), (0, 100, 200), 95, 'ForgeFly')
        s = text_of(m)
        self.assertIn('Rotation=(Pitch=8192,Yaw=16384,Roll=0)', s)
        self.assertIn('Text="fly 0 fov=95"', s)

    def test_band_lies_across_the_narrow_side(self):
        m = room()
        m.box('CSG_Add', (0, 0, 0), (400, 20, 10), {'top': t3d.Tex('A.B.L', tile=256, band=(.25, .5)), 'all': 'A.B.C'})
        poly = next(p for p in re.findall(r'Begin Polygon.*?End Polygon', text_of(m), re.S) if 'A.B.L' in p)
        o, u, v = (vec(re.search(k + r' .*', poly).group()) for k in ('Origin', 'TextureU', 'TextureV'))
        us = [sum((a - b) * c for a, b, c in zip(vec(x), o, u)) / 128 for x in re.findall(r'Vertex .*', poly)]
        self.assertAlmostEqual(min(us), .25, 3)
        self.assertAlmostEqual(max(us), .5, 3)
        self.assertAlmostEqual(abs(v[0]), .5)        # along the long side, 128 / 256

    def test_a_picture_is_not_mirrored(self):
        m = room()
        logo = t3d.Tex('A.B.L', fit=1, fitv=1, udir=(0, 1, 0), vdir=(-1, 0, 0))
        m.box('CSG_Add', (0, 0, 0), (200, 400, 10), {'top': logo, 'all': 'A.B.C'})
        poly = next(p for p in re.findall(r'Begin Polygon.*?End Polygon', text_of(m), re.S) if 'A.B.L' in p)
        o, u, v = (vec(re.search(k + r' .*', poly).group()) for k in ('Origin', 'TextureU', 'TextureV'))
        at = {tuple(round(sum((a - b) * c for a, b, c in zip(vec(x), o, d)) / 128, 3) for d in (u, v)): vec(x)[:2]
              for x in re.findall(r'Vertex .*', poly)}
        self.assertEqual(at[0, 0], [200, 0])         # looking along +x: top left of the picture is far and left
        self.assertEqual(at[1, 1], [0, 400])


class Arena(unittest.TestCase):
    def test_nodes_and_items_stand_free(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'a.t3d')
            arena.build(p)
            with open(p) as f:
                s = f.read()
        c = check_map.t3d_actors(s)
        self.assertEqual(c['PlayerStart'], 8)
        self.assertEqual(c['UTWeaponPickupFactory'], 6)
        self.assertNotIn('Brush', c)
        names = re.findall(r'Begin Actor Class=\w+ Name=(\w+)', s)
        self.assertEqual(len(names), len(set(names)))


class Check(unittest.TestCase):
    def test_the_last_navigation_point_counts(self):
        class P:
            def __init__(self, value):
                self.value = value
        actors = {1: ('a', {'nextNavigationPoint': P(3)}), 2: ('lamp', {}), 3: ('vest', {})}
        self.assertEqual(check_map.chained(actors), ['a', 'vest'])

    def test_cut_off(self):
        links = [('a', 'b'), ('b', 'a'), ('b', 'pit'), ('ledge', 'a')]
        self.assertEqual(check_map.cut_off(['a', 'b', 'pit', 'ledge'], links), (['ledge'], ['pit']))
        self.assertEqual(check_map.cut_off([], []), ([], []))


if __name__ == '__main__':
    unittest.main()
