"""How strong every lamp of the old map has to be in UT3.

UT3 bakes light along three slanted directions, so a lamp that only grazes a wall still gives it half of its light, where
UT2003 gave it next to nothing. One strength per lamp can only be a compromise between floors, walls and ceilings. But UT3
has light channels: a lamp can shine on some things only. So the world's surfaces are sorted by the way they look, the
models by the kind of mistake the compromise makes with them, and every such group gets lamps of its own strength.
"""
import numpy as np

# Channels nothing in UT3 uses by itself. Unnamed_1 is taken by the lamps of UT2003 that shine on nothing but marked things.
CHANNELS = [f'Unnamed_{i}' for i in range(2, 7)] + [f'Cinematic_{i}' for i in range(1, 7)] + [f'Gameplay_{i}' for i in range(1, 5)]
SIDES = 6
TINT = 1.3                                    # how far the colour of a group's lamps may leave that of the compromise
HOLD = .05                                   # how much a group's lamps stay with the compromise when it hardly matters


def side_of(n):
    """Which way surfaces look: 0 up, 1 down, 2 to 5 to the sides."""
    n = np.asarray(n, float).reshape(-1, 3)
    way = 2 + np.floor((np.degrees(np.arctan2(n[:, 1], n[:, 0])) + 45) / 90).astype(int) % 4
    return np.where(n[:, 2] > .7, 0, np.where(n[:, 2] < -.7, 1, way))


def fit(A, W, T, usual, low=.3, high=8.0, rounds=400, hold=.02, tint=0):
    """Lamp strengths x (lamps, 3), none negative, for the least W * (A x - T)^2. Lamps the points say little about stay near
    `usual`. A: light of each lamp of strength 1 at each point, T: the light wanted there (points, 3), W: weight of a point."""
    G, g = (A * W[:, None]).T @ A, (A * W[:, None]).T @ T
    keep = (hold * np.diag(G) + 1e-3)[:, None]
    x = usual.copy()
    for _ in range(rounds):
        x *= (g + keep * usual) / np.maximum(G @ x + keep * x, 1e-12)
    x = np.clip(x, usual * low, usual.max(1, keepdims=True) * high)
    if tint:                                                                        # brighter or darker, but the same colour, more or less
        r = x / np.maximum(usual, 1e-9)
        m = x.sum(1, keepdims=True) / np.maximum(usual.sum(1, keepdims=True), 1e-9)
        x = usual * np.clip(r, m / tint, m * tint)
    return x


def sort_models(A, W, T, unit, x, groups, rounds=6):
    """Models that need the same lamps: the group of each model (0 .. groups - 1) and the lamps of each group.
    unit: the model each point belongs to, 0 .. n - 1; model 0 (the ground) stays in group 0."""
    n = int(unit.max()) + 1
    weight = np.maximum(np.bincount(unit, W * T.mean(1), n), 1e-12)
    wrong = np.bincount(unit, W * (A @ x - T).mean(1), n) / weight                  # too bright or too dark, as a share
    order = np.argsort(wrong)
    place = np.empty(n)
    place[order] = (np.cumsum(weight[order]) - weight[order] / 2) / weight.sum()
    group = np.minimum((place * groups).astype(int), groups - 1)
    if groups > 1:                                                                  # group 0: where the compromise fits best
        size = np.array([np.average(np.abs(wrong[group == k]), weights=weight[group == k]) if (group == k).any() else 9 for k in range(groups)])
        group = np.argsort(np.argsort(size))[group]
    lamps = [x] * groups
    for _ in range(rounds):
        group[0] = 0
        lamps = [fit(A[group[unit] == k], W[group[unit] == k], T[group[unit] == k], x, .02, rounds=150, hold=HOLD, tint=TINT) if (group == k).any() else x
                 for k in range(groups)]
        off = np.stack([np.bincount(unit, W * ((A @ y - T) ** 2).sum(1), n) for y in lamps])
        best = off.argmin(0)
        if (best[1:] == group[1:]).all():
            break
        group = best
    group[0] = 0
    return group, lamps


def share(powers, on, effect, most=1000):
    """The lamps of all groups, with as few lamps as it takes: what looks almost the same is shared, and in a map full of
    lamps `almost` means more, until there are at most `most` or two and a half for each old one."""
    for near, dim in ((.2, .0015), (.3, .004), (.5, .01), (.8, .03)):
        out = bundle(powers, on, effect, near, dim)
        if len(out) <= max(most, 2.5 * powers.shape[1]):
            break
    return out


def bundle(powers, on, effect, near, dim):
    """One lamp can shine on several groups when they want about the same of it: [(lamp, [groups], strength)].
    powers: (groups, lamps, 3), on: which are needed (groups, lamps), effect: most light a lamp of strength 1 gives a group."""
    out = []
    for j in range(powers.shape[1]):
        bundles = []
        for g in sorted(np.flatnonzero(on[:, j]), key=lambda g: -effect[g, j] * powers[g, j].max()):
            p = powers[g, j]
            for b in bundles:
                gap = np.abs(p - b[1]).max()
                if gap <= near * p.max() or gap * effect[g, j] <= dim:
                    b[0].append(int(g))
                    break
            else:
                bundles.append(([int(g)], p))
        out += [(j, sorted(g), p) for g, p in bundles]
    return out
