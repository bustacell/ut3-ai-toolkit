# Which UT3 parser to build on

Four open projects can read Unreal Tournament 3 files. Checked on 2026-12-18 by reading their repositories and
source (nothing was run). The toolkit is MIT-licensed and written in Python, like the UT99, UT2003, UT2004 and UT4
toolkits, so two questions decide: may we reuse the code, and does it read what a floor plan needs (BSP, terrain,
static mesh actors, items, NavigationPoints and ReachSpecs)?

| Project | Language | License | UT3 maps | Use here |
|---|---|---|---|---|
| [gmv](https://github.com/shibisty/gmv), package `unreal3` | TypeScript | MIT | BSP, terrain, StaticMeshComponents incl. `StaticMeshCollectionActor` matrices, archetype chains, LZO packages | **Ported** (package reader, LZO). Reference for the geometry step. |
| [ext-mv](https://github.com/shibisty/ext-mv) | TypeScript | none | Browser viewer; claims 66/66 UT3 maps, 401/401 static meshes | Reading only: without a license its code may not be copied. Useful as a viewer to compare floor plans against. |
| [Unrealizer](https://github.com/urpackage-org/Unrealizer) | Rust | GPL-3.0 | Asset converter and viewer, UE1 to UE5, UT3 included | Not copied: GPL code would make the toolkit GPL. Could be run as a separate tool if a user installs it. |
| [UELib](https://github.com/EliotVU/Unreal-Library) | C# | MIT | Package reader and decompiler for UE1 to UE3, builds for UT3 (512) | Reference for package layout details and UT3-specific quirks. No geometry. |

## Decision

Port the package layer of **gmv** to Python (`tools/atlas/ue3pkg.py`, `tools/atlas/lzo1x.py`) and build the
atlas on top of it, the same way the UT2003 and UT2004 toolkits read `.ut2` packages themselves. Reasons:

- The licence allows it (MIT, credited in NOTICE and THIRD-PARTY-LICENSES).
- One small, readable code path for exactly what a floor plan needs, with no Node, .NET or Rust runtime for users.
- The navigation network is plain UE3 objects (`ReachSpec` with `Start`, `End`, `Distance`, `reachFlags`), which
  none of the four projects draws. We read it ourselves anyway.

Things to keep in mind from the code review:

- gmv is young (first commit 2026-11-10) and its UT3 status is "beta". Its README contradicts itself (maps listed
  as supported and as "not done yet"). Trust nothing until it is checked on real maps.
- Retail UT3 maps are **cooked**: meshes, materials and textures they use are copied into the map package, static
  mesh actors are often merged into `StaticMeshCollectionActor` (one LocalToWorld matrix per component after the
  properties), and property values the map does not override come from archetypes. The geometry step needs all
  three.
- Packages are LZO-compressed in 128 KiB blocks. The pure-Python decompressor manages about 11 MB/s, a few seconds
  per map; `pip install python-lzo` is picked up automatically when present.

## Checked on the real game

Run on 2026-12-19 over every `.ut3` map of a patched install with the Titan Pack:

- All packages are version 512, licensee 0, LZO-compressed, and all of them read without an error.
- `ReachSpec` ends are tagged `NavReference` structs with the fields `Nav` and `Guid` (not `Actor`). With that, every
  path end resolves.
- BSP, terrain, static mesh and Matinee layouts hold. The stored surface normals agree with the polygon winding, and
  mesh collision lies inside the mesh bounds.
- The level's BSP Model must be taken from the Level object's own reference; on two maps it is not inside the Level.
- kDOP collision triangles are wound clockwise seen from outside.
- The path nodes are the best test of the floors: practically all have floor beneath, and the rest are mostly in
  or just above water (bots cross it in vehicles), in low gravity, on moving bridges, or are power cores and vehicle
  spawns.
