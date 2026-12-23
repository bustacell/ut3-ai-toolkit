r"""Rebuild a UT2003 map as a UT3 map: reads your own UT2003 and writes what Port-Map.ps1 builds in the UT3 editor.

  python tools\portmap\port_map.py DM-Antalus [--out output\portmap] [--relief 0.6] [--stage shapes|textures]

Writes <out>\<Map>-2K3\<Map>-2K3.t3d (the level), three packages (textures, materials, meshes) and report.json. Nothing
is changed in UT2003. The result contains the original artwork: it is for your own machine, do not publish it.
"""
import argparse
import json
import math
import os
import re
import sys
import time

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), 'mapgen')]
import t3d                                                                                          # noqa: E402
from check_map import cut_off                                                                        # noqa: E402
import ue2src as src                                                                                # noqa: E402
from materials import GAMMA, SCREEN, TONE, Graph, Library, resized                                                         # noqa: E402
from meshes import Meshes, face_normals                                                             # noqa: E402
import lightfit                                                                                     # noqa: E402
from shadows import Shade                                                                           # noqa: E402
from solids import facing, hollow, outwards, pieces                                                 # noqa: E402
from ue2geo import read_terrain_visibility, rotator_matrix                                          # noqa: E402
from upk import Bool, Float, Upk                                                                    # noqa: E402

UNLIT, BACKDROP, INVISIBLE, PORTAL, NOTSOLID, TWOSIDED = 0x400000, 0x80, 1, 0x4000000, 8, 0x100
GRAVITY2003, GRAVITY3 = 950.0, 520.0
# Measured on UT2003's own pictures and baked corner colours (its default brightness, contrast and gamma):
#   stored light = 1.57 * brightness/255 * colour * (1 - (d/r)^2)^2 * angle, summed over the lamps that reach the corner, 1 at most
#   picture = texture * 2 * (stored light + ambient light of the zone)
STORED, SHOWN = 1.57, 2.0
PLAYERS = .4                                 # sky light on players only
MODEL_GROUPS = 3                             # sets of lamps for models, besides the main one
SPOTS = (8, 12)                             # light effects with a cone: static spot, spotlight
# Measured on test plates in UT3: a surface facing a baked lamp shows texture * LAMP * brightness, under a skylight SKY * brightness
LAMP, SKY = 3 ** -.5, 0.66
WEAPONS = dict(BioRifle='UTWeap_BioRifle_Content', ShockRifle='UTWeap_ShockRifle', LinkGun='UTWeap_LinkGun',
               Minigun='UTWeap_Stinger', FlakCannon='UTWeap_FlakCannon', RocketLauncher='UTWeap_RocketLauncher',
               SniperRifle='UTWeap_SniperRifle', Redeemer='UTWeap_Redeemer_Content', Painter='UTWeap_Redeemer_Content',
               AssaultRifle='UTWeap_Enforcer', SuperShockRifle='UTWeap_InstagibRifle')
ITEMS = dict(RocketAmmoPickup='UTAmmo_RocketLauncher', LinkAmmoPickup='UTAmmo_LinkGun', ShockAmmoPickup='UTAmmo_ShockRifle',
             FlakAmmoPickup='UTAmmo_FlakCannon', MinigunAmmoPickup='UTAmmo_Stinger', SniperAmmoPickup='UTAmmo_SniperRifle',
             BioAmmoPickup='UTAmmo_BioRifle', AssaultAmmoPickup='UTAmmo_Enforcer', MiniHealthPack='UTPickupFactory_HealthVial',
             HealthCharger='UTPickupFactory_MediumHealth', HealthPack='UTPickupFactory_MediumHealth',
             SuperHealthCharger='UTPickupFactory_SuperHealth', SuperHealthPack='UTPickupFactory_SuperHealth',
             ShieldCharger='UTArmorPickup_Vest', ShieldPack='UTArmorPickup_Vest', SuperShieldCharger='UTArmorPickup_ShieldBelt',
             SuperShieldPack='UTArmorPickup_ShieldBelt', UDamageCharger='UTPickupFactory_UDamage',
             UDamagePack='UTPickupFactory_UDamage', WildcardBase='UTPickupFactory_Berserk')
# What starts a moving part: somebody standing on it, a trigger (once, or as long as somebody is in it), or nothing at all.
MOVES = dict(StandOpenTimed='stand', BumpOpenTimed='stand', TriggerOpenTimed='touch', TriggerPound='touch', TriggerToggle='touch',
             TriggerControl='while', ConstantLoop='loop', LoopMove='loop')
_LIFT, _DOOR = 'A_Movers.Elevators.A_Elevator_Metal', 'A_Movers.Doors.A_Door_Metal01'
SOUNDS = dict(stand=dict(OpenSound=_LIFT + '02_OpenStartCue', OpeningAmbientSound=_LIFT + '_Loop03Cue', OpenedSound=_LIFT + '02_OpenStopCue',
                         CloseSound=_LIFT + '02_OpenStartCue', ClosingAmbientSound=_LIFT + '_Loop03Cue', ClosedSound=_LIFT + '02_OpenStopCue'),
              touch=dict(OpenSound=_DOOR + '_OpenStartCue', OpenedSound=_DOOR + '_OpenStopCue', CloseSound=_DOOR + '_CloseStartCue',
                         ClosedSound=_DOOR + '_CloseStopCue'), loop={})
SOUNDS['while'] = SOUNDS['touch']
NODES = ('PathNode', 'JumpSpot', 'JumpDest', 'LiftExit', 'LiftCenter', 'AssaultPath', 'RoadPathNode', 'InventorySpot', 'Door', 'AutoDoor')
VOLUMES = dict(BlockingVolume='BlockingVolume', WaterVolume='UTWaterVolume', LavaVolume='UTLavaVolume', PhysicsVolume='PhysicsVolume')


def rgb_of(h, s):
    """The engine's own way from hue and saturation to a colour: hues mix like paint, and 255 is no saturation at all."""
    h, s = h % 256, min(255, s) / 255
    c = ((85 - h) / 85, h / 85, 0) if h < 86 else (0, (170 - h) / 85, (h - 85) / 85) if h < 171 else ((h - 170) / 85, 0, (255 - h) / 84)
    return np.array(c) * (1 - s) + s


# UT2003's engine repairs some of Epic's maps while it loads them (UGameEngine::FixUpLevel) and says nothing about it. The
# numbers in the map files are not what the game shows: it pushes the fog back. (start, end), None = as the map says.
ENGINE_FOG = {
    'br-disclosure': (500, None), 'br-twintombs': (1500, None), 'ctf-chrome': (800, None), 'ctf-december': (1000, None),
    'ctf-geothermal': (1000, 8000), 'ctf-lostfaith': (1000, None), 'ctf-maul': (1500, None), 'dm-asbestos': (1000, None),
    'dm-curse3': (500, None), 'dm-gael': (1000, 7000), 'dm-insidious': (500, None), 'dm-leviathan': (0, 10000),
    'dm-oceanic': (400, 6000), 'dm-plunge': (700, None), 'dm-serpentine': (1000, 7000), 'dm-trainingday': (700, None),
    'dom-core': (1000, None), 'dom-ruination': (700, None), 'dom-suntemple': (1000, None)}      # DM-Phobos2 loses its fog


def ambient_of(zone):
    """Ambient light of a zone, on the engine's own curve: a little goes a long way."""
    b = 1.4 * zone.get('AmbientBrightness', 0) / 255
    return b * .7 / (.01 + b ** .5) * rgb_of(zone.get('AmbientHue', 0), zone.get('AmbientSaturation', 255))


def vec(p, k, d=(0.0, 0.0, 0.0)):
    v = p.get(k)
    return np.array(v if isinstance(v, (list, tuple)) and len(v) >= 3 and v[0] != 'struct' else d, float)[:3]


def actors_of(p):
    """(export, class, properties) of everything in a map. Things the mapper deleted can still be in the file, marked
    bDeleteMe: 485 lamps and 48 player starts in DM-DE-Grendelkeep. The game never shows them."""
    a = [(e, p.class_name(e), p.props(e)[0]) for e in p.exports if p.class_name(e) not in ('Polys', 'Model', 'Texture', 'ReachSpec')]
    return [x for x in a if not x[2].get('bDeleteMe')]


class Port:
    def __init__(self, root, map_name, out, relief=0.6, stage='full', draft=False):
        self.t0, self.relief, self.stage = time.time(), relief, stage
        f = os.path.join(root, 'Maps', map_name + '.ut2')
        if not os.path.exists(f):
            raise SystemExit(f'{f} not found')
        self.count, self.left, self.used, self.mats_of = {}, {}, set(), {}      # used: what the level needs of the packages
        self.s = src.Source(root, f)
        self.p = self.s.map
        self.old, self.name = map_name, map_name + '-2K3'
        self.short = ''.join(c for c in map_name if c.isalnum()) + '2K3'
        self.dir = os.path.join(out, self.name)
        os.makedirs(self.dir, exist_ok=True)
        self.lib = Library(self.s, self.short + '_Tex', self.short + '_RawMat', relief)
        self.mup = Upk(self.short + '_RawMesh')
        self.me = Meshes(self.mup, self.lib.M.name, self.mats_of)
        self.me.draft = draft
        self.m = t3d.Map(map_name)
        self.m.light_scale = 1.0
        self.m.pickup_lights = False          # UT2003 has no such lamps
        self.moves, self.lifts = [], {}       # plans for the Kismet of moving parts; mover of the old map -> (its actor here, its plan)
        self.solid = []                       # world triangles players stand on
        self.shade = []                       # triangles that throw shadows, one array per thing
        self.baked = []                       # light UT2003 stored: (corners, normals, colours, sizes, lamps that reach them, name)
        self.actors = actors_of(self.p)
        self.zones()

    def add(self, what, n=1): self.count[what] = self.count.get(what, 0) + n
    def skip(self, what): self.left[what] = self.left.get(what, 0) + 1

    # ------------------------------------------------------------------ zones, sky
    def zone(self, props):
        v = props.get('Region')
        return src.struct_of(self.p, v).get('ZoneNumber', 0) if v else 0

    def zones(self):
        self.info = {}
        for e, c, q in self.actors:
            if c in ('ZoneInfo', 'SkyZoneInfo', 'RockingSkyZoneInfo', 'LevelInfo'):
                self.info.setdefault(0 if c == 'LevelInfo' else self.zone(q), (c, q))
        self.level = next((q for _, c, q in self.actors if c == 'LevelInfo'), {})
        sky = [(self.zone(q), vec(q, 'Location')) for _, c, q in self.actors if c.endswith('SkyZoneInfo')]
        self.sky_zones = {z for z, _ in sky if z}
        self.sky_at = sky[0][1] if sky else None
        starts = [self.zone(q) for _, c, q in self.actors if c == 'PlayerStart']
        self.main_zone = max(set(starts), key=starts.count) if starts else 0
        self.bsp = src.bsp_polys(self.p)
        if self.sky_at is not None:           # the sky room is a zone of its own; its size decides how far it can grow
            room = np.concatenate([q for q, *_, z in self.bsp if z in self.sky_zones] or [self.sky_at[None]])
            self.sky_box = room.min(0), room.max(0)
            pts = [vec(q, 'Location')[None] for _, c, q in self.actors if c in ('StaticMeshActor', 'SkyZoneInfo') and self.in_sky(q)]
            pts = np.concatenate(pts + [q for q, *_, z in self.bsp if z in self.sky_zones] or [self.sky_at[None]])
            self.K = min(400.0, 230000 / max(np.abs(pts - self.sky_at).max(), 64))
        self.sky_tex = []

    def in_sky(self, props):
        if not self.sky_zones:
            return False
        z = self.zone(props)
        if not z and props.get('StaticMesh') and self.sky_at is not None:     # a horizon often has its own zero point inside the rock
            r = self.s.res(self.p, props['StaticMesh'])
            if r:
                mid = self.world(src.static_mesh(*r)['pos'], props)
                mid = (mid.min(0) + mid.max(0)) / 2
                return bool((mid > self.sky_box[0]).all() and (mid < self.sky_box[1]).all())
        return z in self.sky_zones

    # ------------------------------------------------------------------ static meshes
    def matname(self, r, unlit=False, flags=0, over=None):
        if self.stage == 'shapes' and not unlit:
            return self.grey()
        n = self.lib.material(*r, unlit=unlit, flags=flags, over=over) if r else None
        return n

    def grey(self):
        if not hasattr(self, '_grey'):
            g = Graph(self.lib.M, self.lib.unique('M_Clay'))
            g.finish('opaque', True, True, diffuse=g.color(.42, .42, .42))
            self._grey = g.name
        return self._grey

    def hidden(self):
        if not hasattr(self, '_hidden'):
            g = Graph(self.lib.M, self.lib.unique('M_Hidden'))
            g.finish('masked', False, False, emissive=g.color(0, 0, 0), opacity=g.const(0.0))
            self._hidden = g.name
        return self._hidden

    def mesh(self, ref, sky=False):
        """(name of the UT3 mesh, UT2003 mesh data) for a mesh reference of the map."""
        r = self.s.res(self.p, ref)
        if not r:
            return None
        key = (r[0].path, r[1]['i'], sky)
        if not hasattr(self, '_mesh'):
            self._mesh = {}
        if key not in self._mesh:
            d = src.static_mesh(*r)
            known = set(self.lib.tex)
            mats = [self.matname(self.s.res(r[0], a), sky) for a, _ in d['slots']] or [None]
            if sky:
                self.sky_tex += [k for k in self.lib.tex if k not in known]
            leafy = sum(self.masked(self.s.res(r[0], a)) for a, _ in d['slots']) * 2 > len(d['slots'])
            name = self.lib.unique('S_' + r[1]['name'] + ('_sky' if sky else ''))
            t = d['tri']
            mats = [n or self.hidden() for n in mats]
            ok = self.me.add(name, d['pos'][t], [u[t] for u in d['uv']], np.minimum(d['mat'], len(mats) - 1), mats, d['nrm'][t],
                             0 if sky or leafy or self.stage == 'shapes' and False else 20, slots=[c for _, c in d['slots']] or None, top=256)
            d['mats'] = mats
            d['walk'] = None
            if d['simple'] and d['model']:
                d['walk'] = self.hull(name, src.model_polys(r[0], d['model']))
            self._mesh[key] = (name if ok else None, d)
        return self._mesh[key]

    def masked(self, r):
        """1 for leaves and grilles: many small cut-out faces, better lit per corner than with a light map."""
        if not r:
            return 0
        c, q = r[0].class_name(r[1]), r[0].props(r[1])[0]
        return int(bool(q.get('bAlphaTexture') or q.get('bMasked') or q.get('Opacity') or q.get('AlphaTest')))

    def hull(self, name, polys):
        """Collision shape of a mesh as a mesh of its own that nobody sees."""
        tri = [(q[0], q[i], q[i + 1]) for q, _ in polys for i in range(1, len(q) - 1)]
        if not tri:
            return None
        v = np.array(tri)
        n = np.concatenate([[m] * (len(q) - 2) for q, m in polys])
        flip = (np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0]) * n).sum(1) > 0
        v[flip] = v[flip][:, ::-1]
        name = self.lib.unique(name + '_walk')
        return (name, v) if self.me.add(name, v, [], np.zeros(len(v), int), [self.hidden()]) else None

    def place(self, name, loc, rot=(0, 0, 0), s3=(1, 1, 1), scale=1.0, pivot=None, block=True, shots=True, seen=True, shadow=True,
              lit=True, mats=None, cull=0, group=None, dynamic=False, light=None):
        """One static mesh. block: stops players; shots: stops shots; seen: visible; light: its name in self.shines."""
        self.used.add(('Mesh', name))
        self.used.update(('Mat', q) for q in list((mats or {}).values()) + self.mats_of.get(name, []))
        i = self.m.counts.get('StaticMeshActor', 0)
        c = f'StaticMeshComponent_{i}'
        arch = "StaticMeshComponent'Engine.Default__StaticMeshActor:StaticMeshComponent0'"
        o = [f'Begin Object Class=StaticMeshComponent Name=StaticMeshComponent0 ObjName={c} Archetype={arch}',
             f"   StaticMesh=StaticMesh'{self.mup.name}.{name}'", '   bOverrideLightMapResolution=False']
        o += [f"   Materials({k})=Material'{self.lib.M.name}.{q}'" for k, q in (mats or {}).items()]
        if light:
            o.append(f'   @light {light}@')
        if not shadow:
            o += ['   CastShadow=False', '   bCastDynamicShadow=False']
        if not lit:
            o += ['   bAcceptsLights=False', '   bUsePrecomputedShadows=False']
        if not seen:
            o += ['   HiddenGame=True', '   bUsePrecomputedShadows=False'] + ['   bAcceptsLights=False'] * lit
        if not block:
            o.append('   BlockNonZeroExtent=False')
        if not shots:
            o.append('   BlockZeroExtent=False')
        if cull:
            o.append(f'   CullDistance={cull:.0f}')
        o += [f'   Name="{c}"', f'   ObjectArchetype={arch}', 'End Object']
        ref = f"StaticMeshComponent'{c}'"
        pr = {'StaticMeshComponent': ref, 'Components(0)': ref, 'CollisionComponent': ref, 'DrawScale': f'{scale:.5f}',
              'DrawScale3D': t3d.xyz(s3)}
        if not block and not shots:
            pr.update(bCollideActors='False', bBlockActors='False')
        if not seen:
            pr['bHidden'] = 'True'
        if pivot is not None and np.any(pivot):
            pr['PrePivot'] = t3d.xyz(pivot)
        if group:
            pr['Tag'] = f'"{group}"'
        return self.m.actor('StaticMeshActor', loc, [a * 360 / 65536 for a in rot], o, **pr)

    # ------------------------------------------------------------------ lifts, doors, spinning parts
    def mover(self, e, c, q, name, d, mats, block, shots, shadow):
        """A moving part as InterpActor. Its Kismet follows after the build, see kismet.py. None = it stands still."""
        spin = vec(q, 'RotationRate') if q.get('Physics') == 5 else np.zeros(3)
        how = MOVES.get(q.get('InitialState'))
        at, turn = vec(q, 'BasePos', vec(q, 'Location')), vec(q, 'BaseRot', vec(q, 'Rotation'))
        keys = [np.zeros(6)]
        for k in range(1, max(1, min(8, q.get('NumKeys', 2)))):
            keys.append(np.concatenate([vec(q, f'KeyPos[{k}]'), vec(q, f'KeyRot[{k}]')]))
        if not np.any(keys):
            how = None
        near = []
        if how in ('touch', 'while'):
            tag = q.get('Tag', c)
            near = [vec(t, 'Location').tolist() + [t.get('CollisionRadius', 40.0), t.get('CollisionHeight', 40.0)] for _, k, t in self.actors
                    if k in ('Trigger', 'UseTrigger') and t.get('Event', 'None') == tag and tag != 'None']
            if not near:
                self.skip('movers that wait for a script')
                how = None
        if not how and not spin.any():
            return None
        name = self.lit_part(e, q, name, d, mats) or name
        self.used.add(('Mesh', name))
        self.used.update(('Mat', x) for x in list(mats.values()) + self.mats_of.get(name, []))
        door = how in ('touch', 'while') and bool(block or shots)
        i = self.m.counts.get('InterpActor', 0)
        body, a2 = f'MoverMesh_{i}', "StaticMeshComponent'Engine.Default__InterpActor:StaticMeshComponent0'"
        # UT3 bakes no light on moving things, and with a light environment they get all lamps at once: this mesh brings its own light
        o = [f'Begin Object Class=StaticMeshComponent Name=StaticMeshComponent0 ObjName={body} Archetype={a2}',
             f"   StaticMesh=StaticMesh'{self.mup.name}.{name}'", '   BlockRigidBody=True', '   LightEnvironment=None', '   bAcceptsLights=False']
        o += [f"   Materials({k})=Material'{self.lib.M.name}.{x}'" for k, x in mats.items()]
        o += ['   CollideActors=False'] * door        # until the paths are built: the editor pushes path nodes out of closed doors
        o += ['   CastShadow=False'] * (not shadow) + ['   BlockNonZeroExtent=False'] * (not block) + ['   BlockZeroExtent=False'] * (not shots)
        o += [f'   Name="{body}"', f'   ObjectArchetype={a2}', 'End Object']
        ref = f"StaticMeshComponent'{body}'"
        pr = {'StaticMeshComponent': ref, 'LightEnvironment': 'None', 'Components(0)': 'None', 'Components(1)': ref, 'CollisionComponent': ref,
              'DrawScale': f'{q.get("DrawScale", 1.0):.5f}', 'DrawScale3D': t3d.xyz(vec(q, 'DrawScale3D', (1, 1, 1))), 'Tag': '"Mover"'}
        if np.any(vec(q, 'PrePivot')):
            pr['PrePivot'] = t3d.xyz(vec(q, 'PrePivot'))
        if (block or shots) and not door:      # a mover touches nobody unless it is told to
            pr.update(bCollideActors='True', bBlockActors='True')
        if how:
            for k, s in SOUNDS[how].items():
                pr[k] = f"SoundCue'{s}'"
        else:
            pr.update(Physics='PHYS_Rotating', RotationRate='(Pitch={:.0f},Yaw={:.0f},Roll={:.0f})'.format(*spin))
        actor = self.m.actor('InterpActor', at, [a * 360 / 65536 for a in turn], o, **pr)
        if how:
            trig = []
            for t in near:
                j = self.m.counts.get('Trigger', 0)
                a3 = "CylinderComponent'Engine.Default__Trigger:CollisionCylinder'"
                trig.append(self.m.actor('Trigger', t[:3], (0, 0, 0), [
                    f'Begin Object Class=CylinderComponent Name=CollisionCylinder ObjName=TriggerSize_{j} Archetype={a3}',
                    f'   CollisionHeight={t[4]:.1f}', f'   CollisionRadius={t[3]:.1f}', f'   Name="TriggerSize_{j}"', f'   ObjectArchetype={a3}',
                    'End Object'], CylinderComponent=f"CylinderComponent'TriggerSize_{j}'", CollisionComponent=f"CylinderComponent'TriggerSize_{j}'",
                    **{'Components(1)': f"CylinderComponent'TriggerSize_{j}'"}))
            self.moves.append(dict(actor=actor, how=how, time=q.get('MoveTime', 1.0), stay=q.get('StayOpenTime', 4.0), triggers=trig, solid=door, keys=[
                (at + k[:3]).tolist() + [float(x) * 360 / 65536 for x in (turn[2] + k[5], turn[0] + k[3], turn[1] + k[4])] for k in keys]))
            self.lifts[e['i']] = (actor, len(self.moves) - 1)
        self.add({'stand': 'lifts', 'touch': 'doors', 'while': 'doors', 'loop': 'looping parts'}.get(how, 'spinning parts'))
        return actor

    def lit_part(self, e, q, name, d, mats):
        """A copy of a mesh that carries the light it has in UT2003 at its place of rest."""
        P = self.world(d['pos'], q)
        n = (d['nrm'] / vec(q, 'DrawScale3D', (1, 1, 1))) @ np.array(rotator_matrix(vec(q, 'Rotation')))
        n /= np.maximum(np.linalg.norm(n, axis=1), 1e-6)[:, None]
        glow = self.rest_light(q, P, n)
        skins = [self.s.res(self.p, x) for x in src.ref_array(self.p, q.get('Skins'))]
        home = self.s.res(self.p, q['StaticMesh'])[0]
        self.in_fog(self.zone(q))
        names = [self.lib.leaf(*x, 1) if x else None for x in (k < len(skins) and skins[k] or self.s.res(home, a) for k, (a, _) in enumerate(d['slots']))]
        self.in_fog(None)
        t, new = d['tri'], self.lib.unique(name + '_lit')
        g = glow[t]
        if not self.me.add(new, d['pos'][t], [d['uv'][0][t], g[..., :2], g[..., [2, 2]]], np.minimum(d['mat'], max(0, len(names) - 1)),
                           [x or self.hidden() for x in names] or [self.hidden()], d['nrm'][t], 0):
            return None
        mats.clear()
        return new

    def rest_light(self, q, P, N):
        """UT3 light at the corners of a moving part: what the map stored for them, or else its strongest lamps, as UT2003
        lights moving things."""
        i = q.get('StaticMeshInstance')
        col, lamps = src.stored_light(self.p, self.p.exports[i - 1]) if i else ((), {})
        if q.get('bUnlit'):
            C = np.ones((len(P), 3))
        elif len(col) == len(P):
            C = col / 255 + self.old_light(P, N, lamps)
        else:
            every = np.ones(len(P), bool)
            each = sorted((self.old_light(P, N, {x[0]['i']: (every, False)}) for x in self.found), key=lambda x: -x.sum())
            C = sum(each[:q.get('MaxLights', 4)], np.zeros((len(P), 3)))
        return (SHOWN * np.minimum(1, C) + self.dark) ** GAMMA

    def world(self, v, q):
        """Corner positions of a mesh in the level."""
        s = vec(q, 'DrawScale3D', (1, 1, 1)) * q.get('DrawScale', 1.0)
        return ((v - vec(q, 'PrePivot')) * s) @ np.array(rotator_matrix(vec(q, 'Rotation'))) + vec(q, 'Location')

    def meshes(self):
        for e, c, q in self.actors:
            if c not in ('StaticMeshActor', 'Mover', 'KActor') or not q.get('StaticMesh'):
                continue
            loc = vec(q, 'Location')
            sky = self.in_sky(q)
            r = self.mesh(q['StaticMesh'], sky)
            if not r or not r[0]:
                self.skip('meshes without a file')
                continue
            name, d = r
            self.in_fog(None if sky else self.zone(q))
            rot, s3, sc, piv = vec(q, 'Rotation'), vec(q, 'DrawScale3D', (1, 1, 1)), q.get('DrawScale', 1.0), vec(q, 'PrePivot')
            mats = {}
            for k, ref in enumerate(src.ref_array(self.p, q.get('Skins'))):
                x = self.s.res(self.p, ref)
                if x and k < len(d['mats']) and self.stage == 'full':
                    n = self.matname(x, sky) or self.hidden()
                    if n != d['mats'][k]:
                        mats[k] = n
            second = self.s.res(self.p, q['UV2Texture']) if q.get('UV2Texture') and len(d['uv']) > 1 and not sky else None
            baked = bool(second) and q.get('UV2Mode', 0) == 1
            if (second or self.lib.fog != self.main_fog) and self.stage == 'full':
                home = self.s.res(self.p, q['StaticMesh'])[0]
                skins = [self.s.res(self.p, x) for x in src.ref_array(self.p, q.get('Skins'))]
                for k, (ref, _) in enumerate(d['slots']):
                    own_mat = k < len(skins) and skins[k] or self.s.res(home, ref)
                    if second and q.get('UV2Mode', 0) == 2:
                        n = self.matname(second, over=(*second, 2))
                    else:
                        n = self.matname(own_mat, over=(*second, q.get('UV2Mode', 0)) if second else None)
                    if n:
                        mats[k] = n
                if second:
                    self.add('models with a second texture')
            self.in_fog(None)
            if sky:
                name = self.sky_mesh(name, d, q, mats) or name
                self.place(name, (loc - self.sky_at) * self.K, rot, s3, sc * self.K, piv, False, False, shadow=False, lit=False, mats=mats, group='Sky')
                self.add('sky pieces')
                continue
            hits = q.get('bCollideActors', True)
            stop = hits and q.get('bBlockActors', True) and q.get('bBlockPlayers', True) and q.get('bBlockNonZeroExtentTraces', True)
            shots = hits and q.get('bBlockZeroExtentTraces', True)
            own = stop and not d['simple']
            seen = not q.get('bHidden')
            if seen and (c == 'Mover' or q.get('Physics') == 5) and self.mover(e, c, q, name, d, mats, stop, shots, q.get('bShadowCast') is not False):
                part = self.lifts.get(e['i'])
                if not part or self.moves[part[1]]['how'] not in ('touch', 'while'):        # nobody stands on a door
                    self.solid.append(self.world(d['pos'][d['tri']], q))
                continue
            if seen or own:
                self.place(name, loc, rot, s3, sc, piv, own, shots, seen, not q.get('bShadowCast') is False, mats=mats,
                           cull=q.get('CullDistance', 0), group='Mover' if c == 'Mover' else None, light=f"model {e['i']}")
                self.add('moving parts' if c == 'Mover' else 'meshes')
            w = self.world(d['pos'][d['tri']], q)
            if own:
                self.solid.append(w)
            if seen and q.get('bShadowCast') is not False:
                self.shade.append(w)
            if stop and d['simple'] and d['walk']:
                self.place(d['walk'][0], loc, rot, s3, sc, piv, True, False, False)
                self.solid.append(self.world(d['walk'][1], q))
                self.add('collision shapes')
            i = q.get('StaticMeshInstance')
            if i and seen and not q.get('bUnlit') and not q.get('bSpecialLit'):
                col, lamps = src.stored_light(self.p, self.p.exports[i - 1])
                if len(col) == len(d['pos']):
                    n = (d['nrm'] / s3) @ np.array(rotator_matrix(rot))
                    size = np.bincount(d['tri'].reshape(-1), np.repeat(face_normals(w)[1] / 3, 3), len(col))     # surface per corner
                    self.baked.append((self.world(d['pos'], q), n / np.maximum(np.linalg.norm(n, axis=1), 1e-6)[:, None], col, size, lamps, f"model {e['i']}"))

    # ------------------------------------------------------------------ level surfaces
    def surfaces(self, cell=1536):
        groups = {}
        for q, n, f, a, (base, us, vs), zone in self.bsp:
            mid = q.mean(0)
            if f & PORTAL:
                continue
            sky = zone in self.sky_zones
            if f & (BACKDROP | INVISIBLE):
                if not sky and not f & NOTSOLID:
                    groups.setdefault(('block',) + tuple((mid // 4096).astype(int)), []).append((q, n, None, None, 0))
                continue
            r = self.s.res(self.p, a) if a else None
            if not r:
                self.skip('surfaces without a texture')
                continue
            t = r
            while t and t[0].class_name(t[1]) != 'Texture':       # size of the texture the coordinates are meant for
                pr = t[0].props(t[1])[0]
                k = next((k for k in ('Diffuse', 'Material', 'Material1', 'SelfIllumination', 'Material2', 'Specular') if pr.get(k)), None)
                t = self.s.res(t[0], pr[k]) if k else None
            pr = t[0].props(t[1])[0] if t else {}
            uv = np.stack([(q - base) @ us / pr.get('USize', 256), (q - base) @ vs / pr.get('VSize', 256)], 1)
            uv -= np.floor(uv.min(0))
            self.in_fog(zone)
            # a sky room without any light is drawn as bright as its textures
            lamplit = sky and not f & (UNLIT | 4 | 0x40) and self.stage == 'full' and bool(self.sky_lamps or self.sky_ambient().any())
            nm = self.lib.leaf(*r, 1, True, bool(f & TWOSIDED)) if lamplit else self.matname(r, sky, f & (4 | 0x40 | 2 | TWOSIDED | UNLIT))
            self.in_fog(None)
            if not nm:
                continue
            soft = bool(f & (NOTSOLID | 4 | 0x40))
            key = ('sky', 'lit')[:1 + lamplit] if sky else ('soft' if soft else 'solid',) + tuple((mid // cell).astype(int)) + (int(lightfit.side_of(n)[0]),)
            groups.setdefault(key, []).append((q, n, uv, nm, f))
        for key, polys in groups.items():
            kind = key[0]
            v, u, mat, names, nrm = [], [], [], [], []
            for q, n, uv, nm, f in polys:
                nm = nm or self.hidden()
                if nm not in names:
                    names.append(nm)
                up = np.cross(q, np.roll(q, -1, 0)).sum(0) @ n > 0        # all corners: the first three may lie on one line
                if uv is None:
                    uv = np.zeros((len(q), 2))
                for i in range(1, len(q) - 1):
                    o = (0, i + 1, i) if up else (0, i, i + 1)
                    v.append(q[list(o)])
                    u.append(uv[list(o)])
                    nrm.append([n] * 3)
                    mat.append(names.index(nm))
            v, u = np.array(v), np.array(u)
            sets = [u]
            if kind == 'sky':
                if len(key) > 1:
                    v, sets, mat, nrm = self.lit_sky(v, u, mat, nrm)
                v = (v - self.sky_at) * self.K
            mid = np.zeros(3) if kind == 'sky' else np.round((v.reshape(-1, 3).min(0) + v.reshape(-1, 3).max(0)) / 2)
            name = self.lib.unique('B_' + '_'.join(str(k).replace('-', 'm') for k in key))
            if not self.me.add(name, v - mid, sets, mat, names, np.array(nrm), 0 if kind in ('sky', 'block') else 16, precise=False):
                continue
            if kind == 'sky':
                self.place(name, mid, block=False, shots=False, shadow=False, lit=False, group='Sky')
            elif kind == 'block':
                self.place(name, mid, seen=False, shots=False)
                self.solid.append(v)
            else:
                self.place(name, mid, block=kind == 'solid', shots=kind == 'solid', shadow=kind == 'solid', group='Surface', light=f'side {key[-1]}')
                if kind == 'solid':
                    self.solid.append(v)
                    self.shade.append(v)
            self.add('surfaces', len(polys))

    def sky_mesh(self, name, d, q, mats):
        """A sky piece with the light UT2003 stored for it; None when it has none."""
        i = q.get('StaticMeshInstance')
        if not i or q.get('bUnlit') or self.stage != 'full':
            return None
        col, _ = src.stored_light(self.p, self.p.exports[i - 1])
        if len(col) != len(d['pos']):
            return None
        glow = (SHOWN * np.minimum(1, col / 255 + self.sky_ambient())) ** GAMMA
        skins = [self.s.res(self.p, x) for x in src.ref_array(self.p, q.get('Skins'))]
        home = self.s.res(self.p, q['StaticMesh'])[0]
        slots = [k < len(skins) and skins[k] or self.s.res(home, a) for k, (a, _) in enumerate(d['slots'])]
        names = [x and self.lib.leaf(*x, 1, True) or self.hidden() for x in slots]
        t, new = d['tri'], self.lib.unique(name + '_lit')
        g = glow[t]
        if not self.me.add(new, d['pos'][t], [d['uv'][0][t], g[..., :2], g[..., [2, 2]]], np.minimum(d['mat'], len(names) - 1), names, d['nrm'][t], 0):
            return None
        mats.clear()
        return new

    def lit_sky(self, v, u, mat, nrm):
        """Triangles of the sky room cut small, with the light of its lamps in two more UV sets."""
        v, u, mat, nrm = v.astype(float), u.astype(float), np.asarray(mat), np.asarray(nrm, float)
        most = np.ptp(v.reshape(-1, 3), 0).max() / 40
        while len(v) < 12000:                  # always halve the longest edge: neighbours agree on it, so no cracks open
            edge = np.linalg.norm(v - np.roll(v, -1, 1), axis=2)
            k = edge.argmax(1)
            cut = edge.max(1) > most
            if not cut.any():
                break
            i, k = np.where(cut)[0], k[cut]
            a, b, c = k, (k + 1) % 3, (k + 2) % 3

            def halves(x):
                m = (x[i, a] + x[i, b]) / 2
                return np.concatenate([x[~cut], np.stack([x[i, a], m, x[i, c]], 1), np.stack([m, x[i, b], x[i, c]], 1)])
            v, u, nrm = halves(v), halves(u), halves(nrm)
            mat = np.concatenate([mat[~cut], mat[i], mat[i]])
        glow = self.sky_light(v.reshape(-1, 3), nrm.reshape(-1, 3)).reshape(-1, 3, 3)
        return v, [u, glow[..., :2], glow[..., [2, 2]]], mat, nrm

    # ------------------------------------------------------------------ terrain
    def terrain(self):
        for num, (e, c, p) in enumerate([a for a in self.actors if a[1] == 'TerrainInfo']):
            r = self.s.res(self.p, p.get('TerrainMap', 0))
            if not r:
                continue
            w, h, d = src.mips(*r)[0]
            hm = np.frombuffer(d, '<u2', w * h).reshape(h, w).astype(float)
            sc, loc = vec(p, 'TerrainScale', (64, 64, 64)), vec(p, 'Location')
            layers = []
            for v in src.indexed(p, 'Layers'):
                q = src.struct_of(self.p, v)
                t, a = self.s.res(self.p, q.get('Texture', 0)), self.s.res(self.p, q.get('AlphaMap', 0))
                if t:
                    layers.append((q, t, a))
            if not layers:
                continue
            self.steep = False
            nm = self.grey() if self.stage == 'shapes' else self.ground(layers, num, w, h, sc, loc, self.lib.sky_fog if self.in_sky(p) else self.lib.fog)
            vis = read_terrain_visibility(self.p, e)
            turn = src.Reader(self.p.data, p['EdgeTurnBitmap'][1]) if isinstance(p.get('EdgeTurnBitmap'), tuple) else None
            turns = np.frombuffer(self.p.data, '<u4', turn.idx(), turn.p) if turn else None
            ij = np.stack(np.meshgrid(np.arange(w), np.arange(h)), 2).astype(float)
            pos = np.concatenate([loc[:2] + (ij - [w / 2, h / 2]) * sc[:2], (loc[2] + (hm - 32768) * sc[2] / 256)[..., None]], 2)
            quads = np.array([(i, j) for j in range(h - 1) for i in range(w - 1)
                              if vis is None or (vis[(j * w + i) >> 5] >> ((j * w + i) & 31)) & 1], int).reshape(-1, 2)
            nr = np.zeros_like(pos)
            gx, gy = np.gradient(pos[..., 2], axis=1) / sc[0], np.gradient(pos[..., 2], axis=0) / sc[1]
            nr[..., 0], nr[..., 1], nr[..., 2] = -gx, -gy, 1
            nr /= np.linalg.norm(nr, axis=2, keepdims=True)
            sky = self.in_sky(p)
            reached = {}
            for x in self.p.exports:
                if self.p.class_name(x) == 'TerrainSector':
                    info, ox, oy, lit = src.sector_light(self.p, x)
                    if info == e['i']:
                        for lamp, b in lit.items():
                            m = reached.setdefault(lamp, np.zeros((h, w), bool))[oy:oy + b.shape[0], ox:ox + b.shape[1]]
                            m |= b[:m.shape[0], :m.shape[1]]
            if reached and not sky:
                on = np.zeros((h, w))
                for k in ((0, 0), (1, 0), (0, 1), (1, 1)):
                    np.add.at(on, (quads[:, 1] + k[1], quads[:, 0] + k[0]), sc[0] * sc[1] / 4)
                on /= nr[..., 2]                                        # surface per corner
                self.baked.append((pos.reshape(-1, 3), nr.reshape(-1, 3), np.zeros((w * h, 3)), on.reshape(-1),
                                   {k: (b.reshape(-1), False) for k, b in reached.items()}, None))
            shine = np.minimum(1, self.old_light(pos.reshape(-1, 3), nr.reshape(-1, 3), {k: (b.reshape(-1), False) for k, b in reached.items()}))
            shine = .42 ** (1 / TONE) * ((SHOWN * shine + self.dark) ** GAMMA).reshape(h, w, 3)             # grass is that much darker, measured
            size = 16
            for key in {tuple(k) for k in (quads // size).tolist()}:
                qs = quads[(quads // size == key).all(1)]
                a, b, cc, dd = ((qs[:, 1] + y, qs[:, 0] + x) for x, y in ((0, 0), (1, 0), (1, 1), (0, 1)))
                flip = np.array([bool((turns[(j * w + i) >> 5] >> ((j * w + i) & 31)) & 1) if turns is not None else False for i, j in qs])
                T = []
                for k in range(len(qs)):
                    A, B, C_, D = ((s[0][k], s[1][k]) for s in (a, b, cc, dd))
                    T += [(A, D, B), (B, D, C_)] if flip[k] else [(A, C_, B), (A, D, C_)]
                T = np.array(T)
                v, u, n = pos[T[..., 0], T[..., 1]], ij[T[..., 0], T[..., 1]], nr[T[..., 0], T[..., 1]]
                mid = np.round((v.reshape(-1, 3).min(0) + v.reshape(-1, 3).max(0)) / 2)
                name = self.lib.unique(f'G_{num}_{key[0]}_{key[1]}')
                u = [u, np.stack([v[..., 2] / 100, 0 * v[..., 2]], 2)][:1 + self.steep]
                if sky:
                    self.me.add(name, (v - self.sky_at) * self.K, u, np.zeros(len(v), int), [nm], n, 0, precise=True)
                    self.place(name, (0, 0, 0), block=False, shots=False, shadow=False, lit=True, group='Sky')
                    continue
                self.me.add(name, v - mid, u, np.zeros(len(v), int), [nm], n, 32, precise=True)
                self.place(name, mid, group='Ground')
                self.solid.append(v)
                self.shade.append(v)
                self.add('ground tiles')
            self.plants(p, num, pos, quads, w, h, shine)

    def mask(self, r):
        """How much of something a map asks for: the transparency of the picture, or its brightness when it has none."""
        im = self.lib.picture(*r)
        a = im.getchannel('A')
        return a if a.getextrema() != (255, 255) else im.convert('L')

    def ground(self, layers, num, w, h, sc, loc, fog):
        """All terrain layers blended in one material, sharp at any distance."""
        g = Graph(self.lib.M, self.lib.unique(f'M_Ground{num}'), fog)
        masks = [np.asarray(self.mask(a).resize((w, h), Image.BILINEAR)) if a and a[0].class_name(a[1]) == 'Texture' else None
                 for _, _, a in layers]
        use = [i for i, m in enumerate(masks) if i == 0 or m is not None and m.max() > 2]        # UT2003 skips layers without a mask
        cover = 0
        for i in use:                          # layers that a later one hides completely cost samplers for nothing
            if masks[i] is None or (masks[i].min() > 250):
                cover = i
        use = [i for i in use if i >= cover][:9]
        pages, where = [], {}
        for i in use:
            if masks[i] is None or i == cover:
                continue
            k = len(where)
            if k % 4 == 0:
                pages.append(np.zeros((h, w, 4), np.uint8))
            pages[-1][:, :, k % 4] = masks[i]
            where[i] = (len(pages) - 1, 'rgba'[k % 4])
        maps = []
        for k, pg in enumerate(pages):
            im = resized(Image.fromarray(pg), (w * 4, h * 4), Image.BICUBIC) if w <= 256 else Image.fromarray(pg)
            maps.append(self.lib.raw_texture(f'T_Ground{num}_layers{k}', im, False, (True, True)))
        muv = g.uv(0, 1.0 / w, 1.0 / h)
        half = g.add(muv, g.vec2(.5 / w, .5 / h))
        out = nout = None
        for i in use:
            q, t, _ = layers[i]
            while t and t[0].class_name(t[1]) != 'Texture':
                pr = t[0].props(t[1])[0]
                ref = next((pr[k] for k in ('Diffuse', 'Material', 'Material1') if pr.get(k)), 0)
                t = self.s.res(t[0], ref)
            if not t:
                continue
            uv = self.layer_uv(g, src.matrix(self.p, q.get('TerrainMatrix')), q, w, h, sc, loc)
            ref = self.lib.texture(*t)
            c = g.colour(ref, uv)
            nm = self.lib.normal_map(*t) if self.relief and len(use) <= 5 else None
            nn = g.tex(nm, uv) if nm else None
            if out is None:
                out, nout = c, nn
                continue
            m = where.get(i)
            mask = g.tex(maps[m[0]], half, m[1]) if m else g.const(1.0)
            out = g.lerp(out, c, mask)
            if nn and nout:
                nout = g.lerp(nout, nn, mask)
        g.finish('opaque', True, False, diffuse=out, normal=nout, spec=g.times(out, .12) if nout else None, power=g.const(12.0) if nout else None)
        self.add('ground layers', len(use))
        return g.name

    def layer_uv(self, g, M, q, w, h, sc, loc):
        """Where a layer's texture lies: the map stores the matrix from world position to texture for every layer. The mesh
        knows column and row (UV 0) and, for layers thrown at cliffs from the side, height / 100 (UV 1)."""
        if not M[:3, :2].any():
            M = np.zeros((4, 4))
            M[0, 0], M[1, 1] = (1 / (s * (abs(q.get(k, 1.0)) or 1.0)) for s, k in zip(sc, ('UScale', 'VScale')))
        k = np.array([M[0, :2] * sc[0], M[1, :2] * sc[1], M[2, :2] * 100])                # per column, per row, per 100 up
        off = M[3, :2] + M[0, :2] * (loc[0] - w / 2 * sc[0]) + M[1, :2] * (loc[1] - h / 2 * sc[1])
        off -= np.floor(off)
        if not (k[2].any() or k[0, 1] or k[1, 0]):
            uv = g.uv(0, k[0, 0], k[1, 1])
            return g.add(uv, g.vec2(*off)) if off.any() else uv
        if k[2].any():
            self.steep = True
        parts = (g.uv(0)[0], 'r'), (g.uv(0)[0], 'g'), (g.uv(1)[0], 'r') if k[2].any() else None
        uv = []
        for c in (0, 1):
            t = g.const(off[c])
            for part, x in zip(parts, k[:, c]):
                if part and abs(x) > 1e-9:
                    t = g.add(t, g.times(part, x))
            uv.append(t)
        return g.node('AppendVector', [('A', uv[0]), ('B', uv[1])])

    def plants(self, p, num, pos, quads, w, h, shine):
        """Grass and stones that UT2003 scatters over the terrain while it runs: here real meshes, one per tile."""
        for li, v in enumerate(src.indexed(p, 'DecoLayers')):
            for q in src.struct_array(self.p, v) if isinstance(v, tuple) and v[0] == 'array' else [src.struct_of(self.p, v)]:
                r = self.s.res(self.p, q.get('StaticMesh', 0))
                dm = self.s.res(self.p, q.get('DensityMap', 0))
                if not r or not dm or not q.get('ShowOnTerrain', 1):
                    continue
                d = src.static_mesh(*r)
                if not len(d['tri']):
                    continue
                dens = np.asarray(self.mask(dm).resize((w, h), Image.BILINEAR), float) / 255

                def span(k, axis=None, dflt=(1.0, 1.0)):
                    z = src.struct_of(self.p, q.get(k)) if isinstance(q.get(k), tuple) else {}
                    if axis:
                        z = src.struct_of(self.p, z.get(axis)) if isinstance(z.get(axis), tuple) else {}
                    return z.get('Min', dflt[0]), z.get('Max', dflt[1])
                dn = span('DensityMultiplier', None, (.1, .1))
                sx = [span('ScaleMultiplier', a) for a in 'XYZ']
                rng = np.random.default_rng(q.get('Seed', 0) + li + 1)
                per = max(1, q.get('MaxPerQuad', 1))
                sel = quads[dens[quads[:, 1], quads[:, 0]] > .02]
                own = min(1, len(d['uv']))
                mats = [m and self.lib.leaf(*m, own) or self.hidden() for m in (self.s.res(r[0], a) for a, _ in d['slots'])]
                tri, tiles, total = d['tri'], {}, 0
                fade = span('FadeoutRadius', None, (2000, 4000))
                for i, j in sel:
                    for _k in range(per):
                        if rng.random() > dens[j, i] * rng.uniform(min(dn), max(dn) + 1e-6):
                            continue
                        a, b = rng.random(2)
                        z = pos[j, i] * (1 - a) * (1 - b) + pos[j, i + 1] * a * (1 - b) + pos[j + 1, i] * (1 - a) * b + pos[j + 1, i + 1] * a * b
                        ang = rng.uniform(0, 2 * math.pi) if q.get('RandomYaw', 1) else 0
                        s = np.array([rng.uniform(min(k), max(k) + 1e-6) for k in sx])
                        cs, sn = math.cos(ang), math.sin(ang)
                        tiles.setdefault((i // 8, j // 8), []).append((z, s, np.array([[cs, sn, 0], [-sn, cs, 0], [0, 0, 1]]), shine[j + int(b + .5), i + int(a + .5)]))
                        total += 1
                most = max(1, 16000 // len(tri))           # UT3 draws at most 65535 corners per mesh
                for key, spots in ((k, v[i:i + most]) for k, v in tiles.items() for i in range(0, len(v), most)):
                    v_ = np.concatenate([(d['pos'][tri] * s) @ R + z for z, s, R, _ in spots])
                    mid = np.round(v_.reshape(-1, 3).mean(0))
                    name = self.lib.unique(f'P_{num}_{li}_{key[0]}_{key[1]}')
                    glow = np.repeat([k[3] for k in spots], len(tri), axis=0)[:, None].repeat(3, 1)              # light of the ground
                    self.me.add(name, v_ - mid, [np.concatenate([u[tri]] * len(spots)) for u in d['uv'][:own]] + [glow[..., :2], glow[..., [2, 2]]],
                                np.minimum(np.concatenate([d['mat']] * len(spots)), len(mats) - 1), mats)
                    self.place(name, mid, block=False, shots=False, shadow=False, lit=False, cull=.3 * min(fade) + .7 * max(fade) + 4 * np.ptp(pos[0, :2, 0]), group='Plants')
                self.add('plants', total)

    # ------------------------------------------------------------------ water sheets
    def fluids(self):
        for e, c, q in self.actors:
            if c != 'FluidSurfaceInfo' or q.get('bHidden'):
                continue
            step, nx, ny = q.get('FluidGridSpacing', 24.0), q.get('FluidXSize', 48), q.get('FluidYSize', 48)
            hexa = q.get('FluidGridType', 1) != 0
            sx, sy = step * nx, step * (0.866 if hexa else 1) * ny
            k = max(1, int(max(sx, sy) // 256))
            gx, gy = np.linspace(-.5, .5, k + 1), np.linspace(-.5, .5, k + 1)
            ut, vt = q.get('UTiles', 1.0), q.get('VTiles', 1.0)
            v, u = [], []
            for i in range(k):
                for j in range(k):
                    c4 = [(gx[i], gy[j]), (gx[i + 1], gy[j]), (gx[i + 1], gy[j + 1]), (gx[i], gy[j + 1])]
                    for o in ((0, 2, 1), (0, 3, 2)):
                        v.append([(c4[a][0] * sx, c4[a][1] * sy, 0) for a in o])
                        u.append([((c4[a][0] + .5) * ut, (c4[a][1] + .5) * vt) for a in o])
            skins = src.ref_array(self.p, q.get('Skins'))
            r = self.s.res(self.p, skins[0]) if skins else None
            name = self.lib.unique('W_' + e['name'])
            self.me.add(name, np.array(v, float), [np.array(u)], np.zeros(len(v), int), [self.water(r, max(sx, sy))], np.tile([0., 0, 1], (len(v), 3, 1)), 0)
            self.place(name, vec(q, 'Location'), vec(q, 'Rotation'), vec(q, 'DrawScale3D', (1, 1, 1)), q.get('DrawScale', 1.0),
                       vec(q, 'PrePivot'), False, False, shadow=False, group='Water')
            self.add('water surfaces')

    def water(self, r, size):
        """Water of its own: the original colour, small moving waves, a bright rim at flat angles, bent light below."""
        g = Graph(self.lib.M, self.lib.unique('M_Water'), self.lib.fog)
        v = self.lib.value(g, *r, None, 0) if r else None
        base = (v.rgb or v.glow) if v else None
        base = base or g.color(.05, .12, .13)
        waves = self.waves()
        t = max(1.0, size / 512)
        a = g.tex(waves, g.node('Panner', [('Coordinate', g.uv(0, t, t))], [('SpeedX', Float(.021)), ('SpeedY', Float(.034))]))
        b = g.tex(waves, g.node('Panner', [('Coordinate', g.uv(0, t * 1.7, t * 1.7))], [('SpeedX', Float(-.043)), ('SpeedY', Float(.013))]))
        n = g.node('Normalize', [('VectorInput', g.mul(g.add(a, b), g.color(.35, .35, 1.0)))])
        rim = g.node('Fresnel', (), [('Exponent', Float(3.0))])
        mirror = v and any(self.lib.M.exports[k - 1]['cls'] == self.lib.M.cls('MaterialExpressionReflectionVector', 'Engine') for k in g.nodes)
        if mirror:                             # the original already mirrors a painted sky: keep it, and let the waves bend it
            g.finish('alpha', False, True, emissive=g.times(base, .18), opacity=v.a or g.const(.9), normal=n, distort=g.times((n[0], 'rg'), 1.5))
            return g.name
        sky = g.color(*self.sky_tint())
        g.finish('alpha', True, True, diffuse=g.times(base, .55), emissive=g.add(g.times(base, .12), g.mul(sky, g.lerp(g.const(.03), g.const(.55), rim))),
                 opacity=g.lerp(g.const(.45), g.const(.92), rim), normal=n, spec=g.color(.9, .9, .85), power=g.const(60.0),
                 distort=g.times((n[0], 'rg'), 1.5))
        return g.name

    def sky_tint(self):
        """Middle colour of the sky, in linear light: what still water shows at a flat angle."""
        if not hasattr(self, '_tint'):
            found = []
            for k in self.sky_tex:
                pkg, exp = self.lib.info.get(self.lib.tex[k], (None, None))
                if pkg:
                    im = np.asarray(self.lib.picture(pkg, exp).convert('RGBA'), float)
                    if im[:, :, 3].min() > 250 and min(im.shape[:2]) >= 64 and im[:, :, :3].std((0, 1)).max() > 4:
                        found.append(((im[:, :, :3] / 255) ** GAMMA).mean((0, 1)))
            self._tint = np.mean(found, axis=0) if found else np.array([.12, .16, .18])
        return self._tint

    def waves(self):
        if not hasattr(self, '_waves'):
            n = 256
            y, x = np.mgrid[0:n, 0:n] / n * 2 * math.pi
            rng = np.random.default_rng(7)
            hgt = np.zeros((n, n))
            for _ in range(60):
                a, b = rng.integers(-9, 10, 2)
                if a or b:
                    hgt += np.sin(a * x + b * y + rng.uniform(0, 7)) / math.hypot(a, b) ** 1.1
            hgt /= np.abs(hgt).max()
            dx, dy = np.roll(hgt, -1, 1) - np.roll(hgt, 1, 1), np.roll(hgt, -1, 0) - np.roll(hgt, 1, 0)
            nn = np.stack([-dx * 5, -dy * 5, np.ones_like(hgt)], 2)
            nn /= np.linalg.norm(nn, axis=2, keepdims=True)
            im = Image.fromarray(((nn * .5 + .5) * 255).round().astype(np.uint8)).convert('RGBA')
            from materials import bgra_mips
            from upk import Byte
            name = self.lib.unique('N_Waves')
            self.lib.T.texture(name, 'PF_A8R8G8B8', bgra_mips(im), False, (False, False), [('UnpackMin', Float(-1.0), i) for i in range(3)]
                               + [('CompressionSettings', Byte('TC_NormalmapUncompressed'))])
            self._waves = self.lib.M.imp('Texture2D', f'{self.lib.T.name}.{name}')
        return self._waves

    # ------------------------------------------------------------------ light
    def lamps(self):
        """Lamps of the map: (export, class, properties, brightness, effect, reach, colour), and the light without any."""
        self.found, self.sky_lamps = [], []
        for e, c, q in self.actors:
            if not c.lower().endswith('light') or q.get('LightType', 1) == 0 or not q.get('bInitiallyOn', True):
                continue
            found = self.sky_lamps if self.in_sky(q) else self.found
            b = q.get('LightBrightness', 64) / 255
            if b <= 0:
                continue
            eff = q.get('LightEffect', 20 if c == 'Sunlight' else 12 if c == 'Spotlight' else 0)
            eff = 12 if eff in SPOTS else eff
            found.append((e, c, q, SHOWN * STORED * b, 20 if c == 'Sunlight' else eff, 25 * (q.get('LightRadius', 64) + 1),
                          rgb_of(q.get('LightHue', 0), q.get('LightSaturation', 255))))
        self.dark = np.maximum(SHOWN * self.ambient(), .02)

    def sky_ambient(self):
        return ambient_of(next((self.info[z][1] for z in self.sky_zones if z in self.info), {}))

    def sky_light(self, P, N):
        """UT3 light at points of the sky room, from its own lamps. The room stays unlit in UT3: its light goes into the mesh."""
        C = np.zeros((len(P), 3)) + self.sky_ambient()
        for lamp in self.sky_lamps:
            f = self.reach(lamp, P, N)
            C += (STORED * lamp[2].get('LightBrightness', 64) / 255 * f[0] * f[1])[:, None] * lamp[6]
        return (SHOWN * np.minimum(1, C)) ** GAMMA

    def old_light(self, P, N, lamps):
        """Sum of the lamps as UT2003 adds it up at points P: (n, 3). lamps: {export number: (points it reaches, already in?)}"""
        C = np.zeros((len(P), 3))
        for lamp in self.found:
            b, done = lamps.get(lamp[0]['i'], (None, True))
            if b is not None and not done and b.any():
                f = self.reach(lamp, P[b], N[b])
                C[b] += (STORED * lamp[2].get('LightBrightness', 64) / 255 * f[0] * f[1])[:, None] * lamp[6]
        return C

    def lights(self):
        """UT2003 adds its lamps up as screen colours, UT3 in linear light. Every lamp keeps its place, reach and angle; its
        strength and colour are solved so that the sum in UT3 comes closest to the light of UT2003 at the corners of its
        terrain and meshes, where the map also says which lamp reaches which corner."""
        found, floor = self.found, self.dark ** GAMMA
        for j, channels, power in self.solve(found, floor):
            e, c, q, b, eff, r, col = found[j]
            main = None in channels
            if not main and q.get('bSpecialLit'):
                continue
            bright = max(float(power.max()), 1e-4)
            rgb = tuple(int(round(255 * x)) for x in (power / bright) ** (1 / SCREEN))
            L, R = vec(q, 'Location'), vec(q, 'Rotation')
            base = dict(Brightness=f'{bright:.4f}', LightColor=f'(B={rgb[2]},G={rgb[1]},R={rgb[0]},A=0)')
            if q.get('bSpecialLit'):
                base['LightingChannels'] = '(bInitialized=True,BSP=False,Static=False,Dynamic=False,Unnamed_1=True)'
            elif self.shines:                                  # CompositeDynamic: the light on players, who have the main lamps.
                own = ''.join(f',{k}=True' for k in channels if k)               # Nothing bakes BSP light: it is for the flash of a shot
                base['LightingChannels'] = f'(bInitialized=True,BSP=False,Static={main},Dynamic=False,CompositeDynamic={main}{own})'
            if eff == 20:
                self.m._light('DirectionalLight', L, base)
                self.turn(R)
                self.add('suns' if main else 'lamps for some things only')
                continue
            base.update(Radius=f'{r:.1f}', FalloffExponent=f'{2 * GAMMA:.2f}')
            if eff == 12:
                cone = min(80.0, max(4.0, math.degrees(math.acos(self.cone(q)[1]))))
                self.m._light('SpotLight', L, dict(base, OuterConeAngle=f'{cone:.1f}', InnerConeAngle='0.0'))
                self.turn(R)
            else:
                self.m._light('PointLight', L, base)
            self.add('lights' if main else 'lamps for some things only')
        top = float(floor.max())
        dark = tuple(int(round(255 * (x / top) ** (1 / SCREEN))) for x in floor)
        self.m.skylight([0, 0, 600], top / SKY, dark, top / SKY, dark)
        # Players of UT2003 are never darker than this, whatever the level does; without it UT3's dark armour turns black
        self.m._light('SkyLight', [0, 0, 700], dict(Brightness=PLAYERS, LightColor='(B=255,G=255,R=255,A=0)', LowerBrightness=PLAYERS / 2,
                                                    LowerColor='(B=255,G=255,R=255,A=0)',
                                                    LightingChannels='(bInitialized=True,BSP=False,Static=False,Dynamic=False,CompositeDynamic=True)'))
        self.coronas()
        for i, a in enumerate(self.m._actors):                 # now it is known which lamps every thing listens to
            if '@light ' in a:
                a = re.sub(r'\n *@light (.*)@', lambda k: self.shines.get(k[1]) and
                           f'\n   LightingChannels=(bInitialized=True,BSP=True,Static=False,{self.shines[k[1]]}=True)' or '', a)
                self.m._actors[i] = a

    @staticmethod
    def cone(q):
        """Cosine at the edge of a spotlight's cone in UT2003 and in UT3. Both fade with the square of the way to the middle,
        but UT2003 does that with screen colours: in UT3 the cone has to be slimmer."""
        old = 1 - max(4, q.get('LightCone', 128)) / 256
        return old, old + .4 * (1 - old)

    def reach(self, lamp, P, N, new=False):
        """(angle, fading with distance) of one lamp at points P with normals N, shadows aside. new: as UT3 fades it."""
        e, c, q, b, eff, r, col = lamp
        L = vec(q, 'Location')
        if eff == 20:
            return np.clip(N @ -np.array(rotator_matrix(vec(q, 'Rotation')))[0], 0, 1), np.ones(len(P))
        else:
            d = L - P
            dist = np.maximum(1, np.linalg.norm(d, axis=1))
            fade = np.clip(1 - (dist / r) ** 2, 0, 1) ** (2 * GAMMA if new else 2)
            if eff == 12:
                edge = self.cone(q)[int(new)]
                fade = fade * np.clip((-(d / dist[:, None]) @ np.array(rotator_matrix(vec(q, 'Rotation')))[0] - edge) / (1 - edge), 0, 1) ** 2
            return np.clip((d * N).sum(1) / dist, 0, 1), fade

    @staticmethod
    def baked_angle(cos):
        """UT3 bakes light along three slanted directions, so a lamp that only grazes a surface still gives it more than half
        of its light (measured on test plates in the game)."""
        return np.where(cos > 0, .58 + .42 * cos, 0)

    def solve(self, found, floor):
        """Lamps for UT3: [(number in found, channels, strength)]. Channel None is for the ground, for most models and for
        everything that moves; every other one shines on one group of things only (see lightfit). Also fills self.shines:
        thing -> channel of its lamps."""
        start = np.array([b ** GAMMA / LAMP * (.95 * col ** GAMMA + .05) for _, _, _, b, _, _, col in found]).reshape(-1, 3)
        self.shines, everyone = {}, np.ones(len(found), bool)
        if not self.baked or not found:
            return [(j, [None], x) for j, x in enumerate(start)]
        rng = np.random.default_rng(1)
        P, N, C, S, U, lamps, at = [], [], [], [], [], [], 0
        ground = sum(x[5] is None for x in self.baked)
        baked = sorted(self.baked, key=lambda x: x[5] is not None) + self.walls()
        area = sum(x[3].sum() for x in baked)
        for m, (p, n, c, size, l, _) in enumerate(baked):
            k = np.sort(rng.choice(len(p), min(len(p), max(60, int(40000 * size.sum() / area))), False))     # large things get more
            P.append(p[k]); N.append(n[k]); C.append(c[k]); S.append(size[k] * len(p) / len(k))
            U.append(np.full(len(k), max(0, m - ground + 1) if m < len(self.baked) else -1))                 # 0: the ground, -1: surfaces
            lamps.append((at, {i: (b[k], done) for i, (b, done) in l.items()}))
            at += len(k)
        P, N, C, S, U = np.concatenate(P), np.concatenate(N), np.concatenate(C) / 255, np.concatenate(S), np.concatenate(U)
        A = np.zeros((len(P), len(found)))
        for j, lamp in enumerate(found):
            seen, todo = np.zeros(len(P), bool), np.zeros(len(P), bool)
            for s, l in lamps:
                b, done = l.get(lamp[0]['i'], (None, True))
                if b is not None:
                    seen[s:s + len(b)] = b
                    todo[s:s + len(b)] = b & (not done)
            if seen.any():
                f = self.reach(lamp, P[seen], N[seen], True)
                A[seen, j] = LAMP * self.baked_angle(f[0]) * f[1]
            C += self.old_light(P, N, {lamp[0]['i']: (todo, False)})
        lit = A.sum(1) > 0
        if lit.sum() < 100:
            return [(j, [None], x) for j, x in enumerate(start)]
        A, C, S, U, N = A[lit], C[lit], S[lit] / S[lit].sum(), U[lit], N[lit]
        want = (SHOWN * np.minimum(1, C) + self.dark) ** GAMMA
        eye = (want.mean(1) + .004) ** (1 / GAMMA - 1)                    # an error counts as much as the eye sees of it
        T = np.maximum(want - floor, 0)
        W = eye ** 2 * S * len(S)                                          # and large surfaces more than small ones
        one = lightfit.fit(A, W, T, start)                                 # the best compromise
        channels = iter(lightfit.CHANNELS)
        sets = []

        def reached(rows, lamps_of):
            """Lamps a group needs: all that reach any of its points, unless nobody would notice."""
            r = np.array([any(l.get(x[0]['i'], (np.zeros(1),))[0].any() for l in lamps_of) for x in found])
            most = A[rows].max(0, initial=0)
            return r & (most * one.max(1) > .0005), most

        side = lightfit.side_of(N)
        whole = baked[len(self.baked):]                                    # all points of the surfaces, not just the ones picked
        for k in range(lightfit.SIDES):
            rows = (U < 0) & (side == k)
            if not whole or not rows.any():
                continue
            on = lightfit.side_of(whole[0][1]) == k
            c = next(channels)
            self.shines[f'side {k}'] = c
            x = lightfit.fit(A[rows], W[rows], T[rows], one, .02, hold=lightfit.HOLD, tint=lightfit.TINT)
            sets.append((c, x, *reached(rows, [{i: (b[on],) for i, (b, _) in whole[0][4].items()}]), rows))
        main, rows = one, U >= 0
        if rows.any():
            ids, unit = np.unique(np.append(U[rows], 0), return_inverse=True)
            unit = unit[:-1]
            group, lamps_of = lightfit.sort_models(A[rows], W[rows], T[rows], unit, one, 1 + MODEL_GROUPS)
            names = [None] + [x[5] for x in baked[ground:len(self.baked)]]
            main = lamps_of[0] = np.clip(lamps_of[0], start * .3, None)    # players are lit by these: none may go out
            for k in range(1, 1 + MODEL_GROUPS):
                mine = [int(i) for i, g in zip(ids, group) if g == k]
                if mine:
                    c = next(channels)
                    self.shines.update({names[i]: c for i in mine})
                    mark = rows & np.isin(U, mine)
                    sets.append((c, lamps_of[k], *reached(mark, [baked[ground + i - 1][4] for i in mine]), mark))
                    rows = rows & ~mark

        sets.insert(0, (None, main, everyone, A[rows].max(0, initial=0), rows))
        name, powers, on, effect, marks = zip(*sets)
        plan = lightfit.share(np.array(powers), np.array(on), np.array(effect))
        got = np.zeros((len(sets), len(found), 3))
        for j, gs, p in plan:
            got[gs, j] = p
        light = np.zeros_like(T)
        for x, mark in zip(got, marks):
            light[mark] = A[mark] @ x

        def off(y):
            got = sum((y[:, ch] + floor[ch]) ** (1 / GAMMA) for ch in range(3)) / 3
            return float((np.abs(got - want.mean(1) ** (1 / GAMMA)) / (want.mean(1) ** (1 / GAMMA) + .08)) @ S)
        self.light_fit = dict(corners=len(A), lamps=len(found), off_before=round(off(A @ start), 3), off_one=round(off(A @ one), 3), off=round(off(light), 3))
        return [(j, [name[g] for g in gs], p) for j, gs, p in plan]

    def walls(self):
        """Points spread over the level's own surfaces, like the entries of self.baked but without light. The map stores no
        corner light for them, so `solve` works out what UT2003 shows there; lamps often shine on nothing else."""
        rng = np.random.default_rng(2)
        P, N, S, faces = [], [], [], []
        for q, n, f, a, uv, z in self.bsp:
            if z in self.sky_zones or f & (BACKDROP | INVISIBLE | PORTAL | UNLIT):
                continue
            q = np.asarray(q, float)
            e1, e2 = q[1:-1] - q[0], q[2:] - q[0]
            area = np.linalg.norm(np.cross(e1, e2), axis=1) / 2
            if area.sum() >= 64:
                faces.append((q, n, area, e1, e2))
        cell = max(64 ** 2, sum(a.sum() for _, _, a, _, _ in faces) / 12000)
        for q, n, area, e1, e2 in faces:
            k = int(np.clip(area.sum() / cell, 1, 400))
            t = rng.choice(len(area), k, p=area / area.sum())
            u, v = rng.random((2, k, 1))
            u, v = np.where(u + v > 1, 1 - u, u), np.where(u + v > 1, 1 - v, v)
            P.append(q[0] + u * e1[t] + v * e2[t])
            N.append(np.tile(n, (k, 1)))
            S.append(np.full(k, area.sum() / k))
        if not P:
            return []
        P, N = np.concatenate(P), np.concatenate(N)
        lamps, lines = {}, []
        for lamp in self.found:
            if not lamp[2].get('bSpecialLit'):
                f = self.reach(lamp, P, N)
                k = np.flatnonzero(f[0] * f[1] > .001)
                far = P[k] - np.array(rotator_matrix(vec(lamp[2], 'Rotation')))[0] * 65536 if lamp[4] == 20 else np.tile(vec(lamp[2], 'Location'), (len(k), 1))
                lines.append((lamp[0]['i'], k, far))
        dark = Shade(np.concatenate(self.shade)).blocked(np.concatenate([P[k] + N[k] for _, k, _ in lines]), np.concatenate([b for _, _, b in lines])) \
            if lines and self.shade else np.zeros(sum(len(k) for _, k, _ in lines), bool)
        for i, k, _ in lines:
            see, dark = ~dark[:len(k)], dark[len(k):]
            on = np.zeros(len(P), bool)
            on[k[see]] = True
            lamps[i] = (on, False)
        return [(P, N, np.zeros((len(P), 3)), np.concatenate(S), lamps, 'surfaces')]

    def turn(self, R):
        x = self.m._actors[-1]
        self.m._actors[-1] = x.replace('Rotation=(Pitch=0,Yaw=0,Roll=0)', 'Rotation=(Pitch=%d,Yaw=%d,Roll=%d)' % tuple(int(v) for v in R))

    def ambient(self):
        """Light without any lamp in the zones players use, by how many starts and items lie in them."""
        hits = [self.zone(q) for _, c, q in self.actors if c in ('PlayerStart', 'PathNode', 'InventorySpot')]
        col = np.zeros(3)
        for z in hits:
            q = self.info.get(z, (None, self.level))[1]
            col += ambient_of(q) / len(hits)
        return col

    def coronas(self):
        self.add('coronas left out', sum(1 for _, c, q in self.actors if q.get('bCorona')))

    def fog(self):
        """Distance fog of the zone where players start, and of the sky room, for the materials."""
        def of(q, k=1.0):
            if not q or not q.get('bDistanceFog'):
                return None
            rgb = tuple((c / 255) ** GAMMA for c in q.get('DistanceFogColor', [128, 128, 128, 0])[:3])
            near, far = q.get('DistanceFogStart', 3000.0), q.get('DistanceFogEnd', 8000.0)
            if k == 1.0:
                if self.old.lower() == 'dm-phobos2':
                    return None
                a, b = ENGINE_FOG.get(self.old.lower(), (None, None))
                near, far = near if a is None else a, far if b is None else b
            return rgb, k * near, k * far
        zones = {z: of(q) for z, (_, q) in self.info.items() if z not in self.sky_zones}
        self.lib.fog = self.main_fog = zones.get(self.main_zone, of(self.level))
        self.zone_fog = {z: f for z, f in zones.items() if z}      # zone 0: things whose middle lies inside a wall
        self.lib.sky_fog = of(next((self.info[z][1] for z in self.sky_zones if z in self.info), None), getattr(self, 'K', 1.0))
        self.add('kinds of fog', len({f for f in [*zones.values(), self.lib.sky_fog] if f}))

    def in_fog(self, zone):
        """Materials made from now on are for things in this zone. The eye of UT2003 sees everything through the fog of its own
        zone; here everything wears the fog of the zone it stands in, which is the same picture unless one looks through a door."""
        self.lib.fog = self.zone_fog.get(zone, self.main_fog)

    # ------------------------------------------------------------------ gameplay
    def floor(self, at, reach=400.0, up=40.0):
        """Height of the ground below a point, or None."""
        if not hasattr(self, '_ground'):
            t = np.concatenate(self.solid) if self.solid else np.zeros((0, 3, 3))
            n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
            t = t[np.abs(n[:, 2]) > .3 * np.linalg.norm(n, axis=1)]
            self._ground = (t, t[..., :2].min(1), t[..., :2].max(1))
        t, lo, hi = self._ground
        x = np.asarray(at, float)
        t = t[((lo <= x[:2]) & (hi >= x[:2])).all(1)]
        if not len(t):
            return None
        a, b, c = t[:, 0], t[:, 1], t[:, 2]
        d = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])
        d = np.where(np.abs(d) < 1e-9, 1e-9, d)
        u = ((x[0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (x[1] - a[:, 1])) / d
        v = ((b[:, 0] - a[:, 0]) * (x[1] - a[:, 1]) - (x[0] - a[:, 0]) * (b[:, 1] - a[:, 1])) / d
        z = a[:, 2] + u * (b[:, 2] - a[:, 2]) + v * (c[:, 2] - a[:, 2])
        z = z[(u >= -1e-3) & (v >= -1e-3) & (u + v <= 1.001) & (z <= x[2] + up) & (z >= x[2] - reach)]
        return float(z.max()) if len(z) else None

    def gameplay(self):
        ctf = self.old.upper().startswith('CTF')
        taken, names, rides, self.same = [], {}, {}, {}        # same: thing in the old map -> its name in the new one
        for e, c, q in self.actors:                             # players also walk on volumes: authors smooth stairs and rough floors with them
            if self.stops(c, q) and q.get('Brush') and not self.in_sky(q):
                self.solid += [v[[0, i, i + 1]][None] for v in self.sides(q) for i in range(1, len(v) - 1)]
        self.__dict__.pop('_ground', None)
        for e, c, q in self.actors:
            if self.in_sky(q) and c != 'PlayerStart':
                continue
            L, yaw = vec(q, 'Location'), vec(q, 'Rotation')[1] * 360 / 65536
            if c == 'PlayerStart':
                f = self.floor(L)
                at = (L[0], L[1], max(L[2], f + 50) if f is not None else L[2])
                if ctf:
                    self.same[e['i']] = self.m.actor('UTTeamPlayerStart', at, (0, yaw, 0), TeamNumber=int(q.get('TeamNumber', 0)))
                else:
                    self.same[e['i']] = self.m.actor('PlayerStart', at, (0, yaw, 0))
                self.add('player starts')
            elif c == 'xWeaponBase':
                w = WEAPONS.get(q.get('@WeaponType'))
                f = self.floor(L)
                if not w:
                    self.skip(f'weapon {q.get("@WeaponType")}')
                    continue
                z = f if f is not None else L[2]
                self.same[e['i']] = self.m.weapon(w, L[0], L[1], z)
                taken.append(L)
                self.add('weapons')
            elif c in ITEMS:
                f = self.floor(L)
                self.same[e['i']] = self.m.item(ITEMS[c], L[0], L[1], f if f is not None else L[2] - 20)
                taken.append(L)
                self.add('items')
            elif c in ('xRedFlagBase', 'xBlueFlagBase'):
                f = self.floor(L)
                self.same[e['i']] = self.m.flag_base(int(c == 'xBlueFlagBase'), L[0], L[1], f if f is not None else L[2] - 50)
                self.m._actors[-1] = self.m._actors[-1].replace('Rotation=(Pitch=0,Yaw=0,', 'Rotation=(Pitch=0,Yaw=%d,' % vec(q, 'Rotation')[1])
                self.add('flags')
            elif c == 'AdrenalinePickup':
                self.skip('adrenaline (UT3 has none)')
        for e, c, q in self.actors:
            if c in NODES:
                L = vec(q, 'Location')
                if c == 'InventorySpot' and any(np.abs(L[:2] - t[:2]).max() < 60 and abs(L[2] - t[2]) < 120 for t in taken):
                    continue
                f = self.floor(L, 160)
                lift = self.lifts.get(q.get('MyLift', 0))
                if lift and self.moves[lift[1]]['how'] == 'stand' and c in ('LiftCenter', 'LiftExit'):
                    at = (L[0], L[1], f + 52 if f is not None else L[2])
                    rides.setdefault(lift[0], {}).setdefault(c, []).append((e['i'], at))
                    continue
                at = (L[0], L[1], f + 50 if f is not None else L[2])
                names[e['i']] = self.m.actor('PathNode', at)
                self.add('path nodes')
        for actor, r in rides.items():          # bots step on the lift at its LiftCenter and leave it at a LiftExit
            mid = None
            for i, at in r.get('LiftCenter', ())[:1]:
                mid = names[i] = self.m.actor('LiftCenter', at, MyLift=f"InterpActor'{actor}'", Base=f"InterpActor'{actor}'")
            for i, at in r.get('LiftExit', ()):
                names[i] = self.m.actor('LiftExit', at, MyLiftCenter=f"LiftCenter'{mid}'") if mid else self.m.actor('PathNode', at)
            self.add('lift stops for bots', len(r.get('LiftExit', ())))
        for e, c, q in self.actors:
            L = vec(q, 'Location')
            if c in ('UTJumppad', 'JumpPad', 'xKicker'):
                self.jump_pad(q, L, names)
            elif c in ('Teleporter', 'TransbeaconTeleporter') and q.get('bEnabled', True):
                f = self.floor(L)
                tag = q.get('Tag', 'None')
                k = self.m.counts.get('UTTeleporterCustomMesh', 0)          # UT3 shows a grey plane there; the original is invisible and as wide as its cylinder
                a1, a2 = (f"{c}'UTGame.Default__UTTeleporterCustomMesh:{n}'" for c, n in (('CylinderComponent', 'CollisionCylinder'), ('StaticMeshComponent', 'PortalMesh')))
                cyl, pane = f"CylinderComponent'TeleSize_{k}'", f"StaticMeshComponent'TelePane_{k}'"
                self.m.actor('UTTeleporterCustomMesh', (L[0], L[1], f + 50 if f is not None else L[2]), (0, vec(q, 'Rotation')[1] * 360 / 65536, 0), [
                             f'Begin Object Class=CylinderComponent Name=CollisionCylinder ObjName=TeleSize_{k} Archetype={a1}',
                             f'   CollisionHeight={max(q.get("CollisionHeight", 40), 30):.1f}', f'   CollisionRadius={max(q.get("CollisionRadius", 18), 18):.1f}', '   CollideActors=True',
                             f'   Name="TeleSize_{k}"', f'   ObjectArchetype={a1}', 'End Object',
                             f'Begin Object Class=StaticMeshComponent Name=PortalMesh ObjName=TelePane_{k} Archetype={a2}', '   HiddenGame=True', '   CollideActors=False',
                             f'   Name="TelePane_{k}"', f'   ObjectArchetype={a2}', 'End Object'],
                             Mesh=pane, CylinderComponent=cyl, CollisionComponent=cyl, **{'Components(3)': cyl, 'Components(5)': pane},
                             URL=f'"{q.get("URL", "")}"', Tag=f'"{tag}"')
                way = [vec(o, 'Location') - L for _, k, o in self.actors if k in NODES]
                way = min(way, key=np.linalg.norm, default=None)
                if way is not None and np.linalg.norm(way[:2]) > 240:            # a stop in front helps the path builder up to it
                    p = L + np.append(way[:2] / np.linalg.norm(way[:2]) * 150, 0)
                    g = self.floor(p, 200)
                    if g is not None:
                        self.m.actor('PathNode', (p[0], p[1], g + 50))
                self.add('teleporters')
        for e, c, q in self.actors:
            if c in VOLUMES and q.get('Brush'):
                self.volume(e, c, q)
            elif c.endswith('Volume') and q.get('Brush') and c not in ('DefaultPhysicsVolume', 'ConvexVolume', 'Volume'):
                self.skip(c)

    def jump_only(self):
        """Starts and items UT2003's own bots only get to with a jump. UT3's path builder looks for walks, not for jumps."""
        links, spot = [], {i: i for i in self.same}
        for e in self.p.exports:
            if self.p.class_name(e) == 'ReachSpec':
                q = self.p.props(e)[0]
                if not q.get('reachFlags', 0) & 264:            # 8 = a jump, 256 = a jump somebody placed by hand
                    links.append((q.get('Start', 0), q.get('End', 0)))
        for e, c, q in self.actors:
            for k in ('markedItem', 'myPickupBase'):
                if q.get(k) in self.same:
                    spot[q[k]] = e['i']
        there, home = cut_off(sorted(set(spot.values())), links)
        return sorted(self.same[i] for i, at in spot.items() if at in there or at in home)

    def jump_pad(self, q, L, names):
        v = vec(q, 'JumpVelocity')
        target = names.get(q.get('JumpTarget', 0))
        f = self.floor(L)
        z = f if f is not None else L[2] - 40
        if v[2] <= 10:
            self.skip('jump pads without a throw')
            return
        fly = 2 * v[2] / GRAVITY2003
        if not target:                         # no target stored: where the throw comes down
            for k in np.linspace(.35, 1.0, 40):
                t = fly * k
                pt = L + v * t - np.array([0, 0, GRAVITY2003 / 2 * t * t])
                g = self.floor(pt, 60, 60) if t > v[2] / GRAVITY2003 else None
                if g is not None:
                    target = self.m.actor('PathNode', (pt[0], pt[1], g + 50))
                    break
        if not target:
            self.skip('jump pads without a target')
            return
        at = next(a for a in self.m._actors if f'Name={target}\n' in a)
        tz = float(at.split('Location=(X=')[1].split('Z=')[1].split(')')[0])
        top = max(v[2] ** 2 / (2 * GRAVITY2003), tz - L[2] + 60)       # the same height as in UT2003 in UT3's gravity
        time_ = math.sqrt(2 * top / GRAVITY3) + math.sqrt(2 * max(0, top - (tz - L[2])) / GRAVITY3)
        self.m.actor('UTJumpPad', (L[0], L[1], z + 50), JumpTarget=f"PathNode'{target}'", JumpTime=f'{time_:.2f}')
        self.add('jump pads')

    def sides(self, q):
        """The faces of a volume in the world."""
        polys = src.model_polys(self.p, self.p.exports[q['Brush'] - 1])
        R = np.array(rotator_matrix(vec(q, 'Rotation')))
        ms, ps, piv, L = vec(q, 'MainScale', (1, 1, 1)), vec(q, 'PostScale', (1, 1, 1)), vec(q, 'PrePivot'), vec(q, 'Location')
        return [((v - piv) * ms) @ R * ps + L for v, _ in polys]

    @staticmethod
    def stops(c, q):
        """Does this volume stop players? Authors switched some off and left them in the map."""
        return c == 'BlockingVolume' and all(q.get(k, True) for k in ('bCollideActors', 'bBlockActors', 'bBlockPlayers', 'bBlockNonZeroExtentTraces'))

    def volume(self, e, c, q):
        if c == 'BlockingVolume' and not self.stops(c, q):
            return self.skip('blocking volumes that were switched off')
        w = self.sides(q)
        if len(w) < 4:
            return self.skip(c + ' without a shape')
        if self.in_sky(q):
            return
        mid = np.round(np.concatenate(w).mean(0))
        cls, pr = VOLUMES[c], {}
        if c == 'PhysicsVolume':
            g = q.get('Gravity')
            if q.get('bPainCausing') and q.get('DamagePerSec', 0):
                pr.update(bPainCausing='True', DamagePerSec=f'{q["DamagePerSec"]:.1f}')
                if q['DamagePerSec'] >= 200 or q.get('@DamageType', '').lower() in ('fell', 'gibbed'):
                    cls, pr = 'UTKillZVolume', {}
            elif g and isinstance(g, list) and abs(g[2] + GRAVITY2003) > 20:
                cls, pr = 'GravityVolume', dict(GravityZ=f'{g[2] * GRAVITY3 / GRAVITY2003:.1f}')
            else:
                return
        if c == 'LavaVolume':
            pr = dict(DamagePerSec=f'{q.get("DamagePerSec", 40.0):.1f}')
        shots = c == 'BlockingVolume' and q.get('bBlockZeroExtentTraces', False)
        w = outwards([v - mid for v in w])
        if c == 'BlockingVolume' and hollow(w):          # UT3 only knows volumes without dents: others end up solid or without any effect
            h = self.hull(f'Block{e["i"]}', [(v, facing(v)) for v in w])
            if h:
                self.place(h[0], mid, block=True, shots=bool(shots), seen=False, shadow=False)
                self.add('volumes with dents')
            return
        parts = pieces(w) if hollow(w) else [w]
        for part in parts or [w]:
            at = np.round(np.concatenate(part).mean(0))
            self.brush(cls, mid + at, [v - at for v in part], pr, shots)
        self.add('volumes')

    def brush(self, cls, at, faces, props, shots=False):
        i = self.m.counts.get(cls, 0)
        self.m.counts[cls] = i + 1
        out = []
        for v in faces:
            v = [tuple(x) for x in v]
            try:
                out += self.m._poly(v, t3d.Tex(t3d.HIDDEN), v)
            except ZeroDivisionError:
                continue
        n, comp = f'{cls}_{i}', f'BrushComponent_{cls}{i}'
        poly = '\n'.join('         ' + s for s in out)
        extra = ''.join(f'   {k}={v}\n' for k, v in props.items())
        # without UT3's own template the volume has no collision settings and UT3 crashes when the map starts
        arch = f"BrushComponent'{'UTGame' if cls.startswith('UT') else 'Engine'}.Default__{cls}:BrushComponent0'"
        self.m._actors.append(f"""Begin Actor Class={cls} Name={n}
   Begin Object Class=Polys Name=Polys_{n} ObjName=Polys_{n} Archetype=Polys'Engine.Default__Polys'
      Name="Polys_{n}"
      ObjectArchetype=Polys'Engine.Default__Polys'
   End Object
   Begin Object Class=BrushComponent Name=BrushComponent0 ObjName={comp} Archetype={arch}
      Brush=Model'Model_{n}'
{'      BlockZeroExtent=True' + chr(10) if shots else ''}      Name="{comp}"
      ObjectArchetype={arch}
   End Object
{extra}   Begin Brush Name=Model_{n}
      Begin PolyList
{poly}
      End PolyList
   End Brush
   Brush=Model'Model_{n}'
   BrushComponent=BrushComponent'{comp}'
   Components(0)=BrushComponent'{comp}'
   CollisionComponent=BrushComponent'{comp}'
   Location={t3d.xyz(at)}
   Name="{n}"
End Actor""")

    # ------------------------------------------------------------------ everything
    def run(self, views=()):
        self.fog()
        self.lamps()
        self.meshes()
        self.surfaces()
        self.terrain()
        self.fluids()
        t = time.time()
        self.lights()
        t = time.time() - t
        self.gameplay()
        for v in views:
            self.m.view(*v)
        kill = self.level.get('KillZ', -10000.0)
        info = dict(name=self.name, source=self.old, title=self.level.get('Title', self.old), author=self.level.get('Author', ''),
                    killz=kill, rebuilt=self.count, left=self.left, notes=self.lib.notes, missing=self.s.missing,
                    mesh=self.me.stats, light=getattr(self, 'light_fit', None), textures=len(self.lib.T.exports), materials=len([1 for k in self.lib.M.exports if not k['outer']]),
                    packages=[self.lib.T.name, self.lib.M.name, self.mup.name])
        for up in (self.lib.T, self.lib.M, self.mup):
            up.save(os.path.join(self.dir, up.name + '.upk'))
        # Meshes are written as plain triangles and materials as plain graphs. The editor turns both into what the game needs
        # when the level brings them in; moved to new packages they can be saved like that.
        raw = {'Mesh': self.mup.name, 'Mat': self.lib.M.name}
        with open(os.path.join(self.dir, 'post.txt'), 'w', encoding='ascii') as f:
            f.writelines(f'OBJ RENAME OLDPACKAGE={raw[k]} OLDNAME={n} NEWPACKAGE={self.short}_{k} NEWNAME={n}\n' for k, n in sorted(self.used))
        with open(os.path.join(self.dir, 'finish.json'), 'w', encoding='ascii') as f:
            json.dump(dict(tone=TONE, movers=self.moves), f, indent=1)
        info['jump_only'] = self.jump_only()
        info.update(raw=list(raw.values()), finished=[f'{self.short}_{k}' for k in raw])
        info['actors'] = self.m.write(os.path.join(self.dir, self.name + '.t3d'))[1]
        info.update(seconds=round(time.time() - self.t0, 1), light_seconds=round(t, 1))
        with open(os.path.join(self.dir, 'report.json'), 'w', encoding='utf-8') as f:
            json.dump(info, f, indent=1)
        return info


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('map')
    a.add_argument('--ut2003')
    a.add_argument('--out', default=os.path.join(REPO, 'output', 'portmap'))
    a.add_argument('--relief', type=float, default=0.6)
    a.add_argument('--stage', choices=('full', 'textures', 'shapes'), default='full')
    a.add_argument('--draft', action='store_true', help='coarse shadows, for quick test builds')
    a.add_argument('--views')
    o = a.parse_args()
    root = o.ut2003
    if not root:
        with open(os.path.join(REPO, 'config.json'), encoding='utf-8-sig') as f:
            root = json.load(f).get('ut2003Root')
    if not root:
        raise SystemExit('Where is UT2003? Set ut2003Root in config.json or pass --ut2003')
    views = json.load(open(o.views, encoding='utf-8')) if o.views else ()
    i = Port(root, o.map, o.out, o.relief, o.stage, o.draft).run([tuple(v) for v in views])
    print(f"{i['name']}: {i['actors']} actors, {i['textures']} textures, {i['materials']} materials, {i['mesh']['meshes']} meshes with "
          f"{i['mesh']['tris']} triangles in {i['seconds']} s "
          f"({i['light_seconds']} s of it for the light)")
    print('  rebuilt:', ', '.join(f'{v} {k}' for k, v in i['rebuilt'].items()))
    if i['light']:
        print('  light: {lamps} lamps solved on {corners} corners, typical error {off:.0%} (one strength per lamp {off_one:.0%}, unsolved {off_before:.0%})'.format(**i['light']))
    if i['left'] or i['notes'] or i['missing']:
        print('  left out:', ', '.join(f'{v} {k}' for k, v in {**i['left'], **i['notes'], **i['missing']}.items()))


if __name__ == '__main__':
    main()
