"""Static meshes for UT3 without the editor's import: UT2003 triangles as they are, plus what UT3 needs and UT2003 does not
have: a second UV set without overlaps for the baked light, and smoothing groups that repeat the original shading.

UT3 stores a mesh twice: raw triangles and the finished buffers. Only the raw triangles are written here, with an old
version number, so UT3 builds the rest itself when it loads the mesh.
"""
import struct

import numpy as np

from upk import Bool, Int, Obj, bulk  # noqa: F401  (Obj: for callers)

RAW = np.dtype([('v', '<f4', (3, 3)), ('uv', '<f4', (3, 8, 2)), ('col', 'u1', (3, 4)), ('mat', '<i4'), ('smooth', '<u4'),
                ('nuv', '<i4')])
assert RAW.itemsize == 252


def weld(p, eps=0.05):
    """Index of the shared position of every point."""
    return np.unique(np.round(p / eps).astype(np.int64), axis=0, return_inverse=True)[1].reshape(-1)


def face_normals(v):
    n = np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0])
    ln = np.linalg.norm(n, axis=1)
    return n / np.maximum(ln, 1e-9)[:, None], ln / 2


def neighbours(key):
    """{triangle: [(other triangle, corner pair here, corner pair there)]} over shared edges. key: (m, 3) welded corners."""
    edges = {}
    for t, (a, b, c) in enumerate(key.tolist()):
        for i, (x, y) in enumerate(((a, b), (b, c), (c, a))):
            edges.setdefault((x, y) if x < y else (y, x), []).append((t, i))
    out = [[] for _ in range(len(key))]
    for ts in edges.values():
        if 1 < len(ts) <= 6:
            for t, i in ts:
                out[t] += [(u, i, j) for u, j in ts if u != t]
    return out


def smoothing(key, nrm, near):
    """Smoothing mask per triangle: triangles share a bit where the original normals run through their common edge."""
    m = len(key)
    patch = np.full(m, -1)
    n = 0
    for s in range(m):
        if patch[s] >= 0:
            continue
        patch[s], todo = n, [s]
        while todo:
            t = todo.pop()
            for u, i, j in near[t]:
                if patch[u] >= 0:
                    continue
                a, b = (i, (i + 1) % 3), (j, (j + 1) % 3)
                if key[t][a[0]] != key[u][b[0]]:
                    b = b[::-1]
                if nrm[t][a[0]] @ nrm[u][b[0]] > .97 and nrm[t][a[1]] @ nrm[u][b[1]] > .97:
                    patch[u] = n
                    todo.append(u)
        n += 1
    touch = {}
    for t in range(m):
        for k in key[t]:
            touch.setdefault(int(k), set()).add(int(patch[t]))
    adj = [set() for _ in range(n)]
    for s in touch.values():
        if len(s) > 1:
            for a in s:
                adj[a] |= s
    bit = np.zeros(n, int)
    for a in range(n):
        used = {int(bit[b]) for b in adj[a] if b < a}
        bit[a] = next((i for i in range(32) if i not in used), a % 32)
    return (1 << bit[patch]).astype(np.uint32)


def charts(v, key, near, limit=0.62):
    """Chart number per triangle: connected triangles that face roughly the same way."""
    n, area = face_normals(v)
    chart = np.full(len(v), -1)
    seeds = []
    for s in np.argsort(-area):
        if chart[s] >= 0:
            continue
        c, axis = len(seeds), n[s]
        seeds.append(axis)
        chart[s], todo = c, [s]
        while todo:
            for u, _, _ in near[todo.pop()]:
                if chart[u] < 0 and n[u] @ axis > limit:
                    chart[u] = c
                    todo.append(u)
    return chart, np.array(seeds)


def pack(sizes, side, pad):
    """Shelf packing of rectangles (w, h) into side x side: positions, or None when they do not fit."""
    order = np.lexsort((-sizes[:, 0], -sizes[:, 1]))
    pos = np.zeros_like(sizes)
    x, y, row = pad, pad, 0.0
    for i in order:
        w, h = sizes[i]
        if w + 2 * pad > side:
            return None
        if x + w + pad > side:
            x, y, row = pad, y + row + pad, 0.0
        if y + h + pad > side:
            return None
        pos[i] = x, y
        x += w + pad
        row = max(row, h)
    return pos


def unwrap(v, key, near, side, pad=2.0, least=2.0):
    """((m, 3, 2) light map coordinates in 0..1 for a side x side light map, pixels per unit). No chart gets smaller than
    `least` pixels: the light builder leaves a face without a pixel of its own black."""
    chart, axes = charts(v, key, near)
    uv = np.zeros((len(v), 3, 2))
    count = len(axes)
    size = np.zeros((count, 2))
    order = np.argsort(chart, kind='stable')
    cuts = np.searchsorted(chart[order], np.arange(count + 1))
    for c in range(count):
        t = order[cuts[c]:cuts[c + 1]]
        p, axis = v[t], axes[c]
        e = np.concatenate([p[:, 1] - p[:, 0], p[:, 2] - p[:, 1], p[:, 0] - p[:, 2]])
        e -= np.outer(e @ axis, axis)
        d = e[np.argmax((e * e).sum(1))]
        ln = np.linalg.norm(d)
        d = d / ln if ln > 1e-6 else np.array([1.0, 0, 0])
        q = np.stack([p @ d, p @ np.cross(axis, d)], 2)
        q -= q.reshape(-1, 2).min(0)
        size[c] = q.reshape(-1, 2).max(0)
        if size[c][1] > size[c][0]:
            q, size[c] = q[:, :, ::-1], size[c][::-1]
        uv[t] = q
    lo, hi, best = 0.0, (side - 2 * pad) / max(1e-6, size[:, 0].max()), None
    pos = pack(np.maximum(size * hi, least), side, pad)
    if pos is not None:
        best = (hi, pos)
    else:
        for _ in range(16):
            k = (lo + hi) / 2
            pos = pack(np.maximum(size * k, least), side, pad)
            if pos is None:
                hi = k
            else:
                lo, best = k, (k, pos)
    if best is None:
        return None
    k, pos = best
    fit = np.maximum(size * k, least) / np.maximum(size, 1e-6)
    return (uv * fit[chart][:, None] + pos[chart][:, None]) / side, k


def light_side(area, texel, top=512, low=16):
    """Light map size (power of two) for a surface area at `texel` units per light map pixel."""
    want = (area * 1.7) ** 0.5 / texel
    side = low
    while side < want and side < top:
        side *= 2
    return side


class Meshes:
    draft = False                                          # coarse light maps, for quick test builds
    def __init__(self, up, mat_pkg, mats_of=None):
        self.up, self.mat_pkg = up, mat_pkg
        self.mats_of = {} if mats_of is None else mats_of          # mesh name -> its material names
        self.stats = dict(tris=0, meshes=0, texels=0)

    def add(self, name, v, uvs, mat, materials, nrm=None, texel=0, collide=True, slots=None, precise=False, top=512):
        """v: (m, 3, 3) triangles in UT2003's order; uvs: list of (m, 3, 2); mat: slot per triangle; materials: names per
        slot; nrm: (m, 3, 3) corner normals; texel: units per light map pixel, 0 = light per vertex; collide: triangles
        stop players."""
        v = np.asarray(v, float)
        keep = face_normals(v)[1] > 1e-3
        v, mat = v[keep], np.asarray(mat, int)[keep]
        uvs = [np.asarray(u, float)[keep] for u in uvs][:3] or [np.zeros((len(v), 3, 2))]
        if not len(v):
            return None
        key = weld(v.reshape(-1, 3)).reshape(-1, 3)
        near = neighbours(key)
        raw = np.zeros(len(v), RAW)
        raw['v'], raw['mat'], raw['col'] = v, mat, 255
        raw['smooth'] = smoothing(key, np.asarray(nrm, float)[keep], near) if nrm is not None else 1
        area = face_normals(v)[1].sum()
        side = light_side(area, texel * (4 if self.draft else 1), top) if texel else 0
        got = unwrap(v, key, near, side) if side else None
        # many small faces waste space on their borders: grow until the light is about as fine as asked for
        while side and side < max(top, 1024 if got is None else 0) and (got is None or got[1] * texel < .6):
            side *= 2
            got = unwrap(v, key, near, side)
        lm = got[0] if got else None
        if lm is None:
            side = 0
        for i, u in enumerate(uvs):
            raw['uv'][:, :, i] = u
        if side:
            raw['uv'][:, :, len(uvs)] = lm
        raw['nuv'] = len(uvs) + (1 if side else 0)
        p = [('LightMapResolution', Int(side)), ('LightMapCoordinateIndex', Int(len(uvs) if side else 0)),
             ('UseSimpleBoxCollision', Bool(False)), ('UseSimpleLineCollision', Bool(False)),
             ('UseSimpleRigidBodyCollision', Bool(False))]
        if precise:
            p.append(('UseFullPrecisionUVs', Bool(True)))
        refs = [self.up.imp('Material', f'{self.mat_pkg}.{m}') if m else 0 for m in materials]
        hit = slots or [True] * len(refs)
        self.stats['tris'] += len(v)
        self.stats['meshes'] += 1
        self.mats_of[name] = list(materials)
        self.stats['texels'] += side * side
        return self.up.add('StaticMesh', name, p, lambda off: native(raw, refs, hit, off))


def native(raw, refs, hit, off):
    p = raw['v'].reshape(-1, 3)
    lo, hi = p.min(0), p.max(0)
    mid, half = (lo + hi) / 2, (hi - lo) / 2
    o = bytearray(struct.pack('<7f', *mid, *half, float(np.linalg.norm(p - mid, axis=1).max())))
    o += struct.pack('<i', 0)                                   # no simple collision
    o += struct.pack('<4i', 0x20, 0, 8, 0)                      # collision tree: built by UT3
    o += struct.pack('<2i', 0, 1)                               # version 0 = rebuild, one level of detail
    data = raw.tobytes()
    o += struct.pack('<iiii', 0, len(raw), len(data), off + len(o) + 16) + data
    o += struct.pack('<i', len(refs))
    for i, (r, c) in enumerate(zip(refs, hit)):
        o += struct.pack('<9i', r, 1 if c else 0, 1 if c else 0, 1, 0, 0, 0, 0, i)
    o += struct.pack('<4i', 12, 0, 12, 0)                       # positions
    o += struct.pack('<6i', 1, 16, 0, 0, 16, 0)                 # tangents, UVs
    o += struct.pack('<4i', 4, 0, 4, 0)                         # shadow volume
    o += struct.pack('<i', 0)
    o += struct.pack('<4i', 2, 0, 2, 0)                         # triangles, wireframe
    o += struct.pack('<2i', 16, 0) + struct.pack('<i', 0)       # edges, double sided flags
    o += struct.pack('<5i', 1, 0, 0, 0, 0)
    return bytes(o)
