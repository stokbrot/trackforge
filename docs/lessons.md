# Lessons (from building Doberschau and other tracks) – read before changing stage code

## Geometry
- **Downward faces are invisible in AC.** Markings, sidewalks, decals were invisible although Blender showed them.
  Every flat mesh goes through `flip_down_faces`; QA checks the exported kn5 again.
- **Scale 1, metres.** Never export objects with unapplied scale/rotation tricks; the exporter uses world matrices.
- **Z-fighting:** decals 7–12 mm above the asphalt, markings 12 mm, kerbs as real geometry.
- **Terrain under the road** is lowered by `road.terrain_sink_m` and blended over `terrain_blend_m`, otherwise grass
  pokes through the asphalt or the road floats on a dam. Sidewalks lift the terrain edge instead.
- **Tile cracks:** fine and coarse terrain tiles meet with T-junctions - hidden by 2 m skirts (no physics).

## Physics / AC
- Surfaces by name prefix: `<digits>ROAD|GRASS|KERB|WALL|SAND|PAVE`. Everything else is visual only.
- Houses are NOT physics (thousands of faces) - one invisible box per house (`5000WALL_hit`) + the world-edge wall.
- `IS_PITLANE=1` always means the 80 km/h limiter (cannot be changed offline) - don't use it for town speed limits.
- Dummy orientation: rows of the 4x4 matrix are the local axes; forward = the road direction (see `kn5.dummy`).
- Several layouts: geometry in `<id>.kn5`, dummies in `<id>_<layout>.kn5`, `models_<layout>.ini`, `ui/<layout>/`.
- AI lines cannot be generated - recorded in game.

## Materials / textures
- DDS with mipmaps (BC1/BC3) instead of PNG: less VRAM, no shimmering. Big surfaces 2048 px, rest 1024.
- Alpha cut-out vegetation: `ksPerPixelAT` + CSP `SHADER_REPLACEMENT` with `CULL_MODE = NONE` (both sides).
- Never reference textures by absolute paths in library files - pack them (`assets/library` is packed).
- AC + CSP lighting is brighter than Blender: the exporter darkens ambient/diffuse (`DARK`) by default.

## CSP
- Night lights: `[INCLUDE: common/conditions.ini]` and `CONDITION = NIGHT_SMOOTH`. A self-made condition with
  a wrong sun-angle convention (0–180° from zenith!) kept every lamp off.
- GrassFX needs the terrain materials listed in `GRASS_MATERIALS`, asphalt etc. in `OCCLUDING_MATERIALS`.

## Working with the agent
- Long operations headless (`tf stage`) - MCP calls time out and lose state on Blender restarts.
- Never delete user files, never purge orphans in user .blend files (asset libraries die).
- Procedural "models" of real things (cars, motorbikes, monuments) look cheap - import a licensed model or skip it.
- Consistency beats peaks: one hero tree next to box houses looks worse than all-medium quality.
- Look at the pictures. Every "it should work" without a render was wrong at least once.
