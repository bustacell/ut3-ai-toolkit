"""Look inside a UT3 map or package: summary, classes, placed actors with positions, bot paths.

    python tools/atlas/ue3dump.py DM-Deck --summary          version, compression, table sizes, top classes
    python tools/atlas/ue3dump.py DM-Deck --actors           every placed actor of a known kind with its Location
    python tools/atlas/ue3dump.py DM-Deck --class UTWeaponPickupFactory --props
    python tools/atlas/ue3dump.py DM-Deck --json out.json    things + bot paths, the first step of the atlas JSON

A map is a name (looked up under <ut3Root>/UTGame/CookedPC, any folder, `.ut3`) or a path to a file. Only reads.

The quickest way to see what a map holds, also when a custom map makes atlas_read.py stumble.
"""
import argparse
import collections
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ue3pkg  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]

# kind -> class-name pattern (first match wins), from the classes in the stock and Titan Pack maps. The pickups' light
# actors (UTWeaponPickupLight, UTHealthPickupLight, ...) must not match.
KINDS = [
    ('flag', r'^UTCTF(Red|Blue)FlagBase'),
    ('core', r'^UTOnslaughtPowerCore'),
    ('node', r'^UTOnslaught(Power[Nn]ode|CountdownNode)'),
    ('orb', r'^UTOnslaughtFlagBase'),
    ('objective', r'^UTOnslaught(SpecialObjective|TarydiumMine|TarydiumProcessor)|^UTWarfareBarricade'),
    ('turret', r'^UTVehicleFactory_(ShieldedTurret|Turret)'),
    ('vehicle', r'^UTVehicleFactory'),
    ('weapon', r'^UTWeaponPickupFactory|^UTWeaponLocker(_Content)?$'),
    ('ammo', r'^UTAmmo_'),
    ('health', r'^UTPickupFactory_(HealthVial|MediumHealth|SuperHealth)'),
    ('armor', r'^UTArmorPickup_'),
    ('powerup', r'^UTPickupFactory_'),
    ('deployable', r'^UTDeployablePickupFactory'),
    ('spawn', r'PlayerStart$'),
    ('teleporter', r'^UTTeleporter|^UTOnslaughtNodeTeleporter|^Teleporter$'),
    ('jumppad', r'^UTJumpPad$'),
    ('lift', r'LiftCenter$|LiftExit$'),
    ('nav', r'PathNode$|^UTDefensePoint|^CoverLink$'),
]
KIND_RE = [(k, re.compile(p)) for k, p in KINDS]


def kind_of(cls):
    for k, rx in KIND_RE:
        if rx.search(cls):
            return k
    return None


def config():
    p = ROOT / 'config.json'
    return json.loads(p.read_text(encoding='utf-8-sig')) if p.exists() else {}


def find_package(name):
    p = Path(name)
    if p.is_file():
        return p
    root = config().get('ut3Root')
    if not root:
        sys.exit('No ut3Root in config.json: run python tools/start.py --game "<UT3 folder>" first.')
    cooked = Path(root) / 'UTGame' / 'CookedPC'
    stem = p.stem if p.suffix else name
    for ext in ('.ut3', '.upk', '.u'):
        hits = sorted(cooked.rglob(stem + ext))
        if hits:
            return hits[0]
    sys.exit(f'{name}: not found under {cooked}')


def props_dict(pkg, e):
    try:
        return pkg.properties(e)
    except ue3pkg.UE3Error as err:
        return {'_error': str(err)}


def location(props):
    p = props.get('Location')
    return list(p.value) if p is not None and isinstance(p.value, tuple) else None


def collect(pkg):
    """Placed actors of known kinds and every ReachSpec, as plain data."""
    things, errors = [], collections.Counter()
    for e in pkg.level_actors():
        k = kind_of(e.class_name)
        if not k:
            continue
        pr = props_dict(pkg, e)
        if '_error' in pr:
            errors[e.class_name] += 1
            continue
        t = {'kind': k, 'class': e.class_name, 'name': e.name, 'loc': location(pr)}
        rot = pr.get('Rotation')
        if rot is not None and isinstance(rot.value, tuple):
            t['yaw'] = round(rot.value[1] % 65536 * 360 / 65536, 1)
        for key in ('WeaponPickupClass', 'InventoryType', 'VehicleClass', 'TeamNum', 'DefenderTeamIndex'):
            if key in pr:
                v = pr[key].value
                t[key] = pkg.obj_path(v) if pr[key].type in ('ObjectProperty', 'ClassProperty') else v
        things.append(t)
    by_index = {e.index: e for e in pkg.exports}
    paths = []
    for e in pkg.exports:
        if not e.class_name.endswith('ReachSpec') or e.name.startswith('Default__'):
            continue
        pr = props_dict(pkg, e)
        if '_error' in pr:
            errors[e.class_name] += 1
            continue
        start = pr['Start'].value if 'Start' in pr else 0
        end = ue3pkg.actor_ref(pkg, pr.get('End'))
        paths.append({'class': e.class_name,
                      'start': by_index[start].name if start in by_index else start,
                      'end': by_index[end].name if end in by_index else end,
                      'distance': pr['Distance'].value if 'Distance' in pr else None,
                      'flags': pr['reachFlags'].value if 'reachFlags' in pr else 0})
    return things, paths, errors


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('map')
    ap.add_argument('--summary', action='store_true')
    ap.add_argument('--actors', action='store_true')
    ap.add_argument('--class', dest='cls', help='list exports of this class (exact name)')
    ap.add_argument('--props', action='store_true', help='with --class: print every property')
    ap.add_argument('--json', help='write things + bot paths to this file')
    a = ap.parse_args(argv)
    path = find_package(a.map)
    pkg = ue3pkg.Package.open(path)

    if a.summary or not (a.actors or a.cls or a.json):
        comp = {0: 'none', 1: 'zlib', 2: 'LZO', 4: 'LZX'}.get(pkg.compression, pkg.compression)
        print(f'{path.name}: version {pkg.version}/{pkg.licensee}, engine {pkg.engine_version}, cooker '
              f'{pkg.cooker_version}, compression {comp} ({len(pkg.chunks)} chunks)')
        print(f'  names {len(pkg.names)}, imports {len(pkg.imports)}, exports {len(pkg.exports)}, '
              f'placed actors {sum(1 for _ in pkg.level_actors())}')
        top = collections.Counter(e.class_name for e in pkg.exports).most_common(25)
        print('  top classes: ' + ', '.join(f'{c} {n}' for c, n in top))
    if a.cls:
        for e in pkg.exports:
            if e.class_name == a.cls:
                pr = props_dict(pkg, e)
                print(f'{e.index} {e.name} outer={pkg.obj_name(e.outer)} loc={location(pr) if "_error" not in pr else pr["_error"]}')
                if a.props and '_error' not in pr:
                    for k, p in pr.items():
                        v = p.value if not isinstance(p.value, bytes) else p.value[:32].hex() + ('...' if len(p.value) > 32 else '')
                        if p.type in ('ObjectProperty', 'ClassProperty', 'ComponentProperty') and isinstance(v, int):
                            v = f'{v} ({pkg.obj_path(v)})'
                        print(f'    {k}: {p.type}{"/" + p.struct if p.struct else ""} = {v}')
    if a.actors or a.json:
        things, paths, errors = collect(pkg)
        if a.actors:
            for t in sorted(things, key=lambda t: (t['kind'], t['name'])):
                loc = ', '.join(f'{c:.0f}' for c in t['loc']) if t['loc'] else '?'
                extra = {k: v for k, v in t.items() if k not in ('kind', 'class', 'name', 'loc')}
                print(f'{t["kind"]:<13} {t["class"]:<34} {t["name"]:<28} ({loc}) {extra or ""}')
            kinds = collections.Counter(t['kind'] for t in things)
            print(f'\n{len(things)} things ({", ".join(f"{k} {n}" for k, n in kinds.most_common())}), {len(paths)} reach specs')
        if errors:
            print('could not read: ' + ', '.join(f'{c} x{n}' for c, n in errors.most_common()), file=sys.stderr)
        if a.json:
            out = {'map': path.stem, 'package': {'version': pkg.version, 'licensee': pkg.licensee,
                                                 'compression': pkg.compression},
                   'things': things, 'paths': paths, 'unread': dict(errors)}
            Path(a.json).parent.mkdir(parents=True, exist_ok=True)
            Path(a.json).write_text(json.dumps(out, indent=1), encoding='utf-8')
            print(f'wrote {a.json}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
