"""Which lamps can a point see? Straight lines against all triangles of a level, for many lines at once."""
import numpy as np

WIDE, LEAF = 8, 8


def spread(x):
    """The lowest ten bits of whole numbers with two free places behind each."""
    x = (x | (x << 16)) & 0x030000FF
    x = (x | (x << 8)) & 0x0300F00F
    x = (x | (x << 4)) & 0x030C30C3
    return (x | (x << 2)) & 0x09249249


class Shade:
    """tri: (n, 3, 3). Triangles are sorted so that neighbours stay together, then boxed in groups, and the boxes in groups."""

    def __init__(self, tri):
        tri = np.asarray(tri, np.float32).reshape(-1, 3, 3)
        mid = tri.mean(1)
        lo, hi = (mid.min(0), mid.max(0)) if len(mid) else (np.zeros(3), np.ones(3))
        q = ((mid - lo) / np.maximum(hi - lo, 1e-3) * 1023).astype(np.int64)
        tri = tri[np.argsort(spread(q[:, 0]) | spread(q[:, 1]) << 1 | spread(q[:, 2]) << 2, kind='stable')]
        self.a, self.e, self.f = tri[:, 0], tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
        self.levels = [self.pack(tri.min(1), tri.max(1), LEAF)] if len(tri) else []
        while self.levels and len(self.levels[-1][0]) > WIDE:
            self.levels.append(self.pack(*self.levels[-1], WIDE))

    @staticmethod
    def pack(lo, hi, k):
        at = np.arange(0, len(lo), k)
        return np.minimum.reduceat(lo, at) - .01, np.maximum.reduceat(hi, at) + .01

    def blocked(self, a, b, part=40000):
        """For every line from a to b (n, 3): is there something in between?"""
        a, b = np.asarray(a, np.float32), np.asarray(b, np.float32)
        out = np.zeros(len(a), bool)
        if self.levels:
            for i in range(0, len(a), part):
                out[i:i + part] = self._blocked(a[i:i + part], b[i:i + part])
        return out

    def _blocked(self, a, b):
        d = b - a
        with np.errstate(divide='ignore'):
            inv = 1 / np.where(np.abs(d) < 1e-6, 1e-6, d)
        hit = np.zeros(len(a), bool)
        top = len(self.levels[-1][0])
        ray, box = np.repeat(np.arange(len(a)), top), np.tile(np.arange(top), len(a))
        for depth in range(len(self.levels) - 1, -1, -1):
            lo, hi = self.levels[depth]
            t0, t1 = (lo[box] - a[ray]) * inv[ray], (hi[box] - a[ray]) * inv[ray]
            near, far = np.minimum(t0, t1).max(1), np.maximum(t0, t1).min(1)
            k = (near <= far) & (far >= 0) & (near <= 1)
            ray, box = ray[k], box[k]
            size, below = (WIDE, len(self.levels[depth - 1][0])) if depth else (LEAF, len(self.a))
            ray, box = np.repeat(ray, size), (box[:, None] * size + np.arange(size)).reshape(-1)
            k = box < below
            ray, box = ray[k], box[k]
        for i in range(0, len(ray), 2000000):                      # what is left are single triangles
            r, t = ray[i:i + 2000000], box[i:i + 2000000]
            r, t = r[~hit[r]], t[~hit[r]]
            e, f, D = self.e[t], self.f[t], d[r]
            p = np.cross(D, f)
            det = (e * p).sum(1)
            det = np.where(np.abs(det) < 1e-9, np.inf, det)
            s = a[r] - self.a[t]
            u = (s * p).sum(1) / det
            q = np.cross(s, e)
            v, w = (D * q).sum(1) / det, (f * q).sum(1) / det
            hit[r[(u >= 0) & (v >= 0) & (u + v <= 1) & (w > 1e-4) & (w < 1 - 1e-4)]] = True
        return hit
