# Workflow

```
 you                         Claude (agent)                              Blender (headless)
 ───                         ──────────────                              ──────────────────
 "build road X"  ─────────▶  /new-track: interview, tf new, track.yaml
 download geodata ◀────────  /geodata: what + where (docs/data-sources.md)
 put into data/  ─────────▶  tf check, tf data, tf osm                    
                             /trace-road: tf stage terrain, trace  ────▶ terrain + aerial, helper curves
 draw the road  ◀──────────  explains, checks your curves (MCP)
 "done"          ─────────▶  tf stage road  ─────────────────────────────▶ road, markings, carved terrain
                             /build-track: roadside, buildings,     ────▶ kerbs, rails, houses, trees,
                             vegetation, props, export, qa                 lamps, kn5 + track folder, pictures
                             looks at every QA picture, fixes
 drive in AC     ◀──────────  /export-test: what to test, AI line
 feedback        ─────────▶  /fix-feedback: tf locate, fixes, re-export
```

## Stages
| Stage | Builds | Main settings (track.yaml) |
|---|---|---|
| `terrain` | terrain tiles with aerial texture, fine near the road, far ring, world-edge wall | `area.*` |
| `trace` | helper curves for you to draw | – |
| `road` | asphalt (physics ROAD), shoulders (GRASS), markings, terrain carved under the road | `road.*`, `sections` |
| `roadside` | kerbs + sidewalks (PAVE), guardrails / walls (WALL), delineators, patches + sealed cracks, side-road stubs | `sections`, kit |
| `buildings` | LoD2 / footprint houses with facades, roofs, plinth; invisible collision boxes | `detail.buildings_max_dist_m` |
| `vegetation` | trees (canopy / OSM / aerial / avenue sections), forests (impostors far away), grass cards; stays within half the triangle budget | `detail.trees*`, `sections: trees`, kit |
| `props` | street lamps (+ night lights), bus stops, signs, power poles, fences, hedges, walls | `detail.*` |
| `export` | `<ac>/content/tracks/<id>/` complete | `track.layouts`, `budget` |
| `qa` | checks + pictures in `<project>/qa/` | `qa.*` |

Re-running a stage replaces only what that stage made. Your own additions go into the collection `TF_Custom`.

## AI line
Cannot be computed - drive it: Content Manager → Settings → Assetto Corsa → System → enable *Developer apps*.
Practice session → AI app → *Start recording* → one clean lap → stop → exit and wait → rename
`ai/fast_lane.ai.candidate` to `fast_lane.ai`. Pit lane: same with *Start pits* → `pit_lane.ai`.

## Sharing
`uv run tf package <project>` → `dist/<id>_<date>.zip`. Unzip into `assettocorsa/content/tracks/`. Needs CSP.
