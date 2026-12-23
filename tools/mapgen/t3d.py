"""UT3 map generator library: convex CSG brushes with world-aligned materials, lights and actors -> .t3d text for the
UT3 editor (Unreal Engine 3). Ported from the UT2004 AI Toolkit's t3d.py; the shapes are the same, the file is not:

- UT3 levels start EMPTY (additive). `Map.shell(a, b)` adds the solid block the rooms are cut out of; call it first.
- Brushes, lights and meshes are objects with sub-objects. A light's component does not inherit what stock lights
  have (baked light map, no dynamic shadows), so `light()` writes it out; without it the map gets hard black shadows.
- Materials only stick to a surface when they are loaded already, so `write()` puts one actor that refers to all of
  them in front of the brushes.
- No CSG_Active builder brush: the import crashes on it.

Coordinates are Unreal units (X forward, Y right, Z up). Vertices are in world space, so textures line up across
brushes.
"""
import math
import os

HIDDEN = 'EngineMaterials.RemoveSurfaceMaterial'   # stock maps put it on surfaces nobody sees
LIT = 3584                                         # the lighting flags the editor writes on every polygon


def _sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
def _add(a, b): return (a[0] + b[0], a[1] + b[1], a[2] + b[2])
def _mul(a, s): return (a[0] * s, a[1] * s, a[2] * s)
def _dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def _cross(a, b): return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
def _len(a): return math.sqrt(_dot(a, a))
def _norm(a): return _mul(a, 1.0 / _len(a))


class Tex:
    """Material on a face. name = Package.Group.Name, or MaterialInstanceConstant'Package.Group.Name' for an instance.
    tile = world units one repeat covers (stock maps: 128 to 512). vtop = world Z where a repeat starts on vertical
    faces (trim alignment). fit / fitv = repeats across the face's width / height instead of tile. pan = shift in uu.
    band = (u0, u1): only that part of the texture's width, laid across the narrow side of the face and running along
    its long side every `tile` uu. Lamp materials are sheets with one glowing strip: band turns it into a light strip.
    udir / vdir = world directions of the picture's right and down (with fit=1, fitv=1: one picture on the face).
    On a floor seen while looking along +x, right is (0, 1, 0) and down is (-1, 0, 0): Unreal is left-handed."""

    def __init__(self, name, tile=512, vtop=None, fit=None, fitv=None, pan=(0, 0), rot90=False, band=None,
                 udir=None, vdir=None):
        self.name, self.tile, self.vtop = name, tile, vtop
        self.fit, self.fitv, self.pan, self.rot90, self.band = fit, fitv, pan, rot90, band
        self.udir, self.vdir = udir, vdir

    @property
    def path(self):
        return self.name.split("'")[1] if "'" in self.name else self.name

    @property
    def ref(self):
        return self.name if "'" in self.name else f"Material'{self.name}'"


def T(x):
    return x if isinstance(x, Tex) else Tex(x)


def _fmt(v):
    return f"{v[0]:+013.6f},{v[1]:+013.6f},{v[2]:+013.6f}"


def xyz(v):
    return f"(X={v[0]:.6f},Y={v[1]:.6f},Z={v[2]:.6f})"


class Map:
    def __init__(self, title):
        self.title = title
        self.counts = {}
        self.materials = {}      # path -> reference, in order of use
        self._brushes = []
        self._actors = []

    # ------------------------------------------------------------------ brushes
    def shell(self, a, b):
        """The solid block every room is cut out of. Leave at least 64 uu around the rooms."""
        if self._brushes:
            raise ValueError('shell() must come before every other brush')
        self.box("CSG_Add", a, b, Tex(HIDDEN))

    def poly_brush(self, op, polys):
        """polys: list of (vertex list, Tex)."""
        if op not in ("CSG_Add", "CSG_Subtract"):
            raise ValueError(op)
        if not self._brushes and op != "CSG_Add":
            raise ValueError('UT3 levels start empty: call shell() first')
        i = len(self._brushes)
        out = []
        for verts, tex in polys:
            tex = T(tex)
            self.materials.setdefault(tex.path, tex.ref)
            # at most 16 vertices per polygon: split bigger faces into a fan with the same mapping
            pieces = [verts]
            if len(verts) > 16:
                pieces, k = [], 1
                while k < len(verts) - 1:
                    j = min(k + 14, len(verts) - 1)
                    pieces.append([verts[0]] + verts[k:j + 1])
                    k = j
            for piece in pieces:
                out += self._poly(piece, tex, verts)
        poly = "\n".join("         " + s for s in out)
        self._brushes.append(f"""Begin Actor Class=Brush Name=Brush_{i} Archetype=Brush'Engine.Default__Brush'
   Begin Object Class=Polys Name=Polys_{i} ObjName=Polys_{i} Archetype=Polys'Engine.Default__Polys'
      Name="Polys_{i}"
      ObjectArchetype=Polys'Engine.Default__Polys'
   End Object
   Begin Object Class=BrushComponent Name=BrushComponent0 ObjName=BrushComponent_{i} Archetype=BrushComponent'Engine.Default__Brush:BrushComponent0'
      Brush=Model'Model_{i}'
      LightingChannels=(bInitialized=True,Dynamic=True)
      Name="BrushComponent_{i}"
      ObjectArchetype=BrushComponent'Engine.Default__Brush:BrushComponent0'
   End Object
   CsgOper={op}
   Begin Brush Name=Model_{i}
      Begin PolyList
{poly}
      End PolyList
   End Brush
   Brush=Model'Model_{i}'
   BrushComponent=BrushComponent'BrushComponent_{i}'
   Components(0)=BrushComponent'BrushComponent_{i}'
   CollisionComponent=BrushComponent'BrushComponent_{i}'
   Location=(X=0.000000,Y=0.000000,Z=0.000000)
   Tag="Brush"
   Name="Brush_{i}"
   ObjectArchetype=Brush'Engine.Default__Brush'
End Actor""")

    def _poly(self, out_verts, tex, verts):
        """out_verts: the vertices written; verts: the whole face, so the pieces of a split face share one mapping.
        The engine repeats a texture every 128 / |TextureU| uu."""
        n = _norm(_cross(_sub(verts[1], verts[0]), _sub(verts[2], verts[0])))
        s = 128.0 / tex.tile
        if abs(n[2]) > 0.7:            # floor, ceiling, ramp: project from above
            ud, vd = ((0, 1, 0), (1, 0, 0)) if tex.rot90 else ((1, 0, 0), (0, 1, 0))
            origin = (0, 0, 0)
        else:
            ud, vd = _cross(_norm((n[0], n[1], 0)), (0, 0, 1)), (0, 0, -1)
            origin = (0, 0, tex.vtop or 0)
        if tex.udir and tex.vdir:
            ud, vd, origin = _norm(tex.udir), _norm(tex.vdir), (0, 0, 0)
        if tex.band:
            edges = [_sub(b, a) for a, b in zip(verts, verts[1:] + verts[:1])]
            vd = _norm(max(edges, key=lambda e: _dot(e, e)))
            ud, origin = _cross(vd, n), (0, 0, 0)
        ku = kv = s
        us, vs = [_dot(v, ud) for v in verts], [_dot(v, vd) for v in verts]
        if tex.fit:
            ku = 128.0 * tex.fit / (max(us) - min(us))
            origin = _add(origin, _mul(ud, min(us) - _dot(origin, ud)))
        if tex.fitv:
            kv = 128.0 * tex.fitv / (max(vs) - min(vs))
            origin = _add(origin, _mul(vd, min(vs) - _dot(origin, vd)))
        if tex.band:
            u0, u1 = tex.band
            ku = 128.0 * (u1 - u0) / (max(us) - min(us))
            origin = _mul(ud, min(us) - u0 * 128.0 / ku)
        origin = _sub(origin, _add(_mul(ud, tex.pan[0]), _mul(vd, tex.pan[1])))
        return ([f"Begin Polygon Texture={tex.path} Flags={LIT}", f"   Origin   {_fmt(origin)}",
                 f"   Normal   {_fmt(n)}", f"   TextureU {_fmt(_mul(ud, ku))}", f"   TextureV {_fmt(_mul(vd, kv))}"]
                + [f"   Vertex   {_fmt(v)}" for v in out_verts] + ["End Polygon"])

    def convex(self, op, faces):
        """faces: list of (vertex list, tex). Winding is fixed so every normal points away from the centroid."""
        allv = [v for f, _ in faces for v in f]
        c = _mul((sum(v[0] for v in allv), sum(v[1] for v in allv), sum(v[2] for v in allv)), 1.0 / len(allv))
        polys = []
        for verts, tex in faces:
            n = _cross(_sub(verts[1], verts[0]), _sub(verts[2], verts[0]))
            fc = _mul(tuple(map(sum, zip(*verts))), 1.0 / len(verts))
            if _dot(n, _sub(fc, c)) < 0:
                verts = verts[::-1]
            polys.append((verts, tex))
        self.poly_brush(op, polys)

    @staticmethod
    def _side(tex, key):
        if isinstance(tex, dict):
            return tex.get(key, tex.get("sides" if key in ("n", "s", "e", "w") else "_", tex.get("all")))
        return tex

    def box(self, op, a, b, tex):
        """Axis box from corner a to corner b. tex: one texture or dict with keys top, bottom, n(+Y), s(-Y),
        e(+X), w(-X), sides, all."""
        x0, y0, z0 = (min(a[i], b[i]) for i in range(3))
        x1, y1, z1 = (max(a[i], b[i]) for i in range(3))
        P = lambda x, y, z: (x, y, z)
        g = lambda k: self._side(tex, k)
        faces = [
            ([P(x0, y0, z1), P(x1, y0, z1), P(x1, y1, z1), P(x0, y1, z1)], g("top")),
            ([P(x0, y1, z0), P(x1, y1, z0), P(x1, y0, z0), P(x0, y0, z0)], g("bottom")),
            ([P(x0, y1, z0), P(x0, y1, z1), P(x1, y1, z1), P(x1, y1, z0)], g("n")),
            ([P(x1, y0, z0), P(x1, y0, z1), P(x0, y0, z1), P(x0, y0, z0)], g("s")),
            ([P(x1, y1, z0), P(x1, y1, z1), P(x1, y0, z1), P(x1, y0, z0)], g("e")),
            ([P(x0, y0, z0), P(x0, y0, z1), P(x0, y1, z1), P(x0, y1, z0)], g("w")),
        ]
        self.convex(op, faces)

    def wedge(self, op, a, b, up, tex):
        """Ramp in box a..b whose top rises toward direction up ('+x','-x','+y','-y'): low edge at zmin."""
        x0, y0, z0 = (min(a[i], b[i]) for i in range(3))
        x1, y1, z1 = (max(a[i], b[i]) for i in range(3))
        g = lambda k: self._side(tex, k)
        # build for +x then rotate by mapping
        if up in ("+x", "-x"):
            hi = x1 if up == "+x" else x0
            lo = x0 if up == "+x" else x1
            B = [(lo, y0, z0), (hi, y0, z0), (hi, y1, z0), (lo, y1, z0)]
            T2 = [(hi, y0, z1), (hi, y1, z1)]
            faces = [
                (B, g("bottom")),
                ([(lo, y0, z0), (lo, y1, z0), (hi, y1, z1), (hi, y0, z1)], g("top")),
                ([(hi, y0, z0), (hi, y1, z0), (hi, y1, z1), (hi, y0, z1)], g("back")),
                ([(lo, y0, z0), (hi, y0, z0), (hi, y0, z1)], g("sides")),
                ([(lo, y1, z0), (hi, y1, z0), (hi, y1, z1)], g("sides")),
            ]
        else:
            hi = y1 if up == "+y" else y0
            lo = y0 if up == "+y" else y1
            faces = [
                ([(x0, lo, z0), (x0, hi, z0), (x1, hi, z0), (x1, lo, z0)], g("bottom")),
                ([(x0, lo, z0), (x1, lo, z0), (x1, hi, z1), (x0, hi, z1)], g("top")),
                ([(x0, hi, z0), (x1, hi, z0), (x1, hi, z1), (x0, hi, z1)], g("back")),
                ([(x0, lo, z0), (x0, hi, z0), (x0, hi, z1)], g("sides")),
                ([(x1, lo, z0), (x1, hi, z0), (x1, hi, z1)], g("sides")),
            ]
        self.convex(op, faces)

    def prism(self, op, center, r, z0, z1, sides, tex, axis="z", rot=0.0):
        """Regular n-gon prism. axis z: vertical pillar at center (x,y); axis x/y: horizontal (arches), center =
        (a, b, c) of the axis line midpoint, z0..z1 = extent along the axis."""
        g = lambda k: self._side(tex, k)
        ring = []
        for i in range(sides):
            ang = rot + 2 * math.pi * i / sides
            ring.append((r * math.cos(ang), r * math.sin(ang)))

        def P(u, v, w):
            if axis == "z":
                return (center[0] + u, center[1] + v, w)
            if axis == "y":
                return (center[0] + u, w, center[2] + v)
            return (w, center[1] + u, center[2] + v)

        faces = [([P(u, v, z1) for u, v in ring], g("top")), ([P(u, v, z0) for u, v in ring[::-1]], g("bottom"))]
        for i in range(sides):
            (u0, v0), (u1, v1) = ring[i], ring[(i + 1) % sides]
            faces.append(([P(u0, v0, z0), P(u1, v1, z0), P(u1, v1, z1), P(u0, v0, z1)], g("sides")))
        self.convex(op, faces)

    def pyramid(self, op, center, half, z0, z1, tex, apex_half=0.0):
        """Square pyramid / frustum: base half-width `half` at z0, top half-width `apex_half` at z1."""
        cx, cy = center
        g = lambda k: self._side(tex, k)
        b = [(cx - half, cy - half, z0), (cx + half, cy - half, z0), (cx + half, cy + half, z0), (cx - half, cy + half, z0)]
        if apex_half <= 0:
            a = (cx, cy, z1)
            faces = [(b[::-1], g("bottom"))] + [([b[i], b[(i + 1) % 4], a], g("sides")) for i in range(4)]
        else:
            h = apex_half
            t = [(cx - h, cy - h, z1), (cx + h, cy - h, z1), (cx + h, cy + h, z1), (cx - h, cy + h, z1)]
            faces = [(b[::-1], g("bottom")), (t, g("top"))]
            faces += [([b[i], b[(i + 1) % 4], t[(i + 1) % 4], t[i]], g("sides")) for i in range(4)]
        self.convex(op, faces)

    def stairs(self, start, direction, steps, rise, run, width, tread, riser, base_z=0.0):
        """Additive straight stairs. start = (x, y) of the bottom front edge centre, direction '+x','-x','+y','-y'.
        Each step is a box from base_z to its tread height, so the flight is solid underneath."""
        sx, sy = start
        d = {"+x": (1, 0), "-x": (-1, 0), "+y": (0, 1), "-y": (0, -1)}[direction]
        hw = width / 2.0
        for i in range(steps):
            a0, a1 = i * run, (i + 1) * run
            top = base_z + (i + 1) * rise
            if d[0]:
                xa, xb = sx + d[0] * a0, sx + d[0] * a1
                a, b = (min(xa, xb), sy - hw, base_z), (max(xa, xb), sy + hw, top)
                front = "w" if d[0] > 0 else "e"
            else:
                ya, yb = sy + d[1] * a0, sy + d[1] * a1
                a, b = (sx - hw, min(ya, yb), base_z), (sx + hw, max(ya, yb), top)
                front = "s" if d[1] > 0 else "n"
            r = T(riser)
            self.box("CSG_Add", a, b, {"top": tread, front: Tex(r.name, tile=r.tile, vtop=top), "all": riser})

    # ------------------------------------------------------------------ actors
    def _name(self, cls):
        i = self.counts.get(cls, 0)
        self.counts[cls] = i + 1
        return i, f"{cls}_{i}"

    def actor(self, cls, loc, rot=None, objects=(), **props):
        """Any placeable class. rot = (pitch, yaw, roll) in degrees. objects = lines of sub-objects."""
        _, name = self._name(cls)
        rot = rot or (0, 0, 0)
        lines = [f"Begin Actor Class={cls} Name={name}"] + ["   " + s for s in objects]
        lines += [f"   {k}={v}" for k, v in props.items()]
        lines += [f"   Location={xyz(loc)}",
                  "   Rotation=(Pitch={},Yaw={},Roll={})".format(*(int(round(r * 65536 / 360)) for r in rot)),
                  f'   Name="{name}"', "End Actor"]
        self._actors.append("\n".join(lines))
        return name

    @staticmethod
    def look(frm, to):
        """Rotation (degrees) that faces `to`, level: for player starts."""
        return (0, math.degrees(math.atan2(to[1] - frm[1], to[0] - frm[0])) % 360, 0)

    light_scale = 2.0             # brightness in the plans is what it was while every lamp was baked twice (see _light)
    pickup_lights = True          # the small lamps stock UT3 maps put over their pickups

    def pickup_light(self, cls, loc):
        if self.pickup_lights:
            self.actor(cls, loc)

    def _light(self, cls, loc, props):
        i = self.counts.get(cls, 0)
        comp = f"{cls}Component_{i}"
        # Lamps name their template like the ones in stock maps. Without it the game adds a second sun and sky light of
        # brightness 1 while it loads the map.
        arch = f"{cls}Component'Engine.Default__{cls}:{cls}Component0'"
        props = {**dict(UseDirectLightMap="True", CastDynamicShadows="False",
                        LightAffectsClassification="LAC_STATIC_AFFECTING",
                        LightingChannels="(bInitialized=True,BSP=True,Static=True,Dynamic=False)"), **props}
        for k in ("Brightness", "LowerBrightness"):
            if k in props:
                props[k] = f"{float(props[k]) * self.light_scale:.4f}"
        obj = [f"Begin Object Class={cls}Component Name={cls}Component0 ObjName={comp} Archetype={arch}"]
        obj += [f"   {k}={v}" for k, v in props.items()] + [f'   Name="{comp}"', f"   ObjectArchetype={arch}", "End Object"]
        ref = f"{cls}Component'{comp}'"
        # Every lamp actor is born with a lamp of its own in this place of its component list. Anywhere else, ours would only
        # join it: all light baked twice, and "lighting needs to be rebuilt" on the screen.
        slot = {"PointLight": 2, "SpotLight": 4}.get(cls, 1)
        return self.actor(cls, loc, objects=obj, LightComponent=ref, **{f"Components({slot})": ref})

    def light(self, loc, radius=1024, bright=1.0, color=(255, 255, 255), falloff=2.0, shadows=True):
        """Baked point light. Stock maps: radius 256 to 512 for accents, 800 and more for halls, brightness 1 to 3.
        shadows=False: light that goes through walls. One weak, wide one (brightness 0.1 to 0.2) keeps the sides no lamp
        reaches from going black; a skylight does too, but brightens everything, however low its brightness."""
        r, g, b = color
        off = {} if shadows else dict(CastShadows="False", CastStaticShadows="False")
        return self._light("PointLight", loc, dict(**off, Radius=f"{radius:.1f}", Brightness=f"{bright:.3f}",
                                                   FalloffExponent=f"{falloff:.2f}", LightColor=f"(B={b},G={g},R={r},A=0)"))

    def skylight(self, loc, bright=0.25, color=(255, 255, 255), lower=0.0, lower_color=(255, 255, 255)):
        """Even light from above (and from below with `lower`): keeps shadows from going black. One per map, in a room."""
        r, g, b = color
        lr, lg, lb = lower_color
        return self._light("SkyLight", loc, dict(Brightness=f"{bright:.3f}", LightColor=f"(B={b},G={g},R={r},A=0)",
                                                 LowerBrightness=f"{lower:.3f}", LowerColor=f"(B={lb},G={lg},R={lr},A=0)"))

    def mesh(self, path, loc, rot=None, scale=1.0, collide=True):
        """Stock static mesh, named Package.Group.Name."""
        i = self.counts.get("StaticMeshActor", 0)
        arch = "StaticMeshComponent'Engine.Default__StaticMeshActor:StaticMeshComponent0'"
        comp = f"StaticMeshComponent_{i}"
        obj = [f"Begin Object Class=StaticMeshComponent Name=StaticMeshComponent0 ObjName={comp} Archetype={arch}",
               f"   StaticMesh=StaticMesh'{path}'", f'   Name="{comp}"', f"   ObjectArchetype={arch}", "End Object"]
        ref = f"StaticMeshComponent'{comp}'"
        props = {"StaticMeshComponent": ref, "Components(0)": ref, "CollisionComponent": ref, "DrawScale": f"{scale:.4f}"}
        if not collide:
            props.update(bCollideActors="False", bBlockActors="False")
        return self.actor("StaticMeshActor", loc, rot, obj, **props)

    def start(self, x, y, floor, look=(0, 0), team=None):
        """Player start; with team (0 red, 1 blue) a start for team games."""
        rot = self.look((x, y), look)
        if team is None:
            return self.actor("PlayerStart", (x, y, floor + 80), rot)
        return self.actor("UTTeamPlayerStart", (x, y, floor + 80), rot, TeamNumber=team)

    def flag_base(self, team, x, y, floor, look=(0, 0)):
        """Flag base of a CTF map (team 0 red, 1 blue). Play it as UTGameContent.UTCTFGame_Content: the plain
        UTGame.UTCTFGame class crashes while the map loads."""
        return self.actor(("UTCTFRedFlagBase", "UTCTFBlueFlagBase")[team], (x, y, floor + 50), self.look((x, y), look))

    def view(self, label, at, look_at, fov=90, tag="ForgeCam"):
        """Camera point for Film-Map.ps1: a still (tag ForgeCam), or a point of the flight (tag ForgeFly, label "fly 3")."""
        d = _sub(look_at, at)
        rot = (math.degrees(math.atan2(d[2], math.hypot(d[0], d[1]))), math.degrees(math.atan2(d[1], d[0])) % 360, 0)
        return self.actor("Note", at, rot, Tag=f'"{tag}"', Text=f'"{label} fov={fov}"')

    def node(self, x, y, floor):
        return self.actor("PathNode", (x, y, floor + 50))

    def jump_pad(self, x, y, floor, target, time=1.2):
        """Jump pad that throws players to the path node `target` (the name node() returned; place that one first).
        time = seconds in the air: higher is a steeper arc. The editor works out the speed."""
        if f"Name={target}\n" not in "\n".join(self._actors):
            raise ValueError(f"jump_pad: place the target {target} first")
        return self.actor("UTJumpPad", (x, y, floor + 50), JumpTarget=f"PathNode'{target}'", JumpTime=f"{time:.2f}")

    def weapon(self, cls, x, y, floor):
        """cls: UTWeap_RocketLauncher, UTWeap_BioRifle_Content (the bio rifle lives in UTGameContent), ..."""
        pkg = "UTGameContent" if cls.endswith("_Content") else "UTGame"
        self.pickup_light("UTWeaponPickupLight", (x, y, floor + 32))
        return self.actor("UTWeaponPickupFactory", (x, y, floor + 44), WeaponPickupClass=f"Class'{pkg}.{cls}'")

    def item(self, cls, x, y, floor):
        """Ammo, health, armour or powerup at the height the stock maps use."""
        h = 20 if cls.endswith("HealthVial") else 14.4 if cls.startswith("UTAmmo") else 44
        if cls.startswith("UTArmorPickup"):      # stock maps light these from just below, like the weapons
            self.pickup_light("UTArmorPickupLight", (x, y, floor + 32))
        elif cls in ("UTPickupFactory_MediumHealth", "UTPickupFactory_SuperHealth"):
            self.pickup_light("UTHealthPickupLight", (x, y, floor + 32))
        return self.actor(cls, (x, y, floor + h))

    # ------------------------------------------------------------------ output
    def _loader(self):
        mats = "\n".join(f"      Materials({i})={ref}" for i, ref in enumerate(self.materials.values()))
        return f"""Begin Actor Class=StaticMeshActor Name=MaterialLoader_0 Archetype=StaticMeshActor'Engine.Default__StaticMeshActor'
   Begin Object Class=StaticMeshComponent Name=StaticMeshComponent0 ObjName=StaticMeshComponent_9999 Archetype=StaticMeshComponent'Engine.Default__StaticMeshActor:StaticMeshComponent0'
{mats}
   End Object
   StaticMeshComponent=StaticMeshComponent'StaticMeshComponent_9999'
   Location=(X=0.0,Y=0.0,Z=0.0)
End Actor"""

    def write(self, path):
        out = ["Begin Map", "Begin Level NAME=PersistentLevel"] + ([self._loader()] if self.materials else []) + self._brushes + self._actors
        out += ["End Level", "Begin Surface", "End Surface", "End Map", ""]
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", newline="\r\n") as f:
            f.write("\n".join(out))
        return len(self._brushes), len(self._actors)
