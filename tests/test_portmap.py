"""Porting UT2003 maps: package writer, moving parts, light formula. No game files needed."""
import os
import struct
import sys
import tempfile
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, 'tools', d) for d in ('portmap', 'atlas', 'mapgen')]
import check_map                                                                       # noqa: E402
import kismet                                                                          # noqa: E402
import lightfit                                                                        # noqa: E402
import meshes                                                                          # noqa: E402
import port_map                                                                        # noqa: E402
import shadows                                                                         # noqa: E402
import solids                                                                          # noqa: E402
import ue2src                                                                          # noqa: E402
import ue3dump                                                                         # noqa: E402
from ue3pkg import Package, Reader, read_props                                         # noqa: E402
from upk import Bool, Byte, Float, Int, Name, Obj, Str, Struct, Upk                    # noqa: E402


def positions(path):
    """File positions of all data blocks that point right behind themselves."""
    with open(path, 'rb') as f:
        d = f.read()
    return [i for i in range(len(d) - 3) if struct.unpack_from('<i', d, i)[0] == i + 4]


def volume(faces):
    return sum(np.dot(f[0], np.cross(f[i], f[i + 1])) for f in faces for i in range(1, len(f) - 1)) / 6


def small_map(path):
    up = Upk('Map')
    world = up.add('World', 'TheWorld')
    text = b''.join(struct.pack('<i', len(s) + 1) + s + b'\0' for s in (b'unreal', b'', b'UTFrontEnd'))
    actors = [3, 4]
    native = (struct.pack('<ii', 2, len(actors)) + struct.pack('<2i', *actors) + text + struct.pack('<i', 0) + struct.pack('<i', 0)
              + struct.pack('<iii', 7777, 1, 0) + struct.pack('<i', 0) + struct.pack('<i', 0) + b'tail')
    level = up.add('Level', 'PersistentLevel', (), native, world)
    up.add('InterpActor', 'InterpActor_0', [('Tag', Name('Mover'))], b'', level)
    up.add('Trigger', 'Trigger_0', (), b'', level)
    up.texture('Shadows', 'PF_DXT1', [(8, 8, bytes(32)), (4, 4, bytes(8))])
    up.save(path)


class PortMap(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = t.name

    def test_names_with_numbers(self):
        up = Upk('T')
        a, b = struct.unpack('<ii', up.fname('Wall_7'))
        assert (up.names[a], b) == ('Wall', 8)
        a, b = struct.unpack('<ii', up.fname('Wall_07'))
        assert (up.names[a], b) == ('Wall_07', 0)

    def test_package_round_trip(self):
        up = Upk('T')
        ref = up.add('Material', 'M_Red_3', [('TwoSided', Bool(True)), ('OpacityMaskClipValue', Float(.5)), ('BlendMode', Byte('BLEND_Masked'))])
        up.add('MaterialExpressionScalarParameter', 'Expr_0', [('R', Float(2)), ('ParameterName', Name('Glow')), ('Desc', Str('hi')), ('N', Int(-3))], outer=ref)
        up.save(os.path.join(self.dir, 'T.upk'))
        p = Package.open(os.path.join(self.dir, 'T.upk'))
        assert [e.name for e in p.exports] == ['M_Red_3', 'Expr_0'] and p.exports[1].outer == 1
        q = ue3dump.props_dict(p, p.exports[0])
        assert q['TwoSided'].value is True and q['OpacityMaskClipValue'].value == .5 and q['BlendMode'].value == 'BLEND_Masked'
        q = ue3dump.props_dict(p, p.exports[1])
        assert (q['ParameterName'].value, q['Desc'].value, q['N'].value) == ('Glow', 'hi', -3)

    def test_moving_parts(self):
        path = os.path.join(self.dir, 'Map.ut3')
        small_map(path)
        before = len(positions(path))
        m = kismet.MapFile(path)
        keys = [[0, 0, 0, 0, 0, 0], [0, 0, 256, 0, 0, 90]]
        kismet.wire(m, [dict(actor='InterpActor_0', how='touch', keys=keys, time=.5, stay=2, triggers=['Trigger_0'])])
        m.save(path)
        assert len(positions(path)) == before                 # the texture's data is still where the texture says
        p = Package.open(path)
        cls = {str(e.class_name): e for e in p.exports}
        seq = cls['Sequence']
        assert p.obj_name(seq.outer) == 'PersistentLevel'
        lev = cls['Level']
        assert p.data[lev.offset:lev.offset + lev.size].endswith(struct.pack('<ii', 1, seq.index) + b'tail')
        q = ue3dump.props_dict(p, cls['InterpTrackMove'])
        r = Reader(read_props(Reader(q['PosTrack'].raw, p))['Points'].raw, p, 0)
        assert r.i32() == 2
        first, second = read_props(r), read_props(r)
        assert first['OutVal'].value == (0, 0, 0) and second['OutVal'].value == (0, 0, 256) and second['InVal'].value == .5
        q = ue3dump.props_dict(p, cls['SeqEvent_Touch'])
        assert p.obj_name(q['Originator'].value) == 'Trigger_0'
        with self.assertRaises(SystemExit):                       # never two of them
            kismet.MapFile(path).add_sequence(1)

    def test_every_face_gets_light_pixels(self):
        """A wall of many small stones: each needs pixels of its own in the light map, or it stays black."""
        stone = np.array([[[0, 0, 0], [1, 0, 0], [1, 1, 0]], [[0, 0, 0], [1, 1, 0], [0, 1, 0]]], float) * 24
        v = np.concatenate([stone + [30 * x, 30 * y, 0] for x in range(16) for y in range(16)])
        made, real = {}, meshes.unwrap
        meshes.unwrap = lambda *a: made.setdefault(a[3], real(*a))
        try:
            meshes.Meshes(Upk('Stones'), 'Mats').add('Wall', v, [v[..., :2] / 64], np.zeros(len(v), int), ['Stone'], texel=20)
        finally:
            meshes.unwrap = real
        side = max(made)
        uv, scale = made[side]
        self.assertGreaterEqual(scale * 20, .6)
        px = uv * side
        self.assertGreaterEqual((px.max(1) - px.min(1)).min(), 1.99)
        self.assertGreaterEqual(uv.min(), 0)
        self.assertLessEqual(uv.max(), 1)

    def test_volume_faces_look_outwards(self):
        """A U-shaped volume, once as it is and once mirrored: no face may be turned the wrong way, or UT3 fills the gap."""
        ring = [(0, 0), (30, 0), (30, 30), (20, 30), (20, 10), (10, 10), (10, 30), (0, 30)]
        side = [np.array([(*ring[i], 0), (*ring[(i + 1) % 8], 0), (*ring[(i + 1) % 8], 9), (*ring[i], 9)], float) for i in range(8)]
        caps = [[(0, 0), (30, 0), (30, 10), (0, 10)], [(0, 10), (10, 10), (10, 30), (0, 30)], [(20, 10), (30, 10), (30, 30), (20, 30)]]
        shape = side + [np.array([(*q, 9) for q in c], float) for c in caps] + [np.array([(*q, 0) for q in c[::-1]], float) for c in caps]
        for turn in (1, -1):
            seen = solids.outwards([f * (turn, 1, 1) for f in shape])
            self.assertAlmostEqual(volume(seen), 9 * (30 * 30 - 10 * 20), 3)
            self.assertTrue(solids.hollow(seen))
            parts = solids.pieces(seen)
            self.assertFalse(any(solids.hollow(q, .01) for q in parts))
            self.assertAlmostEqual(sum(volume(q) for q in parts), 9 * (30 * 30 - 10 * 20), 2)
        box = [
            np.array(f, float) for f in ([(0, 0, 0), (0, 9, 0), (9, 9, 0), (9, 0, 0)], [(0, 0, 9), (9, 0, 9), (9, 9, 9), (0, 9, 9)],
                                         [(0, 0, 0), (9, 0, 0), (9, 0, 9), (0, 0, 9)], [(0, 9, 0), (0, 9, 9), (9, 9, 9), (9, 9, 0)],
                                         [(0, 0, 0), (0, 0, 9), (0, 9, 9), (0, 9, 0)], [(9, 0, 0), (9, 9, 0), (9, 9, 9), (9, 0, 9)])]
        self.assertFalse(solids.hollow(solids.outwards(box)))

    def test_switched_off_volumes_stop_nobody(self):
        self.assertTrue(port_map.Port.stops('BlockingVolume', {}))
        self.assertFalse(port_map.Port.stops('BlockingVolume', {'bBlockActors': False}))
        self.assertFalse(port_map.Port.stops('WaterVolume', {}))

    def test_shadows_agree_with_trying_every_triangle(self):
        r = np.random.default_rng(3)
        tri = r.uniform(-900, 900, (400, 1, 3)) + r.uniform(-120, 120, (400, 3, 3))
        a, b = r.uniform(-900, 900, (2, 200, 3))
        every = np.zeros(200, bool)
        for i, (x, d) in enumerate(zip(a, b - a)):
            for t in tri:
                m = np.stack([-d, t[1] - t[0], t[2] - t[0]], 1)
                w, u, v = np.linalg.solve(m, x - t[0])
                every[i] |= u >= 0 and v >= 0 and u + v <= 1 and 0 < w < 1
        self.assertTrue(every.any() and not every.all())
        np.testing.assert_array_equal(shadows.Shade(tri).blocked(a, b), every)
        self.assertFalse(shadows.Shade(np.zeros((0, 3, 3))).blocked(a, b).any())

    def test_lamps_find_the_strength_that_was_wanted(self):
        r = np.random.default_rng(4)
        A, x = r.uniform(0, 1, (500, 5)) ** 3, r.uniform(.5, 2, (5, 3))
        got = lightfit.fit(A, np.ones(500), A @ x, np.ones((5, 3)), hold=0)
        np.testing.assert_allclose(got, x, atol=.02)
        self.assertEqual(lightfit.side_of([(0, 0, 1), (0, 0, -1), (1, 0, 0), (0, 1, 0), (-1, 0, 0), (0, -1, 0)]).tolist(), [0, 1, 2, 3, 4, 5])

    def test_models_that_need_other_lamps_get_them(self):
        r = np.random.default_rng(5)
        A, unit = r.uniform(0, 1, (600, 3)), np.repeat(np.arange(6), 100)
        need = np.array([1, 1, .3, 1, .3, 1])[unit][:, None]                    # two of six models want far less light
        group, lamps = lightfit.sort_models(A, np.ones(600), A @ np.ones((3, 3)) * need, unit, np.ones((3, 3)), 2)
        self.assertEqual(group.tolist(), [0, 0, 1, 0, 1, 0])
        self.assertLess(lamps[1].max(), .5)

    def test_groups_that_want_the_same_share_a_lamp(self):
        powers = np.array([[[1, 1, 1]], [[1.1, 1.1, 1.1]], [[3, 3, 3]], [[9, 9, 9]]], float)
        got = lightfit.share(powers, np.array([[True], [True], [True], [False]]), np.ones((4, 1)))
        self.assertEqual(sorted(g for _, g, _ in got), [[0, 1], [2]])

    def test_a_material_list_that_is_longer_than_it_says(self):
        class Fake:
            names, data = ['None'], b'x' + bytes([2, 0, 0]) + bytes([0]) + b'rest'       # two empty entries, then the end of the properties

            def props(self, exp):
                return {'Materials': ('array', 1, 2)}, ue2src.Reader(self.data, 0)
        self.assertEqual(ue2src.tagged_slots(Fake(), 1), ([(0, True), (0, True)], 4))
        self.assertEqual(ue2src.mesh_props(Fake(), None)[1].p, 5)

    def test_textures_without_a_picture(self):
        def mip(data, w, h):
            return struct.pack('<iB', 0, len(data)) + data + struct.pack('<iiBB', w, h, 0, 0)

        class Fake:
            def props(self, exp):
                return {}, ue2src.Reader(b'\x02' + mip(b'', 8, 8) + mip(b'abcd', 1, 1), 0)
        self.assertEqual(ue2src.mips(Fake(), None), [(1, 1, b'abcd')])

    def test_deleted_things_stay_deleted(self):
        class Fake:
            exports = [('Light', {}), ('Light', {'bDeleteMe': True}), ('Polys', {}), ('PlayerStart', {'bDeleteMe': False})]
            class_name = staticmethod(lambda e: e[0])
            props = staticmethod(lambda e: (e[1], None))
        self.assertEqual([c for _, c, _ in port_map.actors_of(Fake)], ['Light', 'PlayerStart'])

    def test_light_reaches_what_faces_the_lamp(self):
        lamp = (None, 'Light', {}, 200, 0, 1000.0, np.ones(3))
        port = port_map.Port.__new__(port_map.Port)
        up, down = np.array([[0, 0, 1.0]]), np.array([[0, 0, -1.0]])
        cos, near = port.reach((None, 'Light', {'Location': [0, 0, 100.0]}) + lamp[3:], np.zeros((1, 3)), up)[:2]
        far = port.reach((None, 'Light', {'Location': [0, 0, 900.0]}) + lamp[3:], np.zeros((1, 3)), up)[1]
        self.assertGreater(near[0], far[0])
        self.assertAlmostEqual(cos[0], 1)
        self.assertLessEqual(port.reach((None, 'Light', {'Location': [0, 0, 100.0]}) + lamp[3:], np.zeros((1, 3)), down)[0][0], 0)

    def test_moving_parts_are_lit_by_their_strongest_lamps(self):
        port = port_map.Port.__new__(port_map.Port)
        port.dark = np.full(3, .1)
        port.found = [({'i': i}, 'Light', {'Location': [0, 0, 100.0], 'LightBrightness': b}, b / 255, 0, 1000.0, np.ones(3))
                      for i, b in enumerate((10, 60, 20))]
        at, up = np.zeros((1, 3)), np.array([[0, 0, 1.0]])
        one, two, all_of_them = (port.rest_light({'MaxLights': n}, at, up)[0, 0] for n in (1, 2, 9))
        port.found = port.found[1:2]
        self.assertAlmostEqual(port.rest_light({}, at, up)[0, 0], one)
        self.assertTrue(one < two < all_of_them)
        self.assertGreater(port.rest_light({'bUnlit': True}, at, -up)[0, 0], all_of_them)
        self.assertAlmostEqual(port.rest_light({}, at, -up)[0, 0], .1 ** port_map.GAMMA)

    def test_jumps_of_the_original_are_known(self):
        links = [('A', 'B'), ('B', 'A')]
        self.assertEqual(check_map.cut_off(['A', 'B', 'C'], links), (['C'], []))


if __name__ == '__main__':
    unittest.main()
