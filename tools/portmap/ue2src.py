"""What the port needs from UT2003 (Unreal Engine 2) files, on top of the package reader: every mip of a texture, static
meshes with normals, all UV sets, material slots and collision model, brush polygons, structs in arrays."""
import os
import struct
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'atlas'))
import ue2geo                                                                                       # noqa: E402
import ue2pkg                                                                                       # noqa: E402
from ue2pkg import Reader, read_props                                                               # noqa: E402


class Source:
    """The UT2003 installation and one of its maps."""

    def __init__(self, root, map_file):
        self.inst = ue2pkg.Install(root)
        self.map = ue2pkg.Pkg(map_file)
        self.missing = {}

    def res(self, pkg, ref):
        """(package, export) of an object reference, or None (noted in .missing) when the file has no such object."""
        if not ref:
            return None
        if ref > 0:
            return pkg, pkg.exports[ref - 1]
        path = pkg.path_of(ref).split('.')
        s = self.inst.package(path[0])
        x = s.find_path('.'.join(path[1:])) if s else None
        if x is None and s is not None:
            x = next((e for e in s.exports if e['name'].lower() == path[-1].lower()), None)
        if x is None:
            self.missing['.'.join(path)] = self.missing.get('.'.join(path), 0) + 1
            return None
        return s, x

    @staticmethod
    def props(pkg, exp):
        return pkg.props(exp)[0]


def struct_of(pkg, val):
    """Properties of a struct stored as a tagged list."""
    return read_props(pkg, Reader(pkg.data, val[2])) if isinstance(val, tuple) and val[0] == 'struct' else {}


def ref_array(pkg, val):
    """Object references of an array property."""
    if not (isinstance(val, tuple) and val[0] == 'array'):
        return []
    r = Reader(pkg.data, val[1])
    return [r.idx() for _ in range(r.idx())]


def struct_array(pkg, val):
    if not (isinstance(val, tuple) and val[0] == 'array'):
        return []
    r = Reader(pkg.data, val[1])
    return [read_props(pkg, r) for _ in range(r.idx())]


def indexed(props, name):
    """Values of a static array property: Layers, Layers[1], Layers[2]..."""
    out = {}
    for k, v in props.items():
        if k == name:
            out[0] = v
        elif k.startswith(name + '[') and k.endswith(']'):
            out[int(k[len(name) + 1:-1])] = v
    return [out[i] for i in sorted(out)]


def mips(pkg, exp):
    """[(width, height, bytes)] of every mip level of a Texture that has a picture, biggest first."""
    _, r = pkg.props(exp)
    out = []
    for _ in range(r.idx()):
        r.i32()
        data = r.raw(r.idx())
        w, h = r.i32(), r.i32()
        r.p += 2
        if len(data):                         # a few maps carry textures whose pictures are gone (DM-Injector's sky)
            out.append((w, h, data))
    return out


def tagged_slots(pkg, pos):
    """([(material reference, collides)], where they end), or (None, 0) when the array is not stored like that."""
    try:
        r = Reader(pkg.data, pos)
        q = [read_props(pkg, r) for _ in range(r.idx())]
        if all(set(x) <= {'Material', '@Material', 'EnableCollision'} for x in q):
            return [(x.get('Material', 0), x.get('EnableCollision', True)) for x in q], r.p
    except (IndexError, KeyError, struct.error, ValueError):
        pass
    return None, 0


def mesh_props(pkg, exp):
    """Properties of a StaticMesh and a reader behind them. One mesh of BR-Slaughterhouse says its material list is a byte
    shorter than it is, so everything behind the list has to be read again from where the list really ends."""
    props, r = pkg.props(exp)
    val = props.get('Materials')
    if isinstance(val, tuple) and val[0] == 'array':
        out, end = tagged_slots(pkg, val[1])
        if out is not None and end == val[1] + val[2] + 1:
            r = Reader(pkg.data, end)
            props.update(read_props(pkg, r))
    return props, r


def slots(pkg, val):
    """[(material reference, collides)] of a StaticMesh's Materials array. Packages from before the release (version 119 and
    older, some early 120) store the pair without property tags."""
    if not (isinstance(val, tuple) and val[0] == 'array'):
        return []
    _, pos, size = val
    out, end = tagged_slots(pkg, pos)
    if out is not None and end - pos - size in (0, 1):
        return out
    r = Reader(pkg.data, pos)
    out = []
    for _ in range(r.idx()):
        c = r.u8()
        out.append((r.idx(), bool(c)))
    return out


def static_mesh(pkg, exp):
    """dict(pos, nrm: (n, 3); uv: [(n, 2)] per channel; tri: (m, 3); mat: (m,) slot; slots; simple: players collide with
    `model` only; model: export of the collision Model or None)."""
    props, r = mesh_props(pkg, exp)
    d = pkg.data
    r.p += 41
    secs = []
    for _ in range(r.idx()):
        r.i32()
        first, _, _, ntri, _ = (r.u16() for _ in range(5))
        secs.append((first, ntri))
    r.p += 25
    n = r.idx()
    vert = np.frombuffer(d, '<f4', 6 * n, r.p).reshape(n, 6)
    r.p += 24 * n + 4
    for _ in range(2):
        k = r.idx()
        r.p += 4 * k + 4
    uv = []
    for _ in range(r.idx()):
        k = r.idx()
        uv.append(np.frombuffer(d, '<f4', 2 * k, r.p).reshape(k, 2))
        r.p += 8 * k + 8
    ni = r.idx()
    ind = np.frombuffer(d, '<u2', ni, r.p).astype(int)
    r.p += 2 * ni + 4
    k = r.idx()
    r.p += 2 * k + 4
    ref = r.idx()
    model = pkg.exports[ref - 1] if 0 < ref <= len(pkg.exports) and pkg.class_name(pkg.exports[ref - 1]) == 'Model' else None
    tri, mat = [], []
    for i, (first, count) in enumerate(secs):
        t = ind[first:first + 3 * count].reshape(-1, 3)
        t = t[(t < n).all(1)]
        t = t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])]
        tri.append(t)
        mat.append(np.full(len(t), i))
    if not tri:
        tri, mat = [np.zeros((0, 3), int)], [np.zeros(0, int)]
    return dict(pos=vert[:, :3].astype(float), nrm=vert[:, 3:].astype(float), uv=[np.nan_to_num(u).astype(float) for u in uv],
                tri=np.concatenate(tri), mat=np.concatenate(mat), slots=slots(pkg, props.get('Materials')),
                simple=props.get('UseSimpleBoxCollision', True), model=model)


def model_polys(pkg, exp):
    """[(points (k, 3), normal)] of a brush: from the Polys object behind its Model."""
    _, r = pkg.props(exp)
    d = pkg.data
    r.p += 41
    for _ in range(2):
        k = r.idx()
        r.p += 12 * k
    for _ in range(r.idx()):                                # nodes
        r.p += 25
        for _ in range(7):
            r.idx()
        r.p += 34 + 1 + 20
    for _ in range(r.idx()):                                # surfaces
        r.idx()
        r.p += 4
        for _ in range(6):
            r.idx()
        r.p += 20
    for _ in range(r.idx()):                                # vertices
        r.idx()
        r.idx()
    r.i32()
    zones = r.i32()
    for _ in range(zones):
        r.idx()
        r.p += 16 + 4
    ref = r.idx()
    if not (0 < ref <= len(pkg.exports)) or pkg.class_name(pkg.exports[ref - 1]) != 'Polys':
        return []
    _, r = pkg.props(pkg.exports[ref - 1])
    n = r.i32()
    r.i32()
    out = []
    for _ in range(n):
        k = r.idx()
        if not 3 <= k <= 64:
            raise ValueError(f'polygon with {k} corners')
        head = struct.unpack_from('<12f', d, r.p)
        r.p += 48
        pts = np.frombuffer(d, '<f4', 3 * k, r.p).reshape(k, 3).astype(float)
        r.p += 12 * k + 4
        for _ in range(5):
            r.idx()
        r.p += 4
        out.append((pts, np.array(head[3:6])))
    return out


def bsp_polys(pkg):
    """[(points, normal, flags, material reference, (base, u axis, v axis), zone)] of the level's own surfaces."""
    e = ue2geo.level_model(pkg)
    _, r = pkg.props(e)
    d = pkg.data
    r.p += 41
    arrays = []
    for _ in range(2):
        k = r.idx()
        arrays.append(np.frombuffer(d, '<f4', 3 * k, r.p).reshape(k, 3).astype(float))
        r.p += 12 * k
    vec, pts = arrays
    nodes, surfs = [], []
    for _ in range(r.idx()):
        r.p += 25
        vp, su = r.idx(), r.idx()
        for _ in range(5):
            r.idx()
        r.p += 34
        zone = d[r.p - 1]                     # the zone in front of the surface
        k = r.u8()
        r.p += 20
        nodes.append((vp, su, k, zone))
    for _ in range(r.idx()):
        a = r.idx()
        f = r.u32()
        q = [r.idx() for _ in range(6)]
        r.p += 20
        surfs.append((a, f, q))
    verts = []
    for _ in range(r.idx()):
        verts.append(r.idx())
        r.idx()
    out = []
    for vp, su, k, zone in nodes:
        if k >= 3:
            a, f, q = surfs[su]
            out.append((pts[verts[vp:vp + k]], vec[q[1]], f, a, (pts[q[0]], vec[q[2]], vec[q[3]]), zone))
    return out


def stored_light(pkg, exp):
    """Baked light of one placed mesh (StaticMeshInstance): corner colours (n, 3) as 0..255 and, for every lamp near it,
    {export number of the lamp: (which corners it reaches, already part of the colours?)}. Many maps keep the colours black
    and leave the adding up to the game."""
    _, r = pkg.props(exp)
    n = r.idx()
    col = np.frombuffer(pkg.data, np.uint8, 4 * n, r.p).reshape(n, 4)[:, :3].astype(float)
    r.p += 4 * n
    r.i32()
    lamps = {}
    for _ in range(r.idx()):
        lamp, k = r.idx(), r.idx()
        bits = np.unpackbits(np.frombuffer(pkg.data, np.uint8, k, r.p), bitorder='little')[:n].astype(bool)
        r.p += k
        lamps[lamp] = (bits, bool(r.i32()))
    return col, lamps


def sector_light(pkg, exp):
    """Which lamp reaches which corner of one terrain sector: (terrain export number, first column, first row,
    {export number of the lamp: (rows, columns) of booleans})."""
    _, r = pkg.props(exp)
    info = r.idx()
    qx, qy, ox, oy = (r.i32() for _ in range(4))
    r.p += 25                                                          # bounding box
    lamps = {}
    for _ in range(r.idx()):
        lamp, k = r.idx(), r.idx()
        bits = np.unpackbits(np.frombuffer(pkg.data, np.uint8, k, r.p), bitorder='little')
        r.p += k
        lamps[lamp] = bits[:(qx + 1) * (qy + 1)].reshape(qy + 1, qx + 1).astype(bool)
    return info, ox, oy, lamps


def matrix(pkg, val):
    """(4, 4) numbers of a stored Matrix struct, rows X, Y, Z, W."""
    q = struct_of(pkg, val)
    return np.array([[struct_of(pkg, q.get(k + 'Plane')).get(a, 0.0) for a in 'XYZW'] for k in 'XYZW'])
