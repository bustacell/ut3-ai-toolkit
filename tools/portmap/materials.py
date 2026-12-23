"""Rebuild UT2003 materials as UT3 materials, node by node, and copy their textures bit for bit.

UT2003 mixes colours as they are on screen, UT3 in linear light and turns them into screen colours at the end. Adding up is
where that differs: ten weak lamps, a haze or a thin cloud come out wrong. The port meets in the middle. Its level gets a
tone curve (Scene_MidTones = TONE in the level's post process settings), so everything here is mixed in a space between the two:
every colour, from a texture or a number, is raised to the power GAMMA = 2.2 / TONE. "Times 2" becomes 2 ** GAMMA.

    lib = Library(source, 'PortTex', 'PortMat')
    m = lib.material(pkg, export)          # Material name in PortMat, None when there is nothing to show
"""
import io
import math
import struct

import numpy as np
from PIL import Image

from ue2src import indexed, mips, ref_array
from upk import Arr, Bool, Byte, Float, Int, LinColor, Obj, Struct, Upk

SCREEN = 2.2                       # from linear light to screen colours
TONE = 1.6                         # 1 = UT3's own light, 2.2 = exactly UT2003's, but players and weapons would get too dark
GAMMA = SCREEN / TONE
TWICE = 2 ** GAMMA
P8, DXT1, RGBA8, DXT3, DXT5, L8 = 0, 3, 5, 7, 8, 9
DXT = {DXT1: ('PF_DXT1', b'DXT1', 8), DXT3: ('PF_DXT3', b'DXT3', 16), DXT5: ('PF_DXT5', b'DXT5', 16)}
OPAQUE, MASKED, ALPHA, ADD, MODULATE, HIDDEN = 'opaque', 'masked', 'alpha', 'add', 'modulate', 'hidden'
BLEND = {OPAQUE: 'BLEND_Opaque', MASKED: 'BLEND_Masked', ALPHA: 'BLEND_Translucent', ADD: 'BLEND_Additive',
         MODULATE: 'BLEND_Modulate'}


def lin(c):
    return (c / 255.0) ** GAMMA


def decode(fmt, w, h, data, palette=None):
    """One mip level as an RGBA picture."""
    if fmt in DXT:
        head = b'DDS ' + struct.pack('<7I44x', 124, 0x1007, h, w, 0, 0, 0) + \
            struct.pack('<2I4s5I', 32, 4, DXT[fmt][1], 0, 0, 0, 0, 0) + struct.pack('<5I', 0x1000, 0, 0, 0, 0)
        need = max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * DXT[fmt][2]
        return Image.open(io.BytesIO(head + bytes(data).ljust(need, b'\0'))).convert('RGBA')
    a = np.frombuffer(data, np.uint8)
    if fmt == RGBA8:
        return Image.fromarray(a[:w * h * 4].reshape(h, w, 4)[:, :, [2, 1, 0, 3]].copy())
    if fmt == L8:
        return Image.fromarray(a[:w * h].reshape(h, w).copy()).convert('RGBA')
    if fmt == P8:
        pal = palette if palette is not None else np.stack([np.arange(256)] * 3 + [np.full(256, 255)], 1).astype(np.uint8)
        return Image.fromarray(pal[a[:w * h].reshape(h, w)])
    raise ValueError(f'texture format {fmt}')


def resized(im, size, how):
    """Resize every channel by itself. Pillow otherwise multiplies the colours by the fourth channel first, which wipes
    out pictures that keep something else than transparency in it."""
    return Image.merge(im.mode, [b.resize(size, how) for b in im.split()])


def bgra_mips(im):
    """[(w, h, BGRA bytes)] down to 1x1 from an RGBA picture."""
    out = []
    while True:
        a = np.asarray(im.convert('RGBA'))
        out.append((im.width, im.height, a[:, :, [2, 1, 0, 3]].tobytes()))
        if im.width == 1 and im.height == 1:
            return out
        im = resized(im, (max(1, im.width // 2), max(1, im.height // 2)), Image.BOX)


class Graph:
    """The node graph of one UT3 material. A node is (export number, output): 'rgb', 'r', 'g', 'b', 'a' or None."""

    def __init__(self, up, name, fog=None):
        """fog: (linear colour, distance where it starts, distance where nothing else is left)"""
        self.up, self.name, self.fog = up, name, fog
        self.ref = up.add('Material', name)
        self.nodes, self.cache, self.depth = [], {}, {}
        self.uvs = 1
        self.textures, self.raw = [], {}

    def input(self, node, kind='ExpressionInput'):
        ref, out = node
        p = [('Expression', Obj(ref))]
        if out:
            p += [('Mask', Int(1))] + [('Mask' + c, Int(1)) for c in 'RGBA' if c.lower() in out]
        return Struct(p, kind)

    def node(self, cls, inputs=(), props=(), out=None):
        key = (cls, tuple(inputs), tuple(props), out)
        base = key[:3]
        if base not in self.cache:
            p = [(k, self.input(v)) for k, v in inputs if v] + list(props)
            level = 1 + max([self.depth.get(v[0], 0) for _, v in inputs if v] or [0])
            p += [('EditorX', Int(0)), ('EditorY', Int(0))]
            ref = self.up.add('MaterialExpression' + cls, f'MaterialExpression{cls}_{len(self.nodes)}', p, outer=self.ref)
            self.cache[base] = ref
            self.depth[ref] = level
            self.nodes.append(ref)
        return self.cache[base], out

    # ---- small vocabulary
    def tex(self, ref, uv=None, out='rgb'):
        if ref not in self.textures:
            self.textures.append(ref)
        return self.node('TextureSample', [('Coordinates', uv)] if uv else [], [('Texture', Obj(ref))], out)

    def colour(self, ref, uv=None):
        """Colour of a texture, ready for mixing. Its raw numbers, for use as a mask: self.raw[colour]."""
        t = self.tex(ref, uv)
        c = self.node('Power', [('Base', t), ('Exponent', self.const(GAMMA))])
        self.raw[c] = t
        return c

    def uv(self, channel=0, u=1.0, v=1.0):
        self.uvs = max(self.uvs, channel + 1)
        return self.node('TextureCoordinate', (), [('CoordinateIndex', Int(channel)), ('UTiling', Float(u)), ('VTiling', Float(v))])

    def const(self, v): return self.node('Constant', (), [('R', Float(v))])
    def color(self, r, g, b): return self.node('Constant3Vector', (), [('R', Float(r)), ('G', Float(g)), ('B', Float(b))])
    def vec2(self, x, y): return self.node('Constant2Vector', (), [('R', Float(x)), ('G', Float(y))])
    def mul(self, a, b): return self.node('Multiply', [('A', a), ('B', b)])
    def add(self, a, b): return self.node('Add', [('A', a), ('B', b)])
    def sub(self, a, b): return self.node('Subtract', [('A', a), ('B', b)])
    def lerp(self, a, b, t): return self.node('LinearInterpolate', [('A', a), ('B', b), ('Alpha', t)])
    def inv(self, a): return self.node('OneMinus', [('Input', a)])
    def times(self, a, k): return a if abs(k - 1) < 1e-6 else self.mul(a, self.const(k))

    def wave(self, rate, phase):
        """sin(2 pi (rate * time + phase))"""
        t = self.add(self.times(self.node('Time'), rate), self.const(phase))
        return self.node('Sine', [('Input', t)], [('Period', Float(1.0))])

    def fogged(self, blend, diffuse, emissive, spec):
        """UT2003's fog grows in a straight line and leaves the sky alone; UT3's own fog can do neither. UT2003 mixes screen
        colours, here light is mixed: the two weights bend so that a dark scene ends up as hazy as it was. The distance is the
        fourth part of ScreenPosition: PixelDepth does not compile for solid materials."""
        rgb, start, end = self.fog
        f = self.node('ConstantClamp', [('Input', self.times(self.sub(self.node('ScreenPosition', out='a'), self.const(start)), 1 / max(1.0, end - start)))],
                      [('Min', Float(0)), ('Max', Float(1))])
        if blend == MODULATE:
            return diffuse, self.lerp(emissive, self.const(1), f), spec
        old = [((1 - k) * .13 + k * c ** (1 / GAMMA)) ** GAMMA for k in np.arange(.05, 1, .05) for c in rgb]        # a dark wall in this fog
        new = [((1 - k) ** 2 * .13 ** GAMMA + k * k * c, k * (1 - k) * (.13 ** GAMMA + c)) for k in np.arange(.05, 1, .05) for c in rgb]
        mix = float(np.clip(sum((o - a) * b for o, (a, b) in zip(old, new)) / max(1e-9, sum(b * b for _, b in new)), 0, 1))
        keep = self.mul(self.inv(f), self.add(self.const(1), self.times(f, mix - 1)))
        diffuse, emissive, spec = (self.mul(x, keep) if x else None for x in (diffuse, emissive, spec))
        if blend != ADD:
            haze = self.mul(self.mul(f, self.add(self.const(mix), self.times(f, 1 - mix))), self.color(*rgb))
            emissive = self.add(emissive, haze) if emissive else haze
        return diffuse, emissive, spec

    def finish(self, blend, lit, two_sided, diffuse=None, emissive=None, opacity=None, normal=None, spec=None, power=None,
               clip=0.5, distort=None, extra=()):
        if self.fog:
            diffuse, emissive, spec = self.fogged(blend, diffuse, emissive, spec)
        p = []
        for k, n, kind in (('DiffuseColor', diffuse, 'ColorMaterialInput'), ('SpecularColor', spec, 'ColorMaterialInput'),
                           ('SpecularPower', power, 'ScalarMaterialInput'), ('Normal', normal, 'VectorMaterialInput'),
                           ('EmissiveColor', emissive, 'ColorMaterialInput'),
                           ('Distortion', distort, 'Vector2MaterialInput')):
            if n:
                p.append((k, self.input(n, kind)))
        if opacity and blend in (ALPHA, MASKED):
            p.append(('OpacityMask' if blend == MASKED else 'Opacity', self.input(opacity, 'ScalarMaterialInput')))
        if blend == MASKED:
            p.append(('OpacityMaskClipValue', Float(clip)))
        if blend != OPAQUE:
            p.append(('BlendMode', Byte(BLEND[blend])))
        if not lit:
            p.append(('LightingModel', Byte('MLM_Unlit')))
        if two_sided:
            p.append(('TwoSided', Bool(True)))
        if blend == MASKED:
            p.append(('bIsMasked', Bool(True)))
        p += [('bUsedWithStaticLighting', Bool(True))] + list(extra)
        p.append(('Expressions', Arr(self.nodes)))
        self.layout()
        self.up.set(self.ref, *p)
        self.up.exports[self.ref - 1]['native'] = material_native(self.uvs)

    def layout(self):
        """Tidy positions, so the graph reads well in the UT3 material editor: inputs left, result right."""
        deepest = max(self.depth.values(), default=1)
        rows = {}
        for ref in self.nodes:
            col = deepest - self.depth[ref]
            y = rows.get(col, 0)
            rows[col] = y + 150
            props = self.up.exports[ref - 1]['props']
            for i, (k, _) in enumerate(props):
                if k == 'EditorX':
                    props[i] = ('EditorX', Int(260 + 220 * (self.depth[ref] * -1 + deepest)))
                elif k == 'EditorY':
                    props[i] = ('EditorY', Int(y))


def material_native(uvs):
    """Compiled shader info, left empty with a fresh id: UT3 finds nothing compiled for it and compiles the graph."""
    import uuid
    one = struct.pack('<iii', 0, 0, 0) + uuid.uuid4().bytes + struct.pack('<i', uvs) + struct.pack('<9i', *[0] * 9)
    return one + one[:12] + uuid.uuid4().bytes + one[28:]


class Value:
    """What a UT2003 material gives to its user: colour, alpha, self-lit part, and how it blends."""

    def __init__(self, rgb=None, a=None, glow=None, glow_mask=None, blend=OPAQUE, two=False, lit=True, ref=0.5):
        self.rgb, self.a, self.glow, self.glow_mask = rgb, a, glow, glow_mask
        self.blend, self.two, self.lit, self.ref = blend, two, lit, ref


class Library:
    def __init__(self, src, tex='PortTex', mat='PortMat', relief=0.0):
        self.src, self.relief = src, relief
        self.T, self.M = Upk(tex), Upk(mat)
        self.tex, self.mats, self.used, self.notes = {}, {}, set(), {}
        self.info = {}
        self.fog = self.sky_fog = None                   # fog of the zone the next material is for, of the sky room

    def note(self, s):
        self.notes[s] = self.notes.get(s, 0) + 1

    def unique(self, name):
        name = ''.join(c if c.isalnum() or c == '_' else '_' for c in name)
        n, i = name, 2
        while n.lower() in self.used:
            n, i = f'{name}_{i}', i + 1
        self.used.add(n.lower())
        return n

    # ---- textures
    def palette(self, pkg, props):
        r = self.src.res(pkg, props.get('Palette', 0))
        if not r:
            return None
        rd = r[0].props(r[1])[1]
        n = rd.idx()
        return np.frombuffer(rd.raw(4 * n), np.uint8).reshape(n, 4)

    def picture(self, pkg, exp):
        """First mip level as an RGBA picture."""
        p, levels = pkg.props(exp)[0], mips(pkg, exp)
        if not levels:                        # all that is left is the average colour, stored blue first
            b, g, r, a = p.get('MipZero') or (0, 0, 0, 255)
            return Image.new('RGBA', (4, 4), (r, g, b, a))
        return decode(p.get('Format', 0), *levels[0], self.palette(pkg, p) if p.get('Format', 0) == P8 else None)

    def texture(self, pkg, exp):
        """Import reference of the copied Texture2D for the material package."""
        key = (pkg.path, exp['i'])
        if key not in self.tex:
            p = pkg.props(exp)[0]
            fmt, levels = p.get('Format', 0), mips(pkg, exp)
            clamp = (p.get('UClampMode', 0) == 1, p.get('VClampMode', 0) == 1)
            name = self.unique('T_' + exp['name'])
            if fmt in DXT and levels:
                out = [(max(4, w), max(4, h), d.ljust(DXT[fmt][2], b'\0')) for w, h, d in levels]
                self.T.texture(name, DXT[fmt][0], out, False, clamp)
            else:
                self.T.texture(name, 'PF_A8R8G8B8', bgra_mips(self.picture(pkg, exp)), False, clamp)
            self.tex[key] = self.M.imp('Texture2D', f'{self.T.name}.{name}')
            self.info[self.tex[key]] = (pkg, exp)
        return self.tex[key]

    def raw_texture(self, name, im, srgb=True, clamp=(False, False)):
        name = self.unique(name)
        self.T.texture(name, 'PF_A8R8G8B8', bgra_mips(im), srgb, clamp)
        return self.M.imp('Texture2D', f'{self.T.name}.{name}')

    def normal_map(self, pkg, exp):
        """Relief from the texture's brightness, for the UT3 lights to catch: (import reference) or None."""
        key = (pkg.path, exp['i'], 'normal')
        if key not in self.tex:
            im = self.picture(pkg, exp)
            if min(im.size) < 64:
                self.tex[key] = None
                return None
            h = np.asarray(im.convert('L'), np.float32) / 255
            soft = sum(np.asarray(Image.fromarray((h * 255).astype(np.uint8)).resize(
                (max(1, im.width // k), max(1, im.height // k)), Image.BOX).resize(im.size, Image.BICUBIC), np.float32) / 255
                for k in (2, 4)) / 2
            h = 0.5 * h + 0.5 * soft
            k = 4.0 * self.relief * im.width / 512
            dx = (np.roll(h, -1, 1) - np.roll(h, 1, 1)) * k * 2
            dy = (np.roll(h, -1, 0) - np.roll(h, 1, 0)) * k * 2
            n = np.stack([-dx, -dy, np.ones_like(h)], 2)
            n /= np.linalg.norm(n, axis=2, keepdims=True)
            rgb = Image.fromarray(((n * 0.5 + 0.5) * 255).round().astype(np.uint8)).convert('RGBA')
            name = self.unique('N_' + exp['name'])
            ext = [('UnpackMin', Float(-1.0), i) for i in range(3)]
            p = pkg.props(exp)[0]
            clamp = (p.get('UClampMode', 0) == 1, p.get('VClampMode', 0) == 1)
            self.T.texture(name, 'PF_A8R8G8B8', bgra_mips(rgb), False, clamp,
                           ext + [('CompressionSettings', Byte('TC_NormalmapUncompressed')), ('LODGroup', Byte('TEXTUREGROUP_WorldNormalMap'))])
            self.tex[key] = self.M.imp('Texture2D', f'{self.T.name}.{name}')
        return self.tex[key]

    # ---- materials
    def material(self, pkg, exp, unlit=False, flags=0, over=None):
        """Name of the UT3 material for a UT2003 material, None when it is invisible. unlit: sky surfaces. over: (package,
        texture, mode) of the second texture some models wear on their second UV set: 0 a pattern, 1 baked light, 2 a skin."""
        key = (pkg.path, exp['i'], unlit, flags, None if unlit else self.fog, over and (over[0].path, over[1]['i'], over[2]))
        if key not in self.mats:
            g = Graph(self.M, self.unique(('U_' if unlit else 'M_') + exp['name']), self.sky_fog if unlit else self.fog)
            v = self.value(g, pkg, exp, g.uv(1) if over and over[2] == 2 else None, 0) or Value(g.color(.2, .2, .2))
            if over and over[2] != 2:
                top = self.value(g, over[0], over[1], g.uv(1), 0)
                if top and top.rgb and v.rgb:
                    v.rgb = g.times(g.mul(v.rgb, top.rgb), TWICE)
                    v.lit = v.lit and over[2] == 0
            if flags & 4 and v.blend == OPAQUE:
                v.blend = ADD
            if flags & 0x40:
                v.blend = MODULATE
            if flags & 2 and v.blend == OPAQUE and v.a:
                v.blend = MASKED
            v.two = v.two or bool(flags & 0x100)
            if v.blend == HIDDEN:
                self.mats[key] = None
                g.finish(OPAQUE, False, False, emissive=g.color(0, 0, 0))
            else:
                self.finish(g, v, unlit or bool(flags & 0x400000))
                self.mats[key] = g.name
        return self.mats[key]

    def leaf(self, pkg, exp, uvs, sky=False, two=False):
        """Like material(), for grass, lamp-lit skies and moving parts: they carry their light in the UV sets after their own."""
        key = (pkg.path, exp['i'], 'leaf', uvs, sky, two)
        if key not in self.mats:
            g = Graph(self.M, self.unique('L_' + exp['name']), self.sky_fog if sky else self.fog)
            v = self.value(g, pkg, exp, None, 0)
            c = v and (v.rgb or v.glow)
            if not c or v.blend == HIDDEN:
                self.mats[key] = None
                return None
            uv = g.uv(uvs), g.uv(uvs + 1)
            light = g.node('AppendVector', [('A', (uv[0][0], 'rg')), ('B', (uv[1][0], 'r'))])
            if v.blend == ADD and v.a:
                c = g.mul(c, v.a)
            if v.blend == MODULATE:
                c = g.times(c, TWICE)
            elif v.lit:                        # what glows by itself needs no light
                glow = v.rgb and not sky and v.glow
                if glow and v.glow_mask:
                    c, glow = g.mul(c, g.inv(v.glow_mask)), g.mul(glow, v.glow_mask)
                c = g.mul(c, light)
                c = g.add(c, glow) if glow else c
            g.finish(v.blend, False, v.two or two, emissive=c, opacity=v.a, clip=v.ref)
            self.mats[key] = g.name
        return self.mats[key]

    def finish(self, g, v, unlit):
        glow = v.glow
        if glow and v.glow_mask:
            glow = g.mul(glow, v.glow_mask)
        if v.blend == ADD:
            c = v.rgb if v.rgb else glow
            if v.a:
                c = g.mul(c, v.a)
            return g.finish(ADD, False, v.two, emissive=c)
        if v.blend == MODULATE:
            return g.finish(MODULATE, False, v.two, emissive=g.times(v.rgb or glow, TWICE))
        lit = v.lit and not unlit and bool(v.rgb)
        if not lit:
            c = v.rgb if v.rgb else glow or g.color(0, 0, 0)
            return g.finish(v.blend, False, v.two, emissive=c, opacity=v.a, clip=v.ref)
        if glow and v.glow_mask:                 # the self-lit part replaces the lit part where the mask is white
            rgb = g.mul(v.rgb, g.inv(v.glow_mask))
        else:
            rgb = v.rgb
        normal = spec = power = None
        if self.relief and v.blend in (OPAQUE, MASKED) and g.textures:
            base = next(((r, n) for r, n in getattr(g, 'plain', [])), None)
            if base:
                nm = self.normal_map(*self.info[base[0]])
                if nm:
                    normal = g.tex(nm, base[1])
                    spec = g.times(rgb, 0.35 * min(1.0, self.relief))
                    power = g.const(18.0)
        g.finish(v.blend, True, v.two, diffuse=rgb, emissive=glow, opacity=v.a, normal=normal, spec=spec, power=power, clip=v.ref)

    def value(self, g, pkg, exp, uv, depth):
        if depth > 12:
            return None
        cls, p = pkg.class_name(exp), pkg.props(exp)[0]

        def sub(name, uv=uv):
            r = self.src.res(pkg, p.get(name, 0))
            return self.value(g, *r, uv, depth + 1) if r else None

        fn = getattr(self, 'do_' + cls, None)
        if fn:
            return fn(g, pkg, exp, p, uv, sub)
        self.note(f'material class {cls} not rebuilt')
        return sub('FallbackMaterial') or sub('Material')

    def do_Texture(self, g, pkg, exp, p, uv, sub):
        ref = self.texture(pkg, exp)
        rgb = g.colour(ref, uv)
        if not hasattr(g, 'plain'):
            g.plain = [(ref, uv)]
        rgb = self.detail(g, pkg, p, uv, rgb)
        alpha = p.get('bAlphaTexture') or p.get('bMasked')
        return Value(rgb, g.tex(ref, uv, 'a'), blend=ALPHA if p.get('bAlphaTexture') else MASKED if p.get('bMasked') else OPAQUE,
                     two=p.get('bTwoSided', False), ref=0.5 if alpha else 0.5)

    def detail(self, g, pkg, p, uv, rgb):
        """The fine pattern UT2003 lays over a texture up close: times 2, repeated DetailScale times."""
        r = self.src.res(pkg, p.get('Detail', 0))
        if not r or r[0].class_name(r[1]) != 'Texture' or not rgb:
            return rgb
        k = p.get('DetailScale', 8.0) or 8.0
        fine = g.mul(uv, g.const(k)) if uv else g.uv(0, k, k)
        return g.mul(rgb, g.times(g.colour(self.texture(*r), fine), TWICE))

    def do_Cubemap(self, g, pkg, exp, p, uv, sub):
        faces = [self.src.res(pkg, r) for r in indexed(p, 'Faces')]
        if len(faces) != 6 or not all(faces):
            return None
        key = (pkg.path, exp['i'], 'cube')
        if key not in self.tex:
            name = self.unique('C_' + exp['name'])
            for r in faces:
                self.texture(*r)
            local = {e['name']: i + 1 for i, e in enumerate(self.T.exports)}
            refs = [local[self.M.imports[-self.tex[(r[0].path, r[1]['i'])] - 1][3]] for r in faces]
            self.T.add('TextureCube', name, [(k, Obj(v)) for k, v in zip(('FacePosX', 'FaceNegX', 'FacePosY', 'FaceNegY', 'FacePosZ', 'FaceNegZ'), refs)],
                lambda off: struct.pack('<iiii', 0, 0, 0, off + 16))
            self.tex[key] = self.M.imp('TextureCube', f'{self.T.name}.{name}')
        return Value(g.colour(self.tex[key], uv or self.reflection(g)), lit=False)

    @staticmethod
    def reflection(g):
        return g.node('Transform', [('Input', g.node('ReflectionVector'))])

    def do_TexEnvMap(self, g, pkg, exp, p, uv, sub):
        r = self.src.res(pkg, p.get('Material', 0))
        if r and r[0].class_name(r[1]) != 'Cubemap':
            v = g.node('ReflectionVector')
            uv = g.add(g.mul(g.node('ComponentMask', [('Input', v)], [('R', Bool(True)), ('G', Bool(True))]), g.const(.5)), g.const(.5))
            return sub('Material', uv)
        return sub('Material', self.reflection(g))

    def do_Shader(self, g, pkg, exp, p, uv, sub):
        d, o, s, sm, im = (sub(k) for k in ('Diffuse', 'Opacity', 'Specular', 'SpecularityMask', 'SelfIlluminationMask'))
        light = self.src.res(pkg, p.get('SelfIllumination', 0))
        if light and light[0].class_name(light[1]) == 'ColorModifier':       # a tint counts only outside a shader: UT2003 drops it here
            light = self.src.res(light[0], light[0].props(light[1])[0].get('Material', 0))
        i = self.value(g, *light, uv, 1) if light else None
        out = Value(two=bool(p.get('TwoSided')))
        if d:
            out.rgb, out.blend, out.a, out.lit = self.detail(g, pkg, p, uv, d.rgb or d.glow), d.blend, d.a, d.lit
            out.two |= d.two
        if o:
            out.a, out.blend = o.a or self.grey(g, o.rgb), ALPHA
        if i:
            out.glow = i.rgb or i.glow
            mask = im or None
            out.glow_mask = (mask.a or self.grey(g, mask.rgb)) if mask else None
            if not d:
                out.lit = False
                out.rgb, out.glow = out.glow, None
                if im:
                    out.rgb, out.glow_mask = g.mul(out.rgb, out.glow_mask), None
        if s and s.rgb:
            c = s.rgb
            if sm:
                c = g.mul(c, sm.a or self.grey(g, sm.rgb))
            # UT2003 lays the shine under the light like the colour itself: in the dark nothing gleams
            c = g.times(c, TWICE if p.get('ModulateSpecular2X') else 1.0)
            out.rgb = g.add(out.rgb, c) if out.rgb else c
        mode = p.get('OutputBlending', 0)
        out.blend = {1: MASKED, 2: MODULATE, 3: ADD, 4: HIDDEN, 5: ADD, 6: MODULATE}.get(mode, out.blend)
        if not (out.rgb or out.glow):
            return None
        return out

    @staticmethod
    def grey(g, rgb):
        """One number out of a colour used as a mask."""
        rgb = g.raw.get(rgb, rgb)
        return (rgb[0], 'r') if rgb and rgb[1] == 'rgb' else \
            g.node('ComponentMask', [('Input', rgb)], [('R', Bool(True))]) if rgb else None

    def do_FinalBlend(self, g, pkg, exp, p, uv, sub):
        v = sub('Material')
        if not v:
            return None
        mode = p.get('FrameBufferBlending', 0)
        blend = {0: OPAQUE, 1: MODULATE, 2: ALPHA, 3: ALPHA, 4: ADD, 5: MODULATE, 6: ADD, 7: HIDDEN}[mode]
        if mode == 4 and v.a:
            v.a = None                                     # "translucent" adds the colour as it is
        if p.get('AlphaTest'):
            if blend in (OPAQUE, ALPHA):
                # UT2003 also fades the soft edge of a blended leaf; cut in the middle of that edge, or leaves look fat and dark
                v.ref = max(.45 if blend == ALPHA else .02, min(.98, p.get('AlphaRef', 0) / 255))
                blend = MASKED
        v.blend = blend
        v.two = v.two or bool(p.get('TwoSided'))
        return v

    def do_Combiner(self, g, pkg, exp, p, uv, sub):
        a, b, m = sub('Material1'), sub('Material2'), sub('Mask')
        a, b = a or b, b or a
        if not a:
            return m
        ca, cb = a.rgb or a.glow, b.rgb or b.glow
        t = (m.a or self.grey(g, m.rgb)) if m else a.a
        if t and p.get('InvertMask'):
            t = g.inv(t)
        op = p.get('CombineOperation', 0)
        boost = TWICE if p.get('Modulate2X') else TWICE ** 2 if p.get('Modulate4X') else 1.0
        if op == 0:
            c = ca
        elif op == 1:
            c = cb
        elif op == 2:
            c = g.times(g.mul(ca, cb), boost)
        elif op == 3:
            c = g.add(ca, cb)
        elif op == 4:
            c = g.sub(ca, cb)
        elif op == 5:
            c = g.lerp(cb, ca, t) if t else ca            # white mask shows Material1
        elif op == 6:
            c = g.add(ca, g.mul(cb, t)) if t else g.add(ca, cb)
        else:
            c = (m.rgb if m else ca)
        ao = p.get('AlphaOperation', 0)
        al = {0: t, 1: g.mul(a.a, b.a) if a.a and b.a and ao == 1 else a.a, 2: g.add(a.a, b.a) if a.a and b.a and ao == 2 else a.a,
              3: a.a, 4: b.a}.get(ao, t)
        return Value(c, al, blend=OPAQUE, two=a.two or b.two, lit=a.lit or b.lit)

    def do_ColorModifier(self, g, pkg, exp, p, uv, sub):
        v = sub('Material')
        if not v:
            return None
        c = p.get('Color', [255, 255, 255, 255])
        r, gr, b, al = c
        k = g.color(lin(r), lin(gr), lin(b))
        v.rgb = g.mul(v.rgb, k) if v.rgb else None
        v.glow = g.mul(v.glow, k) if v.glow else None
        if al < 255 and p.get('AlphaBlend', True):
            v.a = g.times(v.a, al / 255) if v.a else g.const(al / 255)
            v.blend = ALPHA if v.blend == OPAQUE else v.blend
        v.two = v.two or bool(p.get('RenderTwoSided', True))
        return v

    def do_ConstantColor(self, g, pkg, exp, p, uv, sub):
        r, gr, b, al = p.get('Color', [0, 0, 0, 255])
        return Value(g.color(lin(r), lin(gr), lin(b)), g.const(al / 255))

    def do_FadeColor(self, g, pkg, exp, p, uv, sub):
        c1, c2 = (p.get(k, [0, 0, 0, 255]) for k in ('Color1', 'Color2'))
        t = g.add(g.times(g.wave(1 / max(.01, p.get('FadePeriod', 1.0)), p.get('FadePhase', 0.0)), .5), g.const(.5))
        return Value(g.lerp(*(g.color(lin(c[0]), lin(c[1]), lin(c[2])) for c in (c1, c2)), t),
                     g.lerp(g.const(c1[3] / 255), g.const(c2[3] / 255), t))

    def do_VertexColor(self, g, pkg, exp, p, uv, sub):
        return Value(g.color(1, 1, 1), g.const(1.0))

    def do_OpacityModifier(self, g, pkg, exp, p, uv, sub):
        v, o = sub('Material'), sub('Opacity')
        if v and o:
            v.a, v.blend = o.a or self.grey(g, o.rgb), ALPHA
        return v

    def do_MaterialSwitch(self, g, pkg, exp, p, uv, sub):
        refs = [r for r in ref_array(pkg, p.get('Materials')) if r]
        r = self.src.res(pkg, refs[min(p.get('Current', 0), len(refs) - 1)]) if refs else None
        return self.value(g, *r, uv, 9) if r else sub('Material')

    def do_MaterialSequence(self, g, pkg, exp, p, uv, sub):
        from ue2src import struct_array
        for q in struct_array(pkg, p.get('SequenceItems')):
            r = self.src.res(pkg, q.get('Material', 0))
            if r:
                return self.value(g, *r, uv, 9)
        return sub('FallbackMaterial')

    def do_ScriptedTexture(self, g, pkg, exp, p, uv, sub):
        return sub('FallbackMaterial') or Value(g.color(.01, .01, .01))

    do_TexMatrix = lambda self, g, pkg, exp, p, uv, sub: sub('Material')

    # ---- texture coordinates
    def do_TexCoordSource(self, g, pkg, exp, p, uv, sub):
        return sub('Material', g.uv(min(2, p.get('SourceChannel', 0))))

    def do_TexPanner(self, g, pkg, exp, p, uv, sub):
        pitch, yaw, _ = p.get('PanDirection', [0, 0, 0])
        rate = p.get('PanRate', 0.1)
        a, b = yaw * 2 * math.pi / 65536, pitch * 2 * math.pi / 65536
        x, y = rate * math.cos(a) * math.cos(b), rate * math.sin(a) * math.cos(b)
        return sub('Material', g.node('Panner', [('Coordinate', uv or g.uv())], [('SpeedX', Float(x)), ('SpeedY', Float(y))]))

    def do_TexRotator(self, g, pkg, exp, p, uv, sub):
        yaw = p.get('Rotation', [0, 0, 0])[1] * 2 * math.pi / 65536
        kind = p.get('TexRotationType', 0)
        r = self.src.res(pkg, p.get('Material', 0))
        q = r[0].props(r[1])[0] if r else {}
        cx, cy = p.get('UOffset', 0) / max(1, q.get('USize', 256)), p.get('VOffset', 0) / max(1, q.get('VSize', 256))
        pr = [('CenterX', Float(cx)), ('CenterY', Float(cy))]
        if kind == 1:
            return sub('Material', g.node('Rotator', [('Coordinate', uv or g.uv())], pr + [('Speed', Float(yaw))]))
        turn = g.const(yaw)
        if kind == 2:
            osc = p.get('OscillationRate', [0, 0, 0])[1] / 65536
            amp = p.get('OscillationAmplitude', [0, 0, 0])[1] * 2 * math.pi / 65536
            turn = g.times(g.wave(osc, p.get('OscillationPhase', [0, 0, 0])[1] / 65536), amp)
        return sub('Material', g.node('Rotator', [('Coordinate', uv or g.uv()), ('Time', turn)], pr + [('Speed', Float(1.0))]))

    def do_TexScaler(self, g, pkg, exp, p, uv, sub):
        us, vs = p.get('UScale', 1.0) or 1.0, p.get('VScale', 1.0) or 1.0
        r = self.src.res(pkg, p.get('Material', 0))
        q = r[0].props(r[1])[0] if r else {}
        ou, ov = p.get('UOffset', 0) / max(1, q.get('USize', 256)), p.get('VOffset', 0) / max(1, q.get('VSize', 256))
        c = g.uv(0, 1 / us, 1 / vs) if uv is None else g.mul(uv, g.vec2(1 / us, 1 / vs))
        return sub('Material', g.add(c, g.vec2(ou, ov)) if ou or ov else c)

    def do_TexOscillator(self, g, pkg, exp, p, uv, sub):
        c = uv or g.uv()
        move, scale = [], []
        for ax in 'UV':
            w = g.times(g.wave(p.get(ax + 'OscillationRate', 1.0), p.get(ax + 'OscillationPhase', 0.0)),
                        p.get(ax + 'OscillationAmplitude', 0.1))
            kind = p.get(ax + 'OscillationType', 0)
            zero, one = g.const(0.0), g.const(1.0)
            move.append(w if kind in (0, 3) else zero)
            scale.append(g.add(one, w) if kind in (1, 2) else one)
        if any(p.get(ax + 'OscillationType', 0) in (1, 2) for ax in 'UV'):
            c = g.mul(c, g.node('AppendVector', [('A', scale[0]), ('B', scale[1])]))
        return sub('Material', g.add(c, g.node('AppendVector', [('A', move[0]), ('B', move[1])])))
