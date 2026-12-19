"""Tests for the atlas geometry (ue3geo.py, sight.py, atlas_read.py) on made-up shapes; no game files needed.

    python -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools', 'atlas'))
import atlas_read  # noqa: E402
import map_atlas  # noqa: E402
import map_info  # noqa: E402
import sight  # noqa: E402
import ue3geo  # noqa: E402


def box(lo, hi):
    """Outward triangles of an axis-aligned box."""
    v = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])], float)
    return ue3geo.outward(v, ue3geo.BOX_TRIS)


def square(x0, y0, x1, y1, z=0.0, src='bsp'):
    return dict(v=[[x0, y0, z], [x1, y0, z], [x1, y1, z], [x0, y1, z]], z=z, src=src)


def area(floors):
    from shapely.geometry import Polygon
    return sum(Polygon([p[:2] for p in f['v']]).area for f in floors)


class Geometry(unittest.TestCase):
    def test_box_is_closed_and_outward(self):
        t = box((0, 0, 0), (2, 3, 4))
        volume = np.einsum('ij,ij->i', t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6
        self.assertAlmostEqual(volume, 24.0)

    def test_yaw_turns_x_into_y(self):
        np.testing.assert_allclose(np.array([1.0, 0, 0]) @ ue3geo.rot_matrix((0, 16384, 0)), [0, 1, 0], atol=1e-9)

    def test_only_the_top_of_a_box_is_floor(self):
        floors = []
        atlas_read.add_faces(box((0, 0, 0), (100, 100, 50)), floors, [], 'mesh')
        self.assertAlmostEqual(area(floors), 10000.0)
        self.assertTrue(all(f['z'] == 50 for f in floors))


class Volumes(unittest.TestCase):
    def test_carries(self):
        t = box((0, 0, 0), (100, 100, 64))
        self.assertTrue(atlas_read.carries(t, np.array([[50.0, 50, 114]])))     # stands on it
        self.assertFalse(atlas_read.carries(t, np.array([[50.0, 50, 400]])))    # far above
        self.assertFalse(atlas_read.carries(t, np.array([[150.0, 50, 114]])))   # beside it
        self.assertFalse(atlas_read.carries(t, np.array([[50.0, 50, 30]])))     # inside it

    def test_wall_blocker(self):
        self.assertTrue(atlas_read.wall_blocker(box((0, 0, 0), (500, 16, 300))))
        self.assertFalse(atlas_read.wall_blocker(box((0, 0, 0), (500, 400, 300))))   # too thick
        self.assertFalse(atlas_read.wall_blocker(box((0, 0, 0), (500, 16, 32))))     # too low


class Sight(unittest.TestCase):
    mark = [(128.0, 128.0, 50.0)]

    def test_wall_hides_what_is_behind_it(self):
        wall = box((600, -2000, -100), (620, 2000, 2000))
        near, far = square(0, 0, 256, 256), square(800, 0, 1056, 256)
        self.assertEqual(sight.visible_floors([near, far], self.mark, wall), [near])

    def test_no_wall_keeps_both(self):
        near, far = square(0, 0, 256, 256), square(800, 0, 1056, 256)
        away = box((5000, 5000, 0), (5010, 5010, 10))
        self.assertEqual(len(sight.visible_floors([near, far], self.mark, away)), 2)

    def test_long_face_is_cut_at_the_wall(self):
        wall = box((1024, -2000, -100), (1040, 2000, 2000))
        out = sight.visible_floors([square(0, 0, 2560, 256)], self.mark, wall)
        self.assertAlmostEqual(area(out), 1024 * 256, delta=256 * 256)

    def test_small_mesh_faces_are_not_tested(self):
        wall = box((600, -2000, -100), (620, 2000, 2000))
        near, step = square(0, 0, 256, 256), square(800, 0, 900, 100, src='mesh')
        self.assertIn(step, sight.visible_floors([near, step], self.mark, wall))


class MapInfo(unittest.TestCase):
    def test_title_and_player_count(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, loc = Path(d, 'UTGame', 'Config'), Path(d, 'UTGame', 'Localization', 'INT')
            cfg.mkdir(parents=True)
            loc.mkdir(parents=True)
            (cfg / 'UTMaps.ini').write_text('[DM-Test UTUIDataProvider_MapInfo]\nFriendlyName=<Strings:UI.Names.Test>\n')
            (loc / 'UI.int').write_text('[Names]\nTest="Test Arena"\n', encoding='utf-16')
            (loc / 'Maps.int').write_text('[DM-Test UTUIDataProvider_MapInfo]\nNumPlayers="4-8 Players"\n')
            self.assertEqual(map_info.read(d, 'DM-Test'),
                             dict(Title='Test Arena', IdealPlayerCountMin=4, IdealPlayerCountMax=8))


class Batch(unittest.TestCase):
    def test_menu_maps_are_left_out(self):
        for name in ('UTFrontEnd', 'EnvyEntry', 'UTCin-UT3Credits', 'UTM-MissionSelection'):
            self.assertFalse(map_atlas.playable(name), name)
        for name in ('DM-Deck', 'WAR-Torlan_Necris', 'VCTF-Kargo'):
            self.assertTrue(map_atlas.playable(name), name)


if __name__ == '__main__':
    unittest.main()
