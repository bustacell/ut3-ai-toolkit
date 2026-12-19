# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
"""Which game this toolkit is for, and where that game is installed: the one place shared code asks.

Each toolkit has a committed toolkit.json at its top level, for example
  {"game": "ut2004", "name": "UT2004", "rootKey": "ut2004Root", ...per-game values...}
and the user's gitignored config.json holds the install folder under rootKey. Shared scripts use

  import toolkit
  toolkit.GAME, toolkit.NAME        'ut2004', 'UT2004'
  toolkit.root()                    the game folder from config.json (absolute)
  toolkit.get('forgeSong', default) a per-game value from toolkit.json

so one copy of a script serves every game it is shared with. Scripts in tools/<sub>/ import it after
sys.path.insert(0, <tools folder>).
"""
import json, os

TOOLS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TOOLS)


def _load(name, required):
    p = os.path.join(ROOT, name)
    if not os.path.exists(p):
        if required:
            raise SystemExit(f'{p} is missing')
        return {}
    with open(p, encoding='utf-8-sig') as f:
        return json.load(f)


INFO = _load('toolkit.json', True)
GAME = INFO['game']
NAME = INFO['name']
ROOT_KEY = INFO['rootKey']


def get(key, default=None):
    return INFO.get(key, default)


def config():
    return _load('config.json', False)


def root(cfg=None):
    """The game folder from config.json (relative paths count from the toolkit folder)."""
    p = (cfg if cfg is not None else config()).get(ROOT_KEY)
    if not p:
        raise SystemExit(f'config.json has no "{ROOT_KEY}" (your {NAME} folder)')
    return p if os.path.isabs(p) else os.path.normpath(os.path.join(ROOT, p))
