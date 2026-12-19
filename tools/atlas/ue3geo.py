"""Geometry of a UT3 map (package version 512) as numpy triangles: what a player can stand on.

Layouts after gmv's ue3map.ts and ue3mesh.ts (MIT, Copyright (c) 2026 Alexander Shibisty; see
THIRD-PARTY-LICENSES.md). Collision rules and the kDOP, AggGeom and Matinee parts are this toolkit's own.

Collision, not looks: players (non-zero extent checks) collide with a static mesh's simplified collision, the hulls
and boxes of its RB_BodySetup (AggGeom). A mesh without a BodySetup lets players through. Only when the mesh has
UseSimpleBoxCollision=False do they collide with its triangles, which are the ones in the kDOP tree. So floors come
from those shapes, and a component with CollideActors, BlockActors or BlockNonZeroExtent off gives none.

Model (BSP), after the properties: Bounds (28 bytes), Vectors, Points, Nodes (bulk arrays: element size, count,
  data; a node is 64 bytes: Plane 4f, iVertPool @16, iSurf @20, NumVertices byte @54), Surfs (owner i32, count,
  56 bytes each: Material, PolyFlags, pBase, vNormal, vTextureU, vTextureV, ...), Verts (bulk, pVertex first).
StaticMesh: Bounds (28), BodySetup i32, kDOP nodes (bulk), kDOP triangles (bulk, 4 x u16: three vertices and the
  material), InternalVersion, [names], LODs: bulk data, sections, two i32, position stream (bulk, 3f first).
Terrain: Heights TArray<u16> (z = (h - 32768) / 128 local), InfoData TArray<u8> (bit 0 hidden quad, bit 1 other
  diagonal). The default DrawScale3D is 256.
"""
import math
import struct

import numpy as np

from ue3pkg import Reader, UE3Error, object_array, object_body, read_props, struct_props

PF_INVISIBLE, PF_NOTSOLID, PF_PORTAL = 0x1, 0x8, 0x4000000


# ---------------------------------------------------------------------------------------------- properties ---
def val(props, name, default=None):
    p = props.get(name)
    return default if p is None else p.value


def vec(props, name, default):
    v = val(props, name)
    return v if isinstance(v, tuple) and len(v) == 3 else default


def struct_array(pkg, prop):
    """ArrayProperty of tagged structs -> list of property maps."""
    if prop is None or len(prop.raw) < 4:
        return []
    r = Reader(prop.raw, pkg)
    n = r.i32()
    return [read_props(r) for _ in range(n)]


# ---------------------------------------------------------------------------------------------- transforms ---
def rot_matrix(rot):
    """Rotator (pitch, yaw, roll; 65536 = full turn) -> 3x3, rows are the rotated X, Y, Z axes."""
    p, y, r = (v * math.pi / 32768.0 for v in rot)
    sp, cp, sy, cy, sr, cr = math.sin(p), math.cos(p), math.sin(y), math.cos(y), math.sin(r), math.cos(r)
    return np.array([[cp * cy, cp * sy, sp],
                     [sr * sp * cy - cr * sy, sr * sp * sy + cr * cy, -sr * cp],
                     [-(cr * sp * cy + sr * sy), cy * sr - cr * sp * sy, cr * cp]])


def actor_matrix(props, scale3=(1.0, 1.0, 1.0)):
    """(3x3, translation): world = local @ M + T. PrePivot is taken off before scaling."""
    s = val(props, 'DrawScale', 1.0)
    s3 = vec(props, 'DrawScale3D', scale3)
    M = np.diag([s * a for a in s3]) @ rot_matrix(vec(props, 'Rotation', (0, 0, 0)))
    T = np.array(vec(props, 'Location', (0.0, 0.0, 0.0)), float) - np.array(vec(props, 'PrePivot', (0.0, 0.0, 0.0))) @ M
    return M, T


def component_matrix(props, actor):
    """Component (Translation, Rotation, Scale, Scale3D) inside its actor's matrix."""
    s = val(props, 'Scale', 1.0)
    M = np.diag([s * a for a in vec(props, 'Scale3D', (1.0, 1.0, 1.0))]) @ rot_matrix(vec(props, 'Rotation', (0, 0, 0)))
    T = np.array(vec(props, 'Translation', (0.0, 0.0, 0.0)), float)
    return M @ actor[0], T @ actor[0] + actor[1]


def normals(tri):
    """Unit normals and areas of an (n, 3, 3) triangle array."""
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    ln = np.linalg.norm(n, axis=1)
    return n / np.maximum(ln, 1e-9)[:, None], ln / 2


# ---------------------------------------------------------------------------------------------- collision ---
BOX_TRIS = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6],
                     [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])


def outward(v, t):
    """Triangles (n, 3, 3) of one convex shape, all wound so that the normal points away from its middle."""
    tri = v[t]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    flip = np.einsum('ij,ij->i', n, tri.mean(axis=1) - v.mean(axis=0)) < 0
    tri[flip] = tri[flip][:, [0, 2, 1]]
    return tri


def agg_shapes(pkg, prop):
    """The convex parts of a KAggregateGeom, each as outward triangles (n, 3, 3): hulls and boxes (spheres and capsules
    are left out: nobody stands on those)."""
    agg = struct_props(pkg, prop)
    out = []
    for e in struct_array(pkg, agg.get('ConvexElems')):
        v, f = e.get('VertexData'), e.get('FaceTriData')
        if v is None or f is None:
            continue
        nv, nf = struct.unpack_from('<i', v.raw)[0], struct.unpack_from('<i', f.raw)[0]
        if nv < 4 or nf < 12 or len(v.raw) != 4 + 12 * nv:
            continue
        V = np.frombuffer(v.raw, '<f4', nv * 3, 4).reshape(-1, 3).astype(float)
        F = np.frombuffer(f.raw, '<i4', nf, 4)[:nf // 3 * 3].reshape(-1, 3)
        if F.min() < 0 or F.max() >= nv:
            raise UE3Error('convex hull index out of range')
        out.append(outward(V, F))
    for e in struct_array(pkg, agg.get('BoxElems')):
        x, y, z = (val(e, k, 0.0) / 2 for k in 'XYZ')
        V = np.array([[a, b, c] for a in (-x, x) for b in (-y, y) for c in (-z, z)], float)
        tm = e.get('TM')
        if tm is not None and len(tm.raw) == 64:
            m = np.frombuffer(tm.raw, '<f4').reshape(4, 4).astype(float)
            V = V @ m[:3, :3] + m[3, :3]
        out.append(outward(V, BOX_TRIS))
    return out


def agg_geom(pkg, prop):
    """All triangles of agg_shapes."""
    out = agg_shapes(pkg, prop)
    return np.concatenate(out) if out else np.zeros((0, 3, 3))


def read_static_mesh(pkg, e):
    """dict(tris: collision triangles for players, convex: bool, bounds: (origin, extent)) of a StaticMesh."""
    r = pkg.reader(e)
    props = object_body(r, e)
    b = struct.unpack_from('<6f', r.b, r.p)
    bounds = (np.array(b[:3]), np.array(b[3:]))
    if val(props, 'UseSimpleBoxCollision', True):
        ref = val(props, 'BodySetup', 0)
        tris = np.zeros((0, 3, 3))
        if ref > 0:
            bp = pkg.properties(pkg.exports[ref - 1])
            if 'AggGeom' in bp and not val(bp, 'bNoCollision', False) and val(bp, 'bBlockNonZeroExtent', True):
                tris = agg_geom(pkg, bp['AggGeom'])
        return dict(tris=tris, convex=True, bounds=bounds)
    r.skip(28 + 4)
    size, count = r.i32(), r.i32()
    r.skip(size * count)
    size, count = r.i32(), r.i32()
    if size != 8:
        raise UE3Error(f'kDOP triangle of {size} bytes')
    idx = np.frombuffer(r.bytes(size * count), '<u2').reshape(-1, 4)[:, :3]
    if r.i32() >= 17:
        r.array(lambda x: x.fname(), 4096)
    if r.i32() < 1:
        raise UE3Error('no LOD')
    flags, _, disk, _ = r.u32(), r.i32(), r.i32(), r.i32()      # bulk data header
    if not flags & 0x21 and disk > 0:
        r.skip(disk)
    r.array(lambda x: x.skip(9 * 4), 4096)                      # sections (version 512)
    r.skip(8)
    size, count = r.i32(), r.i32()
    pos = np.frombuffer(r.bytes(size * count), '<f4').reshape(count, -1)[:, :3].astype(float)
    if len(idx) and idx.max() >= count:
        raise UE3Error('kDOP vertex out of range')
    return dict(tris=pos[idx][:, [0, 2, 1]], convex=False, bounds=bounds)   # stored clockwise seen from outside


# ---------------------------------------------------------------------------------------------------- BSP ---
def read_model(pkg, e):
    """[(points (n, 3), normal, polyflags, material ref)] of the polygons of a Model."""
    r = pkg.reader(e)
    object_body(r, e)
    r.skip(28)

    def bulk(least):
        size, count = r.i32(), r.i32()
        if size < least or count < 0:
            raise UE3Error(f'Model: element size {size}')
        return size, count, r.bytes(size * count)
    _, nv, d = bulk(12)
    V = np.frombuffer(d, '<f4').reshape(nv, 3).astype(float)
    _, npt, d = bulk(12)
    P = np.frombuffer(d, '<f4').reshape(npt, 3).astype(float)
    ns, nn, nd = bulk(64)
    r.i32()
    surfs = [struct.unpack('<iIii', r.bytes(56)[:16]) for _ in range(r.i32())]
    vs, nvt, vd = bulk(4)
    vt = np.ndarray((nvt,), '<i4', vd, 0, (vs,)) if nvt else np.zeros(0, int)
    out = []
    for i in range(nn):
        o = i * ns
        pool, si = struct.unpack_from('<ii', nd, o + 16)
        n = nd[o + 54]
        if n < 3 or not 0 <= si < len(surfs) or pool < 0 or pool + n > nvt:
            continue
        mat, flags, _, vn = surfs[si]
        out.append((P[vt[pool:pool + n]], V[vn], flags, mat))
    return out


def level_model(pkg):
    """The level's own BSP Model, which the Level object names after its actor list and URL. (Guessing it as the largest
    Model inside the Level fails on maps that keep it at the top of the package.)"""
    e = next((e for e in pkg.exports if e.class_name == 'Level' and not e.name.startswith('Default__')), None)
    if e is None:
        return None
    r = pkg.reader(e)
    object_body(r, e)
    r.i32()                             # Actors: owner, count, references
    r.skip(4 * r.i32())
    for _ in range(4):                  # URL: protocol, host, map, portal, options, port, valid
        r.fstring()
    r.array(lambda x: x.fstring(), 256)
    r.skip(8)
    ref = r.i32()
    return pkg.exports[ref - 1] if 0 < ref <= len(pkg.exports) and pkg.obj_class(ref) == 'Model' else None


def model_bounds(pkg, ref):
    """(min, max) of a volume's brush Model, or None."""
    if not isinstance(ref, int) or ref <= 0:
        return None
    e = pkg.exports[ref - 1]
    r = pkg.reader(e)
    object_body(r, e)
    b = struct.unpack_from('<6f', r.b, r.p)
    o, x = np.array(b[:3]), np.array(b[3:])
    return o - x, o + x


# ------------------------------------------------------------------------------------------------ terrain ---
def read_terrain(pkg, e):
    """(P: (H, W, 3) world positions, shown: (H-1, W-1) bool) of a Terrain actor."""
    r = pkg.reader(e)
    props = object_body(r, e)
    W, H = val(props, 'NumVerticesX', 0), val(props, 'NumVerticesY', 0)
    if W < 2 or H < 2 or r.i32() != W * H:
        raise UE3Error(f'terrain size {W}x{H} does not match its height map')
    h = np.frombuffer(r.bytes(W * H * 2), '<u2').reshape(H, W).astype(float)
    shown = np.ones((H - 1, W - 1), bool)
    if r.i32() == W * H:
        info = np.frombuffer(r.bytes(W * H), 'u1').reshape(H, W)
        shown = (info[:-1, :-1] & 1) == 0
    M, T = actor_matrix(props, (256.0, 256.0, 256.0))
    x, y = np.meshgrid(np.arange(W, dtype=float), np.arange(H, dtype=float))
    return np.stack([x, y, (h - 32768) / 128], axis=-1) @ M + T, shown


# ------------------------------------------------------------------------------------------------ Matinee ---
def matinee_moves(pkg):
    """{actor export index: [(x, y, z) offsets from its start]} for every actor moved by a Matinee position track.
    A SeqAct_Interp names its InterpData and, per group, the actors it moves (links with the group's name)."""
    out = {}
    for e in pkg.exports:
        if e.class_name != 'SeqAct_Interp' or e.name.startswith('Default__'):
            continue
        try:
            links = struct_array(pkg, pkg.properties(e).get('VariableLinks'))
            groups, actors = {}, {}
            for ln in links:
                for ref in object_array(pkg, ln.get('LinkedVariables')):
                    if ref <= 0:
                        continue
                    v = pkg.exports[ref - 1]
                    vp = pkg.properties(v)
                    if v.class_name == 'InterpData':
                        for g in object_array(pkg, vp.get('InterpGroups')):
                            gp = pkg.properties(pkg.exports[g - 1])
                            for t in object_array(pkg, gp.get('InterpTracks')):
                                te = pkg.exports[t - 1]
                                if te.class_name == 'InterpTrackMove':
                                    groups[str(val(gp, 'GroupName', 'InterpGroup')).lower()] = \
                                        track_points(pkg, pkg.properties(te))
                    elif val(vp, 'ObjValue', 0):
                        actors.setdefault(str(val(ln, 'LinkDesc', '')).lower(), []).append(val(vp, 'ObjValue'))
        except (UE3Error, IndexError, struct.error):
            continue
        for name, pts in groups.items():
            for a in actors.get(name, []):
                if len(pts) > len(out.get(a, [])):
                    out[a] = pts
    return out


def track_points(pkg, props):
    """Offsets of a move track's keys from its first key, only those that move at least 1 uu."""
    pt = props.get('PosTrack')
    if pt is None:
        return []
    keys = [k['OutVal'].value for k in struct_array(pkg, struct_props(pkg, pt).get('Points'))
            if 'OutVal' in k and isinstance(k['OutVal'].value, tuple)]
    if not keys:
        return []
    o = keys[0]
    out = []
    for k in keys[1:]:
        d = tuple(round(a - b, 1) for a, b in zip(k, o))
        if max(map(abs, d)) >= 1 and d not in out:
            out.append(d)
    return out
