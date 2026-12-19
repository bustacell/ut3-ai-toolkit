"""Which floors belong to the arena: those some path node or item can see.

UT3 maps stand in large backdrops (streets behind a fence, a sea floor, the next building) whose floors are ordinary
BSP and terrain, joined to the arena's floors and kept apart from it only by collision: glass, fences, blocking
volumes. Bots' path nodes cover every place players reach and see each other, so a spot without a clear line at eye
height to any node near it is outside.
"""
import numpy as np

EYE = 50.0        # a path node sits about this high above its floor
CELL = 256.0      # big faces are tested, and cut, in cells of this size
LONG = 1200.0     # a face longer than this is always cut to what is seen
NODES = 10        # nearest nodes tried per spot


class Solids:
    """Collision triangles (n, 3, 3) that block the view."""

    def __init__(self, tris):
        import shapely
        self.tris = tris
        lo, hi = tris.min(axis=1), tris.max(axis=1)
        self.tree = shapely.STRtree(shapely.box(lo[:, 0], lo[:, 1], hi[:, 0], hi[:, 1]))

    def blocked(self, a, b):
        """For segments a -> b (n, 3): True where a triangle lies between the ends."""
        import shapely
        out = np.zeros(len(a), bool)
        step = 4000
        for s in range(0, len(a), step):
            A, B = a[s:s + step], b[s:s + step]
            lines = shapely.linestrings(np.stack([A[:, :2], B[:, :2]], axis=1))
            i, j = self.tree.query(lines, predicate='intersects')
            for k in range(0, len(i), 2000000):
                ii, jj = i[k:k + 2000000], j[k:k + 2000000]
                out[s + ii[cross(A[ii], B[ii], self.tris[jj])]] = True
        return out


def cross(a, b, t):
    """Segment against triangle, pairwise (Moeller-Trumbore); hits at the very ends do not count."""
    d, e1, e2 = b - a, t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
    p = np.cross(d, e2)
    det = np.einsum('ij,ij->i', e1, p)
    ok = np.abs(det) > 1e-6
    inv = 1.0 / np.where(ok, det, 1.0)
    s = a - t[:, 0]
    u = np.einsum('ij,ij->i', s, p) * inv
    q = np.cross(s, e1)
    v = np.einsum('ij,ij->i', d, q) * inv
    w = np.einsum('ij,ij->i', e2, q) * inv
    return ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (w > 0.01) & (w < 0.99)


def seen(spots, marks, solids, reach, below=48.0, above=420.0):
    """For spots (n, 3) on floors: True where one of the nearest marks (m, 3) has a clear line to eye height."""
    out = np.zeros(len(spots), bool)
    eye = spots + (0, 0, EYE)
    for s in range(0, len(spots), 2000):
        P = eye[s:s + 2000]
        dist = np.hypot(P[:, None, 0] - marks[None, :, 0], P[:, None, 1] - marks[None, :, 1])
        dz = marks[None, :, 2] - (P[:, None, 2] - EYE)
        dist[(dz < -below) | (dz > above) | (dist > reach)] = np.inf
        near = np.argsort(dist, axis=1)[:, :NODES]
        todo = np.arange(len(P))
        for k in range(near.shape[1]):
            m = near[todo, k]
            fine = np.isfinite(dist[todo, m])
            todo, m = todo[fine], m[fine]     # sorted: no further candidate either
            if not len(todo):
                break
            clear = ~solids.blocked(marks[m], P[todo])
            out[s + todo[clear]] = True
            todo = todo[~clear]
    return out


def plane_z(v):
    """z(x, y) on the plane of a face (first three corners that are not in line)."""
    P = np.array(v, float)
    for k in range(2, len(P)):
        n = np.cross(P[k - 1] - P[0], P[k] - P[0])
        if abs(n[2]) > 1e-6:
            return lambda x, y: float(P[0, 2] - (n[0] * (x - P[0, 0]) + n[1] * (y - P[0, 1])) / n[2])
    return lambda x, y: float(P[:, 2].mean())


def span(f):
    """Longer side of the face's box seen from above."""
    xs, ys = [p[0] for p in f['v']], [p[1] for p in f['v']]
    return max(max(xs) - min(xs), max(ys) - min(ys))


def cells(f):
    """The face cut into cells: [(polygon, z function)]."""
    from shapely.geometry import Polygon, box
    pg = Polygon([p[:2] for p in f['v']])
    if not pg.is_valid:
        pg = pg.buffer(0)
    zat = plane_z(f['v'])
    x0, y0, x1, y1 = pg.bounds if not pg.is_empty else (0, 0, 0, 0)
    if x1 - x0 <= CELL * 1.5 and y1 - y0 <= CELL * 1.5:
        return [(pg, zat)]
    out = []
    for i in range(int(x0 // CELL), int(x1 // CELL) + 1):
        for j in range(int(y0 // CELL), int(y1 // CELL) + 1):
            g = pg.intersection(box(i * CELL, j * CELL, (i + 1) * CELL, (j + 1) * CELL))
            for q in getattr(g, 'geoms', [g]):
                if q.geom_type == 'Polygon' and q.area > 16:
                    out.append((q, zat))
    return out


def visible_floors(floors, marks, solids, reach=1500.0, whole=0.6, sources=('bsp', 'volume')):
    """Drop faces of these sources, and large mesh faces, that no mark sees; a big face seen only in part
    keeps the cells that are seen, one seen for the most part (`whole`) stays as it is, unless it is very long
    (slivers that run far out of the arena)."""
    import shapely
    marks = np.array(marks, float)
    if not len(marks):
        return floors
    S = Solids(solids)
    out, work, spots = [], [], []
    for f in floors:
        if f['src'] not in sources and (f['src'] != 'mesh' or span(f) <= CELL * 1.5):
            out.append(f)
            continue
        cs = cells(f)
        work.append((f, cs, len(spots)))
        for g, zat in cs:
            c = g.representative_point()
            spots.append((c.x, c.y, zat(c.x, c.y)))
    if not spots:
        return floors
    ok = seen(np.array(spots), marks, S, reach)
    # a cell somebody stands in belongs to the arena even if its middle is hidden behind a crate
    shapes = [c for _, cs, _ in work for c in cs]
    i, j = shapely.STRtree([g for g, _ in shapes]).query(shapely.points(marks[:, :2]), predicate='intersects')
    for m, k in zip(i, j):
        if not ok[k]:
            x, y, z = marks[m]
            ok[k] = -24 <= z - shapes[k][1](x, y) <= 140
    for f, cs, at in work:
        good = ok[at:at + len(cs)]
        area = np.array([g.area for g, _ in cs])
        if not good.any():
            continue
        if area[good].sum() >= (whole if span(f) < LONG else 0.97) * area.sum():
            out.append(f)
            continue
        for (g, zat), k in zip(cs, good):
            if k:
                v = [[round(x, 1), round(y, 1), round(zat(x, y), 1)] for x, y in list(g.exterior.coords)[:-1]]
                out.append(dict(f, v=v, z=sum(p[2] for p in v) / len(v)))
    return out
