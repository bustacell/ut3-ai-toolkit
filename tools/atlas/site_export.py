# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
r"""Export atlas results as website data, in the same layout as the UT99 AI Toolkit's Map Atlas website:

  python tools\atlas\site_export.py output\atlas output\site\map-atlas-ut2004 [--toolkit "ut2004-ai-toolkit v1.0.0"]  (UT2003: ...-ut2003)

writes  <out>\data\catalog.json   (one entry per map: names, stats, thumbnail outline and marks, SVG list)
        <out>\data\maps\<id>.json (detail: levels with outlines, merged floors, things, movers, nav, ONS links)
        <out>\svg\<id>\all.svg, L1.svg, ...  (the drawn sheets)

Same field names as the UT99 site, so its page code works. UT2003/UT2004 additions: things with c = core, node, vehicle,
turret, goal, bomb, objective, controlpoint (domination points); `onsLinks` (power node links of the default
setup, pairs of [x, y, z]); catalog counts vehicles, nodes; `game` = "UT2004" or "UT2003".
Floors: the thousands of triangles of a UT2003/UT2004 map are merged per level and 24 uu height band, simplified by 4 uu,
and cut into hole-free pieces (the site fills each floor polygon), so a map has hundreds of floor polygons.
"""
import argparse
import json
import math
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))  # tools folder: toolkit.py
import toolkit  # noqa: E402
sys.path.insert(0, HERE)

UU_PER_M = 52.5
BAND = 24.0

WEAPON_LONG = {'shockrifle': 'Shock Rifle', 'linkgun': 'Link Gun', 'minigun': 'Minigun',
               'rocketlauncher': 'Rocket Launcher', 'flakcannon': 'Flak Cannon', 'sniperrifle': 'Lightning Gun',
               'classicsniperrifle': 'Sniper Rifle', 'biorifle': 'Bio-Rifle', 'redeemer': 'Redeemer',
               'onsgrenadelauncher': 'Grenade Launcher', 'onsavril': 'AVRiL', 'onsminelayer': 'Mine Layer',
               'painter': 'Ion Painter', 'supershockrifle': 'Super Shock Rifle', 'weaponlocker': 'Weapon Locker',
               'assaultrifle': 'Assault Rifle', 'shieldgun': 'Shield Gun'}
THING_LONG = {'minihealthpack': ('Health Vial (+5)', ''), 'healthcharger': ('Health Pack (+25)', ''),
              'superhealthcharger': ("Big Keg O' Health (+100)", 'KEG'), 'healthpack': ('Health Pack (+25)', ''),
              'superhealthpack': ("Big Keg O' Health (+100)", 'KEG'),
              'shieldcharger': ('Shield Pack (+50)', '+50 SHIELD'), 'shieldpack': ('Shield Pack (+50)', '+50 SHIELD'),
              'supershieldcharger': ('Super Shield Pack (+100)', '+100 SHIELD'),
              'supershieldpack': ('Super Shield Pack (+100)', '+100 SHIELD'),
              'udamagecharger': ('Damage Amplifier', 'DAMAGE AMP'), 'udamagepack': ('Damage Amplifier', 'DAMAGE AMP'),
              'teleporter': ('Teleporter', ''), 'onsteleportpad': ('Teleport Pad', ''),
              'utjumppad': ('Jump Pad', ''), 'xbombspawn': ('Ball Spawn', 'BALL'),
              'adrenalinepickup': ('Adrenaline', '')}
FEATURED = {'dm-rankin': 1, 'ctf-faceclassic': 2, 'ons-torlan': 3, 'dm-deck17': 4, 'br-colossus': 5,
            'as-convoy': 6, 'dom-access': 7}

if toolkit.GAME == 'ut3':
    WEAPON_LONG.update({'sniperrifle': 'Sniper Rifle', 'stinger': 'Stinger Minigun', 'avril': 'Longbow AVRiL',
                        'enforcer': 'Enforcer'})
    THING_LONG = {'healthvial': ('Health Vial (+5)', ''), 'mediumhealth': ('Health Pack (+25)', ''),
                  'superhealth': ("Big Keg O' Health (+100)", 'KEG'), 'shieldbelt': ('Shield Belt (+100)', 'BELT'),
                  'vest': ('Body Armor (+50)', 'VEST'), 'thighpads': ('Thigh Pads (+30)', 'PADS'),
                  'helmet': ('Helmet (+20)', 'HELMET'), 'udamage': ('Damage Amplifier', 'DAMAGE AMP'),
                  'berserk': ('Berserk', 'BERSERK'), 'invisibility': ('Invisibility', 'INVISIBILITY'),
                  'invulnerability': ('Invulnerability', 'INVULNERABILITY'), 'jumpboots': ('Jump Boots', 'JUMP BOOTS'),
                  'slowfield': ('Slow Field', 'SLOW FIELD'), 'teleporter': ('Teleporter', ''),
                  'teleportercustommesh': ('Teleporter', ''), 'onslaughtnodeteleporter': ('Node Teleporter', ''),
                  'jumppad': ('Jump Pad', ''), 'deployableshapedcharge': ('Shaped Charge', ''),
                  'deployablespiderminetrap': ('Spider Mine Trap', ''), 'deployableempmine': ('EMP Mine', ''),
                  'deployableslowvolume': ('Stasis Field', ''), 'deployablexrayvolume': ('X-Ray Field', ''),
                  'deployablelinkgenerator': ('Link Station', '')}
    FEATURED = {'dm-deck': 1, 'ctf-coret': 2, 'war-torlan': 3, 'dm-heatray': 4, 'vctf-suspense': 5}


def map_id(name):
    return re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')


def view_angle(atlas, pts):
    """The angle atlas_draw.View uses: principal axis horizontal, red base on the left."""
    import atlas_draw
    v = atlas_draw.View(atlas, True, (0, 0, 100, 100), pts)
    return v.ang


def polygons(geom):
    if geom is None or geom.is_empty:
        return []
    return [g for g in (geom.geoms if hasattr(geom, 'geoms') else [geom]) if g.geom_type == 'Polygon']


def hole_free(pg, depth=0):
    """Cut a polygon with holes into hole-free pieces (quarters of its box, recursively)."""
    from shapely.geometry import box
    if not pg.interiors or depth > 8:
        return [pg]
    minx, miny, maxx, maxy = pg.bounds
    mx, my = (minx + maxx) / 2, (miny + maxy) / 2
    out = []
    for b in (box(minx, miny, mx, my), box(mx, miny, maxx, my), box(minx, my, mx, maxy), box(mx, my, maxx, maxy)):
        for piece in polygons(pg.intersection(b)):
            out += hole_free(piece, depth + 1)
    return out


def merged_floors(atlas):
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    bands = {}
    for f in atlas['floors']:
        try:
            pg = Polygon([(p[0], p[1]) for p in f['v']]).buffer(0)
        except Exception:  # noqa: BLE001
            continue
        if pg.area < 4:
            continue
        key = math.floor(f['z'] / BAND)
        bands.setdefault(key, [[], [], []])
        b = bands[key]
        b[0].append(pg.buffer(2, join_style=2))
        b[1].append(f['z'] * pg.area)
        b[2].append((pg.area, f['slope']))
    out = []
    for key, (pgs, zs, areas) in sorted(bands.items()):
        tot = sum(a for a, _ in areas) or 1
        z = round(sum(zs) / tot)
        slope = round(sum(a * s for a, s in areas) / tot, 3)
        try:
            u = unary_union(pgs).buffer(-2, join_style=2).simplify(4)
        except Exception:  # noqa: BLE001  (GEOS topology errors on degenerate input: repair and retry)
            from shapely.validation import make_valid
            u = unary_union([make_valid(g) for g in pgs]).buffer(0).buffer(-2, join_style=2).simplify(4)
        for pg in polygons(u.buffer(0)):
            try:
                pieces = hole_free(pg)
            except Exception:  # noqa: BLE001
                pieces = [pg]
            for piece in pieces:
                piece = piece.simplify(2)
                if piece.area < 64 or piece.geom_type != 'Polygon':
                    continue
                pts = [[round(x), round(y)] for x, y in list(piece.exterior.coords)[:-1]]
                if len(pts) >= 3:
                    out.append([pts, z, slope])
    return out


def level_entries(atlas):
    import atlas_draw
    out = []
    for i, lev in enumerate(atlas['levels']):
        mine = [f for f in atlas['floors'] if lev['z0'] <= f['z'] < lev['z1']]
        zs = [f['z'] for f in mine] or [0]
        u = atlas_draw.floor_union(mine)
        area = u.area if u is not None else 0
        rings = [[[round(x), round(y)] for x, y in r] for r in atlas_draw.rings(u.simplify(6) if u else None)]
        out.append(dict(idx=i, name=lev['name'], z0=round(min(zs)), z1=round(max(zs)),
                        cut0=round(max(lev['z0'], -1e7)), cut1=round(min(lev['z1'], 1e7)),
                        areaM2=round(area / UU_PER_M ** 2), rings=rings))
    return out


def thing_entry(t):
    cat, cls = t['cat'], t['cls']
    k = cls.lower()
    c = 'controlpoint' if cat == 'dompoint' else cat
    if cat == 'weapon':
        long = WEAPON_LONG.get(k, cls)
        import atlas_draw
        short = atlas_draw.WEAPON_NAMES.get(k, cls.upper())
        if t.get('locker'):
            long = 'Weapon Locker: ' + ', '.join(WEAPON_LONG.get(w.lower(), w) for w in t['locker'])
            short = ' / '.join(atlas_draw.WEAPON_NAMES.get(w.lower(), w.upper()) for w in t['locker'])
    elif k in THING_LONG:
        long, short = THING_LONG[k]
    elif cat == 'ammo':
        long, short = re.sub(r'(?<!^)(?=[A-Z])', ' ', cls.replace('ONS', '')).replace('Pickup', '').strip(), ''
    elif cat == 'spawn':
        long, short = ['Red Spawn', 'Blue Spawn'][t.get('team', 0)] if t.get('team', 0) in (0, 1) else 'Spawn', ''
    elif cat == 'flag':
        long, short = ['Red Flag', 'Blue Flag'][t.get('team', 0) % 2], ['RED', 'BLUE'][t.get('team', 0) % 2]
    elif cat == 'core':
        long, short = ['Red Power Core', 'Blue Power Core'][t.get('team', 0) % 2], 'CORE'
    elif cat == 'goal':
        long, short = ['Red Ball Goal', 'Blue Ball Goal'][t.get('team', 0) % 2], 'GOAL'
    elif cat == 'orb':
        long, short = 'Orb Spawner', 'ORB'
    elif cat == 'node':
        lb = t.get('label', '')   # UT3 names its nodes; a Countdown Node is not a power node
        long, short = (lb if 'Node' in lb else f'{lb} Node') if lb else 'Power Node', 'NODE'
    elif cat == 'dompoint':
        long, short = 'Domination Point ' + t.get('label', ''), t.get('label', '')
    elif cat in ('vehicle', 'turret'):
        long, short = t.get('label', cls).title(), t.get('label', '')
    elif cat == 'objective':
        long, short = t.get('label', cls), str(t.get('order') or '')
    else:
        long, short = cls, ''
    e = dict(c=c, cls=cls, l=long, s=short, x=round(t['loc'][0]), y=round(t['loc'][1]), z=round(t['loc'][2]))
    if cat in ('spawn', 'flag', 'core', 'goal', 'objective'):
        e['tm'] = t.get('team', 0)
    if cat in ('spawn', 'vehicle', 'turret'):
        a = t.get('yaw', 0) * math.pi / 32768
        e['dx'], e['dy'] = round(math.cos(a), 3), round(math.sin(a), 3)
    if t.get('dest'):
        e['tx'], e['ty'], e['tz'] = (round(v) for v in t['dest'])
    if cat == 'jumppad':
        e['kx'], e['ky'], e['kz'] = (round(v) for v in t.get('kick', [0, 0, 0]))
    return e


def thumb(atlas, ang, levels_rings_union):
    import atlas_draw
    u = atlas_draw.floor_union(atlas['floors'])
    if u is None:
        return dict(paths=[], marks=[])
    u = u.simplify(40)
    c, s = math.cos(ang), math.sin(ang)

    def rot(p):
        return (p[0] * c - p[1] * s, p[0] * s + p[1] * c)
    rings = [[rot(p) for p in r] for r in atlas_draw.rings(u)]
    pts = [p for r in rings for p in r]
    minx, maxx = min(p[0] for p in pts), max(p[0] for p in pts)
    miny, maxy = min(p[1] for p in pts), max(p[1] for p in pts)
    sc = min(360 / max(maxx - minx, 1), 200 / max(maxy - miny, 1))
    ox = 20 + (360 - (maxx - minx) * sc) / 2 - minx * sc
    oy = 20 + (200 - (maxy - miny) * sc) / 2 - miny * sc

    def tp(p):
        return round(ox + p[0] * sc), round(oy + p[1] * sc)
    paths = []
    for r in rings:
        q = [tp(p) for p in r]
        if len(q) >= 3:
            paths.append('M' + 'L'.join(f'{x},{y}' for x, y in q) + 'Z')
    marks = []
    for t in atlas['things']:
        cat = t['cat']
        m = None
        if cat in ('flag', 'core', 'goal'):
            m = 'flag'
        elif cat in ('node', 'dompoint'):
            m = 'controlpoint'
        elif cat in ('objective', 'bomb'):
            m = 'objective'
        elif cat == 'powerup':
            m = 'powerup'
        elif cat == 'weapon' and t['cls'].lower() == 'redeemer':
            m = 'weapon'
        if m:
            x, y = tp(rot(t['loc']))
            marks.append([x, y, m, t.get('team', 0)])
    return dict(paths=paths, marks=marks)


def export_map(atlas_path, sheet_dir, out):
    atlas = json.load(open(atlas_path))
    name = atlas['map']
    mid = map_id(name)
    info = atlas.get('info', {})
    allpts = [p for f in atlas['floors'] for p in f['v']]
    ang = view_angle(atlas, allpts) if allpts else 0.0
    b = atlas['bounds']
    things = [thing_entry(t) for t in atlas['things']]
    levels = level_entries(atlas)
    floors = merged_floors(atlas)
    navnames = list(atlas['nav']['points'])
    nidx = {n: i for i, n in enumerate(navnames)}
    nodes = [[round(v) for v in atlas['nav']['points'][n]['loc']] for n in navnames]
    edges = [[nidx[a], nidx[b2], int(d)] for a, b2, _, d in atlas['nav']['links']]
    movers = [dict(p=[[round(x), round(y)] for x, y in mv['poly']], z=round(mv['z']),
                   r=round(max((t[2] for t in mv['travel']), key=abs, default=0)), lift=mv['lift'])
              for mv in atlas['movers']]
    # SVG sheets
    svgs = []
    sd = os.path.join(out, 'svg', mid)
    os.makedirs(sd, exist_ok=True)
    nlev = len(atlas['levels'])
    cand = ([(f'{name}_all.svg', 'all.svg', f'All {nlev} Levels', -1)] if nlev > 1 else []) + \
           [((f'{name}_L{i + 1}.svg' if nlev > 1 else f'{name}.svg'), f'L{i + 1}.svg', f'Level {i + 1}', i)
            for i in range(nlev)]
    for src, dst, label, lev in cand:
        p = os.path.join(sheet_dir, src)
        if os.path.exists(p):
            shutil.copyfile(p, os.path.join(sd, dst))
            svgs.append(dict(file=f'svg/{mid}/{dst}', download=f'{name}_{dst}' if lev >= 0 or nlev > 1 else f'{name}.svg',
                             label=label, level=lev, bytes=os.path.getsize(p)))
    mode = name.split('-')[0].upper()
    collection = 'generated' if 'AI Toolkit' in info.get('Author', '') else 'stock'
    players = ''
    if info.get('IdealPlayerCountMin') or info.get('IdealPlayerCountMax'):
        players = f"{info.get('IdealPlayerCountMin', '?')}-{info.get('IdealPlayerCountMax', '?')}"
    area = sum(lv['areaM2'] for lv in levels)
    detail = dict(id=mid, name=name, game=toolkit.NAME, mode=mode, collection=collection, esutRank=None, esutMatches=None,
                  title=info.get('Title', name), author=info.get('Author', ''), players=players,
                  song=info.get('Song', ''), songId=info.get('Song', ''), ang=round(ang, 4),
                  bounds=[round(v) for v in b], dims=[round(b[3] - b[0]), round(b[4] - b[1]), round(b[5] - b[2])],
                  areaM2=area, levels=levels, floors=floors, things=things, movers=movers,
                  nav=dict(nodes=nodes, edges=edges),
                  onsLinks=[[[round(v) for v in a], [round(v) for v in b2]] for a, b2 in atlas.get('onslinks', [])],
                  svgs=svgs)
    os.makedirs(os.path.join(out, 'data', 'maps'), exist_ok=True)
    json.dump(detail, open(os.path.join(out, 'data', 'maps', mid + '.json'), 'w'), separators=(',', ':'))

    def n(*cats):
        return sum(1 for t in atlas['things'] if t['cat'] in cats)
    wl = sorted({WEAPON_LONG.get(w.lower(), w) for t in atlas['things'] if t['cat'] == 'weapon'
                 for w in (t.get('locker') or ([] if t['cls'].lower() == 'weaponlocker' else [t['cls']]))})
    pl = sorted({THING_LONG[t['cls'].lower()][0] if toolkit.GAME == 'ut3' and t['cls'].lower() in THING_LONG
                 else 'Damage Amplifier' for t in atlas['things'] if t['cat'] == 'powerup'})
    entry = dict(id=mid, name=name, game=toolkit.NAME, mode=mode, collection=collection, esutRank=None, esutMatches=None,
                 title=detail['title'], author=detail['author'], players=players, song=detail['song'],
                 levels=nlev, dims=detail['dims'], areaM2=area, floors=len(floors), weapons=n('weapon'),
                 weaponList=wl, powerupList=pl, health=n('health'), armor=n('armor'), ammo=n('ammo'),
                 powerups=n('powerup'), spawns=n('spawn'), flags=n('flag'), teleporters=n('teleporter'),
                 jumppads=n('jumppad'), lifts=sum(1 for m in atlas['movers'] if m['lift']),
                 objectives=n('objective', 'core', 'node', 'dompoint', 'goal', 'bomb'), vehicles=n('vehicle'),
                 turrets=n('turret'), nodes=n('node'), thingsTotal=len(things), navNodes=len(nodes),
                 navLinks=len(edges), hasRedeemer=any(t['cls'].lower() == 'redeemer' for t in atlas['things']),
                 hasUDamage=(any(t['cls'].lower() == 'udamage' for t in atlas['things']) if toolkit.GAME == 'ut3'
                             else n('powerup') > 0),
                 hasBelt=any(t['cls'].lower() in ('supershieldcharger', 'supershieldpack', 'shieldbelt') for t in atlas['things']),
                 featured=FEATURED.get(mid, 99), svgs=svgs, thumb=thumb(atlas, ang, None))
    return entry


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('atlas_dir')
    ap.add_argument('out')
    ap.add_argument('--toolkit', default=f'{toolkit.GAME}-ai-toolkit')
    ap.add_argument('--only', nargs='*', help='map names to export (default: every map in atlas_dir)')
    a = ap.parse_args(argv)
    import datetime
    entries = []
    for d in sorted(os.listdir(a.atlas_dir)):
        js = os.path.join(a.atlas_dir, d, d + '.atlas.json')
        if not os.path.exists(js) or (a.only and d not in a.only):
            continue
        try:
            entries.append(export_map(js, os.path.join(a.atlas_dir, d), a.out))
            print('ok  ', d, flush=True)
        except Exception as ex:  # noqa: BLE001
            print('FAIL', d, type(ex).__name__, ex, flush=True)
    totals = dict(maps=len(entries), stock=sum(1 for e in entries if e['collection'] == 'stock'),
                  levels=sum(e['levels'] for e in entries), floors=sum(e['floors'] for e in entries),
                  things=sum(e['thingsTotal'] for e in entries), weapons=sum(e['weapons'] for e in entries),
                  navLinks=sum(e['navLinks'] for e in entries), svgs=sum(len(e['svgs']) for e in entries),
                  esut=0, vehicles=sum(e['vehicles'] for e in entries))
    cat = dict(generated=datetime.date.today().isoformat(), toolkit=a.toolkit, game=toolkit.NAME, totals=totals,
               maps=entries)
    os.makedirs(os.path.join(a.out, 'data'), exist_ok=True)
    json.dump(cat, open(os.path.join(a.out, 'data', 'catalog.json'), 'w'), separators=(',', ':'))
    print('catalog:', totals)


if __name__ == '__main__':
    main()
