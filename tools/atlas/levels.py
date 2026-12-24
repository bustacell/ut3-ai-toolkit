# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
"""Level split and floor filters of the map atlases, independent of the file format: they work on the atlas JSON's
floors, movers and marks (positions of items and navigation points). The level split and the island filter are the
same as in the UT99 toolkit's atlas."""

def split_levels(floors, cuts=None, bin_size=32.0, min_gap=96.0, min_share=0.004, max_levels=6):
    """Height bands of a map. cuts = explicit cut heights. Otherwise:
    1. floor area per height bin; a stretch of at least min_gap without floor area separates two height clusters
       (ramps and stairs fill such gaps, so levels joined by ramps stay one cluster),
    2. clusters with less than min_share of the floor area join the cluster below,
    3. a cut between two clusters stays only where floors really stack: some floor area above the cut lies over
       floor area below it, seen from the top. Without stacking one plan shows everything.
    At most max_levels levels; the smallest-overlap cuts go first."""
    zs = [f['z'] for f in floors]
    if not zs:
        return [dict(name='Level 1', z0=-1e9, z1=1e9)]
    if cuts is None:
        cuts = auto_cuts(floors, bin_size, min_gap, min_share, max_levels)
    edges = [-1e9] + sorted(cuts) + [1e9]
    return [dict(name=f'Level {i + 1}', z0=edges[i], z1=edges[i + 1]) for i in range(len(edges) - 1)]


def union(polys):
    """Union of polygons. Thousands of almost touching edges can make GEOS give up ("Ring edge missing"): then once
    more on a 0.01 unit grid, which is far finer than anything the level split looks at."""
    import shapely
    try:
        return shapely.union_all(polys)
    except shapely.errors.GEOSException:
        return shapely.union_all(polys, grid_size=0.01)


def auto_cuts(floors, bin_size, min_gap, min_share, max_levels):
    from shapely.geometry import Polygon
    polys = []
    for f in floors:
        try:
            pg = Polygon([(x, y) for x, y, _ in f['v']]).buffer(0)
        except Exception:
            continue
        if pg.area > 1:
            polys.append((f['z'], pg))
    if not polys:
        return []
    total = sum(pg.area for _, pg in polys)
    lo = min(z for z, _ in polys)
    nb = int((max(z for z, _ in polys) - lo) / bin_size) + 1
    hist = [0.0] * nb
    for z, pg in polys:
        hist[int((z - lo) / bin_size)] += pg.area
    empty = [h < 1e-4 * total for h in hist]
    # clusters = runs of bins separated by >= min_gap of empty bins
    need = max(1, int(round(min_gap / bin_size)))
    clusters, cur, run = [], [0, 0], 0
    for i in range(nb):
        if empty[i]:
            run += 1
            continue
        if run >= need and i > 0:
            clusters.append((cur[0], cur[1]))
            cur = [i, i]
        cur[1] = i
        run = 0
    clusters.append((cur[0], cur[1]))
    # merge small clusters into the one below (the lowest into the one above)
    def area(c):
        return sum(hist[c[0]:c[1] + 1])
    changed = True
    while changed and len(clusters) > 1:
        changed = False
        for k, c in enumerate(clusters):
            if area(c) < min_share * total:
                if k == 0:
                    clusters[1] = (c[0], clusters[1][1])
                else:
                    clusters[k - 1] = (clusters[k - 1][0], c[1])
                del clusters[k]
                changed = True
                break
    # candidate cuts between clusters, kept where floors stack
    cands = []
    for c0, c1 in zip(clusters, clusters[1:]):
        z = lo + ((c0[1] + 1 + c1[0]) / 2.0) * bin_size
        below = union([pg for zz, pg in polys if zz < z])
        above = union([pg for zz, pg in polys if zz >= z and zz < lo + (c1[1] + 1) * bin_size])
        ov = below.intersection(above).area if not below.is_empty and not above.is_empty else 0.0
        # real stacking: a good part of the upper floors lies over lower ones, and that is a sizeable area
        # (crate tops and small ledges over a floor are not a level of their own)
        if ov > 0.5 * above.area and ov > 0.006 * total:
            cands.append((ov, z))
    cands.sort(reverse=True)
    return sorted(z for _, z in cands[:max_levels - 1])


def playable_floors(floors, marks, reach=320.0, zreach=400.0, blockers=()):
    """Drop floor islands nobody plays on (skybox floors, closed-off build leftovers): connected groups of floor
    polygons (touching, or a step apart) that have no item, start or navigation point near them."""
    from shapely.geometry import Point, Polygon
    from shapely.strtree import STRtree
    geoms = []
    for f in floors:
        try:
            g = Polygon([(x, y) for x, y, _ in f['v']]).buffer(24)
            for foot, z0, z1 in blockers:      # invisible walls keep the rooms on both sides apart
                if z0 <= f['z'] + 64 and z1 >= f['z'] + 48 and g.intersects(foot):
                    g = g.difference(foot.buffer(26))  # the same margin as the floor buffer
            geoms.append(g)
        except Exception:
            geoms.append(Polygon())
    tree = STRtree(geoms)
    parent = list(range(len(floors)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, g in enumerate(geoms):
        if g.is_empty:
            continue
        for j in tree.query(g):
            j = int(j)
            if j > i and abs(floors[i]['z'] - floors[j]['z']) < 260 and g.intersects(geoms[j]):
                parent[find(i)] = find(j)
    keep_roots = set()
    for m in marks:
        pt = Point(m[0], m[1]).buffer(reach)
        for j in tree.query(pt):
            j = int(j)
            if abs(floors[j]['z'] - m[2]) < zreach and geoms[j].intersects(pt):
                keep_roots.add(find(j))
    if not keep_roots:
        return floors
    return [f for i, f in enumerate(floors) if find(i) in keep_roots]


def cut_blockers(floors, blockers):
    """Cut wall-blocker footprints out of the floors they stand on (blocker bottom near the floor, covering standing
    height), so rooms closed off by invisible walls become separate islands; playable_floors then drops the ones
    without items or navigation points."""
    if not blockers:
        return floors
    from shapely.geometry import Polygon
    out = []
    for f in floors:
        hits = [b for b in blockers if b[1] <= f['z'] + 64 and b[2] >= f['z'] + 48]
        if not hits:
            out.append(f)
            continue
        pg = Polygon([(x, y) for x, y, _ in f['v']])
        cut = [b[0] for b in hits if pg.intersects(b[0])]
        if not cut or not pg.is_valid:
            out.append(f)
            continue
        rest = pg
        for c in cut:
            rest = rest.difference(c)
        # height of the new vertices from the face's plane
        (x0, y0, z0), (x1, y1, z1), (x2, y2, z2) = f['v'][0], f['v'][1], f['v'][2]
        ux, uy, uz, vx, vy, vz = x1 - x0, y1 - y0, z1 - z0, x2 - x0, y2 - y0, z2 - z0
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx

        def zat(x, y):
            return z0 - (nx * (x - x0) + ny * (y - y0)) / nz if abs(nz) > 1e-9 else f['z']
        for g in (rest.geoms if hasattr(rest, 'geoms') else [rest]):
            if g.geom_type == 'Polygon' and g.area > 16:
                v = [[x, y, zat(x, y)] for x, y in list(g.exterior.coords)[:-1]]
                out.append(dict(f, v=v))
    return out


def parked_scenery(movers, marks, reach=900.0, below=48.0, above=420.0):
    """Movers without position keyframes never travel: they are scenery (CTF-Maul: ships turning high above the
    map). Keep one only if some item or navigation point stands on or near it, like standable() does for mesh
    floors."""
    from shapely.geometry import Point, Polygon
    keep, gone = [], []
    for mv in movers:
        # rotating movers count as parked too (CTF-Maul's ships turn in place); a swinging door has marks next to it
        z0 = mv.pop('_z0', mv['z'])
        if mv['travel'] or mv['lift']:
            keep.append(mv)
            continue
        try:
            geom = Polygon([(p[0], p[1]) for p in mv['poly']]).buffer(0)
        except Exception:  # noqa: BLE001
            keep.append(mv)
            continue
        # anyone from just below its bottom to a jump above its top counts (doors stand on the floor next to marks)
        z1 = mv['z']
        if any(z0 - below <= m[2] <= z1 + above and geom.distance(Point(m[0], m[1])) <= reach for m in marks):
            keep.append(mv)
        else:
            gone.append(mv['name'])
    return keep, gone


def standable(floors, marks, reach=900.0, below=48.0, above=420.0):
    """Static mesh and terrain faces count as floor only where the bots or items say people stand: some navigation
    point or item within `reach` (horizontally) whose height is between just below the face and a jump above it.
    This drops the tops of ceiling beams, trusses, lamps and pipes, which touch the walls and so are not separate
    islands. BSP floors are kept as they are (the level's own rooms)."""
    from shapely.geometry import Point
    from shapely.strtree import STRtree
    if not marks:
        for f in floors:
            f.pop('tq', None)
        return floors
    pts = [Point(m[0], m[1]) for m in marks]
    tree = STRtree(pts)
    out = []
    terrain, seeds = [], set()
    for f in floors:
        # BSP faces are big polygons (a whole room floor): measure from the polygon, not its centre, and reach
        # further, since UT2003/UT2004 maps place fewer path nodes in BSP rooms than around mesh clutter
        bsp = f.get('src') == 'bsp'
        # open terrain (Onslaught) has path nodes thousands of units apart
        r = reach * (1.5 if bsp else 3.5 if f.get('src') == 'terrain' else 1.0)
        if bsp:
            from shapely.geometry import Polygon
            try:
                geom = Polygon([(p[0], p[1]) for p in f['v']]).buffer(0)
            except Exception:  # noqa: BLE001
                out.append(f)
                continue
        else:
            geom = Point(sum(p[0] for p in f['v']) / len(f['v']), sum(p[1] for p in f['v']) / len(f['v']))
        z = f['z']
        if f.get('src') == 'terrain':
            # terrain: a candidate if some mark within the long reach stands at its height; a seed if one stands
            # within the normal reach. Kept are the candidates that walkable terrain joins to a seed (below)
            ok = [geom.distance(pts[int(j)]) for j in tree.query(geom.buffer(r))
                  if z - below <= marks[int(j)][2] <= z + above]
            ok = [d for d in ok if d <= r]
            if ok:
                terrain.append(f)
                if min(ok) <= reach:
                    seeds.add(f['tq'])
            continue
        for j in tree.query(geom.buffer(r)):
            m = marks[int(j)]
            if z - below <= m[2] <= z + above and geom.distance(pts[int(j)]) <= r:
                out.append(f)
                break
    out += walkable_terrain(terrain, seeds)
    return out


def walkable_terrain(terrain, seeds):
    """Terrain quads joined to a seed quad (someone stands near it) through neighbouring candidate quads. Cliffs
    steeper than 45 degrees and holes are no quads at all, so hills outside the arena that only a raised perch
    looks at (DM-TokaraForest) stay out, while long walkable slopes between items (AS-Glacier) stay in."""
    have = {}
    for f in terrain:
        have.setdefault(f['tq'], []).append(f)
    todo = [t for t in seeds if t in have]
    seen = set(todo)
    while todo:
        name, i, j = todo.pop()
        for n in ((name, i + 1, j), (name, i - 1, j), (name, i, j + 1), (name, i, j - 1)):
            if n in have and n not in seen:
                seen.add(n)
                todo.append(n)
    out = []
    for t in seen:
        for f in have[t]:
            f.pop('tq', None)
            out.append(f)
    return out


def link_teleporters(things):
    by_tag = {}
    for t in things:
        if t['cat'] == 'teleporter' and t.get('tag'):
            by_tag.setdefault(t['tag'].lower(), t)
    for t in things:
        if t['cat'] != 'teleporter':
            continue
        url = (t.get('url') or '').strip()
        if url and '#' not in url and '/' not in url:
            dest = by_tag.get(url.lower())
            if dest is not None and dest is not t:
                t['dest'] = dest['loc']
