# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
r"""Draw map atlas sheets (top-down orthographic floor plans) from atlas_read.py JSON, as PNG and SVG.

  python tools\atlas\atlas_draw.py out\ONS-Torlan.atlas.json out\atlas\ [--width 4096] [--paths] [--routes trails.json]
         [--no-rotate] [--level N] [--labels] [--svg-only]

One sheet per level (atlas_read.py splits stacked maps into levels) plus, for maps with several levels, an overview
sheet with all of them. On a level sheet the floors of that level are coloured by height (low = deep teal, high =
warm sand), the floors below show through faintly, and the outline is the edge of the walkable floor. Every weapon,
vehicle, shield tier, health tier, power-up, ammo magazine, adrenaline pill, objective, teleporter, jump pad, lift,
and player start is drawn as a distinct clean symbol on the map, decoded in the right-hand LEGEND panel (no cluttered
text over the floor plan by default; pass --labels to add on-map text labels).
--paths adds the bots' path network; --routes adds real player trails.
CTF maps are turned so the flag axis runs left (red) to right (blue); --no-rotate keeps Unreal's X to the right.
Both files are drawn from the same list of shapes, so the PNG and the SVG show the same thing.
"""
import argparse
import json
import math
import os
import sys

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))  # tools folder: toolkit.py
import toolkit  # noqa: E402
sys.path.insert(0, HERE)

GAME = toolkit.GAME
ATLAS_HEADER = f'{toolkit.NAME.upper()} MAP ATLAS'
UE2 = ('ut2003', 'ut2004')

FONT_FILES = ['bahnschrift.ttf', 'DejaVuSans.ttf', 'arial.ttf']
FONT_SVG = "Bahnschrift, 'DIN Alternate', 'Barlow Semi Condensed', 'Segoe UI', sans-serif"

INK = (9, 14, 24)
PAPER_GRID = (24, 34, 52)
EDGE = (226, 234, 245)
GHOST = (30, 44, 66)
WHITE = (255, 255, 255)
TEAM = {0: (239, 72, 64), 1: (64, 140, 245), 2: (90, 200, 120), 3: (240, 200, 60), 255: (200, 206, 216)}
COL = dict(weapon=(248, 250, 252), health=(92, 220, 140), armor=(250, 196, 70), ammo=(155, 178, 212),
           powerup=(236, 92, 220), teleporter=(108, 230, 255), jumppad=(255, 150, 60), lift=(155, 184, 255),
           path=(110, 200, 255), route=(255, 255, 255), node=(132, 245, 90), objective=(62, 230, 168),
           vehicle=(255, 140, 56), adrenaline=(100, 240, 232))

WEAPON_NAMES = {'shockrifle': 'SHOCK', 'supershockrifle': 'INSTAGIB', 'ut_flakcannon': 'FLAK', 'ut_eightball': 'ROCKETS',
                'sniperrifle': 'SNIPER', 'pulsegun': 'PULSE', 'ripper': 'RIPPER', 'ut_biorifle': 'BIO',
                'minigun2': 'MINIGUN', 'warheadlauncher': 'REDEEMER', 'enforcer': 'ENFORCER', 'chainsaw': 'CHAINSAW',
                'impacthammer': 'HAMMER', 'translocator': 'TRANSLOC'}
POWERUP_NAMES = {'udamage': 'DAMAGE AMP', 'ut_invisibility': 'INVISIBILITY', 'ut_jumpboots': 'JUMP BOOTS',
                 'ut_shieldbelt': 'SHIELD BELT', 'ut_stealth': 'STEALTH'}
ARMOR_NAMES = {'ut_shieldbelt': 'BELT', 'armor2': 'ARMOR', 'thighpads': 'PADS'}

# UT2003/UT2004 names (weapon bases carry the weapon class in WeaponType)
WEAPON_NAMES.update({'linkgun': 'LINK', 'minigun': 'MINIGUN', 'rocketlauncher': 'ROCKETS', 'flakcannon': 'FLAK',
                     'sniperrifle': 'LIGHTNING', 'classicsniperrifle': 'SNIPER', 'biorifle': 'BIO',
                     'redeemer': 'REDEEMER', 'onsgrenadelauncher': 'GRENADES', 'onsavril': 'AVRIL',
                     'onsminelayer': 'MINES', 'painter': 'ION PAINTER', 'weaponlocker': 'LOCKER',
                     'shieldgun': 'SHIELD GUN', 'assaultrifle': 'ASSAULT'})
POWERUP_NAMES.update({'udamagecharger': 'DAMAGE AMP', 'udamagepack': 'DAMAGE AMP'})
ARMOR_NAMES.update({'shieldcharger': '+50 SHIELD', 'shieldpack': '+50 SHIELD', 'supershieldcharger': '+100 SHIELD',
                    'supershieldpack': '+100 SHIELD'})

# UT3 (atlas classes without their UTWeap_/UTPickupFactory_/UTVehicleFactory_ prefixes)
UT3_POWERUPS = {'udamage': ('pwr_udamage', (236, 92, 220), 'DAMAGE AMP', 38.0),
                'berserk': ('pwr_udamage', (255, 112, 72), 'BERSERK', 38.1),
                'invulnerability': ('pwr_udamage', (255, 226, 110), 'INVULNERABILITY', 38.2),
                'slowfield': ('pwr_udamage', (120, 170, 255), 'SLOW FIELD', 38.3)}
UT3_VEHICLES = {  # label: (symbol, rank); the Necris vehicles share the shape of the Axon vehicle of the same role
    'VIPER': ('veh_manta', 11.5), 'SCAVENGER': ('veh_scorpion', 12.5), 'STEALTHBENDER': ('veh_hellbender', 13.3),
    'NIGHTSHADE': ('veh_hellbender', 13.5), 'NEMESIS': ('veh_goliath', 15.5), 'FURY': ('veh_raptor', 17.5),
    'ERADICATOR': ('veh_spma', 18.5), 'DARKWALKER': ('veh_leviathan', 10.5)}
NECRIS = (196, 148, 255)
if GAME == 'ut3':
    WEAPON_NAMES.update({'sniperrifle': 'SNIPER', 'stinger': 'STINGER', 'avril': 'AVRIL'})
    POWERUP_NAMES.update({k: v[2] for k, v in UT3_POWERUPS.items()}, invisibility='INVISIBILITY', jumpboots='JUMP BOOTS')
    ARMOR_NAMES.update({'shieldbelt': 'BELT', 'vest': 'VEST', 'helmet': 'HELMET'})


def _fmt(v):
    s = f'{v:.1f}'
    return s[:-2] if s.endswith('.0') else s


# ------------------------------------------------------------------------------------------------ shape list ---
class Sheet:
    """A list of shapes in sheet pixels, written out as SVG and rendered as PNG."""

    def __init__(self, w, h, bg):
        self.w, self.h, self.bg = w, h, bg
        self.ops = []

    def poly(self, pts, fill=None, stroke=None, width=1.0, alpha=1.0, dash=None, close=True):
        self.ops.append(('poly', pts, fill, stroke, width, alpha, dash, close))

    def line(self, pts, stroke, width=1.0, alpha=1.0, dash=None):
        self.poly(pts, None, stroke, width, alpha, dash, close=False)

    def circle(self, c, r, fill=None, stroke=None, width=1.0, alpha=1.0, dash=None):
        self.ops.append(('circle', c, r, fill, stroke, width, alpha, dash))

    def text(self, xy, s, size, fill, anchor='lm', weight='normal', alpha=1.0, spacing=0.0, halo=0.0):
        self.ops.append(('text', xy, s, size, fill, anchor, weight, alpha, spacing, halo))

    # --- SVG (compact path-batched output for fast browser loading)
    def svg(self, path):
        def col(c):
            return 'none' if c is None else '#%02x%02x%02x' % c

        out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
               f'viewBox="0 0 {self.w} {self.h}">',
               f'<rect width="100%" height="100%" fill="{col(self.bg)}"/>',
               '<g stroke-linejoin="round" stroke-linecap="round">']

        batch_key = None
        batch_segs = []

        def flush_batch():
            nonlocal batch_key, batch_segs
            if not batch_segs:
                return
            fill, stroke, width, alpha, dash, close = batch_key
            attrs = [f'd="{" ".join(batch_segs)}"', f'fill="{col(fill) if close else "none"}"']
            if stroke is not None:
                attrs.append(f'stroke="{col(stroke)}"')
                attrs.append(f'stroke-width="{_fmt(width)}"')
                if dash:
                    attrs.append(f'stroke-dasharray="{_fmt(dash[0])},{_fmt(dash[1])}"')
            if alpha < 0.999:
                attrs.append(f'opacity="{alpha:.3f}"')
            out.append('<path ' + ' '.join(attrs) + '/>')
            batch_key = None
            batch_segs = []

        for op in self.ops:
            if op[0] == 'poly':
                _, pts, fill, stroke, width, alpha, dash, close = op
                if len(pts) < 2:
                    continue
                dk = (round(dash[0], 1), round(dash[1], 1)) if dash else None
                key = (fill if close else None, stroke, round(width, 2), round(alpha, 3), dk, close)
                seg = 'M' + 'L'.join(f'{_fmt(x)},{_fmt(y)}' for x, y in pts) + ('Z' if close else '')
                if key == batch_key:
                    batch_segs.append(seg)
                else:
                    flush_batch()
                    batch_key = key
                    batch_segs = [seg]
            elif op[0] == 'circle':
                flush_batch()
                _, (x, y), r, fill, stroke, width, alpha, dash = op
                attrs = [f'cx="{_fmt(x)}"', f'cy="{_fmt(y)}"', f'r="{_fmt(r)}"', f'fill="{col(fill)}"']
                if stroke is not None:
                    attrs.append(f'stroke="{col(stroke)}"')
                    attrs.append(f'stroke-width="{_fmt(width)}"')
                    if dash:
                        attrs.append(f'stroke-dasharray="{_fmt(dash[0])},{_fmt(dash[1])}"')
                if alpha < 0.999:
                    attrs.append(f'opacity="{alpha:.3f}"')
                out.append('<circle ' + ' '.join(attrs) + '/>')
            else:
                flush_batch()
                _, (x, y), s, size, fill, anchor, weight, alpha, spacing, halo = op
                ta = {'l': 'start', 'm': 'middle', 'r': 'end'}[anchor[0]]
                base = {'t': 'hanging', 'm': 'central', 'b': 'alphabetic'}.get(anchor[1], 'central')
                esc = s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
                attrs = [f'x="{_fmt(x)}"', f'y="{_fmt(y)}"', f'font-family="{FONT_SVG}"',
                         f'font-size="{size:.1f}"', f'font-weight="{weight}"', f'fill="{col(fill)}"',
                         f'text-anchor="{ta}"', f'dominant-baseline="{base}"']
                if alpha < 0.999:
                    attrs.append(f'opacity="{alpha:.3f}"')
                if spacing:
                    attrs.append(f'letter-spacing="{spacing * size:.2f}"')
                if halo:
                    attrs.append(f'stroke="{col(self.bg)}" stroke-width="{halo:.1f}" paint-order="stroke"')
                out.append('<text ' + ' '.join(attrs) + f'>{esc}</text>')
        flush_batch()
        out.append('</g>')
        out.append('</svg>')
        with open(path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(out))

    # --- PNG (2x supersampled, layers composited with alpha)
    def png(self, path, ss=2):
        W, H = self.w * ss, self.h * ss
        img = Image.new('RGB', (W, H), self.bg)
        layer = None
        draw = None
        cur_alpha = None

        def flush():
            nonlocal layer, draw, cur_alpha, img
            if layer is not None:
                if cur_alpha < 1.0:
                    a = layer.getchannel('A').point(lambda v: int(v * cur_alpha))
                    layer.putalpha(a)
                img.paste(layer, (0, 0), layer)
            layer = draw = cur_alpha = None

        for op in self.ops:
            alpha = op[5] if op[0] == 'poly' else (op[6] if op[0] == 'circle' else op[7])
            if alpha != cur_alpha:
                flush()
                layer = Image.new('RGBA', (W, H), (0, 0, 0, 0))
                draw = ImageDraw.Draw(layer)
                cur_alpha = alpha
            if op[0] == 'poly':
                _, pts, fill, stroke, width, _, dash, close = op
                P = [(x * ss, y * ss) for x, y in pts]
                if close and fill is not None and len(P) >= 3:
                    draw.polygon(P, fill=fill + (255,))
                if stroke is not None and len(P) >= 2:
                    seq = P + [P[0]] if close else P
                    if dash:
                        for a, b in dashed(seq, dash[0] * ss, dash[1] * ss):
                            draw.line([a, b], fill=stroke + (255,), width=max(1, round(width * ss)))
                    else:
                        draw.line(seq, fill=stroke + (255,), width=max(1, round(width * ss)), joint='curve')
            elif op[0] == 'circle':
                _, (x, y), r, fill, stroke, width, _, dash = op
                if fill is not None:
                    box = [(x - r) * ss, (y - r) * ss, (x + r) * ss, (y + r) * ss]
                    draw.ellipse(box, fill=fill + (255,))
                if stroke is not None:
                    if dash:
                        segs = 28
                        seq = [((x + r * math.cos(2 * math.pi * i / segs)) * ss,
                                (y + r * math.sin(2 * math.pi * i / segs)) * ss) for i in range(segs + 1)]
                        for a, b in dashed(seq, dash[0] * ss, dash[1] * ss):
                            draw.line([a, b], fill=stroke + (255,), width=max(1, round(width * ss)))
                    else:
                        box = [(x - r) * ss, (y - r) * ss, (x + r) * ss, (y + r) * ss]
                        draw.ellipse(box, outline=stroke + (255,), width=max(1, round(width * ss)))
            else:
                _, (x, y), s, size, fill, anchor, weight, _, spacing, halo = op
                font = load_font(size * ss, weight)
                anchor = anchor[0] + {'t': 'a'}.get(anchor[1], anchor[1])
                hk = dict(stroke_width=round(halo * ss), stroke_fill=self.bg + (255,)) if halo else {}
                if spacing:
                    draw_spaced(draw, (x * ss, y * ss), s, font, fill + (255,), anchor, spacing * size * ss, hk)
                else:
                    draw.text((x * ss, y * ss), s, font=font, fill=fill + (255,), anchor=anchor, **hk)
        flush()
        img = img.resize((self.w, self.h), Image.LANCZOS)
        img.save(path)


_fonts = {}


def load_font(size, weight='normal'):
    key = (round(size), weight)
    if key not in _fonts:
        f = None
        for name in FONT_FILES:
            try:
                f = ImageFont.truetype(name, max(1, round(size)))
                if weight == 'bold' and name == 'bahnschrift.ttf':
                    try:
                        f.set_variation_by_name('Bold')
                    except Exception:
                        pass
                elif name == 'bahnschrift.ttf':
                    try:
                        f.set_variation_by_name('SemiLight')
                    except Exception:
                        pass
                break
            except OSError:
                continue
        _fonts[key] = f or ImageFont.load_default()
    return _fonts[key]


def draw_spaced(draw, xy, s, font, fill, anchor, gap, hk=None):
    widths = [draw.textlength(ch, font=font) for ch in s]
    total = sum(widths) + gap * (len(s) - 1)
    x, y = xy
    if anchor[0] == 'm':
        x -= total / 2
    elif anchor[0] == 'r':
        x -= total
    xs = []
    for w in widths:
        xs.append(x)
        x += w + gap
    if hk:  # every halo first, so a halo never covers the letter before it
        for ch, cx in zip(s, xs):
            draw.text((cx, y), ch, font=font, fill=hk['stroke_fill'], anchor='l' + anchor[1], **hk)
    for ch, cx in zip(s, xs):
        draw.text((cx, y), ch, font=font, fill=fill, anchor='l' + anchor[1])


def dashed(seq, on, off):
    out = []
    carry, drawing = 0.0, True
    for a, b in zip(seq, seq[1:]):
        L = math.dist(a, b)
        if L == 0:
            continue
        t = 0.0
        while t < L:
            step = (on if drawing else off) - carry
            t2 = min(L, t + step)
            if drawing:
                out.append(((a[0] + (b[0] - a[0]) * t / L, a[1] + (b[1] - a[1]) * t / L),
                            (a[0] + (b[0] - a[0]) * t2 / L, a[1] + (b[1] - a[1]) * t2 / L)))
            if t2 - t < step:
                carry += t2 - t
            else:
                carry = 0.0
                drawing = not drawing
            t = t2
    return out


# -------------------------------------------------------------------------------------------------- the atlas ---
def height_color(t):
    """0..1 -> deep teal .. cyan-grey .. warm sand."""
    stops = [(0.0, (22, 72, 92)), (0.45, (52, 120, 134)), (0.75, (150, 150, 128)), (1.0, (214, 176, 112))]
    t = max(0.0, min(1.0, t))
    for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
        if t <= t1:
            k = (t - t0) / (t1 - t0)
            return tuple(round(c0[i] + (c1[i] - c0[i]) * k) for i in range(3))
    return stops[-1][1]


class View:
    """Unreal (x, y) -> sheet pixels: optional rotation (flag axis horizontal), scale, offset."""

    def __init__(self, atlas, rotate, box, pts, frame=None):
        self.ang = 0.0
        if rotate:
            # the map's long axis horizontal (principal axis of the floor points), red base on the left
            n = len(pts)
            mx, my = sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n
            sxx = sum((p[0] - mx) ** 2 for p in pts)
            syy = sum((p[1] - my) ** 2 for p in pts)
            sxy = sum((p[0] - mx) * (p[1] - my) for p in pts)
            self.ang = -0.5 * math.atan2(2 * sxy, sxx - syy)
            flags = sorted((t for t in atlas['things'] if t['cat'] == 'flag'), key=lambda t: t.get('team', 0))
            if len(flags) >= 2 and self._rot(flags[0]['loc'][:2])[0] > self._rot(flags[1]['loc'][:2])[0]:
                self.ang += math.pi
        rp = [self._rot(p) for p in (frame or pts)]
        minx, maxx = min(p[0] for p in rp), max(p[0] for p in rp)
        miny, maxy = min(p[1] for p in rp), max(p[1] for p in rp)
        if frame:  # breathing room, at least 2048 uu across
            cx, cy = (minx + maxx) / 2, (miny + maxy) / 2
            hw, hh = max(1024, (maxx - minx) * 0.75), max(640, (maxy - miny) * 0.75)
            minx, maxx, miny, maxy = cx - hw, cx + hw, cy - hh, cy + hh
        bx, by, bw, bh = box
        self.s = min(bw / max(1.0, maxx - minx), bh / max(1.0, maxy - miny))
        self.ox = bx + (bw - (maxx - minx) * self.s) / 2 - minx * self.s
        self.oy = by + (bh - (maxy - miny) * self.s) / 2 - miny * self.s

    def _rot(self, p):
        c, s = math.cos(self.ang), math.sin(self.ang)
        return (p[0] * c - p[1] * s, p[0] * s + p[1] * c)

    def __call__(self, p):
        x, y = self._rot(p)
        return (self.ox + x * self.s, self.oy + y * self.s)

    def dir(self, yaw):
        a = yaw * math.pi / 32768.0
        return self._rot((math.cos(a), math.sin(a)))


def in_level(z, lev, lift=48.0):
    return lev['z0'] <= z - lift < lev['z1']


def floor_union(floors, grow=3.0):
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    ps = []
    for f in floors:
        try:
            pg = Polygon([(x, y) for x, y, _ in f['v']])
            if pg.is_valid and pg.area > 1:
                ps.append(pg.buffer(grow, join_style=2))
        except Exception:
            pass
    u = unary_union(ps) if ps else None
    return u.buffer(-grow, join_style=2) if u is not None else None


def rings(geom):
    if geom is None or geom.is_empty:
        return []
    gs = list(geom.geoms) if hasattr(geom, 'geoms') else [geom]
    out = []
    for g in gs:
        if g.geom_type != 'Polygon':
            continue
        out.append(list(g.exterior.coords))
        out += [list(i.coords) for i in g.interiors]
    return out


# -------------------------------------------------------------------------------------- distinct symbol library ---
def star(c, r1, r2, n=5, rot=-math.pi / 2):
    return [(c[0] + (r1 if i % 2 == 0 else r2) * math.cos(rot + i * math.pi / n),
             c[1] + (r1 if i % 2 == 0 else r2) * math.sin(rot + i * math.pi / n)) for i in range(2 * n)]


def _reg_poly(n, r, rot=0.0):
    return [(math.cos(rot + i * 2 * math.pi / n) * r, math.sin(rot + i * 2 * math.pi / n) * r) for i in range(n)]


def _gear_pts(n, r_out, r_in):
    return [(math.cos(i * math.pi / n) * (r_out if i % 2 == 0 else r_in),
             math.sin(i * math.pi / n) * (r_out if i % 2 == 0 else r_in)) for i in range(2 * n)]


def _rect_pts(x, y, w, h):
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


def _arc_pts(cx, cy, r, a0, a1, steps=12):
    return [(cx + r * math.cos(a0 + (a1 - a0) * i / steps),
             cy + r * math.sin(a0 + (a1 - a0) * i / steps)) for i in range(steps + 1)]


def symbol_spec_ut3(cat, cls, lbl):
    """UT3's own items; None for everything that looks the same in the other games."""
    if cat == 'weapon' and cls == 'stinger':
        return ('wpn_minigun', (245, 223, 120), 15.5, 'STINGER', 27, False)
    if cat == 'weapon' and cls == 'avril':
        return ('wpn_avril', (255, 132, 75), 16.0, 'AVRIL', 29, False)
    if cat == 'vehicle' and lbl in UT3_VEHICLES:
        sym, rank = UT3_VEHICLES[lbl]
        axon = lbl in ('STEALTHBENDER', 'ERADICATOR')
        return (sym, (255, 190, 130) if axon else NECRIS, 19.5, lbl, rank, True)
    if cat == 'turret':
        return ('veh_turret', (255, 179, 102), 14.0, lbl or 'TURRET', 19.5, True)
    if cat == 'powerup' and cls in UT3_POWERUPS:
        sym, col, name, rank = UT3_POWERUPS[cls]
        return (sym, col, 18.0, name, rank, False)
    if cat == 'armor' and cls == 'helmet':
        return ('arm_pads', (210, 214, 224), 12.5, 'HELMET', 43.5, False)
    if cat == 'deployable':
        return ('wpn_mines', (120, 230, 200), 15.5, 'DEPLOYABLE', 34, False)
    if cat == 'orb':
        return ('obj_bomb', (132, 235, 255), 18.0, 'ORB SPAWNER', 5, False)
    if cat == 'node' and 'COUNTDOWN' in lbl:
        return ('obj_node', (255, 209, 102), 21.0, 'COUNTDOWN NODE', 2.5, False)
    if cat == 'objective':
        return ('obj_as', (62, 230, 168), 17.0, 'BARRICADE' if 'BARRICADE' in lbl else 'OBJECTIVE', 7, False)
    return None


def symbol_spec(t, game=GAME):
    """Return (sym_key, color_rgb, radius_u, legend_label, sort_rank, oriented) for a thing dict."""
    cat = (t.get('cat') or '').lower()
    cls = (t.get('cls') or '').lower()
    lbl = (t.get('label') or '').upper()
    tm = t.get('team', 0)

    if game == 'ut3':
        spec = symbol_spec_ut3(cat, cls, lbl)
        if spec:
            return spec

    if cat == 'weapon':
        if t.get('locker') or cls == 'weaponlocker':
            return ('wpn_locker', (82, 211, 255), 16.5, 'WEAPON LOCKER', 32, False)
        if cls in ('redeemer', 'warheadlauncher'):
            return ('wpn_redeemer', (255, 209, 102), 19.0, 'REDEEMER', 20, False)
        if cls in ('painter', 'onspainter'):
            return ('wpn_painter', (82, 211, 255), 18.0, 'ION PAINTER', 21, False)
        if cls in ('shockrifle', 'asmd', 'supershockrifle'):
            nm = 'INSTAGIB' if cls == 'supershockrifle' else ('ASMD' if cls == 'asmd' else 'SHOCK RIFLE')
            return ('wpn_shock', (192, 132, 252), 15.5, nm, 22, False)
        if cls in ('flakcannon', 'ut_flakcannon'):
            return ('wpn_flak', (255, 171, 56), 15.5, 'FLAK CANNON', 23, False)
        if cls in ('rocketlauncher', 'ut_eightball', 'eightball'):
            return ('wpn_rocket', (255, 94, 94), 16.0, 'ROCKET LAUNCHER', 24, False)
        if cls == 'sniperrifle' and game in UE2:
            return ('wpn_lightning', (92, 232, 255), 16.0, 'LIGHTNING GUN', 25, False)
        if cls in ('classicsniperrifle', 'sniperrifle', 'rifle'):
            return ('wpn_sniper', (232, 241, 255), 15.5, 'SNIPER RIFLE', 25, False)
        if cls in ('linkgun', 'pulsegun'):
            nm = 'PULSE GUN' if cls == 'pulsegun' else 'LINK GUN'
            return ('wpn_link', (86, 240, 130), 15.5, nm, 26, False)
        if cls in ('minigun', 'minigun2', 'miniguncannon'):
            return ('wpn_minigun', (245, 223, 120), 15.5, 'MINIGUN', 27, False)
        if cls in ('biorifle', 'ut_biorifle', 'gesbiorifle'):
            return ('wpn_bio', (164, 255, 61), 15.5, 'BIO-RIFLE', 28, False)
        if cls in ('ripper', 'razorjack'):
            return ('wpn_ripper', (154, 216, 255), 15.5, 'RIPPER', 29, False)
        if cls == 'onsavril':
            return ('wpn_avril', (255, 132, 75), 16.0, 'AVRIL', 29, False)
        if cls == 'onsgrenadelauncher':
            return ('wpn_grenade', (232, 184, 90), 15.5, 'GRENADE LAUNCHER', 30, False)
        if cls == 'onsminelayer':
            return ('wpn_mines', (255, 117, 151), 16.0, 'MINE LAYER', 31, False)
        nm = WEAPON_NAMES.get(cls, cls.upper() or 'WEAPON')
        return ('wpn_generic', (248, 250, 252), 14.5, nm, 33, False)

    if cat == 'vehicle':
        if 'hovercraft' in cls or lbl == 'MANTA':
            return ('veh_manta', (255, 156, 66), 19.0, 'MANTA', 11, True)
        if 'onsrv' in cls or lbl == 'SCORPION':
            return ('veh_scorpion', (255, 184, 77), 18.0, 'SCORPION', 12, True)
        if 'prv' in cls or lbl == 'HELLBENDER':
            return ('veh_hellbender', (255, 132, 56), 19.0, 'HELLBENDER', 13, True)
        if 'shocktank' in cls or lbl == 'PALADIN':
            return ('veh_paladin', (108, 212, 255), 20.0, 'PALADIN', 14, True)
        if 'tank' in cls or lbl == 'GOLIATH':
            return ('veh_goliath', (255, 102, 41), 20.0, 'GOLIATH', 15, True)
        if 'dualattackcraft' in cls or lbl == 'CICADA':
            return ('veh_cicada', (255, 146, 107), 20.0, 'CICADA', 16, True)
        if 'attackcraft' in cls or lbl == 'RAPTOR':
            return ('veh_raptor', (255, 170, 85), 19.0, 'RAPTOR', 17, True)
        if 'artillery' in cls or lbl == 'SPMA':
            return ('veh_spma', (255, 122, 72), 19.5, 'SPMA', 18, True)
        if 'mas' in cls or lbl == 'LEVIATHAN':
            return ('veh_leviathan', (255, 79, 56), 22.0, 'LEVIATHAN', 10, True)
        return ('veh_hellbender', (255, 140, 56), 18.5, lbl or 'VEHICLE', 19, True)

    if cat == 'turret':
        return ('veh_turret', (255, 179, 102), 14.0, 'TURRET', 19.5, True)

    if cat == 'health':
        if cls in ('healthpack', 'superhealth', 'superhealthcharger', 'superhealthpack', 'newsuperhealthcharger'):
            return ('hlth_keg', (92, 220, 140), 16.0, 'BIG KEG (+100)', 44, False)
        if 'minihealth' in cls or 'vial' in cls:
            return ('hlth_vial', (110, 242, 196), 11.0, 'HEALTH VIAL', 46, False)
        return ('hlth_pack', (92, 220, 140), 12.5, 'HEALTH PACK', 45, False)

    if cat == 'armor':
        if cls in ('supershieldcharger', 'supershieldpack', 'ut_shieldbelt', 'shieldbelt'):
            nm = '+100 SHIELD' if game in UE2 else 'SHIELD BELT'
            return ('arm_super', (255, 209, 71), 16.0, nm, 41, False)
        if cls == 'thighpads':
            return ('arm_pads', (230, 184, 76), 13.5, 'THIGH PADS', 43, False)
        nm = '+50 SHIELD' if game in UE2 else 'BODY ARMOR'
        return ('arm_shield', (250, 196, 70), 14.0, nm, 42, False)

    if cat == 'powerup':
        if 'invisib' in cls or 'stealth' in cls:
            return ('pwr_invis', (181, 158, 255), 17.5, 'INVISIBILITY', 39, False)
        if 'jumpboot' in cls:
            return ('pwr_boots', (255, 138, 226), 17.5, 'JUMP BOOTS', 40, False)
        return ('pwr_udamage', (236, 92, 220), 18.0, 'DAMAGE AMP', 38, False)

    if cat == 'ammo':
        return ('ammo_mag', (155, 178, 212), 9.5, 'AMMO / MAGAZINE', 48, False)
    if cat == 'adrenaline':
        return ('adren_pill', (100, 240, 232), 9.5, 'ADRENALINE', 47, False)

    if cat == 'core':
        return ('obj_core', TEAM.get(tm, TEAM[0]), 28.0, 'POWER CORE', 1, False)
    if cat == 'node':
        return ('obj_node', (132, 245, 90), 21.0, 'POWER NODE', 2, False)
    if cat == 'flag':
        return ('obj_flag', TEAM.get(tm, TEAM[0]), 26.0, 'FLAG BASE', 3, False)
    if cat == 'goal':
        return ('obj_goal', TEAM.get(tm, TEAM[0]), 26.0, 'BALL GOAL', 4, False)
    if cat == 'bomb':
        return ('obj_bomb', (255, 190, 59), 21.0, 'BALL SPAWN', 5, False)
    if cat in ('dompoint', 'controlpoint'):
        return ('obj_dom', (216, 109, 255), 21.0, 'DOMINATION POINT', 6, False)
    if cat == 'objective':
        return ('obj_as', (62, 230, 168), 20.0, 'OBJECTIVE (ORDER)', 7, False)

    if cat == 'teleporter':
        return ('nav_tele', (108, 230, 255), 15.0, 'TELEPORTER', 50, False)
    if cat == 'jumppad':
        return ('nav_jump', (255, 150, 60), 14.0, 'JUMP PAD', 51, False)
    if cat == 'lift':
        return ('nav_lift', (155, 184, 255), 14.5, 'LIFT', 52, False)
    if cat == 'spawn':
        return ('nav_spawn', TEAM.get(tm, TEAM[255]), 12.5, 'PLAYER START', 53, True)

    return ('wpn_generic', WHITE, 13.0, cat.upper() or 'ITEM', 60, False)


def draw_symbol(sheet, sym_key, col, c, r, angle=0.0, badge=None):
    """Draw a normalized [-1, +1] symbol at pixel center c with scale r and optional rotation."""
    cx, cy = c
    ca, sa = math.cos(angle), math.sin(angle)

    def xform(pts):
        if angle:
            return [(cx + (px * ca - py * sa) * r, cy + (px * sa + py * ca) * r) for px, py in pts]
        return [(cx + px * r, cy + py * r) for px, py in pts]

    def pt(px, py):
        if angle:
            return (cx + (px * ca - py * sa) * r, cy + (px * sa + py * ca) * r)
        return (cx + px * r, cy + py * r)

    def poly(pts, fill=None, stroke=None, sw=0.2, alpha=1.0, close=True):
        sheet.poly(xform(pts), fill, stroke, max(0.8, sw * r), alpha, None, close)

    def line(x1, y1, x2, y2, stroke, sw=0.2, alpha=1.0):
        sheet.line(xform([(x1, y1), (x2, y2)]), stroke, max(0.8, sw * r), alpha)

    def circ(px, py, rr, fill=None, stroke=None, sw=0.2, alpha=1.0, dash=None):
        d = (dash[0] * r, dash[1] * r) if dash else None
        sheet.circle(pt(px, py), rr * r, fill, stroke, max(0.8, sw * r), alpha, d)

    # ---------- WEAPONS ----------
    if sym_key == 'wpn_locker':
        poly(_rect_pts(-0.96, -0.82, 1.92, 1.64), INK, col, 0.22)
        line(-0.56, -0.36, 0.56, -0.36, col, 0.18)
        line(-0.56, 0.0, 0.56, 0.0, WHITE, 0.18)
        line(-0.56, 0.36, 0.56, 0.36, col, 0.18)
    elif sym_key == 'wpn_redeemer':
        circ(0, 0, 1.32, col, None, 0.1, 0.18)
        circ(0, 0, 1.0, INK, col, 0.2)
        poly([(0, 0), (-0.36, -0.74), (0.36, -0.74)], col)
        poly([(0, 0), (0.76, 0.06), (0.42, 0.68)], col)
        poly([(0, 0), (-0.42, 0.68), (-0.76, 0.06)], col)
        circ(0, 0, 0.26, INK)
        circ(0, 0, 0.14, (255, 92, 92))
    elif sym_key == 'wpn_painter':
        circ(0, 0, 1.24, col, None, 0.1, 0.16)
        circ(0, 0, 0.96, INK, col, 0.18)
        circ(0, 0, 0.48, None, col, 0.15)
        line(0, -1.0, 0, 0.0, (255, 190, 59), 0.22)
        circ(0, 0, 0.2, (255, 190, 59))
    elif sym_key == 'wpn_shock':
        circ(0, 0, 1.0, INK, col, 0.2)
        circ(0, 0, 0.56, None, col, 0.16)
        circ(0, 0, 0.24, WHITE)
        for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
            line(sx * 0.68, sy * 0.68, sx * 0.44, sy * 0.44, col, 0.16)
    elif sym_key == 'wpn_flak':
        circ(0, 0, 1.0, INK, col, 0.18)
        poly([(0, 0.56), (-0.18, -0.68), (0.18, -0.68)], col)
        poly([(-0.14, 0.52), (-0.72, -0.28), (-0.42, -0.52)], col)
        poly([(0.14, 0.52), (0.42, -0.52), (0.72, -0.28)], col)
    elif sym_key == 'wpn_rocket':
        circ(0, 0, 1.0, INK, col, 0.18)
        poly([(0, -0.76), (0.28, -0.22), (0.28, 0.38), (0.58, 0.66), (0.22, 0.54),
              (0, 0.72), (-0.22, 0.54), (-0.58, 0.66), (-0.28, 0.38), (-0.28, -0.22)], col)
        circ(0, -0.1, 0.14, WHITE)
    elif sym_key == 'wpn_lightning':
        circ(0, 0, 1.0, INK, col, 0.18)
        poly([(0.16, -0.78), (-0.46, 0.08), (0.02, 0.08), (-0.18, 0.78), (0.48, -0.1), (0.0, -0.1)], col)
    elif sym_key == 'wpn_sniper':
        circ(0, 0, 1.0, INK, col, 0.18)
        circ(0, 0, 0.54, None, col, 0.14)
        line(0, -0.92, 0, -0.28, col, 0.15)
        line(0, 0.28, 0, 0.92, col, 0.15)
        line(-0.92, 0, -0.28, 0, col, 0.15)
        line(0.28, 0, 0.92, 0, col, 0.15)
        circ(0, 0, 0.12, (255, 92, 92))
    elif sym_key == 'wpn_link':
        circ(0, 0, 1.0, INK, col, 0.18)
        poly([(-0.22, -0.48), (-0.66, 0), (-0.22, 0.48)], None, col, 0.2, close=False)
        poly([(0.22, -0.48), (0.66, 0), (0.22, 0.48)], None, col, 0.2, close=False)
        line(-0.46, 0, 0.46, 0, WHITE, 0.18)
    elif sym_key == 'wpn_minigun':
        circ(0, 0, 1.0, INK, col, 0.18)
        for i in range(6):
            a = i * math.pi / 3
            circ(math.cos(a) * 0.5, math.sin(a) * 0.5, 0.18, col)
        circ(0, 0, 0.16, WHITE)
    elif sym_key == 'wpn_bio':
        circ(0, 0, 1.0, INK, col, 0.18)
        circ(0, -0.36, 0.29, col)
        circ(-0.34, 0.28, 0.29, col)
        circ(0.34, 0.28, 0.29, col)
    elif sym_key == 'wpn_ripper':
        circ(0, 0, 1.0, INK, col, 0.16)
        poly(_gear_pts(6, 0.78, 0.46), col)
        circ(0, 0, 0.24, INK)
    elif sym_key == 'wpn_avril':
        poly(_rect_pts(-0.92, -0.92, 1.84, 1.84), INK, col, 0.2)
        poly([(0, -0.62), (0.5, 0.16), (0.18, 0.16), (0.18, 0.62), (-0.18, 0.62), (-0.18, 0.16), (-0.5, 0.16)], col)
    elif sym_key == 'wpn_grenade':
        circ(0, 0, 1.0, INK, col, 0.18)
        poly(_rect_pts(-0.42, -0.34, 0.84, 0.94), col)
        line(-0.42, 0.12, 0.42, 0.12, INK, 0.16)
        poly(_rect_pts(-0.2, -0.64, 0.4, 0.26), WHITE)
        line(0.18, -0.54, 0.5, -0.68, WHITE, 0.14)
    elif sym_key == 'wpn_mines':
        circ(0, 0, 1.0, INK, col, 0.18)
        line(-0.7, -0.48, 0.7, 0.48, col, 0.16)
        line(-0.7, 0.48, 0.7, -0.48, col, 0.16)
        line(0, -0.74, 0, 0.74, col, 0.14)
        circ(0, 0, 0.38, col, INK, 0.12)
    elif sym_key == 'wpn_generic':
        poly([(0, -1), (1, 0), (0, 1), (-1, 0)], INK, col, 0.24)
        circ(0, 0, 0.32, col)

    # ---------- VEHICLES ----------
    elif sym_key == 'veh_manta':
        circ(0, 0, 1.06, INK, None, 0.1, 0.85)
        poly([(0.92, 0), (0.1, -0.96), (-0.72, -0.82), (-0.36, -0.2), (-0.88, 0),
              (-0.36, 0.2), (-0.72, 0.82), (0.1, 0.96)], INK, col, 0.2)
        circ(0.12, 0, 0.24, col)
    elif sym_key == 'veh_scorpion':
        circ(0, 0, 1.02, INK, None, 0.1, 0.85)
        poly([(0.96, -0.44), (0.35, -0.58), (-0.76, -0.58), (-0.88, -0.26), (-0.88, 0.26),
              (-0.76, 0.58), (0.35, 0.58), (0.96, 0.44), (0.46, 0.16), (0.46, -0.16)], INK, col, 0.2)
        circ(-0.18, 0, 0.24, col)
    elif sym_key == 'veh_hellbender':
        circ(0, 0, 1.04, INK, None, 0.1, 0.85)
        poly(_rect_pts(-0.88, -0.62, 1.76, 1.24), INK, col, 0.2)
        line(0.36, -0.46, 0.36, 0.46, col, 0.18)
        circ(-0.32, 0, 0.26, col)
    elif sym_key == 'veh_goliath':
        circ(0, 0, 1.08, INK, None, 0.1, 0.85)
        poly(_rect_pts(-0.86, -0.74, 1.46, 1.48), INK, col, 0.2)
        line(-0.12, 0, 1.04, 0, WHITE, 0.24)
        circ(-0.14, 0, 0.36, col, INK, 0.1)
    elif sym_key == 'veh_paladin':
        circ(0, 0, 1.1, INK, None, 0.1, 0.85)
        poly(_rect_pts(-0.88, -0.6, 1.32, 1.2), INK, (255, 140, 56), 0.2)
        circ(-0.24, 0, 0.28, (255, 140, 56))
        poly(_arc_pts(0.22, 0, 0.78, -1.1, 1.1, 12), None, col, 0.24, close=False)
    elif sym_key == 'veh_raptor':
        circ(0, 0, 1.06, INK, None, 0.1, 0.85)
        poly([(1.0, 0), (-0.48, -0.92), (-0.22, -0.22), (-0.88, -0.44), (-0.7, 0),
              (-0.88, 0.44), (-0.22, 0.22), (-0.48, 0.92)], INK, col, 0.2)
        circ(0.18, 0, 0.18, WHITE)
    elif sym_key == 'veh_cicada':
        circ(0, 0, 1.08, INK, None, 0.1, 0.85)
        poly([(0.92, 0), (0.22, -0.3), (0.06, -0.96), (-0.42, -0.88), (-0.36, -0.22),
              (-0.94, -0.34), (-0.94, 0.34), (-0.36, 0.22), (-0.42, 0.88), (0.06, 0.96), (0.22, 0.3)], INK, col, 0.19)
        circ(0.28, 0, 0.2, col)
    elif sym_key == 'veh_spma':
        circ(0, 0, 1.06, INK, None, 0.1, 0.85)
        poly(_rect_pts(-0.92, -0.58, 1.84, 1.16), INK, col, 0.2)
        circ(-0.36, 0, 0.34, None, WHITE, 0.18)
        line(-0.36, 0, 0.72, 0, col, 0.22)
    elif sym_key == 'veh_leviathan':
        circ(0, 0, 1.16, col, None, 0.1, 0.16)
        poly(_reg_poly(8, 0.98, math.pi / 8), INK, col, 0.22)
        line(0, 0, 0.96, 0, WHITE, 0.24)
        circ(0, 0, 0.32, col)
    elif sym_key == 'veh_turret':
        circ(0, 0, 0.86, INK, col, 0.24)
        line(-1.1, 0, 1.15, 0, col, 0.22)
        line(0, -1.05, 0, 1.05, col, 0.16)
        circ(0, 0, 0.32, col)

    # ---------- HEALTH ----------
    elif sym_key == 'hlth_keg':
        circ(0, 0, 1.24, (255, 209, 102), None, 0.1, 0.18)
        circ(0, 0, 1.0, INK, (255, 209, 102), 0.22)
        poly(_rect_pts(-0.24, -0.66, 0.48, 1.32), col)
        poly(_rect_pts(-0.66, -0.24, 1.32, 0.48), col)
    elif sym_key == 'hlth_pack':
        circ(0, 0, 1.04, INK)
        poly(_rect_pts(-0.28, -0.82, 0.56, 1.64), col)
        poly(_rect_pts(-0.82, -0.28, 1.64, 0.56), col)
    elif sym_key == 'hlth_vial':
        poly(_rect_pts(-0.56, -0.96, 1.12, 1.92), INK, col, 0.26)
        poly(_rect_pts(-0.28, -0.2, 0.56, 0.86), col)
        line(-0.36, -0.94, 0.36, -0.94, WHITE, 0.24)

    # ---------- ARMOR / SHIELDS ----------
    elif sym_key == 'arm_super':
        circ(0, 0, 1.22, col, None, 0.1, 0.18)
        poly([(-0.92, -0.84), (0.92, -0.84), (0.8, 0.18), (0, 1.02), (-0.8, 0.18)], col, WHITE, 0.2)
        poly([(-0.46, -0.2), (0, 0.34), (0.46, -0.2)], None, INK, 0.24, close=False)
    elif sym_key == 'arm_shield':
        poly([(-0.92, -0.82), (0.92, -0.82), (0.78, 0.18), (0, 1.0), (-0.78, 0.18)], col, INK, 0.22)
    elif sym_key == 'arm_pads':
        circ(0, 0, 1.0, INK, None, 0.1, 0.85)
        poly([(-0.86, -0.72), (-0.14, -0.72), (-0.22, 0.72), (-0.78, 0.44)], col, INK, 0.14)
        poly([(0.14, -0.72), (0.86, -0.72), (0.78, 0.44), (0.22, 0.72)], col, INK, 0.14)

    # ---------- POWER-UPS ----------
    elif sym_key == 'pwr_udamage':
        circ(0, 0, 1.24, None, col, 0.16, 0.6)
        poly(star((0, 0), 0.96, 0.42, 5), col, INK, 0.16)
    elif sym_key == 'pwr_invis':
        circ(0, 0, 1.04, INK, col, 0.2, 1.0, dash=(0.32, 0.24))
        poly([(-0.68, 0), (0, -0.44), (0.68, 0), (0, 0.44)], None, col, 0.18)
        circ(0, 0, 0.2, col)
    elif sym_key == 'pwr_boots':
        circ(0, 0, 1.0, INK, col, 0.18)
        poly([(-0.56, 0.08), (0, -0.54), (0.56, 0.08)], None, col, 0.24, close=False)
        poly([(-0.56, 0.56), (0, -0.06), (0.56, 0.56)], None, col, 0.24, close=False)

    # ---------- AMMO / ADRENALINE ----------
    elif sym_key == 'ammo_mag':
        poly(_rect_pts(-0.92, -0.82, 1.84, 1.64), INK, col, 0.26)
        line(-0.42, -0.44, -0.42, 0.44, col, 0.26)
        line(0.0, -0.44, 0.0, 0.44, col, 0.26)
        line(0.42, -0.44, 0.42, 0.44, col, 0.26)
    elif sym_key == 'adren_pill':
        poly(_rect_pts(-0.96, -0.54, 1.92, 1.08), INK, col, 0.26)
        poly(_rect_pts(-0.78, -0.34, 0.78, 0.68), col)

    # ---------- OBJECTIVES ----------
    elif sym_key == 'obj_core':
        circ(0, 0, 1.55, col, None, 0.1, 0.16)
        poly(_reg_poly(6, 1.0, math.pi / 6), INK, col, 0.22)
        circ(0, 0, 0.38, col)
    elif sym_key == 'obj_node':
        circ(0, 0, 1.45, col, None, 0.1, 0.14)
        poly(_reg_poly(8, 1.0, math.pi / 8), INK, col, 0.22)
        poly(star((0, 0), 0.54, 0.2, 4), col)
    elif sym_key == 'obj_flag':
        circ(0, 0, 1.55, col, None, 0.1, 0.16)
        circ(0, 0, 1.0, INK, col, 0.22)
        line(-0.28, 0.52, -0.28, -0.56, EDGE, 0.16)
        poly([(-0.28, -0.56), (0.54, -0.26), (-0.28, 0.04)], col)
    elif sym_key == 'obj_goal':
        circ(0, 0, 1.48, col, None, 0.1, 0.16)
        circ(0, 0, 1.0, INK, col, 0.24)
        circ(0, 0, 0.46, None, WHITE, 0.16)
    elif sym_key == 'obj_bomb':
        circ(0, 0, 1.45, col, None, 0.1, 0.18)
        circ(0, 0, 0.96, col, INK, 0.2)
        line(-0.82, 0, 0.82, 0, INK, 0.18)
        circ(0, 0, 0.24, INK)
    elif sym_key == 'obj_dom':
        circ(0, 0, 1.4, col, None, 0.1, 0.15)
        poly([(0, -1), (1, 0), (0, 1), (-1, 0)], INK, col, 0.22)
        if badge:
            sheet.text(c, str(badge), r * 0.95, col, 'mm', 'bold')
        else:
            circ(0, 0, 0.3, col)
    elif sym_key == 'obj_as':
        circ(0, 0, 1.4, col, None, 0.1, 0.15)
        poly([(0, -1), (1, 0), (0, 1), (-1, 0)], INK, col, 0.22)
        sheet.text(c, str(badge or '!'), r * 0.92, col, 'mm', 'bold')

    # ---------- NAVIGATION ----------
    elif sym_key == 'nav_tele':
        circ(0, 0, 0.96, INK, col, 0.26)
        circ(0, 0, 0.44, None, col, 0.18)
    elif sym_key == 'nav_jump':
        poly([(-0.58, 0.1), (0, -0.52), (0.58, 0.1)], None, col, 0.28, close=False)
        poly([(-0.58, 0.64), (0, 0.02), (0.58, 0.64)], None, col, 0.28, close=False)
    elif sym_key == 'nav_lift':
        poly(_rect_pts(-0.92, -0.78, 1.84, 1.56), (40, 50, 74), col, 0.22)
        poly([(-0.36, -0.14), (0, -0.5), (0.36, -0.14)], None, WHITE, 0.18, close=False)
        poly([(-0.36, 0.18), (0, 0.54), (0.36, 0.18)], None, WHITE, 0.18, close=False)
    elif sym_key == 'nav_spawn':
        poly([(1.1, 0), (-0.55, 0.72), (-0.18, 0), (-0.55, -0.72)], col, INK, 0.2, 0.95)
    else:
        circ(0, 0, 0.85, INK, col, 0.22)
        circ(0, 0, 0.3, col)


def draw_sheet(atlas, level_idx, out_base, width=4096, paths=False, routes=None, rotate=True, overview=False,
               show_labels=False, write_png=True):
    levels = atlas['levels']
    lev = None if overview else levels[level_idx]
    H = round(width * 9 / 16)
    sheet = Sheet(width, H, INK)
    panel = round(width * 0.24)
    m = round(width * 0.035)
    box = (m, m, width - panel - 2 * m, H - 2 * m)
    pts = [p[:2] for f in atlas['floors'] for p in f['v']]
    frame = None
    if not overview:  # a small level (a tower floor) is framed on its own floors, with room around them
        own = [p[:2] for f in atlas['floors'] if lev['z0'] <= f['z'] < lev['z1'] for p in f['v']]
        if own:
            full = View(atlas, rotate, box, pts)

            def extent(ps):
                r = [full._rot(p) for p in ps]
                return (max(q[0] for q in r) - min(q[0] for q in r)) * (max(q[1] for q in r) - min(q[1] for q in r))

            if extent(own) < 0.2 * extent(pts):
                frame = own
    view = View(atlas, rotate, box, pts, frame)
    u = width / 4096.0  # line widths and sizes scale with the sheet

    # grid: adaptive 512..2048 uu
    span = max(atlas['bounds'][3] - atlas['bounds'][0], atlas['bounds'][4] - atlas['bounds'][1])
    g = 2048 if span > 14000 else (1024 if span > 7000 else 512)
    minx, miny = atlas['bounds'][0] - g, atlas['bounds'][1] - g
    maxx, maxy = atlas['bounds'][3] + g, atlas['bounds'][4] + g
    x = math.floor(minx / g) * g
    while x <= maxx:
        sheet.line([view((x, miny)), view((x, maxy))], PAPER_GRID, 1.0 * u, 0.55)
        x += g
    y = math.floor(miny / g) * g
    while y <= maxy:
        sheet.line([view((minx, y)), view((maxx, y))], PAPER_GRID, 1.0 * u, 0.55)
        y += g

    floors = atlas['floors']
    if overview:
        mine = floors
        below = []
    else:
        mine = [f for f in floors if lev['z0'] <= f['z'] < lev['z1']]
        below = [f for f in floors if f['z'] < lev['z0']]
    zs = sorted(f['z'] for f in mine) or [0]
    zlo, zhi = zs[int(0.02 * (len(zs) - 1))], zs[int(0.98 * (len(zs) - 1))]

    if below:
        for ring in rings(floor_union(below)):
            sheet.poly([view(p) for p in ring], GHOST, (60, 78, 104), 1.2 * u, 0.55)
    for f in sorted(mine, key=lambda f: f['z']):
        t = (f['z'] - zlo) / (zhi - zlo) if zhi > zlo else 0.5
        c = height_color(t)
        if f['slope'] > 0.05:  # ramps a touch lighter
            c = tuple(min(255, v + 14) for v in c)
        P = [view(p[:2]) for p in f['v']]
        sheet.poly(P, c, c, 0.9 * u, 1.0)
    for ring in rings(floor_union(mine)):
        sheet.poly([view(p) for p in ring], None, EDGE, 2.4 * u, 0.95)

    def here(z):
        return overview or in_level(z, lev)

    # lifts and doors
    has_lift = False
    for mv in atlas['movers']:
        if not here(mv['z']) and not (mv['lift'] and here(mv['z'] + max((t[2] for t in mv['travel']), default=0))):
            continue
        P = [view(p) for p in mv['poly']]
        col = COL['lift'] if mv['lift'] else (150, 150, 160)
        sheet.poly(P, (40, 50, 74), col, 2.0 * u, 0.9)
        hatch(sheet, mv['poly'], view, col, 0.45, 26 * u / view.s if view.s else 30)
        if mv['lift']:
            has_lift = True
            if show_labels:
                c = centroid(P)
                rise = max((t[2] for t in mv['travel']), key=abs, default=0)
                below_y = max(p[1] for p in P) + 14 * u
                sheet.text((c[0], below_y), ('LIFT ' + ('+' if rise > 0 else '') + f'{rise:.0f}'), 15 * u, col, 'mm',
                           'bold', 1.0, 0.12, halo=4 * u)

    if paths:
        P = atlas['nav']['points']
        for a, b, fl, d in atlas['nav']['links']:
            pa, pb = P[a]['loc'], P[b]['loc']
            if here(pa[2]) and here(pb[2]):
                sheet.line([view(pa[:2]), view(pb[:2])], COL['path'], 1.2 * u, 0.35)
        for name, p in P.items():
            if here(p['loc'][2]):
                sheet.circle(view(p['loc'][:2]), 3.0 * u, COL['path'], None, 1.0, 0.6)

    if routes:
        for tr in routes:
            pts2 = [view(p[:2]) for p in tr['p'] if here(p[2])]
            if len(pts2) > 2:
                sheet.line(pts2, TEAM.get(tr.get('team', 0), COL['route']), 1.6 * u, 0.18)

    # Onslaught PowerNode links
    has_onslinks = False
    for a, b in atlas.get('onslinks', []):
        if here(a[2]) or here(b[2]):
            has_onslinks = True
            sheet.line([view(a[:2]), view(b[:2])], COL['node'], 5 * u, 0.55, dash=(22 * u, 12 * u))

    # things (distinct symbols; optional labels only when show_labels=True)
    labels = []
    legend_map = {}  # dedup key -> (sort_rank, sym_key, color, legend_label, badge)
    order = ['jumppad', 'teleporter', 'ammo', 'adrenaline', 'health', 'armor', 'powerup', 'turret', 'vehicle',
             'weapon', 'deployable', 'spawn', 'dompoint', 'controlpoint', 'bomb', 'orb', 'goal', 'objective', 'node', 'core', 'flag']
    for t in sorted((t for t in atlas['things'] if t['cat'] in order), key=lambda t: order.index(t['cat'])):
        if not here(t['loc'][2]):
            continue
        c = view(t['loc'][:2])
        draw_thing(sheet, t, c, view, u, labels, here)
        sym_key, col, _, leg_lbl, rank, _ = symbol_spec(t, GAME)
        # Keep legend crisp: deduplicate generic/team items cleanly
        if sym_key in ('obj_core', 'obj_flag', 'obj_goal', 'nav_spawn'):
            dedup = sym_key
            leg_col = TEAM[0] if sym_key != 'nav_spawn' else TEAM[0]
        elif sym_key == 'wpn_generic' or GAME == 'ut3':  # UT3: several items share a symbol shape
            dedup = (sym_key, leg_lbl)
            leg_col = col
        else:
            dedup = sym_key
            leg_col = col
        if dedup not in legend_map:
            badge = 'A' if sym_key == 'obj_dom' else ('1' if sym_key == 'obj_as' else None)
            legend_map[dedup] = (rank, sym_key, leg_col, leg_lbl, badge)

    if has_lift:
        legend_map['nav_lift'] = (52, 'nav_lift', COL['lift'], 'LIFT', None)

    if show_labels:
        for (x, y), s, col, size in labels:
            sheet.text((x, y), s, size, col, 'lm', 'bold', 1.0, 0.10, halo=5 * u)

    legend_rows = sorted(legend_map.values(), key=lambda r: (r[0], r[3]))
    draw_panel(sheet, atlas, lev, levels, width, H, panel, m, u, view, overview, paths, routes,
               legend_rows, has_onslinks, span)
    os.makedirs(os.path.dirname(os.path.abspath(out_base)), exist_ok=True)
    sheet.svg(out_base + '.svg')
    if write_png:
        sheet.png(out_base + '.png')
    return out_base


def centroid(P):
    return (sum(p[0] for p in P) / len(P), sum(p[1] for p in P) / len(P))


def hatch(sheet, poly, view, col, alpha, step):
    from shapely.geometry import LineString, Polygon
    pg = Polygon(poly)
    minx, miny, maxx, maxy = pg.bounds
    d = maxx - minx + maxy - miny
    k = minx + miny - (maxy - miny)
    while k < maxx + maxy:
        ln = LineString([(k, miny - d), (k + 2 * d, miny + d)]).intersection(pg)
        for seg in (list(ln.geoms) if hasattr(ln, 'geoms') else [ln]):
            if seg.geom_type == 'LineString' and not seg.is_empty:
                sheet.line([view(p) for p in seg.coords], col, 1.0, alpha)
        k += step


def draw_thing(sheet, t, c, view, u, labels, here):
    cat, cls = t['cat'], t['cls'].lower()
    x, y = c
    sym_key, col, r_base, leg_lbl, _, oriented = symbol_spec(t, GAME)
    if t.get('legend') and cat in ('core', 'goal', 'node', 'bomb', 'dompoint', 'controlpoint', 'objective', 'flag'):
        r_base = min(r_base, 16.0)
    r = r_base * u

    # Teleporter destination link & jump pad trajectory arc
    if cat == 'teleporter':
        d = t.get('dest')
        if d and here(d[2]):
            sheet.line([c, view(d[:2])], COL['teleporter'], 2.0 * u, 0.6, dash=(10 * u, 8 * u))
    elif cat == 'jumppad':
        k = t.get('kick', [0, 0, 0])
        h = math.hypot(k[0], k[1])
        if h > 1:
            dx, dy = view._rot((k[0] / h, k[1] / h))
        else:
            dx, dy = 0.0, -1.0
        reach = min(900.0, h * (2 * max(k[2], 1) / 950.0)) * view.s
        if reach > 10 * u:
            sheet.line([c, (x + dx * reach, y + dy * reach)], COL['jumppad'], 2.2 * u, 0.7, dash=(4 * u, 7 * u))
        ang = math.atan2(dy, dx) + math.pi / 2
        draw_symbol(sheet, sym_key, col, c, r, angle=ang)
        return

    ang = 0.0
    if oriented:
        dx, dy = view.dir(t.get('yaw', 0))
        ang = math.atan2(dy, dx)

    badge = None
    if sym_key == 'obj_dom':
        lb = t.get('label', '')
        badge = lb if len(lb) <= 2 else ''
    elif sym_key == 'obj_as':
        n = t.get('order')
        badge = str(n) if n else '!'

    draw_symbol(sheet, sym_key, col, c, r, angle=ang, badge=badge)

    # Optional on-map labels (only rendered when draw_sheet(..., show_labels=True))
    if cat == 'weapon':
        name = WEAPON_NAMES.get(cls, t['cls'].upper())
        if t.get('locker'):
            name = ' / '.join(WEAPON_NAMES.get(w.lower(), w.upper()) for w in t['locker'])
        labels.append(((x + r + 6 * u, y), name, col, 15 * u))
    elif cat == 'health' and sym_key == 'hlth_keg':
        labels.append(((x + r + 6 * u, y), 'KEG', col, 14 * u))
    elif cat == 'armor':
        labels.append(((x + r + 6 * u, y), ARMOR_NAMES.get(cls, 'ARMOR'), col, 14 * u))
    elif cat == 'powerup':
        labels.append(((x + r + 8 * u, y), POWERUP_NAMES.get(cls, t['cls'].upper()), col, 15 * u))
    elif cat == 'flag':
        labels.append(((x + r + 10 * u, y), ['RED', 'BLUE', 'GREEN', 'GOLD'][t.get('team', 0) % 4] + ' FLAG', col, 20 * u))
    elif cat in ('core', 'goal'):
        name = ['RED', 'BLUE'][t.get('team', 0) % 2] + (' CORE' if cat == 'core' else ' GOAL')
        labels.append(((x + r + 10 * u, y), name, col, 20 * u))
    elif cat == 'node':
        labels.append(((x + r + 6 * u, y), 'NODE', col, 15 * u))
    elif cat in ('bomb', 'dompoint', 'controlpoint'):
        s = 'BALL' if cat == 'bomb' else t.get('label', '?')
        labels.append(((x + r + 8 * u, y), 'BALL' if cat == 'bomb' else 'POINT ' + s, col, 17 * u))
    elif cat == 'objective':
        labels.append(((x + r + 6 * u, y), t.get('label', '').upper()[:34], col, 14 * u))
    elif cat == 'vehicle':
        labels.append(((x + r + 6 * u, y), t.get('label', 'VEHICLE'), col, 13 * u))


def draw_panel(sheet, atlas, lev, levels, W, H, panel, m, u, view, overview, paths, routes,
               legend_rows=None, has_onslinks=False, span=4096):
    x0 = W - panel - m * 0.2
    sheet.line([(x0, m), (x0, H - m)], (60, 74, 98), 1.4 * u)
    px = x0 + m * 0.85
    pw = W - m * 0.7 - px
    y = m + 20 * u
    sheet.text((px, y), ATLAS_HEADER, 20 * u, (140, 160, 190), 'lt', 'normal', 1.0, 0.35)
    y += 54 * u
    name = atlas['map']
    size = 72 * u if len(name) < 14 else (58 * u if len(name) < 20 else 44 * u)
    sheet.text((px, y), name.upper(), size, EDGE, 'lt', 'bold')
    y += size * 1.25
    if overview:
        sub = f'ALL {len(levels)} LEVELS' if len(levels) > 1 else 'FLOOR PLAN'
    else:
        sub = (lev['name'].upper() + f'  OF {len(levels)}') if len(levels) > 1 else 'FLOOR PLAN'
    sheet.text((px, y), sub, 25 * u, (226, 190, 120), 'lt', 'normal', 1.0, 0.25)
    y += 72 * u

    # level stack diagram
    if len(levels) > 1:
        zs = []
        for lv in levels:
            fz = sorted(f['z'] for f in atlas['floors'] if lv['z0'] <= f['z'] < lv['z1'])
            zs.append(fz[len(fz) // 2] if fz else (zs[-1] if zs else 0.0))
        bw, bh, skew = panel * 0.52, 26 * u, 24 * u
        span_z = max(1.0, zs[-1] - zs[0])
        room = min((len(levels) - 1) * 58 * u, 260 * u)
        tops = [0.0]
        for i in range(1, len(levels)):
            gap = max(bh + 7 * u, room * (zs[i] - zs[i - 1]) / span_z)
            tops.append(tops[-1] + gap)
        for i in range(len(levels) - 1, -1, -1):
            active = overview or levels[i] is lev
            yy = y + tops[-1] - tops[i]
            P = [(px + skew, yy), (px + bw + skew, yy), (px + bw, yy + bh), (px, yy + bh)]
            sheet.poly(P, (214, 176, 112) if active else (34, 48, 70), (120, 140, 170), 1.2 * u)
            label = levels[i]['name'].upper() + (f'   +{(zs[i] - zs[0]) / 52.5:.0f} M' if i else '')
            sheet.text((px + bw + skew + 14 * u, yy + bh / 2), label, 16 * u,
                       EDGE if active else (110, 126, 150), 'lm', 'bold' if active else 'normal', 1.0, 0.14)
        y += tops[-1] + bh + 44 * u

    # Anchor scale bar & height ramp near the bottom so a dense legend never collides
    yb = H - m - 40 * u
    y_ramp = yb - 134 * u
    avail_h = max(240 * u, y_ramp - y - 72 * u)

    # Dynamic Symbol Legend (exact distinct symbols present on this sheet)
    sheet.text((px, y), 'SYMBOL LEGEND', 17 * u, (140, 160, 190), 'lt', 'normal', 1.0, 0.32)
    y += 42 * u

    items = list(legend_rows or [])
    line_items = []
    if has_onslinks:
        line_items.append(('line', COL['node'], True, 'POWER LINKS'))
    if paths:
        line_items.append(('line', COL['path'], False, 'BOT PATHS'))
    if routes:
        line_items.append(('line', TEAM[0], False, 'PLAYER ROUTES'))

    total_rows = len(items) + len(line_items)
    two_col = total_rows > 16 or (total_rows * 52 * u > avail_h and total_rows > 8)
    cols = 2 if two_col else 1
    rows_per_col = math.ceil(total_rows / cols) if total_rows else 1
    row_h = min((54 if two_col else 50) * u, avail_h / max(1, rows_per_col))
    sym_r = min(15.5 * u, row_h * 0.34)
    font_sz = min((15.5 if two_col else 18.0) * u, row_h * 0.42)
    col_w = pw / cols

    combined = [('sym', sym_key, col, lbl, badge) for _, sym_key, col, lbl, badge in items] + line_items
    for idx, entry in enumerate(combined):
        ci = idx // rows_per_col if two_col else 0
        ri = idx % rows_per_col if two_col else idx
        ex = px + ci * col_w
        ey = y + ri * row_h + row_h * 0.35
        if entry[0] == 'sym':
            _, sym_key, col, lbl, badge = entry
            draw_symbol(sheet, sym_key, col, (ex + sym_r + 2 * u, ey), sym_r, angle=0.0, badge=badge)
            sheet.text((ex + sym_r * 2.4 + 12 * u, ey), lbl, font_sz, (212, 222, 236), 'lm', 'normal', 1.0, 0.08)
        else:
            _, col, is_dash, lbl = entry
            dash = (9 * u, 6 * u) if is_dash else None
            sheet.line([(ex + 2 * u, ey), (ex + sym_r * 2.1, ey)], col, 2.8 * u, 0.85, dash=dash)
            sheet.text((ex + sym_r * 2.4 + 12 * u, ey), lbl, font_sz, (212, 222, 236), 'lm', 'normal', 1.0, 0.08)

    # height ramp (cleanly anchored above scale bar)
    sheet.text((px, y_ramp), 'FLOOR HEIGHT', 16 * u, (140, 160, 190), 'lt', 'normal', 1.0, 0.32)
    yr_bar = y_ramp + 34 * u
    n = 40
    bw = panel * 0.62
    for i in range(n):
        xx = px + bw * i / n
        sheet.poly([(xx, yr_bar), (xx + bw / n + 0.5, yr_bar), (xx + bw / n + 0.5, yr_bar + 15 * u),
                    (xx, yr_bar + 15 * u)], height_color(i / (n - 1)), None)
    sheet.text((px, yr_bar + 32 * u), 'LOW', 13.5 * u, (140, 160, 190), 'lm', 'normal', 1.0, 0.2)
    sheet.text((px + bw, yr_bar + 32 * u), 'HIGH', 13.5 * u, (140, 160, 190), 'rm', 'normal', 1.0, 0.2)

    # adaptive scale bar (1024 / 2048 / 4096 UU so huge maps stay crisp)
    target_uu = 4096 if span > 18000 else (2048 if span > 9000 else 1024)
    L = target_uu * view.s
    while L > bw * 1.15 and target_uu > 256:
        target_uu //= 2
        L = target_uu * view.s
    while L < bw * 0.25 and target_uu < 8192:
        target_uu *= 2
        L = target_uu * view.s
    sheet.line([(px, yb), (px + L, yb)], EDGE, 2.4 * u)
    for k in range(5):
        xx = px + L * k / 4
        sheet.line([(xx, yb - (10 if k % 4 == 0 else 6) * u), (xx, yb)], EDGE, 2 * u)
    sheet.text((px, yb + 24 * u), '0', 14 * u, (160, 176, 200), 'mm')
    sheet.text((px + L, yb + 24 * u), f'{target_uu} UU', 14 * u, (160, 176, 200), 'mm', 'normal', 1.0, 0.15)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('atlas')
    ap.add_argument('outdir')
    ap.add_argument('--width', type=int, default=4096)
    ap.add_argument('--paths', action='store_true')
    ap.add_argument('--routes')
    ap.add_argument('--no-rotate', action='store_true')
    ap.add_argument('--level', type=int)
    ap.add_argument('--labels', action='store_true', help='overlay item text labels on the floor plan')
    ap.add_argument('--svg-only', action='store_true', help='skip PNG rasterization and only write SVG')
    a = ap.parse_args(argv)
    atlas = json.load(open(a.atlas))
    routes = json.load(open(a.routes))['trails'] if a.routes else None
    name = atlas['map']
    idx = [a.level - 1] if a.level else range(len(atlas['levels']))
    for i in idx:
        suffix = f'_L{i + 1}' if len(atlas['levels']) > 1 else ''
        out = draw_sheet(atlas, i, os.path.join(a.outdir, name + suffix), a.width, a.paths, routes,
                         not a.no_rotate, show_labels=a.labels, write_png=not a.svg_only)
        print('wrote', out + ('.svg' if a.svg_only else '.png/.svg'))
    if len(atlas['levels']) > 1 and not a.level:
        out = draw_sheet(atlas, 0, os.path.join(a.outdir, name + '_all'), a.width, a.paths, routes,
                         not a.no_rotate, overview=True, show_labels=a.labels, write_png=not a.svg_only)
        print('wrote', out + ('.svg' if a.svg_only else '.png/.svg'))


if __name__ == '__main__':
    main()
