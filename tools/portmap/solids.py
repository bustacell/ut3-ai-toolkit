"""Closed shapes made of flat faces, as volumes store them: turn the faces outwards, find dents, cut into pieces without dents."""
import numpy as np


def facing(v):
    """Normal of a flat face, as long as twice its area."""
    return sum(np.cross(v[i] - v[0], v[i + 1] - v[0]) for i in range(1, len(v) - 1))


def outwards(faces):
    """All faces of a closed shape look outwards. A mirrored brush is turned inside out as a whole, so it is judged as a whole."""
    size = sum(np.dot(v[0], np.cross(v[i], v[i + 1])) for v in faces for i in range(1, len(v) - 1))
    return [v if size > 0 else v[::-1] for v in faces]


def planes(faces):
    """Unit normal and distance of every face that has an area."""
    r = []
    for v in faces:
        n = facing(v)
        k = np.linalg.norm(n)
        if k > 1e-3:
            r.append((n / k, float(v.mean(0) @ n / k)))
    return r


def hollow(faces, eps=1.0):
    """Does the shape have a dent? Then some corner lies in front of one of its faces."""
    p = np.concatenate(faces)
    return any((p @ n).max() - d > eps for n, d in planes(faces))


def cut(faces, n, d, eps=1e-3):
    """The part of a shape without dents that lies behind a plane, closed with a new face. None if nothing is left."""
    out, edge = [], []
    for v in faces:
        s = v @ n - d
        poly = []
        for i in range(len(v)):
            j = (i + 1) % len(v)
            if s[i] <= eps:
                poly.append(v[i])
            if (s[i] < -eps and s[j] > eps) or (s[i] > eps and s[j] < -eps):
                poly.append(v[i] + (v[j] - v[i]) * s[i] / (s[i] - s[j]))
        if len(poly) > 2 and np.linalg.norm(facing(poly := np.array(poly))) > 1e-3:
            on = np.abs(poly @ n - d) < 2 * eps
            if on.all():
                continue                                   # lies in the plane: the new face takes its place
            out.append(poly)
            edge += list(poly[on])
    if len(out) < 3:
        return None
    if len(edge) > 2:
        e = np.array(edge)
        a = np.cross(n, [1, 0, 0] if abs(n[0]) < .9 else [0, 1, 0])
        a /= np.linalg.norm(a)
        b, m = np.cross(n, a), e - e.mean(0)
        e = e[np.argsort(np.arctan2(m @ b, m @ a))]
        e = e[np.linalg.norm(e - np.roll(e, 1, 0), axis=1) > 1e-2]
        if len(e) > 2:
            out.append(e)
    return out


def inside(p, faces):
    """Is the point in the closed shape? Its faces then fill the whole view (solid angles add up to 4 pi)."""
    total = 0.
    for v in faces:
        w = v - p
        k = np.linalg.norm(w, axis=1)
        for i in range(1, len(v) - 1):
            a, b, c = w[0], w[i], w[i + 1]
            x, y, z = k[0], k[i], k[i + 1]
            total += 2 * np.arctan2(a @ np.cross(b, c), x * y * z + (a @ b) * z + (a @ c) * y + (b @ c) * x)
    return abs(total) > 2 * np.pi


def pieces(faces, most=2000):
    """Cut a shape into pieces without dents: UT3's volumes cannot have any. Every piece is again a list of faces."""
    p = np.concatenate(faces)
    lo, hi = p.min(0), p.max(0)
    box = [np.array(q, float) for q in (
        [(lo[0], lo[1], lo[2]), (lo[0], hi[1], lo[2]), (hi[0], hi[1], lo[2]), (hi[0], lo[1], lo[2])],
        [(lo[0], lo[1], hi[2]), (hi[0], lo[1], hi[2]), (hi[0], hi[1], hi[2]), (lo[0], hi[1], hi[2])],
        [(lo[0], lo[1], lo[2]), (hi[0], lo[1], lo[2]), (hi[0], lo[1], hi[2]), (lo[0], lo[1], hi[2])],
        [(lo[0], hi[1], lo[2]), (lo[0], hi[1], hi[2]), (hi[0], hi[1], hi[2]), (hi[0], hi[1], lo[2])],
        [(lo[0], lo[1], lo[2]), (lo[0], lo[1], hi[2]), (lo[0], hi[1], hi[2]), (lo[0], hi[1], lo[2])],
        [(hi[0], lo[1], lo[2]), (hi[0], hi[1], lo[2]), (hi[0], hi[1], hi[2]), (hi[0], lo[1], hi[2])])]
    parts = [box]
    for v, (n, d) in zip([v for v in faces if np.linalg.norm(facing(v)) > 1e-3], planes(faces)):
        new = []
        for q in parts:
            c = np.concatenate(q)
            s = c @ n - d
            touched = s.min() < -.05 and s.max() > .05
            w = v
            for m, k in planes(q) if touched else ():      # only cut where the face itself runs through the piece
                t = w @ m - k
                w = np.array([x for i in range(len(w)) for j in [(i + 1) % len(w)] for x in
                              ([w[i]] if t[i] <= 1e-3 else []) + ([w[i] + (w[j] - w[i]) * t[i] / (t[i] - t[j])] if t[i] * t[j] < 0 else [])])
                if len(w) < 3 or np.linalg.norm(facing(w)) < .1:
                    touched = False
                    break
            new += [x for x in (cut(q, n, d), cut(q, -n, -d)) if x] if touched else [q]
        parts = new
        if len(parts) > most:
            return None
    return [q for q in parts if inside(np.concatenate(q).mean(0), faces)]
