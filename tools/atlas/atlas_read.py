r"""Read everything a map atlas needs from a UT3 map (.ut3): walkable floors (BSP, static mesh collision, terrain,
blocking volumes people stand on), walls, items, spawns, flags, Warfare nodes and links, vehicles, teleporters, jump
pads, lifts, and the bots' path network. Writes one JSON file in the same format as the other UT AI toolkits' atlases,
so the same drawing code and website use it.

  python tools\atlas\atlas_read.py DM-Deck out\DM-Deck.atlas.json [--levels auto|z1,z2,...]

Floors: faces whose normal points up by at least FLOOR_NZ (45 degrees). Static meshes count with their collision
shapes, not their looks (ue3geo.py), and only if the actor and its component block players.
Lifts: InterpActors moved by Matinee; those a LiftCenter names (MyLift) are lifts for sure.
Power cores: the map does not say which team starts at which core (the game decides, and sides can swap between
rounds). Here the first core in the map is red, the second blue.
"""
import argparse
import functools
import json
import math
import os
import re
import struct
import sys
from pathlib import Path

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))  # tools folder: toolkit.py
import toolkit  # noqa: E402
sys.path.insert(0, HERE)
import map_info  # noqa: E402
import ue3geo as geo  # noqa: E402
import ue3pkg  # noqa: E402
from levels import cut_blockers, link_teleporters, playable_floors, split_levels, standable  # noqa: E402
from sight import visible_floors  # noqa: E402
from ue3dump import find_package, kind_of  # noqa: E402

FLOOR_NZ = 0.70
MIN_AREA = 64.0
MAX_MOVER_SPAN = 6000.0   # no door or lift is this wide
HAZARD_WORDS = ('lava', 'magma')
VEHICLE_NAMES = {'ShieldedTurret_Rocket': 'ROCKET TURRET', 'ShieldedTurret_Stinger': 'STINGER TURRET',
                 'StealthBenderGold': 'STEALTHBENDER'}
BAD = (ue3pkg.UE3Error, struct.error, IndexError, ValueError)


def short_class(name):
    """'UTGameContent.UTWeap_BioRifle_Content' -> 'BioRifle'."""
    n = name.rsplit('.', 1)[-1]
    n = re.sub(r'^(UTWeap|UTPickupFactory|UTArmorPickup|UTVehicleFactory|UTAmmo|UTDeployable|UT)_?', '', n)
    return re.sub(r'_Content$', '', n)


def yaw_of(props):
    """Yaw in Unreal units, 0..65535."""
    return int(geo.vec(props, 'Rotation', (0, 0, 0))[1]) % 65536


@functools.lru_cache(maxsize=2)
def package_files(root):
    """{package name in lower case: path} of every .upk and .u under CookedPC."""
    cooked = Path(root) / 'UTGame' / 'CookedPC'
    return {f.stem.lower(): f for ext in ('*.u', '*.upk') for f in cooked.rglob(ext)}


class Reader:
    """Cached properties, meshes and placements of one map."""

    def __init__(self, path, root=None):
        self.pkg = ue3pkg.Package.open(path)
        self.root, self._others = root, {}
        self._props, self._mesh, self.bad_meshes = {}, {}, set()

    def props(self, ref):
        if not isinstance(ref, int) or ref <= 0:
            return {}
        if ref not in self._props:
            try:
                self._props[ref] = self.pkg.properties(self.pkg.exports[ref - 1])
            except BAD:
                self._props[ref] = {}
        return self._props[ref]

    def mesh(self, ref):
        if ref not in self._mesh:
            out = None
            try:
                if isinstance(ref, int) and ref > 0:
                    out = geo.read_static_mesh(self.pkg, self.pkg.exports[ref - 1])
                elif isinstance(ref, int) and ref < 0:
                    out = self.imported_mesh(self.pkg.obj_path(ref))
            except BAD as ex:
                self.bad_meshes.add(f'{self.pkg.obj_path(ref)} ({ex})')
            self._mesh[ref] = out
        return self._mesh[ref]

    def imported_mesh(self, path):
        """A mesh that stays in its own package ('UN_SimpleMeshes.TexPropCube_Dup') instead of being cooked into the
        map."""
        name, _, rest = path.partition('.')
        if name not in self._others:
            files = package_files(str(self.root)) if self.root else {}
            f = files.get(name.lower())
            other = ue3pkg.Package.open(f) if f else None
            self._others[name] = (other, {other.obj_path(e.index).lower(): e for e in other.exports
                                          if e.class_name == 'StaticMesh'} if other else {})
        other, meshes = self._others[name]
        e = meshes.get(rest.lower()) or meshes.get(path.lower())
        if e is None:
            raise ue3pkg.UE3Error('mesh not found' if other else 'package file not found')
        return geo.read_static_mesh(other, e)

    def placed(self, props):
        """(world collision triangles, world bounds corners) of an actor's StaticMeshComponent; triangles is empty
        when players pass through it. None without a mesh."""
        comp = self.props(geo.val(props, 'StaticMeshComponent', 0))
        mesh = self.mesh(geo.val(comp, 'StaticMesh', 0))
        if not mesh:
            return None
        M, T = geo.component_matrix(comp, geo.actor_matrix(props))
        o, x = mesh['bounds']
        corners = np.array([o + x * (a, b, c) for a in (-1, 1) for b in (-1, 1) for c in (-1, 1)]) @ M + T
        tris = mesh['tris']
        if any(geo.val(comp, k, True) is False for k in ('CollideActors', 'BlockActors', 'BlockNonZeroExtent')):
            tris = tris[:0]
        tris = tris @ M + T
        if np.linalg.det(M) < 0:
            tris = tris[:, [0, 2, 1]]
        return tris, corners


def add_faces(tris, floors, walls, src):
    """Sort triangles into floors and walls by their normal."""
    if not len(tris):
        return
    n, area = geo.normals(tris)
    up = (n[:, 2] >= FLOOR_NZ) & (area >= MIN_AREA)
    side = (np.abs(n[:, 2]) < FLOOR_NZ) & (area >= MIN_AREA * 4)
    for t, nz in zip(np.round(tris[up], 1), n[up, 2]):
        floors.append(dict(v=t.tolist(), z=float(t[:, 2].mean()), slope=round(1.0 - float(nz), 3), src=src))
    for t in np.round(tris[side], 1):
        walls.append(dict(v=t.tolist()))


def add_bsp(rd, floors, walls, solids):
    e = geo.level_model(rd.pkg)
    if e is None:
        return 0
    k = 0
    for pts, n, flags, mat in geo.read_model(rd.pkg, e):
        if flags & (geo.PF_PORTAL | geo.PF_NOTSOLID):
            continue   # surfaces that are only invisible (RemoveSurfaceMaterial) still carry players
        name = rd.pkg.obj_path(mat).lower() if mat else ''
        solids.append(np.stack([np.stack([pts[0], pts[i], pts[i + 1]]) for i in range(1, len(pts) - 1)]))
        v = np.round(pts, 1).tolist()
        if n[2] >= FLOOR_NZ:
            if any(w in name for w in HAZARD_WORDS):
                continue   # a lava lake is not a floor
            floors.append(dict(v=v, z=float(pts[:, 2].mean()), slope=round(1.0 - float(n[2]), 3), src='bsp'))
            k += 1
        elif abs(n[2]) < FLOOR_NZ:
            walls.append(dict(v=v))
    return k


def add_terrain(rd, e, floors):
    """Quads of a Terrain actor that are shown and not steeper than 45 degrees."""
    P, shown = geo.read_terrain(rd.pkg, e)
    a, b, c, d = P[:-1, :-1], P[:-1, 1:], P[1:, 1:], P[1:, :-1]
    n = np.cross(c - a, d - b)
    nz = np.abs(n[..., 2]) / np.maximum(np.linalg.norm(n, axis=-1), 1e-9)
    q = np.round(np.stack([a, b, c, d], axis=2), 1)
    k = 0
    for j, i in zip(*np.nonzero(shown & (nz >= FLOOR_NZ))):
        v = q[j, i]
        floors.append(dict(v=v.tolist(), z=float(v[:, 2].mean()), slope=round(1.0 - float(nz[j, i]), 3),
                           src='terrain', tq=(e.name, int(i), int(j))))
        k += 1
    return k


def volume_shapes(rd, props):
    """World triangles of each convex part of a volume's brush: its cached collision hulls, else its bounding box."""
    M, T = geo.actor_matrix(props)
    parts = []
    comp = rd.props(geo.val(props, 'BrushComponent', 0))
    if 'BrushAggGeom' in comp:
        parts = geo.agg_shapes(rd.pkg, comp['BrushAggGeom'])
    if not parts:
        b = geo.model_bounds(rd.pkg, geo.val(props, 'Brush', 0))
        if b is None:
            return []
        V = np.array([[x, y, z] for x in (b[0][0], b[1][0]) for y in (b[0][1], b[1][1]) for z in (b[0][2], b[1][2])])
        parts = [geo.outward(V, geo.BOX_TRIS)]
    parts = [t @ M + T for t in parts]
    return [t[:, [0, 2, 1]] for t in parts] if np.linalg.det(M) < 0 else parts


def carries(tris, marks):
    """True if one of the marks (n, 3) stands on an upward face of this shape."""
    lo, hi = tris.reshape(-1, 3).min(0), tris.reshape(-1, 3).max(0)
    near = marks[((marks[:, :2] >= lo[:2]) & (marks[:, :2] <= hi[:2])).all(1)
                 & (marks[:, 2] >= lo[2]) & (marks[:, 2] <= hi[2] + 130)]
    if not len(near):
        return False
    n, area = geo.normals(tris)
    for t, m in zip(tris[(n[:, 2] >= FLOOR_NZ) & (area >= MIN_AREA)], n[(n[:, 2] >= FLOOR_NZ) & (area >= MIN_AREA)]):
        e, f, d = t[1, :2] - t[0, :2], t[2, :2] - t[0, :2], near[:, :2] - t[0, :2]
        det = e[0] * f[1] - e[1] * f[0]
        u, v = (d[:, 0] * f[1] - d[:, 1] * f[0]) / det, (e[0] * d[:, 1] - e[1] * d[:, 0]) / det
        h = near[:, 2] - (t[0, 2] - (m[0] * d[:, 0] + m[1] * d[:, 1]) / m[2])
        if ((u >= 0) & (v >= 0) & (u + v <= 1) & (h >= 0) & (h <= 130)).any():
            return True
    return False


def wall_blocker(tris):
    """Footprint, z0, z1 of a blocking volume's part that is an invisible wall: at most 96 uu thin, at least 96 uu
    high. (Part by part, because a volume around a door frame is open in the middle.)"""
    from shapely.geometry import MultiPoint
    P = tris.reshape(-1, 3)
    z0, z1 = float(P[:, 2].min()), float(P[:, 2].max())
    foot = MultiPoint(P[:, :2].tolist()).convex_hull
    if foot.geom_type != 'Polygon' or z1 - z0 < 96:
        return None
    c = list(foot.minimum_rotated_rectangle.exterior.coords)
    return None if min(math.dist(c[i], c[i + 1]) for i in range(2)) > 96 else (foot, z0, z1)


def mover(rd, e, props, moves, lifts):
    """Atlas entry of an InterpActor that a Matinee moves (or that rides on one that does), or None."""
    from shapely.geometry import MultiPoint
    ref, p, seen = e.index, props, set()
    while ref not in moves and ref not in lifts and ref not in seen:
        seen.add(ref)
        ref = geo.val(p, 'Base', 0)
        if not isinstance(ref, int) or ref <= 0 or rd.pkg.exports[ref - 1].class_name != 'InterpActor':
            return None
        p = rd.props(ref)
    shape = rd.placed(props)
    if shape is None:
        return None
    tris, corners = shape
    P = tris.reshape(-1, 3) if len(tris) else corners
    hull = MultiPoint(P[:, :2].tolist()).convex_hull
    if hull.geom_type != 'Polygon':
        return None
    R = geo.rot_matrix(geo.vec(p, 'Rotation', (0, 0, 0)))   # move tracks are relative to the actor's own frame
    travel = [[round(float(c), 1) for c in np.array(t) @ R] for t in moves.get(ref, [])]
    lift = ref in lifts or any(abs(t[2]) > 48 and abs(t[2]) > math.hypot(t[0], t[1]) for t in travel)
    return dict(cls=e.class_name, poly=[[round(c, 1) for c in q] for q in hull.exterior.coords],
                z=round(float(P[:, 2].max()), 1), travel=travel, lift=lift, name=e.name,
                _z0=float(P[:, 2].min()), _solid=bool(len(tris)) or ref in lifts)


def walk_points(navpts, links):
    """Points a third, half and two thirds along the paths bots simply walk (reachFlags 1)."""
    out = []
    for a, b in {tuple(sorted(ln[:2])) for ln in links if ln[2] == 1}:
        p, q = np.array(navpts[a]['loc']), np.array(navpts[b]['loc'])
        out += [(p + (q - p) * k).tolist() for k in (0.33, 0.5, 0.67)]
    return out


def near_marks(movers, marks, notes, reach=600.0):
    """Movers with an item or path node near them, anywhere along their travel; the rest is scenery."""
    from shapely.geometry import Point, Polygon
    out = []
    for mv in movers:
        zs = [0.0] + [t[2] for t in mv['travel']]
        z0, z1 = mv.pop('_z0') + min(zs) - 100, mv['z'] + max(zs) + 420
        pg = Polygon(mv['poly'])
        if any(z0 <= m[2] <= z1 and pg.distance(Point(m[0], m[1])) <= reach for m in marks):
            out.append(mv)
        else:
            notes.append(f'mover {mv["name"]} left out: nobody stands near it (scenery)')
    return out


def thing(rd, e, cat, props, loc):
    """Atlas entry of an item, spawn, objective or vehicle."""
    pkg, cls = rd.pkg, e.class_name
    t = dict(kind=cat, cat=cat, cls=short_class(cls), name=e.name, loc=loc, yaw=yaw_of(props))

    def cref(name, default):
        v = geo.val(props, name, 0)
        return short_class(pkg.obj_path(v)) if v else default
    if cat == 'weapon':
        if cls.startswith('UTWeaponLocker'):
            t['cls'] = 'WeaponLocker'
            t['locker'] = [short_class(pkg.obj_path(w['WeaponClass'].value))
                           for w in geo.struct_array(pkg, props.get('Weapons')) if 'WeaponClass' in w]
        else:
            t['cls'] = cref('WeaponPickupClass', 'Weapon')
    elif cat == 'deployable':
        t['cls'] = cref('DeployablePickupClass', 'Deployable')
    elif cat == 'spawn':
        t['team'] = geo.val(props, 'TeamNumber', 0) if cls == 'UTTeamPlayerStart' else 255
    elif cat == 'flag':
        t['team'] = 1 if 'Blue' in cls else 0
    elif cat == 'teleporter':
        t['url'], t['tag'] = geo.val(props, 'URL', '') or '', str(geo.val(props, 'Tag', '') or '')
    elif cat == 'jumppad':
        t['kick'] = [float(x) for x in geo.vec(props, 'JumpVelocity', (0.0, 0.0, 0.0))]
    elif cat in ('vehicle', 'turret'):
        t['label'] = VEHICLE_NAMES.get(t['cls'], t['cls'].upper())
    elif cat in ('node', 'objective'):
        t['label'] = geo.val(props, 'ObjectiveName', '') or {'OnslaughtPowernode': 'Node',
                                                             'OnslaughtCountdownNode': 'Countdown Node'}.get(
            t['cls'], 'Barricade' if 'Barricade' in cls else re.sub(r'^Onslaught', '', t['cls']))
        if cat == 'objective':
            t['team'] = 255
    return t


def link_setups(rd):
    """[dict(name, links: [[node name, node name]])] of a Warfare map, the one named Default first."""
    out = []
    for e in rd.pkg.exports:
        if e.class_name != 'UTOnslaughtMapInfo' or e.name.startswith('Default__'):
            continue
        for s in geo.struct_array(rd.pkg, rd.props(e.index).get('LinkSetups')):
            links = []
            for ln in geo.struct_array(rd.pkg, s.get('NodeLinks')):
                a, b = geo.val(ln, 'FromNode', 0), geo.val(ln, 'ToNode', 0)
                if a > 0 and b > 0:
                    links.append([rd.pkg.obj_name(a), rd.pkg.obj_name(b)])
            out.append(dict(name=str(geo.val(s, 'SetupName', 'Setup')), links=links))
    out.sort(key=lambda s: s['name'].lower() != 'default')
    return out


def read_map(path, root=None, cuts=None):
    rd = Reader(path, root)
    pkg = rd.pkg
    name = os.path.splitext(os.path.basename(str(path)))[0]
    floors, walls, notes, blockers = [], [], [], []
    things, movers, navpts, solids = [], [], {}, []
    stats = dict(staticMeshActors=0, terrainQuads=0, blockingVolumes=0)
    stats['bspFloors'] = add_bsp(rd, floors, walls, solids)
    moves = geo.matinee_moves(pkg)
    actors = [(e, rd.props(e.index)) for e in pkg.level_actors()]
    lifts = {geo.val(p, 'MyLift', 0) for e, p in actors if e.class_name.endswith('LiftCenter')} - {0}
    stood_on = {geo.val(p, 'Base', 0) for e, p in actors if 'nextNavigationPoint' in p or kind_of(e.class_name)}

    stand = np.array([geo.vec(p, 'Location', (0.0, 0.0, -1e9)) for e, p in actors
                      if 'nextNavigationPoint' in p or kind_of(e.class_name)] or [(0.0, 0.0, -1e9)], float)

    for e, props in actors:
        cls = e.class_name
        if cls in ('StaticMeshActor', 'InterpActor'):
            if cls == 'InterpActor':
                mv = mover(rd, e, props, moves, lifts)
                if mv:
                    xs, ys = zip(*mv['poly'])
                    wide = max(max(xs) - min(xs), max(ys) - min(ys)) > MAX_MOVER_SPAN
                    if mv.pop('_solid') and not wide:
                        movers.append(mv)
                    else:
                        notes.append(f'mover {e.name} left out: scenery (' +
                                     (f'wider than {MAX_MOVER_SPAN:.0f} uu)' if wide else 'players pass through it)'))
                    continue
                if not geo.val(props, 'bBlockActors', False):
                    continue
            if geo.val(props, 'bCollideActors', True) is False or geo.val(props, 'bBlockActors', True) is False:
                continue
            shape = rd.placed(props)
            if shape is not None and len(shape[0]):
                add_faces(shape[0], floors, walls, 'mesh')
                solids.append(shape[0])
                stats['staticMeshActors'] += 1
            continue
        if cls == 'Terrain':
            try:
                stats['terrainQuads'] += add_terrain(rd, e, floors)
            except BAD as ex:
                notes.append(f'terrain {e.name} not read: {ex}')
            continue
        if cls == 'BlockingVolume':
            try:
                parts = volume_shapes(rd, props)
            except BAD:
                continue
            solids += parts
            # ramps over stairs and the like: people walk on the volume itself
            if e.index in stood_on or any(carries(t, stand) for t in parts):
                for t in parts:
                    add_faces(t, floors, [], 'volume')
                stats['blockingVolumes'] += 1
            else:
                blockers += [b for b in map(wall_blocker, parts) if b]
            continue
        loc = geo.vec(props, 'Location', None)
        if loc is None:
            continue
        loc = [round(float(c), 1) for c in loc]
        cat = kind_of(cls)
        if 'nextNavigationPoint' in props or cat == 'nav':
            navpts[e.name] = dict(cls=cls, loc=loc)
        if cat and cat not in ('nav', 'lift'):
            things.append(thing(rd, e, cat, props, loc))

    link_teleporters(things)
    cores = [t for t in things if t['cat'] == 'core']
    for i, t in enumerate(cores):
        t['team'] = min(i, 1)
    nodes = {t['name']: t['loc'] for t in things if t['cat'] in ('core', 'node')}
    setups = link_setups(rd)
    for s in setups:
        s['links'] = [ln for ln in s['links'] if ln[0] in nodes and ln[1] in nodes]
    pairs = {tuple(sorted(ln)) for ln in setups[0]['links']} if setups else set()
    onslinks = [[nodes[a], nodes[b]] for a, b in sorted(pairs)]

    links = []
    for e in pkg.exports:
        if not e.class_name.endswith('ReachSpec') or e.name.startswith('Default__'):
            continue
        p = rd.props(e.index)
        a, b = geo.val(p, 'Start', 0), ue3pkg.actor_ref(pkg, p.get('End'))
        if a > 0 and b > 0 and pkg.obj_name(a) in navpts and pkg.obj_name(b) in navpts:
            links.append([pkg.obj_name(a), pkg.obj_name(b), geo.val(p, 'reachFlags', 0), geo.val(p, 'Distance', 0)])

    marks = [t['loc'] for t in things] + [p['loc'] for p in navpts.values()]
    movers = near_marks(movers, marks, notes)
    if not floors:
        raise ValueError('no floors found')
    floors = cut_blockers(floors, blockers)
    floors = standable(floors, marks)
    # open ground of vehicle maps has few nodes and many rocks to hide behind: terrain is tested on foot maps only
    foot = not any(t['cat'] == 'vehicle' for t in things)
    eyes = marks + walk_points(navpts, links)
    floors = visible_floors(floors, eyes, np.concatenate(solids), reach=1500.0 if foot else 3000.0,
                            sources=('bsp', 'volume', 'terrain') if foot else ('bsp', 'volume'))
    floors = playable_floors(floors, marks, blockers=blockers)
    allv = np.array([p for f in floors for p in f['v']])
    bounds = [float(v) for v in (*allv.min(0), *allv.max(0))]
    if rd.bad_meshes:
        notes.append('static meshes not read: ' + ', '.join(sorted(rd.bad_meshes)[:10]))
    return dict(map=name, game=toolkit.NAME, info=map_info.read(root, name, rd), stats=stats, notes=notes,
                bounds=bounds, levels=split_levels(floors, cuts), floors=floors, walls=walls, things=things,
                movers=movers, nav=dict(points=navpts, links=links, pruned=[]), onslinks=onslinks, linkSetups=setups)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('map')
    ap.add_argument('out')
    ap.add_argument('--levels', default='auto')
    a = ap.parse_args(argv)
    cuts = None if a.levels == 'auto' else [float(x) for x in a.levels.split(',')]
    atlas = read_map(find_package(a.map), toolkit.root(), cuts)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, 'w') as f:
        json.dump(atlas, f, separators=(',', ':'))
    print(f"{atlas['map']}: {len(atlas['floors'])} floor faces, {len(atlas['things'])} things, "
          f"{len(atlas['movers'])} movers, {len(atlas['nav']['links'])} path links, {len(atlas['levels'])} levels")
    for n in atlas['notes']:
        print('  note:', n)


if __name__ == '__main__':
    main()
