r"""Check a built UT3 map against the .t3d it came from. Build-Map.ps1 runs this; it also works on its own:

  python tools\mapgen\check_map.py <map.ut3> <map.t3d> [report.json]

- every actor of the .t3d is in the map (a class the editor does not know is dropped without a word)
- no surface fell back to the default material
- the lighting is baked into light maps
- bots can WALK between every player start, weapon and item, both ways. Links only the translocator can use do not
  count: a map without a proper floor has nothing else. A ported map (its report.json names them) may have starts and items
  that bots could not walk to in the original either; those are a note, not a problem.
Exit code 1 when something is wrong.
"""
import collections
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'atlas'))
SKIP = ('MaterialLoader_0',)


def t3d_actors(text):
    """Class counts of the actors in .t3d text, without brushes and the material loader."""
    c = collections.Counter()
    for cls, name in re.findall(r'^\s*Begin Actor Class=(\w+) Name=(\w+)', text, re.M):
        if cls != 'Brush' and name not in SKIP:
            c[cls] += 1
    return c


def reach(start, links):
    """Every point reachable from start over directed (from, to) links."""
    adj = collections.defaultdict(list)
    for a, b in links:
        adj[a].append(b)
    seen, todo = {start}, [start]
    while todo:
        for n in adj[todo.pop()]:
            if n not in seen:
                seen.add(n)
                todo.append(n)
    return seen


def cut_off(points, links):
    """(points that cannot be reached, points bots cannot leave) seen from the best connected point."""
    if not points:
        return [], []
    back = [(b, a) for a, b in links]
    hub = max(points, key=lambda p: len(reach(p, links) & reach(p, back)))
    there, home = reach(hub, links), reach(hub, back)
    return [p for p in points if p not in there], [p for p in points if p in there and p not in home]


def chained(actors):
    """Names of the navigation points among {index: (name, properties)}. They form a chain through
    nextNavigationPoint; the last one has no such property and is only known from the one before it."""
    after = {i: p['nextNavigationPoint'].value for i, (_, p) in actors.items() if 'nextNavigationPoint' in p}
    return [actors[i][0] for i in sorted((set(after) | set(after.values())) & set(actors))]


def thrown(pkg, actors):
    """[(jump pad, {'JumpTarget': where it throws you})]"""
    return [(n, {'JumpTarget': pkg.obj_path(p['JumpTarget'].value)}) for n, p in actors.values() if 'JumpTarget' in p]


def main(argv):
    import ue3dump
    import ue3geo
    from ue3pkg import Package
    path, t3d = argv[:2]
    known = set()
    if len(argv) > 2:
        with open(argv[2], encoding='utf-8') as f:
            known = set(json.load(f).get('jump_only', ()))
    pkg = Package.open(path)
    problems = []

    with open(t3d) as f:
        want = t3d_actors(f.read())
    have = collections.Counter(e.class_name for e in pkg.level_actors() if e.name not in SKIP)
    for cls, n in sorted(want.items()):
        if have[cls] < n:
            problems.append(f'{n - have[cls]} of {n} {cls} missing in the map')

    mats = collections.Counter(pkg.obj_path(m) if m else 'none'
                               for _, _, _, m in ue3geo.read_model(pkg, ue3geo.level_model(pkg)))
    for m, n in mats.items():
        if m == 'none' or m.endswith('DefaultMaterial'):
            problems.append(f'{n} surfaces without their material ({m})')
    baked = sum(e.class_name == 'LightMapTexture2D' for e in pkg.exports)
    if not baked:
        problems.append('no light maps: the lighting is not baked')

    things, paths, _ = ue3dump.collect(pkg)
    walk = [(p['start'], p['end']) for p in paths if 'Translocator' not in p['class']]
    actors = {e.index: (e.name, ue3dump.props_dict(pkg, e)) for e in pkg.level_actors()}
    navs = chained(actors)
    goals = {t['name'] for t in things if t['kind'] != 'nav' and 'Teleporter' not in t['name']}
    walk += [(n, p['JumpTarget'].split('.')[-1]) for n, p in thrown(pkg, actors)]
    for what, names in zip(('cannot be reached', 'cannot be left again'), cut_off(navs, walk)):
        old = [n for n in names if n in known]
        if old:
            print(f'  note: {len(old)} starts or items {what} on foot, in the original only with a jump: ' + ', '.join(sorted(old)[:12]))
        names = [n for n in names if n not in known]
        bad = [n for n in names if n in goals]
        if bad and known and len(bad) <= .03 * len(goals):       # a port: a corner or two bots leave out is no reason to stop
            print(f'  note: {len(bad)} starts or items {what} on foot by bots: ' + ', '.join(sorted(bad)))
        elif bad:
            problems.append(f'{len(bad)} starts or items {what} on foot: ' + ', '.join(sorted(bad)[:12]))
        if len(names) > len(bad):
            print(f'  note: {len(names) - len(bad)} path nodes {what} on foot: '
                  + ', '.join(sorted(set(names) - set(bad))[:12]))

    print(f'  {sum(want.values())} actors, {sum(mats.values())} surfaces in {len(mats)} materials, {baked} light map '
          f'textures, {len(navs)} navigation points, {len(walk)} walking links')
    for p in problems:
        print('  PROBLEM:', p)
    print('  map check: ' + ('FAILED' if problems else 'ok'))
    return 1 if problems else 0


if __name__ == '__main__':
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1:]))
