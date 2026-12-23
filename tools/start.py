"""First-run check for the UT3 AI Toolkit: Python, packages, the UT3 folder, config.json, and what to run next.

    python tools/start.py              check everything and look for UT3 on this PC
    python tools/start.py --game DIR   store the UT3 folder in config.json
    python tools/start.py --ut2003 DIR store a UT2003 folder too (only for porting maps with /port-map)

Without options it only reads. --game, --ut2003 and --player write config.json in this folder (an existing one is copied to
config.json.bak first) and nothing else. The /start skill runs this script; it also works on its own.
"""
import argparse
import importlib.util
import json
import os
import shutil
import string
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / 'config.json'
EXAMPLE = ROOT / 'config.example.json'
MIN_PYTHON = (3, 10)
PACKAGES = {'numpy': 'numpy', 'PIL': 'Pillow', 'shapely': 'shapely'}   # import name -> pip name
KEY = 'ut3Root'
# retail, Steam and GOG installs: the game binary and the cooked maps
MARKERS = ['Binaries/UT3.exe', 'Binaries/Win32/UT3.exe']
MAPS = 'UTGame/CookedPC/Maps'
HINTS = ('ut3', 'tournament 3', 'unreal')


def is_ut2003(path):
    return (Path(path) / 'Maps').is_dir() and (Path(path) / 'System').is_dir() and any((Path(path) / 'Maps').glob('*.ut2'))


def is_game(path):
    return any((Path(path) / m).is_file() for m in MARKERS) and (Path(path) / MAPS).is_dir()


def search_bases():
    drives = [Path(f'{d}:/') for d in string.ascii_uppercase[2:] if os.path.isdir(f'{d}:\\')] if os.name == 'nt' else [Path('/')]
    for d in drives:
        yield d
        for sub in ('Games', 'GOG Games', 'Program Files', 'Program Files (x86)',
                    'Program Files (x86)/Steam/steamapps/common', 'Program Files/Steam/steamapps/common',
                    'SteamLibrary/steamapps/common'):
            yield d / sub
    yield Path.home() / 'Games'


def subdirs(path):
    try:
        return [Path(e.path) for e in os.scandir(path) if e.is_dir()]
    except OSError:
        return []


def find(bases=None):
    """UT3 folders: game-like names in the usual places, plus one level below them."""
    hits = []
    for base in bases if bases is not None else search_bases():
        for d in subdirs(base):
            if not any(h in d.name.lower() for h in HINTS):
                continue
            for c in [d] + subdirs(d):
                if is_game(c) and c.resolve() not in hits:
                    hits.append(c.resolve())
    return hits


def load_config():
    if not CONFIG.exists():
        return None
    return json.loads(CONFIG.read_text(encoding='utf-8-sig'))


def write_config(changes):
    if CONFIG.exists():
        shutil.copyfile(CONFIG, CONFIG.with_name('config.json.bak'))
        cfg = load_config()
    else:
        cfg = json.loads(EXAMPLE.read_text(encoding='utf-8-sig'))
    cfg.update(changes)
    CONFIG.write_text(json.dumps(cfg, indent=2) + '\n', encoding='utf-8')


def line(state, text, fix=None):
    print(f'  [{state}] {text}')
    if fix:
        print(f'        {fix}')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--game', help='UT3 folder (the one with Binaries and UTGame)')
    ap.add_argument('--ut2003', help='UT2003 folder (the one with Maps and System), only for porting maps')
    ap.add_argument('--player', help='your in-game name')
    ap.add_argument('--force', action='store_true', help='store the folder even if it does not look like UT3')
    a = ap.parse_args(argv)

    changes = {}
    if a.game:
        if not is_game(a.game) and not a.force:
            sys.exit(f'{a.game} does not look like a UT3 folder (expected {MARKERS[0]} and {MAPS}). '
                     'Check the path, or add --force.')
        changes[KEY] = str(Path(a.game).resolve())
    if a.ut2003:
        if not is_ut2003(a.ut2003) and not a.force:
            sys.exit(f'{a.ut2003} does not look like a UT2003 folder (expected Maps with .ut2 files and System). '
                     'Check the path, or add --force.')
        changes['ut2003Root'] = str(Path(a.ut2003).resolve())
    if a.player:
        changes['player'] = a.player
    if changes:
        write_config(changes)
        print(f'config.json updated: {", ".join(changes)}\n')

    print('UT3 AI Toolkit: first-run check\n')
    ok = sys.version_info >= MIN_PYTHON
    line('ok' if ok else 'old', f'Python {sys.version.split()[0]}',
         None if ok else 'Python 3.10 or newer is needed: winget install Python.Python.3.12')
    gone = [pip for mod, pip in PACKAGES.items() if importlib.util.find_spec(mod) is None]
    line('ok' if not gone else 'missing', 'packages: ' + (', '.join(gone) or 'all there'),
         None if not gone else 'python -m pip install -r requirements.txt')

    cfg = load_config()
    line('ok' if cfg else 'not yet', 'config.json')
    value = (cfg or {}).get(KEY)
    game = value if value and is_game(value) else None
    if game:
        line('ok', f'UT3: {value}')
    else:
        hits = find()
        if hits:
            line('found', f'UT3: {hits[0]}' + (f' (and {len(hits) - 1} more)' if len(hits) > 1 else ''),
                 f'python tools/start.py --game "{hits[0]}"')
        else:
            line('not found', 'UT3' + (f' (config.json says {value})' if value else ''),
                 'python tools/start.py --game "<folder>"   (the folder with Binaries and UTGame)')

    old = (cfg or {}).get('ut2003Root')
    if old:
        line('ok' if is_ut2003(old) else 'not found', f'UT2003, for /port-map: {old}')

    print('\nNext:')
    if gone or not game:
        print('  fix the lines above, then run this check again')
    else:
        print('  python tools/atlas/map_atlas.py DM-Deck --paths   a first floor plan (only reads your install)')
        print('  python tools/mapgen/arena.py output/mapgen/DM-AIFoundry.t3d   the example map (README: Maps from code)')
    print('  README.md lists everything else')
    return 0


if __name__ == '__main__':
    sys.exit(main())
