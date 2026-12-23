"""Give a finished UT3 map what a text level cannot carry: its tone curve, and its moving parts (lifts, doors and looping
movers) as real Kismet with Matinee.

    python tools/portmap/kismet.py <map.ut3> <finish.json>

The UT3 editor cannot import Kismet from a text level, so this adds it to the saved map: it reads the package, appends the
sequence objects and writes the package again. The result opens in the editor like Kismet made by hand.

finish.json: {"tone": exponent of the tone curve (Scene_MidTones), "movers": [...]}, each mover {"actor": name of the InterpActor, "how": "stand" | "touch" | "while" | "loop", "keys": [[x, y, z,
roll, pitch, yaw], ...] in world units and degrees, "time": seconds, "stay": seconds, "triggers": [names of Trigger actors]}
"""
import json
import os
import struct
import sys

import numpy as np

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
                os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'atlas')]
from ue3pkg import RF_HAS_STACK_HI, Package, Reader, is_component_class, object_body, read_props                # noqa: E402
from upk import Bool, Byte, Float, Int, Name, Obj, Str, Struct, Upk               # noqa: E402


class MapFile(Upk):
    """An existing package with room for more objects. New exports are added as in Upk."""

    def __init__(self, path):
        self.p = p = Package.open(path)
        if p.version != 512:
            raise SystemExit(f'{path}: package version {p.version}, UT3 maps are 512')
        super().__init__(p.name)
        self.names, self._ni = list(p.names), {}
        for i, n in enumerate(self.names):
            self._ni.setdefault(n.lower(), i)
        d = p.data
        r = Reader(d, p, 8)
        self.old_first = r.i32()
        r.fstring()
        r.u32()
        self.at_counts = r.p
        nn, no, ne, eo, ni, io, do = struct.unpack_from('<7i', d, r.p)
        r.p = no
        for _ in range(nn):
            r.fstring()
            r.skip(8)
        self.raw_names, self.first_name = d[no:r.p], no
        self.raw_imports, self.raw_exports, self.raw_depends = d[io:io + 28 * ni], d[eo:do], d[do:self.old_first]
        self.old = (nn, ne, ni)
        self.imports = [None] * ni
        for i in range(1, ni + 1):
            self._ii[(str(p.imports[i - 1].class_name).lower(), p.obj_path(-i).lower())] = -i
        self.exports = [None] * ne
        self.changed = {}                          # export number -> new body
        assert (no < io < eo < do <= self.old_first) and min(e.offset for e in p.exports if e.size) >= self.old_first

    def find(self, name, cls=None):
        for e in self.p.exports:
            if e.name.lower() == name.lower() and (not cls or str(e.class_name) == cls):
                return e.index
        raise SystemExit(f'{self.p.name}: no {cls or "object"} {name}')

    def body(self, i):
        e = self.p.exports[i - 1]
        return self.p.data[e.offset:e.offset + e.size]

    def save(self, path):
        d, (nn, ne, ni) = self.p.data, self.old
        new = [struct.pack('<i', -1) + self.props(e['props']) + e['native'] for e in self.exports[ne:]]
        heads = [(e['cls'], e['outer'], self.fname(e['name'])) for e in self.exports[ne:]]
        imps = self.raw_imports + b''.join(self.fname(a) + self.fname(c) + struct.pack('<i', o) + self.fname(m)
                                           for a, c, o, m in self.imports[ni:])
        names = self.raw_names + b''.join(struct.pack('<i', len(s) + 1) + s.encode('latin-1') + b'\0' + struct.pack('<II', 0, 0x70010)
                                          for s in self.names[nn:])
        entry = 4 * 3 + 8 + 4 + 8 + 8 + 4 + 4 + 4 + 16 + 4
        io = self.first_name + len(names)
        eo = io + len(imps)
        do = eo + len(self.raw_exports) + entry * len(new)
        first = do + len(self.raw_depends) + 4 * len(new)
        shift = first - self.old_first
        data = bytearray(d[self.old_first:])
        # Light maps, textures and the like store the position of their own data in the file: "the bytes right behind me".
        a = np.frombuffer(d, np.uint8, offset=self.old_first).astype(np.int64)
        v = a[:-3] | a[1:-2] << 8 | a[2:-1] << 16 | a[3:] << 24
        for at in np.nonzero(v == self.old_first + np.arange(len(v)) + 4)[0]:
            struct.pack_into('<i', data, int(at), self.old_first + int(at) + 4 + shift)
        table = bytearray(self.raw_exports)
        at = 0
        pos = first + len(data)
        blobs = []
        for e in self.p.exports:                    # class, super, outer, name, archetype, flags, size, offset, ...
            size, off = struct.unpack_from('<ii', table, at + 32)
            if e.index in self.changed:
                blob = self.changed[e.index]
                struct.pack_into('<ii', table, at + 32, len(blob), pos)
                blobs.append(blob)
                pos += len(blob)
            elif size:
                struct.pack_into('<i', table, at + 36, off + shift)
            n = struct.unpack_from('<i', table, at + 40)[0]
            at += 44 + 12 * n + 4
            n = struct.unpack_from('<i', table, at)[0]
            at += 4 + 4 * n + 16 + 4
        assert at == len(table)
        for blob, (c, o, nm) in zip(new, heads):
            table += (struct.pack('<iii', c, 0, o) + nm + struct.pack('<iIIiiiii', 0, 0, 0x70001, len(blob), pos, 0, 0, 0) + bytes(16)
                      + struct.pack('<i', 0))
            blobs.append(blob)
            pos += len(blob)
        head = bytearray(d[:self.first_name])
        struct.pack_into('<i', head, 8, first)
        struct.pack_into('<7i', head, self.at_counts, len(self.names), self.first_name, len(self.exports), eo, len(self.imports), io, do)
        g = self.at_counts + 28 + 16                # generations: the last one counts what is in the file now
        n = struct.unpack_from('<i', head, g)[0]
        struct.pack_into('<iii', head, g + 4 + 12 * (n - 1), len(self.exports), len(self.names), len(self.exports))
        with open(path, 'wb') as f:
            f.write(head + names + imps + table + self.raw_depends + bytes(4 * len(new)) + data + b''.join(blobs))

    # ---- the level
    def put(self, e, props):
        """New properties of an actor or component, behind its old ones: the last one counts."""
        b = self.changed.get(e.index) or self.body(e.index)
        r = Reader(b, self.p)
        if e.flags_hi & RF_HAS_STACK_HI:
            r.skip(28 if r.i32() else 24)           # state frame, as in ue3pkg.object_body
        else:
            r.skip(8 if is_component_class(str(e.class_name)) else 4)
        read_props(r)
        self.changed[e.index] = b[:r.p - 8] + self.props(props)[:-8] + b[r.p - 8:]

    def tone(self, value):
        """Set the map's tone curve in its WorldInfo, where the editor shows it under Default Post Process Settings."""
        e = next(e for e in self.p.exports if str(e.class_name) == 'WorldInfo')
        b = self.changed.get(e.index) or self.body(e.index)
        if 'DefaultPostProcessSettings' in object_body(Reader(b, self.p), e):
            raise SystemExit('the map has post process settings of its own')
        v = struct.pack('<3f', *[value] * 3)
        self.put(e, [('DefaultPostProcessSettings', Struct([('Scene_MidTones', Struct(v, 'Vector'))], 'PostProcessSettings'))])

    def solid(self, actor):
        """Doors are left open for everybody while the editor builds the bots' paths. Here they become solid."""
        e = self.p.exports[actor - 1]
        self.put(e, [('bCollideActors', Bool(True)), ('bBlockActors', Bool(True))])
        mesh = object_body(Reader(self.body(e.index), self.p), e).get('StaticMeshComponent')
        if mesh:
            self.put(self.p.exports[mesh.value - 1], [('CollideActors', Bool(True))])

    def add_sequence(self, ref):
        """Hang a Kismet sequence into the level."""
        lev = next(e for e in self.p.exports if str(e.class_name) == 'Level')
        b = self.body(lev.index)
        r = Reader(b, self.p, 4)
        read_props(r)
        r.i32()
        r.skip(4 * r.i32())                         # actors
        for _ in range(3):                          # address of the level: protocol, host, map, options, portal, port, valid
            r.fstring()
        r.array(lambda x: x.fstring())
        r.fstring()
        r.i32(), r.i32(), r.i32()                   # port, valid, model
        r.skip(4 * r.i32())                         # surfaces
        n = struct.unpack_from('<i', b, r.p)[0]
        if n:
            raise SystemExit('the level already has a Kismet sequence')
        self.changed[lev.index] = b[:r.p] + struct.pack('<ii', 1, ref) + b[r.p + 4:]
        return lev.index


def curve(times, values):
    return [('Points', ('StructArray', [[('InVal', Float(t)), ('OutVal', Struct(struct.pack('<3f', *v), 'Vector')),
                                         ('ArriveTangent', Struct(bytes(12), 'Vector')), ('LeaveTangent', Struct(bytes(12), 'Vector')),
                                         ('InterpMode', Byte('CIM_CurveAuto'))] for t, v in zip(times, values)]))]


def wire(m, movers):
    """Kismet for all movers in one sequence. Returns how many."""
    lev = next(e for e in m.p.exports if str(e.class_name) == 'Level').index
    seq = m.add('Sequence', 'Main_Sequence', outer=lev)
    objs = []
    data_cls, var_cls = m.cls('InterpData'), m.cls('SeqVar_Object')

    def add(cls, name, props, x, y, native=b'', outer=seq):
        more = [('ObjInstanceVersion', Int(1)), ('ParentSequence', Obj(seq)), ('ObjPosX', Int(x)), ('ObjPosY', Int(y)),
                ('DrawWidth', Int(120)), ('DrawHeight', Int(120))] if outer == seq else []
        ref = m.add(cls, name, list(props) + more, native, outer)
        if outer == seq:
            objs.append(ref)
        return ref

    def out(desc, links, delay=0.0):
        return [('Links', ('StructArray', [[('LinkedOp', Obj(a)), ('InputLinkIdx', Int(i))] for a, i in links])), ('LinkDesc', Str(desc)),
                ('ActivateDelay', Float(delay))]

    def var(cls, desc, refs, lo=1, hi=255):
        return [('ExpectedType', Obj(cls)), ('LinkedVariables', ('Array', refs)), ('LinkDesc', Str(desc)), ('MinVars', Int(lo)), ('MaxVars', Int(hi))]

    for i, mv in enumerate(movers):
        actor, y = m.find(mv['actor'], 'InterpActor'), 400 * i
        if mv.get('solid'):
            m.solid(actor)
        keys = mv['keys'] + [mv['keys'][0]] * (mv['how'] == 'loop')
        t = [k * mv['time'] for k in range(len(keys))]
        data = m.add('InterpData', f'InterpData_{i}', (), b'', seq)
        objs.append(data)
        group = m.add('InterpGroup', 'InterpGroup_0', (), b'', data)
        track = m.add('InterpTrackMove', 'InterpTrackMove_0', [
            ('PosTrack', Struct(curve(t, [k[:3] for k in keys]), 'InterpCurveVector')),
            ('EulerTrack', Struct(curve(t, [k[3:] for k in keys]), 'InterpCurveVector')),
            ('LookupTrack', Struct([('Points', ('StructArray', [[('GroupName', Name('None')), ('Time', Float(x))] for x in t]))], 'InterpLookupTrack')),
            ('MoveFrame', Byte('IMF_World'))], b'', group)
        m.set(group, ('InterpTracks', ('Array', [track])), ('GroupName', Name('Mover')))
        m.set(data, ('InterpLength', Float(t[-1])), ('InterpGroups', ('Array', [group])), ('EdSectionEnd', Float(t[-1])),
              ('ObjInstanceVersion', Int(1)), ('ParentSequence', Obj(seq)), ('ObjPosX', Int(560)), ('ObjPosY', Int(y + 230)))
        who = add('SeqVar_Object', f'SeqVar_Object_{i}', [('ObjValue', Obj(actor))], 660, y + 230)
        stay = mv.get('stay', 0)
        act = add('SeqAct_Interp', f'SeqAct_Interp_{i}', [('bLooping', Bool(mv['how'] == 'loop')), ('VariableLinks', ('StructArray', [
            var(data_cls, 'Data', [data], 1, 1), var(var_cls, 'Mover', [who], 0)]))], 560, y, struct.pack('<i', 0))
        # with a door that waits for its trigger, the end of the way up starts the way back after a while
        m.set(act, ('OutputLinks', ('StructArray', [out('Completed', [(act, 1)] if mv['how'] == 'touch' else [], stay), out('Aborted', [])])))
        if mv['how'] == 'stand':
            add('SeqEvent_Mover', f'SeqEvent_Mover_{i}', [('Originator', Obj(actor)), ('OutputLinks', ('StructArray', [
                out('Pawn Attached', [(act, 0)]), out('Pawn Detached', []), out('Open Finished', [(act, 1)]), out('Hit Actor', [(act, 4)])])),
                ('ObjName', Str(mv['actor'] + ' Mover'))], 176, y)
        elif mv['how'] == 'loop':
            add('SeqEvent_LevelStartup', f'SeqEvent_LevelStartup_{i}', [('OutputLinks', ('StructArray', [out('Out', [(act, 0)])]))], 176, y)
        for j, tr in enumerate(mv.get('triggers', ())):
            add('SeqEvent_Touch', f'SeqEvent_Touch_{100 * i + j}', [('Originator', Obj(m.find(tr, 'Trigger'))), ('MaxTriggerCount', Int(0)),
                ('ObjName', Str(tr + ' Touch')), ('OutputLinks', ('StructArray', [
                    out('Touched', [(act, 0)]), out('UnTouched', []), out('Empty', [(act, 1)] if mv['how'] == 'while' else [])]))], 176, y + 130 * j)
    m.set(seq, ('SequenceObjects', ('Array', objs)), ('ObjName', Str('Main_Sequence')), ('DefaultViewZoom', Float(1.0)))
    m.add_sequence(seq)
    return len(movers)


if __name__ == '__main__':
    path, plan = sys.argv[1:3]
    with open(plan, encoding='utf-8') as f:
        plan = json.load(f)
    tone, movers = plan.get('tone', 1.0), plan['movers']
    if movers or tone != 1.0:
        mp = MapFile(path)
        n = wire(mp, movers) if movers else 0
        if tone != 1.0:
            mp.tone(tone)
        mp.save(path + '.new')
        q = Package.open(path + '.new')            # reads back what it wrote before the old file goes
        assert len(q.exports) == len(mp.exports)
        os.replace(path + '.new', path)
        print(f'  {n} moving parts wired up in Kismet')
