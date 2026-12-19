"""Unreal Engine 3 package reader for Unreal Tournament 3 (package version 512, `.upk`, `.u`, `.ut3`).

Python port of the package part of gmv's unreal3 reader (MIT, Copyright (c) 2026 Alexander Shibisty; see
THIRD-PARTY-LICENSES.md), cut down to what the map atlas needs: tables, compressed chunks, tagged properties.

STATUS: verified on every .ut3 map of a patched UT3 install with the Titan Pack (package version 512, licensee 0).
tests/test_ue3pkg.py checks the same layouts on synthetic packages, without game files.

Summary (all little-endian on PC):
    Tag u32 0x9E2A83C1, Version u16 (512) + Licensee u16, HeadersSize i32, PackageGroup FString, PackageFlags u32,
    NameCount/Offset, ExportCount/Offset, ImportCount/Offset (i32 each), DependsOffset (415+),
    [623+: ImportExportGuidsOffset, ImportGuidsCount, ExportGuidsCount], [584+: ThumbnailTableOffset],
    Guid (16), Generations TArray[{ExportCount, NameCount, NetObjectCount (322+)}], EngineVersion, CookerVersion,
    CompressionFlags u32 (1 zlib, 2 LZO, 4 LZX), CompressedChunks TArray[{UncompOffset, UncompSize, CompOffset, CompSize}].
Compressed packages: the summary is stored plainly; everything after it lives in chunks. A chunk is a header
    (Tag, BlockSize, CompressedSize, UncompressedSize), one (compressed, uncompressed) i32 pair per block, the blocks.
Name: FString + u64 flags.  FName in data: name index i32 + number i32 (Name_N is stored as N + 1).
Import: ClassPackage FName, ClassName FName, Outer i32, ObjectName FName.
Export: Class, Super, Outer (i32), ObjectName FName, Archetype i32, ObjectFlags u64, SerialSize, SerialOffset,
    [< 543: component map], ExportFlags u32, NetObjects TArray[i32] + package Guid (322+), PackageFlags u32 (475+).
Object body: [RF_HasStack (flags hi 0x02000000): Node, StateNode, ProbeMask u64, LatentAction, StateStack count,
    Offset if Node], [components: TemplateOwnerClass i32, + TemplateName FName for templates], NetIndex i32,
    then tagged properties up to "None": Name, Type (FName), Size i32, ArrayIndex i32, StructName for
    StructProperty, BoolProperty value as i32 (before version 673; UT3 is 512).
Object references: > 0 export index + 1, < 0 -(import index + 1), 0 none.
"""
import struct
import zlib

try:
    from . import lzo1x
except ImportError:  # run as a script from tools/atlas
    import lzo1x

MAGIC = 0x9E2A83C1
COMPRESS_ZLIB, COMPRESS_LZO, COMPRESS_LZX = 1, 2, 4
RF_HAS_STACK_HI = 0x02000000      # ObjectFlags high dword
RF_ARCHETYPE_HI = 0x00000004      # template objects (archetypes) carry a TemplateName


class UE3Error(ValueError):
    pass


class Reader:
    __slots__ = ('b', 'p', 'pkg')

    def __init__(self, data, pkg=None, pos=0):
        self.b = data
        self.p = pos
        self.pkg = pkg

    def need(self, n):
        if n < 0 or self.p + n > len(self.b):
            raise UE3Error(f'read past the end ({self.p}+{n} > {len(self.b)})')

    def _u(self, fmt, n):
        self.need(n)
        v = struct.unpack_from(fmt, self.b, self.p)[0]
        self.p += n
        return v

    def u8(self): return self._u('<B', 1)
    def u16(self): return self._u('<H', 2)
    def i32(self): return self._u('<i', 4)
    def u32(self): return self._u('<I', 4)
    def f32(self): return self._u('<f', 4)

    def vec(self):
        self.need(12)
        v = struct.unpack_from('<3f', self.b, self.p)
        self.p += 12
        return v

    def bytes(self, n):
        self.need(n)
        v = bytes(self.b[self.p:self.p + n])
        self.p += n
        return v

    def skip(self, n):
        self.need(n)
        self.p += n

    def fstring(self):
        """i32 length with the terminating zero; negative = UTF-16."""
        n = self.i32()
        if n == 0:
            return ''
        if n > 0:
            return self.bytes(n)[:-1].decode('latin-1')
        return self.bytes(-n * 2)[:-2].decode('utf-16-le', 'replace')

    def fname(self):
        i, n = self.i32(), self.i32()
        names = self.pkg.names if self.pkg else []
        s = names[i] if 0 <= i < len(names) else f'name#{i}'
        return f'{s}_{n - 1}' if n else s

    def array(self, fn, limit=4_000_000):
        n = self.i32()
        if n < 0 or n > limit:
            raise UE3Error(f'bad array length {n} at {self.p - 4}')
        return [fn(self) for _ in range(n)]


class Import:
    __slots__ = ('class_package', 'class_name', 'outer', 'name')

    def __init__(self, class_package, class_name, outer, name):
        self.class_package, self.class_name, self.outer, self.name = class_package, class_name, outer, name


class Export:
    __slots__ = ('index', 'class_index', 'super_index', 'outer', 'name', 'archetype', 'flags', 'flags_hi',
                 'size', 'offset', 'class_name')

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)

    def __repr__(self):
        return f'<Export {self.index} {self.class_name} {self.name}>'


def decompress_chunk(src, flags, usize):
    """One compressed chunk: header (tag, block size, compressed size, uncompressed size), block sizes, blocks."""
    tag, block, _csize, total = struct.unpack_from('<IiiI', src, 0)
    if tag != MAGIC:
        raise UE3Error('damaged compressed chunk (no signature)')
    block = block or 0x20000
    nblocks = -(-total // block)
    p = 16 + nblocks * 8
    out = bytearray()
    for b in range(nblocks):
        cs, us = struct.unpack_from('<ii', src, 16 + b * 8)
        part = src[p:p + cs]
        if flags & COMPRESS_LZO:
            out += lzo1x.decompress(part, us)
        elif flags & COMPRESS_ZLIB:
            out += zlib.decompress(part)[:us]
        else:
            raise UE3Error(f'compression {flags} is not supported (LZX is Xbox 360 only)')
        p += cs
    if len(out) < usize:
        raise UE3Error(f'chunk gave {len(out)} bytes, expected {usize}')
    return bytes(out[:max(usize, total)])


class Package:
    """An opened UE3 package. `data` is the whole uncompressed stream (summary + decompressed chunks)."""

    def __init__(self, raw, name=''):
        self.name = name
        if len(raw) < 64:
            raise UE3Error(f'{name}: too small for an Unreal package')
        r = Reader(raw, self)
        if r.u32() != MAGIC:
            raise UE3Error(f'{name}: not an Unreal package (no 0x9E2A83C1 signature)')
        v = r.u32()
        if v == 0x20000:
            raise UE3Error(f'{name}: package compressed as a whole (console format), not supported')
        self.version, self.licensee = v & 0xFFFF, v >> 16
        if not 300 <= self.version <= 900:
            raise UE3Error(f'{name}: package version {self.version}, this reader is for Unreal Engine 3 (512)')
        self.headers_size = r.i32()
        self.group = r.fstring()
        self.package_flags = r.u32()
        nn, no, en, eo, inn, io = (r.i32() for _ in range(6))
        if self.version >= 415:
            r.i32()
        if self.version >= 623:
            r.skip(12)
        if self.version >= 584:
            r.i32()
        self.guid = r.bytes(16)
        r.array(lambda x: (x.i32(), x.i32(), x.i32() if self.version >= 322 else 0), 100000)
        self.engine_version, self.cooker_version = r.i32(), r.i32()
        self.compression = r.u32()
        self.chunks = r.array(lambda x: (x.i32(), x.i32(), x.i32(), x.i32()), 100000)
        self.data = self._stream(raw)
        self._tables(nn, no, en, eo, inn, io)

    @classmethod
    def open(cls, path):
        with open(path, 'rb') as f:
            raw = f.read()
        import os
        return cls(raw, os.path.basename(path))

    def _stream(self, raw):
        if not self.chunks:
            return raw
        end = max(u_off + u_size for u_off, u_size, _, _ in self.chunks)
        out = bytearray(end)
        first = self.chunks[0][0]
        out[:first] = raw[:first]  # the summary before the first chunk is stored as is
        for u_off, u_size, c_off, c_size in self.chunks:
            out[u_off:u_off + u_size] = decompress_chunk(raw[c_off:c_off + c_size], self.compression, u_size)[:u_size]
        return bytes(out)

    def _tables(self, nn, no, en, eo, inn, io):
        r = Reader(self.data, self, no)
        self.names = []
        for _ in range(nn):
            self.names.append(r.fstring())
            r.skip(8)
        r.p = io
        self.imports = [Import(r.fname(), r.fname(), r.i32(), r.fname()) for _ in range(inn)]
        r.p = eo
        self.exports = []
        for i in range(en):
            cls_i, sup, outer = r.i32(), r.i32(), r.i32()
            name = r.fname()
            arch = r.i32() if self.version >= 220 else 0
            flags = r.u32()
            flags_hi = r.u32() if self.version >= 195 else 0
            size = r.i32()
            offset = r.i32() if (size or self.version >= 249) else 0
            if self.version < 543:
                n = r.i32()
                r.skip(n * 12)
            if self.version >= 247:
                r.u32()
            if self.version >= 322:
                n = r.i32()
                r.skip(n * 4 + 16)
            if self.version >= 475:
                r.u32()
            self.exports.append(Export(index=i + 1, class_index=cls_i, super_index=sup, outer=outer, name=name,
                                       archetype=arch, flags=flags, flags_hi=flags_hi, size=size, offset=offset,
                                       class_name=''))
        for e in self.exports:
            e.class_name = 'Class' if e.class_index == 0 else self.obj_name(e.class_index)

    # ---- object references ----
    def obj(self, ref):
        if ref > 0:
            return self.exports[ref - 1] if ref <= len(self.exports) else None
        if ref < 0:
            return self.imports[-ref - 1] if -ref <= len(self.imports) else None
        return None

    def obj_name(self, ref):
        o = self.obj(ref)
        return o.name if o else ''

    def obj_class(self, ref):
        o = self.obj(ref)
        if o is None:
            return ''
        return o.class_name

    def obj_path(self, ref):
        parts = []
        for _ in range(32):
            o = self.obj(ref)
            if o is None:
                break
            parts.insert(0, o.name)
            ref = o.outer
        return '.'.join(parts)

    def reader(self, e):
        return Reader(self.data[e.offset:e.offset + e.size] if e.size > 0 else b'', self)

    def level_actors(self, classes=None):
        """Exports whose outer is a Level (actors placed in the map), optionally only some class names."""
        want = {c.lower() for c in classes} if classes else None
        for e in self.exports:
            if e.name.startswith('Default__') or self.obj_class(e.outer) != 'Level':
                continue
            if want is None or e.class_name.lower() in want:
                yield e

    def properties(self, e):
        """Tagged properties of an export (see object_body)."""
        return object_body(self.reader(e), e)


# ---- tagged properties ----
class Prop:
    __slots__ = ('name', 'type', 'index', 'size', 'struct', 'value', 'raw')

    def __init__(self, name, type_, index, size, struct_=None, value=None, raw=b''):
        self.name, self.type, self.index, self.size = name, type_, index, size
        self.struct, self.value, self.raw = struct_, value, raw

    def __repr__(self):
        return f'<Prop {self.name} {self.type}{"/" + self.struct if self.struct else ""} = {self.value!r}>'


def read_props(r, limit=4096):
    out = {}
    pkg = r.pkg
    for _ in range(limit):
        name = r.fname()
        if name == 'None':
            return out
        type_ = r.fname()
        size, index = r.i32(), r.i32()
        st = None
        if type_ == 'StructProperty':
            st = r.fname()
        elif type_ == 'ByteProperty' and pkg is not None and pkg.version >= 633:
            st = r.fname()  # enum name
        key = f'{name}[{index}]' if index else name
        if type_ == 'BoolProperty':
            v = (r.i32() if pkg is None or pkg.version < 673 else r.u8()) != 0
            out[key] = Prop(name, type_, index, size, None, v)
            continue
        raw = r.bytes(size)
        out[key] = Prop(name, type_, index, size, st, _value(type_, st, raw, pkg), raw)
    raise UE3Error('no "None" after 4096 properties')


def _value(type_, st, raw, pkg):
    n = len(raw)
    if type_ in ('IntProperty', 'ObjectProperty', 'ComponentProperty', 'ClassProperty', 'InterfaceProperty'):
        return struct.unpack_from('<i', raw)[0] if n >= 4 else 0
    if type_ == 'FloatProperty':
        return struct.unpack_from('<f', raw)[0] if n >= 4 else 0.0
    if type_ == 'ByteProperty':
        return raw[0] if n == 1 else Reader(raw, pkg).fname() if n >= 8 else (raw[0] if n else 0)
    if type_ == 'NameProperty':
        return Reader(raw, pkg).fname() if n >= 8 else ''
    if type_ == 'StrProperty':
        return Reader(raw, pkg).fstring()
    if type_ == 'StructProperty':
        if st == 'Vector' and n == 12:
            return struct.unpack('<3f', raw)
        if st == 'Rotator' and n == 12:
            return struct.unpack('<3i', raw)  # Pitch, Yaw, Roll (65536 = 360 degrees)
    return raw


def is_component_class(cls):
    return cls.endswith('Component') or cls.startswith('Distribution')


def object_body(r, e):
    """Skip the UObject header (state frame, component template data, NetIndex) and read the properties."""
    pkg = r.pkg
    if e.flags_hi & RF_HAS_STACK_HI:
        node = r.i32()
        r.i32()          # StateNode
        r.skip(16)       # ProbeMask u64, LatentAction i32, StateStack count i32 (UT3, 512)
        if node:
            r.i32()      # Offset
    if is_component_class(e.class_name):
        r.i32()          # TemplateOwnerClass
        template = bool(e.flags_hi & RF_ARCHETYPE_HI) or e.name.startswith('Default__') or \
            (pkg is not None and pkg.obj_name(e.outer).startswith('Default__'))
        if template:
            r.skip(8)    # TemplateName
    if pkg is None or pkg.version >= 322:
        r.i32()          # NetIndex
    if e.class_name == 'Class':
        return {}
    return read_props(r)


def object_array(pkg, prop):
    """An ArrayProperty of object references: i32 count, then i32 refs."""
    if prop is None or not isinstance(prop.raw, (bytes, bytearray)) or len(prop.raw) < 4:
        return []
    n = struct.unpack_from('<i', prop.raw)[0]
    if n < 0 or 4 + 4 * n > len(prop.raw):
        return []
    return list(struct.unpack_from(f'<{n}i', prop.raw, 4))


def struct_props(pkg, prop):
    """A StructProperty stored as tagged properties (not a native Vector/Rotator): its own property map."""
    if prop is None or not isinstance(prop.raw, (bytes, bytearray)):
        return {}
    return read_props(Reader(prop.raw, pkg))


def actor_ref(pkg, prop):
    """The actor of a reference struct: UT3's NavReference (ReachSpec.End: tagged Nav + Guid), ActorReference (tagged
    Actor + Guid) of later engine versions, or the native form (i32 + 16 bytes)."""
    if prop is None:
        return 0
    if isinstance(prop.value, int):
        return prop.value
    raw = prop.raw
    if len(raw) == 20:
        return struct.unpack_from('<i', raw)[0]
    try:
        sp = struct_props(pkg, prop)
        a = sp.get('Nav') or sp.get('Actor')
        return a.value if a else 0
    except UE3Error:
        return struct.unpack_from('<i', raw)[0] if len(raw) >= 4 else 0
