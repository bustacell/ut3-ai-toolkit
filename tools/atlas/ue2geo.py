# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
"""Geometry of a UT2003 or UT2004 map: the level BSP, static meshes (in the map or in StaticMeshes\\*.usx) and terrain.

Layouts (UT2003 packages are version 120 (retail) and 121 (patch/bonus maps); UT2004 is 127/128. Worked out on the
stock maps and cross-checked: every surface normal equals its node plane, every node's vertices are in range and
lie on that plane, every static mesh's index count equals its sections' triangles). UT2003 nodes carry 16 more
bytes right after ExclusiveSphereBound (zero in every stock map); everything else below is the same in both games:

Model (after the empty property list):
  BoundingBox (2 vectors + valid byte) + BoundingSphere (vector + radius)        41 bytes
  Vectors  TArray<FVector>           normals and texture axes
  Points   TArray<FVector>
  Nodes    TArray<FBspNode>: Plane(4f) ZoneMask(qword) NodeFlags(byte) 7 compact indexes (iVertPool, iSurf, iBack,
           iFront, iPlane, iCollisionBound, iRenderBound) ExclusiveSphereBound(4f) iZone[2](bytes)
           NumVertices(byte) iLeaf[2](int) iSection iFirstVertex iLightMap (ints)
  Surfs    TArray<FBspSurf>: Material, PolyFlags(u32), pBase, vNormal, vTextureU, vTextureV, iBrushPoly, Actor
           (compact indexes, flags excepted) Plane(4f) LightMapScale(f)
  Verts    TArray<FVert>: pVertex, iSide (compact). The pool holds unused leftovers past the points; no node uses them.
StaticMesh (after the property list):
  BoundingBox + BoundingSphere (41 bytes), Sections TArray<int f4, u16 FirstIndex, MinVertex, MaxVertex,
  NumTriangles, NumPrimitives>, BoundingBox again (25), VertexStream TArray<Pos 3f, Normal 3f> + Revision,
  ColorStream and AlphaStream TArray<FColor> + Revision, UVStreams TArray<TArray<2f> + 2 ints>,
  IndexStream TArray<u16> + Revision (triangle list; section s uses NumTriangles*3 indexes from FirstIndex).
"""
import math
import struct

from ue2pkg import Reader

PF_INVISIBLE, PF_NOTSOLID, PF_FAKEBACKDROP, PF_PORTAL = 0x1, 0x8, 0x80, 0x4000000


def read_model(pkg, exp):
    """[(points, normal, polyflags, material ref)] of the BSP polygons of a Model export."""
    _, r = pkg.props(exp)
    r.p += 41
    d = pkg.data
    nv = r.idx()
    vectors = [struct.unpack_from('<3f', d, r.p + 12 * i) for i in range(nv)]
    r.p += 12 * nv
    npt = r.idx()
    points = [struct.unpack_from('<3f', d, r.p + 12 * i) for i in range(npt)]
    r.p += 12 * npt
    nodes = []
    extra = 16 if pkg.ver < 123 else 0  # UT2003 (120/121): 16 more bytes after ExclusiveSphereBound
    for _ in range(r.idx()):
        r.p += 25
        vp, surf = r.idx(), r.idx()
        for _ in range(5):
            r.idx()
        r.p += 18 + extra
        n = r.u8()
        r.p += 20
        nodes.append((vp, surf, n))
    surfs = []
    for _ in range(r.idx()):
        mat = r.idx()
        flags = r.u32()
        r.idx()  # pBase
        vn = r.idx()
        for _ in range(4):
            r.idx()
        r.p += 20
        surfs.append((mat, flags, vn))
    verts = []
    for _ in range(r.idx()):
        verts.append(r.idx())
        r.idx()
    out = []
    for vp, si, n in nodes:
        if n < 3 or si >= len(surfs) or vp + n > len(verts):
            continue
        mat, flags, vn = surfs[si]
        idx = verts[vp:vp + n]
        if any(i >= npt for i in idx):
            continue
        out.append(([points[i] for i in idx], vectors[vn], flags, mat))
    return out


def level_model(pkg):
    """The Level export's BSP model (the Level's native data names it after the actor list and the URL)."""
    lvl = pkg.exports_of('Level')[0]
    _, r = pkg.props(lvl)
    n = r.i32()
    r.i32()
    for _ in range(n):
        r.idx()
    for _ in range(4):
        r.fstring()
    for _ in range(r.idx()):
        r.fstring()
    r.i32()
    r.i32()
    return pkg.exports[r.idx() - 1]


def read_static_mesh(pkg, exp):
    """(vertices [(x,y,z)], triangles [(a,b,c)]) of a StaticMesh export."""
    _, r = pkg.props(exp)
    d = pkg.data
    r.p += 41
    secs = []
    for _ in range(r.idx()):
        r.i32()
        first, _, _, ntri, _ = (r.u16() for _ in range(5))
        secs.append((first, ntri))
    r.p += 25
    nv = r.idx()
    verts = [struct.unpack_from('<3f', d, r.p + 24 * i) for i in range(nv)]
    r.p += 24 * nv
    r.i32()
    for _ in range(2):
        n = r.idx()  # (not r.p += 4 * r.idx(): that reads r.p before idx() moves it)
        r.p += 4 * n
        r.i32()
    for _ in range(r.idx()):
        n = r.idx()
        r.p += 8 * n
        r.i32()
        r.i32()
    ni = r.idx()
    ind = struct.unpack_from('<%dH' % ni, d, r.p)
    tris, bad = [], 0
    for first, ntri in secs:
        for t in range(ntri):
            k = first + 3 * t
            if k + 2 < ni:
                tri = (ind[k], ind[k + 1], ind[k + 2])
                if max(tri) < nv:
                    tris.append(tri)
                else:
                    bad += 1
    if bad and bad > len(tris):
        raise ValueError(f'static mesh layout not understood ({bad} of {bad + len(tris)} triangles out of range)')
    return verts, tris


def rotator_matrix(rot):
    """Unreal rotator (pitch, yaw, roll; 65536 = full turn) -> 3x3 rows (X, Y, Z axes of the rotated frame)."""
    p, y, r = (v * 2 * math.pi / 65536.0 for v in rot)
    sp, cp, sy, cy, sr, cr = math.sin(p), math.cos(p), math.sin(y), math.cos(y), math.sin(r), math.cos(r)
    ax = (cp * cy, cp * sy, sp)
    ay = (sr * sp * cy - cr * sy, sr * sp * sy + cr * cy, -sr * cp)
    az = (-(cr * sp * cy + sr * sy), cy * sr - cr * sp * sy, cr * cp)
    return ax, ay, az


def transform(props):
    """Function local -> world for an actor with Location, Rotation, DrawScale, DrawScale3D, PrePivot."""
    loc = props.get('Location') or [0.0, 0.0, 0.0]
    rot = props.get('Rotation') or [0, 0, 0]
    s = props.get('DrawScale', 1.0)
    s3 = props.get('DrawScale3D') or [1.0, 1.0, 1.0]
    pre = props.get('PrePivot') or [0.0, 0.0, 0.0]
    ax, ay, az = rotator_matrix(rot)

    def f(v):
        x, y, z = ((v[0] - pre[0]) * s * s3[0], (v[1] - pre[1]) * s * s3[1], (v[2] - pre[2]) * s * s3[2])
        return (loc[0] + x * ax[0] + y * ay[0] + z * az[0],
                loc[1] + x * ax[1] + y * ay[1] + z * az[1],
                loc[2] + x * ax[2] + y * ay[2] + z * az[2])
    return f


def tri_normal(a, b, c):
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    ln = math.sqrt(nx * nx + ny * ny + nz * nz)
    if ln < 1e-9:
        return None, 0.0
    return (nx / ln, ny / ln, nz / ln), ln / 2.0


def read_texture_mip0(pkg, exp):
    """(width, height, bytes) of a Texture's first mip level. After the properties: Mips TArray of
    (int SkipPos = file offset after the data, compact byte count, bytes, int USize, int VSize, byte UBits, VBits).
    Terrain heightmaps are Format 10 (G16): 2 bytes per texel."""
    props, r = pkg.props(exp)
    if r.idx() < 1:
        return 0, 0, None
    r.i32()
    n = r.idx()
    data = r.raw(n)
    w, h = r.i32(), r.i32()
    return w, h, data


def read_terrain_visibility(pkg, exp):
    """QuadVisibilityBitmap of a TerrainInfo as a list of uint32 words (bit set = quad shown), or None."""
    props, _ = pkg.props(exp)
    v = props.get('QuadVisibilityBitmap')
    if not (isinstance(v, tuple) and v[0] == 'array'):
        return None
    r = Reader(pkg.data, v[1])
    n = r.idx()
    return list(struct.unpack_from('<%dI' % n, pkg.data, r.p))
