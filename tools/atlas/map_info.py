"""Title, player count and music of a UT3 map. The map file itself has no title: the menus take it from
UTUIDataProvider_MapInfo sections in the Config .ini files, whose values point into Localization/INT
('<Strings:UTGameUI.FriendlyMapNames.HeatRay>'). The player counts of most maps are in sections of the same name in
the .int files."""
import functools
import re
from pathlib import Path

SECTION = re.compile(r'^\[(\S+)\s+UTUIDataProvider_MapInfo\]', re.I)


def text(path):
    b = path.read_bytes()
    return b.decode('utf-16') if b[:2] in (b'\xff\xfe', b'\xfe\xff') else b.decode('cp1252', 'replace')


@functools.lru_cache(maxsize=2)
def tables(root):
    """(map name -> {key: value} from the ini files, 'file.section.key' -> text), all keys lower case."""
    game = Path(root) / 'UTGame'
    maps, strings = {}, {}
    for f in sorted((game / 'Config').glob('*.ini')):
        cur = None
        for line in text(f).splitlines():
            if line.startswith('['):
                m = SECTION.match(line)
                cur = maps.setdefault(m.group(1).lower(), {}) if m else None
            elif cur is not None and '=' in line:
                k, v = line.split('=', 1)
                cur.setdefault(k.strip().lower(), v.strip().strip('"'))
    for f in (game / 'Localization' / 'INT').glob('*.int'):
        sec, cur = '', None
        for line in text(f).splitlines():
            if line.startswith('['):
                sec = line.strip('[] \t').lower()
                m = SECTION.match(line)
                cur = maps.setdefault(m.group(1).lower(), {}) if m else None
            elif '=' in line:
                k, v = line.split('=', 1)
                if cur is not None:
                    cur.setdefault(k.strip().lower(), v.strip().strip('"'))
                strings.setdefault(f'{f.stem}.{sec}.{k.strip()}'.lower(), v.strip().strip('"'))
    return maps, strings


def read(root, name, rd=None):
    """dict(Title, IdealPlayerCountMin, IdealPlayerCountMax, Song), only what is known."""
    out = {}
    if root:
        maps, strings = tables(str(root))
        sec = maps.get(name.lower(), {})

        def value(key):
            v = sec.get(key, '')
            m = re.match(r'<Strings:([^>]+)>', v, re.I)
            return strings.get(m.group(1).lower(), '') if m else v
        if value('friendlyname'):
            out['Title'] = value('friendlyname')
        n = re.findall(r'\d+', value('numplayers'))
        if n:
            out['IdealPlayerCountMin'], out['IdealPlayerCountMax'] = int(n[0]), int(n[-1])
    if rd is not None:
        for e in rd.pkg.level_actors(['WorldInfo']):
            ref = rd.props(e.index).get('MyMapInfo')
            song = rd.props(ref.value).get('MapMusicInfo') if ref is not None else None
            if song is not None and song.value:
                out['Song'] = re.sub(r'^A_Music_', '', rd.pkg.obj_name(song.value))
    return out
