r"""Map atlas for one map, several, or every map of a UT3 install: reads each .ut3 (atlas_read.py) and draws its sheets
(atlas_draw.py) into output\atlas\<map>\.

  python tools\atlas\map_atlas.py DM-Deck WAR-Torlan --paths
  python tools\atlas\map_atlas.py --all [--prefix WAR-] [--jobs 6] [--skip-done]

--all leaves out maps that are not for playing (menus, intro, mission selection; NOT_PLAYABLE). Each map runs in its own
process, so one map that fails does not stop the batch; failures are listed at the end and in output\atlas\_batch.json.
Custom maps count too when they lie anywhere under UTGame\CookedPC.
"""
import argparse
import json
import os
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))  # tools folder: toolkit.py
import toolkit  # noqa: E402
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)

NOT_PLAYABLE = ('envyentry', 'entry', 'utfrontend', 'utcin-', 'utm-')


def playable(name):
    n = name.lower()
    return not any(n == p or (p.endswith('-') and n.startswith(p)) for p in NOT_PLAYABLE)


def one(path, root, out_dir, paths, svg_only):
    import atlas_draw
    import atlas_read
    t0 = time.time()
    name = path.stem
    try:
        atlas = atlas_read.read_map(path, root)
        d = os.path.join(out_dir, name)
        os.makedirs(d, exist_ok=True)
        js = os.path.join(d, name + '.atlas.json')
        with open(js, 'w') as f:
            json.dump(atlas, f, separators=(',', ':'))
        atlas_draw.main([js, d] + (['--paths'] if paths else []) + (['--svg-only'] if svg_only else []))
        return dict(map=name, ok=True, sec=round(time.time() - t0, 1), floors=len(atlas['floors']),
                    things=len(atlas['things']), levels=len(atlas['levels']), notes=atlas['notes'])
    except Exception as ex:  # noqa: BLE001
        return dict(map=name, ok=False, sec=round(time.time() - t0, 1), error=f'{type(ex).__name__}: {ex}',
                    trace=traceback.format_exc()[-1500:])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('maps', nargs='*')
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--prefix', default='')
    ap.add_argument('--paths', action='store_true', help='draw the bot path network')
    ap.add_argument('--svg-only', action='store_true', help='no PNG files')
    ap.add_argument('--jobs', type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument('--skip-done', action='store_true', help='skip maps whose atlas JSON already exists')
    ap.add_argument('--out', default=os.path.join(ROOT, 'output', 'atlas'))
    a = ap.parse_args(argv)
    from ue3dump import find_package
    root = toolkit.root()
    if a.all:
        maps = {p.stem.lower(): p for p in (Path(root) / 'UTGame' / 'CookedPC').rglob('*.ut3')}
        todo = [p for k, p in sorted(maps.items()) if playable(k) and k.startswith(a.prefix.lower())]
    else:
        todo = [Path(find_package(m)) for m in a.maps]
    if not todo:
        ap.error('no maps: give map names or --all')
    if a.skip_done:
        todo = [p for p in todo if not os.path.exists(os.path.join(a.out, p.stem, p.stem + '.atlas.json'))]
    print(f'{len(todo)} maps, {a.jobs} at a time', flush=True)
    results = []
    with ProcessPoolExecutor(max_workers=a.jobs) as ex:
        for f in as_completed([ex.submit(one, p, root, a.out, a.paths, a.svg_only) for p in todo]):
            r = f.result()
            results.append(r)
            print(f"[{len(results)}/{len(todo)}] {'ok  ' if r['ok'] else 'FAIL'} {r['map']} ({r['sec']} s)"
                  + ('' if r['ok'] else ' ' + r['error']), flush=True)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, '_batch.json'), 'w') as f:
        json.dump(sorted(results, key=lambda r: r['map']), f, indent=1)
    bad = [r for r in results if not r['ok']]
    print(f'done: {len(results) - len(bad)} ok, {len(bad)} failed')
    for r in bad:
        print('  FAIL', r['map'], r['error'])
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
