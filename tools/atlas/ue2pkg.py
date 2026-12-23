# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
"""Read Unreal Engine 2 packages (UT2004 / UT2003: .ut2 maps, .usx static meshes, .utx textures, .u code).

Only reading. Gives the name, import and export tables, full object paths, and the tagged property list of an
export. The header, name, import and export tables have the same layout as UT99 (version 120/121 for UT2003, 127/128
for UT2004); what differs between the engines is the native data that follows the properties of geometry objects
(Model, StaticMesh, Texture), which the readers in this folder handle.
"""
import os
import struct

PKG_TAG = 0x9E2A83C1
RF_HAS_STACK = 0x02000000


class Reader:
    def __init__(self, data, pos=0):
        self.d = data
        self.p = pos

    def u8(self):
        v = self.d[self.p]
        self.p += 1
        return v

    def u16(self):
        v = struct.unpack_from('<H', self.d, self.p)[0]
        self.p += 2
        return v

    def i32(self):
        v = struct.unpack_from('<i', self.d, self.p)[0]
        self.p += 4
        return v

    def u32(self):
        v = struct.unpack_from('<I', self.d, self.p)[0]
        self.p += 4
        return v

    def f32(self):
        v = struct.unpack_from('<f', self.d, self.p)[0]
        self.p += 4
        return v

    def vec(self):
        v = struct.unpack_from('<3f', self.d, self.p)
        self.p += 12
        return v

    def raw(self, n):
        v = self.d[self.p:self.p + n]
        self.p += n
        return v

    def idx(self):
        """Unreal compact index."""
        b0 = self.u8()
        neg = b0 & 0x80
        v = b0 & 0x3F
        if b0 & 0x40:
            shift = 6
            while True:
                b = self.u8()
                v |= (b & 0x7F) << shift
                shift += 7
                if not (b & 0x80) or shift > 27:
                    break
        return -v if neg else v

    def fstring(self):
        n = self.idx()
        if n >= 0:
            return self.raw(n).rstrip(b'\0').decode('latin-1')
        return self.raw(-n * 2).decode('utf-16-le').rstrip('\0')


class Pkg:
    def __init__(self, path):
        self.path = path
        self.name = os.path.splitext(os.path.basename(path))[0]
        with open(path, 'rb') as f:
            self.data = f.read()
        r = Reader(self.data)
        if r.u32() != PKG_TAG:
            raise ValueError(f'{path}: not an Unreal package')
        self.ver = r.u16()
        self.lic = r.u16()
        self.flags = r.u32()
        name_count, name_off = r.u32(), r.u32()
        exp_count, exp_off = r.u32(), r.u32()
        imp_count, imp_off = r.u32(), r.u32()
        r.p = name_off
        self.names = []
        for _ in range(name_count):
            if self.ver >= 64:
                s = r.raw(r.idx())
            else:
                end = self.data.index(b'\0', r.p)
                s = self.data[r.p:end + 1]
                r.p = end + 1
            self.names.append(s.rstrip(b'\0').decode('latin-1'))
            r.u32()
        r.p = imp_off
        self.imports = []  # (class package, class name, outer, object name)
        for _ in range(imp_count):
            cpkg, cname, outer, oname = r.idx(), r.idx(), r.i32(), r.idx()
            self.imports.append((self.names[cpkg], self.names[cname], outer, self.names[oname]))
        r.p = exp_off
        self.exports = []
        for i in range(exp_count):
            cls, sup, outer, oname = r.idx(), r.idx(), r.i32(), r.idx()
            flags = r.u32()
            size = r.idx()
            off = r.idx() if size > 0 else 0
            self.exports.append(dict(i=i + 1, cls=cls, name=self.names[oname], flags=flags, size=size, off=off,
                                     outer=outer))

    # --- names -----------------------------------------------------------------------------------------------------
    def obj_name(self, ref):
        if ref < 0:
            return self.imports[-ref - 1][3]
        if ref > 0:
            return self.exports[ref - 1]['name']
        return None

    def class_name(self, exp):
        c = exp['cls']
        if c < 0:
            return self.imports[-c - 1][3]
        if c > 0:
            return self.exports[c - 1]['name']
        return 'Class'

    def path_of(self, ref):
        """Full path of an object reference: 'Package.Group.Name' (imports) or 'MyLevel.Name' style (exports)."""
        chain = []
        if ref < 0:
            i = -ref - 1
            while True:
                chain.append(self.imports[i][3])
                outer = self.imports[i][2]
                if outer == 0:
                    break
                if outer > 0:  # outer is an export of this package
                    e = self.exports[outer - 1]
                    chain.append(e['name'])
                    break
                i = -outer - 1
        elif ref > 0:
            e = self.exports[ref - 1]
            chain.append(e['name'])
            while e['outer'] > 0:
                e = self.exports[e['outer'] - 1]
                chain.append(e['name'])
            chain.append(self.name)
        return '.'.join(chain[::-1])

    def exports_of(self, *classes):
        want = {c.lower() for c in classes}
        return [e for e in self.exports if self.class_name(e).lower() in want]

    def find(self, name, cls=None):
        for e in self.exports:
            if e['name'].lower() == name.lower() and (cls is None or self.class_name(e).lower() == cls.lower()):
                return e
        raise KeyError(name)

    def find_path(self, path):
        """Export whose path inside this package ('Group.Name' or 'Name') matches, case-insensitive."""
        want = path.lower()
        for e in self.exports:
            chain, cur = [e['name']], e
            while cur['outer'] > 0:
                cur = self.exports[cur['outer'] - 1]
                chain.append(cur['name'])
            p = '.'.join(chain[::-1]).lower()
            if p == want or (('.' not in want) and e['name'].lower() == want):
                return e
        raise KeyError(path)

    # --- object data -----------------------------------------------------------------------------------------------
    def reader(self, exp):
        """Reader at the start of an export's tagged properties (state frame skipped)."""
        r = Reader(self.data, exp['off'])
        if exp['flags'] & RF_HAS_STACK:
            skip_state_frame(r, self.ver)
        return r

    def props(self, exp):
        """(props dict, Reader positioned right after the property list)."""
        r = self.reader(exp)
        return read_props(self, r), r


def skip_state_frame(r, ver):
    """UE2 state frame: Node, StateNode (compact), ProbeMask (qword), LatentAction (int), then the code Offset
    (compact) when Node != 0. In saved maps Node is the actor's class, so the Offset (usually -1) is always there."""
    node = r.idx()
    r.idx()  # StateNode
    r.raw(8)  # ProbeMask
    r.i32()  # LatentAction
    if node != 0:
        r.idx()  # Offset


def read_props(pkg, r):
    """Tagged property list -> dict. Object references stay as signed refs ('ref' + resolved name in '@Name').
    Arrays of simple types and unknown structs are skipped; struct Vector/Rotator/Color/Scale are decoded."""
    props = {}
    while True:
        name = pkg.names[r.idx()]
        if name == 'None':
            return props
        info = r.u8()
        ptype = info & 0x0F
        size_code = (info >> 4) & 0x07
        is_array = info & 0x80
        struct_name = pkg.names[r.idx()] if ptype == 10 else None
        size = {0: 1, 1: 2, 2: 4, 3: 12, 4: 16}.get(size_code)
        if size is None:
            size = {5: r.u8, 6: r.u16, 7: r.i32}[size_code]()
        index = 0
        if is_array and ptype != 3:
            b = r.u8()
            if b & 0x80:
                b2 = r.u8()
                if b & 0x40:
                    index = ((b & 0x3F) << 24) | (b2 << 16) | r.u16()
                else:
                    index = ((b & 0x7F) << 8) | b2
            else:
                index = b
        key = name if index == 0 else f'{name}[{index}]'
        if ptype == 3:
            props[key] = bool(is_array)
            continue
        start = r.p
        val = None
        if ptype == 1:
            val = r.d[r.p]
        elif ptype == 2:
            val = struct.unpack_from('<i', r.d, r.p)[0]
        elif ptype == 4:
            val = struct.unpack_from('<f', r.d, r.p)[0]
        elif ptype in (5, 8):
            val = Reader(r.d, r.p).idx()
            props['@' + key] = pkg.obj_name(val)
        elif ptype == 6:
            val = pkg.names[Reader(r.d, r.p).idx()]
        elif ptype == 13:
            val = Reader(r.d, r.p).fstring()
        elif ptype == 10:
            if struct_name in ('Vector', 'Rotator') and size == 12:
                val = list(struct.unpack_from('<3f' if struct_name == 'Vector' else '<3i', r.d, r.p))
            elif struct_name == 'Color' and size == 4:
                b, g, red, alpha = r.d[r.p:r.p + 4]          # UE2 stores colours as B, G, R, A
                val = [red, g, b, alpha]
            elif struct_name == 'Scale' and size == 17:
                val = list(struct.unpack_from('<3f', r.d, r.p))
            else:
                val = ('struct', struct_name, r.p, size)
        elif ptype == 9:
            if name in STRUCT_ARRAYS:
                # array of structs, each a tagged property list. The outer size field is not reliable here
                # (ONS LinkSetups: 4 bytes short of the data), so parse element by element and continue after them.
                # Another class may use the same property name for a plain array: then fall back to the raw range.
                try:
                    n = r.idx()
                    props[key] = [read_props(pkg, r) for _ in range(n)]
                    continue
                except (IndexError, KeyError, struct.error):
                    r.p = start
            val = ('array', r.p, size)
        if val is not None:
            props[key] = val
        r.p = start + size


# Array properties whose elements are structs serialized as tagged property lists (see read_props).
STRUCT_ARRAYS = {'LinkSetups', 'Weapons'}


def name_array(pkg, val):
    """Decode an ('array', pos, size) property of names or object references into a list of names."""
    if not (isinstance(val, tuple) and val[0] == 'array'):
        return []
    r = Reader(pkg.data, val[1])
    return [pkg.names[r.idx()] for _ in range(r.idx())]


class Install:
    """Every package of one UT2003 or UT2004 install by lower-case name (System, Maps, StaticMeshes, Textures, Sounds, ...)."""
    DIRS = ('Maps', 'StaticMeshes', 'Textures', 'System', 'Sounds', 'Animations', 'Music')
    EXTS = ('.ut2', '.usx', '.utx', '.u', '.uax', '.ukx', '.ogg')

    def __init__(self, root):
        self.root = root
        self.files = {}
        for sub in self.DIRS:
            d = os.path.join(root, sub)
            if not os.path.isdir(d):
                continue
            for fn in sorted(os.listdir(d)):
                base, ext = os.path.splitext(fn)
                if ext.lower() in self.EXTS:
                    self.files.setdefault(base.lower(), []).append(os.path.join(d, fn))
        self._open = {}

    def package(self, name):
        key = name.lower()
        if key not in self._open:
            paths = [p for p in self.files.get(key, []) if not p.lower().endswith('.ogg')]
            self._open[key] = Pkg(paths[0]) if paths else None
        return self._open[key]

    def find_map(self, name):
        if os.path.isfile(name):
            return name
        base = name[:-4] if name.lower().endswith('.ut2') else name
        for p in self.files.get(base.lower(), []):
            if p.lower().endswith('.ut2'):
                return p
        raise FileNotFoundError(f'map {name} not found in {self.root}\\Maps')

    def maps(self, prefix=''):
        out = []
        d = os.path.join(self.root, 'Maps')
        for fn in sorted(os.listdir(d)):
            if fn.lower().endswith('.ut2') and fn.lower().startswith(prefix.lower()):
                out.append(os.path.join(d, fn))
        return out
