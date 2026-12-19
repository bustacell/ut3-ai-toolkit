"""Tests for tools/atlas/lzo1x.py and ue3pkg.py on synthetic data (no game files needed).

    python -m unittest discover -s tests -v

The package writer below follows the layouts in the ue3pkg.py docstring, so these tests prove that the reader is
self-consistent and that compressed chunks work; they cannot prove the layouts match real UT3 files.
"""
import os
import random
import struct
import sys
import unittest
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools', 'atlas'))
import lzo1x as lzo  # noqa: E402
import ue3pkg  # noqa: E402


# ---------- a small LZO1X encoder (literal runs, M3 matches, end marker) ----------
def _long(n, base):
    """Length beyond `base` in LZO's zero-run form."""
    out = bytearray()
    n -= base
    while n > 255:
        out.append(0)
        n -= 255
    out.append(n)
    return out


def lzo_compress(data, min_match=4):
    data = bytes(data)
    out = bytearray()
    lits = bytearray()
    first = True
    prev_match = None  # index in out of the last match's distance bytes, for trailing literal bits
    table = {}
    i = 0

    def flush(lits, at_end=False):
        nonlocal first, prev_match
        n = len(lits)
        if not n:
            return
        if first:
            if n <= 238:
                out.append(17 + n)
            else:
                out.append(0)
                out.extend(_long(n - 3, 15))
            out.extend(lits)
        elif n <= 3:
            out[prev_match] |= n  # low 2 bits of the match's first distance byte
            out.extend(lits)
        else:
            if n - 3 <= 15:
                out.append(n - 3)
            else:
                out.append(0)
                out.extend(_long(n - 3, 15))
            out.extend(lits)
        first = False

    while i < len(data):
        key = data[i:i + 3]
        cand = table.get(key)
        table[key] = i
        if cand is not None and i - cand <= 16384 and len(key) == 3:
            n = 0
            while i + n < len(data) and data[cand + n] == data[i + n] and n < 300:
                n += 1
            if n >= min_match and not (first and len(lits) == 0):
                flush(lits)
                lits = bytearray()
                if n - 2 <= 31:
                    out.append(32 | (n - 2))
                else:
                    out.append(32)
                    out.extend(_long(n - 2, 31))
                d = (i - cand - 1) << 2
                prev_match = len(out)
                out.extend(struct.pack('<H', d))
                for k in range(1, n):
                    table[data[i + k:i + k + 3]] = i + k
                i += n
                continue
        lits.append(data[i])
        i += 1
    flush(lits, True)
    out.extend(b'\x11\x00\x00')
    return bytes(out)


class LzoTest(unittest.TestCase):
    def roundtrip(self, data):
        c = lzo_compress(data)
        self.assertEqual(lzo.decompress(c, len(data), use_fast=False), data)
        return c

    def test_literals_only(self):
        for n in (1, 2, 3, 4, 17, 18, 238, 239, 600):
            self.roundtrip(bytes(range(256))[:n] if n <= 256 else os.urandom(n))

    def test_repeats_and_overlap(self):
        c = self.roundtrip(b'abcabcabcabcabcabcabcabcabcabc' * 20 + b'xyz')
        self.assertLess(len(c), 120)
        self.roundtrip(b'a' * 5000)  # overlapping match, long length

    def test_mixed_random(self):
        rnd = random.Random(7)
        words = [bytes(rnd.randrange(256) for _ in range(rnd.randrange(1, 9))) for _ in range(40)]
        for _ in range(20):
            data = b''.join(rnd.choice(words) for _ in range(rnd.randrange(50, 800)))
            self.roundtrip(data)

    def test_truncated_fails(self):
        # a stream cut before the output is complete must fail (a missing end marker alone is tolerated)
        data = bytes(random.Random(3).randrange(256) for _ in range(600))
        c = lzo_compress(data)
        with self.assertRaises(lzo.LzoError):
            lzo.decompress(c[:len(c) // 2], 600, use_fast=False)


# ---------- a synthetic UE3 package ----------
class PkgWriter:
    VERSION, LICENSEE = 512, 0

    def __init__(self):
        self.names, self.imports, self.exports = [], [], []

    def n(self, s):
        if s not in self.names:
            self.names.append(s)
        return self.names.index(s)

    def fname(self, s):
        return struct.pack('<ii', self.n(s), 0)

    def imp(self, pkg_, cls, outer, name):
        for s in (pkg_, cls, name):
            self.n(s)
        self.imports.append((pkg_, cls, outer, name))
        return -len(self.imports)

    def exp(self, cls_ref, outer, name, body, flags_hi=0, archetype=0):
        self.n(name)
        self.exports.append([cls_ref, outer, name, body, flags_hi, archetype])
        return len(self.exports)

    # property helpers
    def prop(self, name, type_, raw, struct_=None, index=0):
        b = self.fname(name) + self.fname(type_) + struct.pack('<ii', len(raw), index)
        if struct_:
            b += self.fname(struct_)
        return b + raw

    def bool_prop(self, name, v):
        return self.fname(name) + self.fname('BoolProperty') + struct.pack('<iii', 0, 0, int(v))

    def end(self):
        return self.fname('None')

    @staticmethod
    def fstring(s):
        b = s.encode('latin-1') + b'\0'
        return struct.pack('<i', len(b)) + b

    def summary(self, offsets, chunks, compression):
        nn, no, en, eo, inn, io, depends = offsets
        s = struct.pack('<II', ue3pkg.MAGIC, self.VERSION | (self.LICENSEE << 16))
        s += struct.pack('<i', 0) + self.fstring('None') + struct.pack('<I', 0)
        s += struct.pack('<6i', nn, no, en, eo, inn, io) + struct.pack('<i', depends)
        s += b'\x11' * 16 + struct.pack('<i', 1) + struct.pack('<3i', en, nn, 0)
        s += struct.pack('<ii', 3601, 136) + struct.pack('<I', compression)
        s += struct.pack('<i', len(chunks)) + b''.join(struct.pack('<4i', *c) for c in chunks)
        return s

    def build(self, compression=0, block=256):
        # names are fixed before the tables are written (fname() may add names while bodies are built)
        n_chunks = 1 if compression else 0
        head = len(self.summary((0,) * 7, [(0, 0, 0, 0)] * n_chunks, compression))
        names = b''.join(self.fstring(s) + struct.pack('<Q', 0x0007001000000000) for s in self.names)
        imports = b''.join(self.fname(p) + self.fname(c) + struct.pack('<i', o) + self.fname(nm)
                           for p, c, o, nm in self.imports)
        # class, super, outer, name, archetype, flags u64, size, offset, component map count (< 543), export flags,
        # net object count, package guid, package flags
        export_size = 4 * 3 + 8 + 4 + 8 + 4 + 4 + 4 + 4 + 4 + 16 + 4
        no = head
        io = no + len(names)
        eo = io + len(imports)
        data_start = eo + export_size * len(self.exports)
        body, table = bytearray(), bytearray()
        for cls_ref, outer, name, data, flags_hi, arch in self.exports:
            off = data_start + len(body)
            body += data
            table += struct.pack('<iii', cls_ref, 0, outer) + self.fname(name) + struct.pack('<i', arch)
            table += struct.pack('<II', 0, flags_hi) + struct.pack('<ii', len(data), off)
            table += struct.pack('<i', 0)  # component map: empty
            table += struct.pack('<I', 0) + struct.pack('<i', 0) + b'\0' * 16 + struct.pack('<I', 0)
        assert len(table) == export_size * len(self.exports)
        stream = names + imports + bytes(table) + bytes(body)
        offsets = (len(self.names), no, len(self.exports), eo, len(self.imports), io, len(stream) + head)
        if not compression:
            return self.summary(offsets, [], 0) + stream
        # one chunk holding everything after the summary, split into `block`-byte LZO blocks
        blocks = [stream[i:i + block] for i in range(0, len(stream), block)]
        comp = [lzo_compress(b) if compression == ue3pkg.COMPRESS_LZO else zlib.compress(b) for b in blocks]
        chunk = struct.pack('<IiiI', ue3pkg.MAGIC, block, sum(map(len, comp)), len(stream))
        chunk += b''.join(struct.pack('<ii', len(c), len(b)) for c, b in zip(comp, blocks)) + b''.join(comp)
        summ = self.summary(offsets, [(head, len(stream), head, len(chunk))], compression)
        assert len(summ) == head
        return summ + chunk


def sample_map(w):
    """A Level with a PlayerStart (state frame), a weapon pickup, two path nodes and a ReachSpec between them."""
    core = w.imp('Core', 'Package', 0, 'Core')
    engine = w.imp('Core', 'Package', 0, 'Engine')
    utgame = w.imp('Core', 'Package', 0, 'UTGame')
    c_level = w.imp('Core', 'Class', engine, 'Level')
    c_start = w.imp('Core', 'Class', utgame, 'UTTeamPlayerStart')
    c_node = w.imp('Core', 'Class', engine, 'PathNode')
    c_weapon = w.imp('Core', 'Class', utgame, 'UTWeaponPickupFactory')
    c_spec = w.imp('Core', 'Class', engine, 'UTReachSpec')
    c_rocket = w.imp('Core', 'Class', utgame, 'UTWeap_RocketLauncher')
    w.exp(w.imp('Core', 'Class', core, 'Package'), 0, 'TheWorld', b'')
    level = w.exp(c_level, 1, 'PersistentLevel', struct.pack('<i', 0) + w.end())
    vec = lambda *v: struct.pack('<3f', *v)
    net = struct.pack('<i', 0)
    state = struct.pack('<ii', 0, 0) + b'\0' * 16  # Node 0, StateNode, ProbeMask, LatentAction, StateStack
    w.exp(c_start, level, 'UTTeamPlayerStart_0',
          state + net + w.prop('Location', 'StructProperty', vec(100, -200, 50), 'Vector') +
          w.prop('Rotation', 'StructProperty', struct.pack('<3i', 0, 16384, 0), 'Rotator') +
          w.prop('TeamNumber', 'ByteProperty', b'\x01') + w.bool_prop('bEnabled', True) + w.end(),
          flags_hi=ue3pkg.RF_HAS_STACK_HI)
    w.exp(c_weapon, level, 'UTWeaponPickupFactory_3',
          net + w.prop('Location', 'StructProperty', vec(0, 0, 0), 'Vector') +
          w.prop('WeaponPickupClass', 'ClassProperty', struct.pack('<i', c_rocket)) + w.end())
    a = w.exp(c_node, level, 'PathNode_0', net + w.prop('Location', 'StructProperty', vec(10, 20, 30), 'Vector') + w.end())
    b = w.exp(c_node, level, 'PathNode_1', net + w.prop('Location', 'StructProperty', vec(510, 20, 30), 'Vector') + w.end())
    end_ref = w.prop('Nav', 'ObjectProperty', struct.pack('<i', b)) + \
        w.prop('Guid', 'StructProperty', b'\0' * 16, 'Guid') + w.end()
    w.exp(c_spec, a, 'UTReachSpec_0',
          net + w.prop('Distance', 'IntProperty', struct.pack('<i', 500)) +
          w.prop('reachFlags', 'IntProperty', struct.pack('<i', 1)) +
          w.prop('Start', 'ObjectProperty', struct.pack('<i', a)) +
          w.prop('End', 'StructProperty', end_ref, 'NavReference') + w.end())
    w.exp(c_level, 0, 'Default__PlayerStart', net + w.end())  # class default: never a placed actor
    return w


class PackageTest(unittest.TestCase):
    def check(self, raw, compression):
        pkg = ue3pkg.Package(raw, 'DM-Test.ut3')
        self.assertEqual((pkg.version, pkg.compression), (512, compression))
        self.assertEqual(len(pkg.chunks), 1 if compression else 0)
        placed = {e.name: e for e in pkg.level_actors()}
        self.assertEqual(set(placed), {'UTTeamPlayerStart_0', 'UTWeaponPickupFactory_3', 'PathNode_0', 'PathNode_1'})
        ps = pkg.properties(placed['UTTeamPlayerStart_0'])
        self.assertEqual(ps['Location'].value, (100.0, -200.0, 50.0))
        self.assertEqual(ps['Rotation'].value, (0, 16384, 0))
        self.assertEqual(ps['TeamNumber'].value, 1)
        self.assertIs(ps['bEnabled'].value, True)
        wp = pkg.properties(placed['UTWeaponPickupFactory_3'])
        self.assertEqual(pkg.obj_path(wp['WeaponPickupClass'].value), 'UTGame.UTWeap_RocketLauncher')
        spec = next(e for e in pkg.exports if e.class_name == 'UTReachSpec')
        sp = pkg.properties(spec)
        self.assertEqual(sp['Distance'].value, 500)
        self.assertEqual(pkg.obj_name(sp['Start'].value), 'PathNode_0')
        self.assertEqual(pkg.obj_name(ue3pkg.actor_ref(pkg, sp['End'])), 'PathNode_1')
        self.assertEqual(pkg.obj_path(spec.index), 'TheWorld.PersistentLevel.PathNode_0.UTReachSpec_0')
        return pkg

    def test_plain(self):
        self.check(sample_map(PkgWriter()).build(0), 0)

    def test_lzo(self):
        self.check(sample_map(PkgWriter()).build(ue3pkg.COMPRESS_LZO, block=128), ue3pkg.COMPRESS_LZO)

    def test_zlib(self):
        self.check(sample_map(PkgWriter()).build(ue3pkg.COMPRESS_ZLIB, block=100), ue3pkg.COMPRESS_ZLIB)

    def test_dump_collect(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools', 'atlas'))
        import ue3dump
        pkg = ue3pkg.Package(sample_map(PkgWriter()).build(ue3pkg.COMPRESS_LZO), 'DM-Test.ut3')
        things, paths, errors = ue3dump.collect(pkg)
        self.assertFalse(errors)
        kinds = sorted(t['kind'] for t in things)
        self.assertEqual(kinds, ['nav', 'nav', 'spawn', 'weapon'])
        spawn = next(t for t in things if t['kind'] == 'spawn')
        self.assertEqual(spawn['yaw'], 90.0)
        self.assertEqual(paths, [{'class': 'UTReachSpec', 'start': 'PathNode_0', 'end': 'PathNode_1',
                                  'distance': 500, 'flags': 1}])

    def test_rejects(self):
        with self.assertRaises(ue3pkg.UE3Error):
            ue3pkg.Package(b'\0' * 100)
        raw = bytearray(sample_map(PkgWriter()).build(0))
        raw[4:8] = struct.pack('<I', 128)  # a UT2004 version number
        with self.assertRaises(ue3pkg.UE3Error):
            ue3pkg.Package(bytes(raw))


if __name__ == '__main__':
    unittest.main()
