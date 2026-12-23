"""Write Unreal Engine 3 packages (.upk, version 512 = UT3) without the editor: textures, materials, static meshes.

    up = Upk('PortTex')
    tex = up.texture('T_wall', 'PF_DXT1', [(512, 512, bytes), (256, 256, bytes), ...])
    up.save(r'...\\PortTex.upk')

Package is the class for one file. References between objects are plain numbers, as in the file itself: an export
(an object in this package) is > 0, an import (an object of another package) is < 0, none is 0.
Property values are written as (type, value) by the small helpers below (Int, Float, Bool, Name, Obj, ...).
"""
import struct
import uuid

MAGIC, VERSION, ENGINE = 0x9E2A83C1, 512, 3809
PUBLIC_STANDALONE, INNER = 0xF0004, 0x70000


class Upk:
    def __init__(self, name):
        self.name = name
        self.names, self._ni = [], {}
        self.imports, self._ii = [], {}
        self.exports = []           # dict(cls, outer, name, props, native, flags)
        self.n('None')

    # ---- names and references
    def n(self, s):
        """Index of a name."""
        i = self._ni.get(s.lower())
        if i is None:
            i = self._ni[s.lower()] = len(self.names)
            self.names.append(s)
        return i

    def fname(self, s):
        """Name as the engine stores it: 'Wall_7' is the text 'Wall' with the number 7 (kept as 8), 'Wall_07' is plain text."""
        a, _, b = s.rpartition('_')
        if a and b.isdigit() and (b == '0' or b[0] != '0') and len(b) < 10:
            return struct.pack('<ii', self.n(a), int(b) + 1)
        return struct.pack('<ii', self.n(s), 0)

    def imp(self, cls, path, cls_pkg='Engine'):
        """Reference to an object of another package: imp('Texture2D', 'PortTex.T_wall')."""
        key = (cls.lower(), path.lower())
        if key not in self._ii:
            outer = 0
            if '.' in path:
                up = path.rsplit('.', 1)[0]
                outer = self.imp('Package', up, 'Core') if '.' not in up else self._imp_group(up)
            self.imports.append((cls_pkg, cls, outer, path.rsplit('.', 1)[-1]))
            self._ii[key] = -len(self.imports)
        return self._ii[key]

    def _imp_group(self, path):
        for (c, p), i in self._ii.items():
            if p == path.lower():
                return i
        return self.imp('Package', path, 'Core')

    def cls(self, name, pkg='Engine'):
        return self.imp('Class', f'{pkg}.{name}', 'Core')

    # ---- objects
    def add(self, cls, name, props=(), native=b'', outer=0, cls_pkg='Engine'):
        """native = bytes, or a function(offset in the file) -> bytes for data that stores its own position."""
        self.exports.append(dict(cls=self.cls(cls, cls_pkg), outer=outer, name=name, props=list(props), native=native,
                                 flags=INNER if outer else PUBLIC_STANDALONE))
        return len(self.exports)

    def set(self, ref, *props):
        self.exports[ref - 1]['props'] += props

    def prop(self, name, typed, index=0):
        kind, v = typed[0], typed[1]
        st = b''
        if kind == 'Bool':
            return self.fname(name) + self.fname('BoolProperty') + struct.pack('<iii', 0, index, 1 if v else 0)
        if kind == 'Int':
            raw = struct.pack('<i', v)
        elif kind == 'Float':
            raw = struct.pack('<f', v)
        elif kind in ('Object', 'Component', 'Class'):
            raw = struct.pack('<i', v)
        elif kind == 'Name':
            raw = self.fname(v)
        elif kind == 'Byte':                       # an enum value is stored by name, a plain byte as a number
            raw = self.fname(v) if isinstance(v, str) else bytes([v])
        elif kind == 'Str':
            raw = struct.pack('<i', len(v) + 1) + v.encode('latin-1') + b'\0' if v else struct.pack('<i', 0)
        elif kind == 'Array':
            raw = struct.pack('<i', len(v)) + b''.join(struct.pack('<i', x) for x in v)
        elif kind == 'StructArray':
            raw = struct.pack('<i', len(v)) + b''.join(self.props(x) for x in v)
        elif kind == 'Struct':
            st, raw = self.fname(typed[2]), v if isinstance(v, (bytes, bytearray)) else self.props(v)
        else:
            raise ValueError(kind)
        t = 'ArrayProperty' if kind == 'StructArray' else kind + 'Property'
        return self.fname(name) + self.fname(t) + struct.pack('<ii', len(raw), index) + st + raw

    def props(self, items):
        return b''.join(self.prop(*x) for x in items) + self.fname('None')

    # ---- file
    def save(self, path):
        bodies = [struct.pack('<i', -1) + self.props(e['props']) for e in self.exports]
        heads = [(e['cls'], e['outer'], self.fname(e['name'])) for e in self.exports]
        imps = b''.join(self.fname(a) + self.fname(c) + struct.pack('<i', o) + self.fname(m) for a, c, o, m in self.imports)
        folder = b'\x05\0\0\0None\0'
        names = b''.join(struct.pack('<i', len(s) + 1) + s.encode('latin-1') + b'\0' + struct.pack('<II', 0, 0x70010)
                         for s in self.names)
        head = 4 + 4 + 4 + len(folder) + 4 + 24 + 4 + 16 + 4 + 12 + 8 + 4 + 4 + 4
        no = head
        io = no + len(names)
        eo = io + len(imps)
        entry = 4 * 3 + 8 + 4 + 8 + 8 + 4 + 4 + 4 + 16 + 4
        do = eo + entry * len(self.exports)
        pos = first = do + 4 * len(self.exports)
        table, blobs = b'', []
        for e, body, (c, o, nm) in zip(self.exports, bodies, heads):
            nat = e['native']
            blob = body + (nat(pos + len(body)) if callable(nat) else nat)
            table += (struct.pack('<iii', c, 0, o) + nm + struct.pack('<iIIiiiii', 0, 0, e['flags'], len(blob), pos, 0, 0, 0)
                      + bytes(16) + struct.pack('<i', 0))
            blobs.append(blob)
            pos += len(blob)
        assert len(table) == entry * len(self.exports)
        guid = uuid.uuid4().bytes
        nn, ne, ni = len(self.names), len(self.exports), len(self.imports)
        summary = (struct.pack('<III', MAGIC, VERSION, first) + folder + struct.pack('<I', 1)
                   + struct.pack('<7i', nn, no, ne, eo, ni, io, do) + guid + struct.pack('<i', 1)
                   + struct.pack('<iii', ne, nn, ne) + struct.pack('<iiII', ENGINE, 0, 0, 0) + struct.pack('<I', 0))
        assert len(summary) == head, (len(summary), head)
        with open(path, 'wb') as f:
            f.write(summary + names + imps + table + bytes(4 * ne))
            for b in blobs:
                f.write(b)
        return pos

    # ---- textures
    def texture(self, name, fmt, mips, srgb=True, clamp=(False, False), extra=()):
        """mips = [(width, height, data)] from the biggest down, already in the format `fmt` (PF_DXT1, PF_A8R8G8B8...)."""
        w, h = mips[0][:2]
        p = [('SizeX', Int(w)), ('SizeY', Int(h)), ('Format', Byte(fmt)), ('NeverStream', Bool(True))]      # sharp from the first frame
        if not srgb:
            p.append(('SRGB', Bool(False)))
        p += [(k, Byte('TA_Clamp')) for k, c in zip(('AddressX', 'AddressY'), clamp) if c]
        return self.add('Texture2D', name, p + list(extra), lambda off: texture_native(mips, off))


def bulk(data, off, element=1):
    """Bulk data stored inline: flags, element count, size, absolute file position of the bytes that follow."""
    return struct.pack('<iiii', 0, len(data) // element, len(data), off + 16) + data


def texture_native(mips, off):
    out = bytearray(bulk(b'', off))                     # source art: none, the mips are final
    out += struct.pack('<i', len(mips))
    for w, h, data in mips:
        out += bulk(data, off + len(out)) + struct.pack('<ii', w, h)
    return bytes(out)


def Int(v): return ('Int', int(v))
def Float(v): return ('Float', float(v))
def Bool(v): return ('Bool', bool(v))
def Byte(v): return ('Byte', v)
def Name(v): return ('Name', v)
def Str(v): return ('Str', v)
def Obj(v): return ('Object', v)
def Arr(v): return ('Array', list(v))
def Struct(v, kind): return ('Struct', v, kind)
def Color(r, g, b, a=255): return ('Struct', bytes([b, g, r, a]), 'Color')
def LinColor(r, g, b, a=1.0): return ('Struct', struct.pack('<4f', r, g, b, a), 'LinearColor')
