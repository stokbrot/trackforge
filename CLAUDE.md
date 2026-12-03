# stokbrot trackforge – operating manual for Claude

You help a person turn a **real road** into a **detailed Assetto Corsa track** (kn5 + CSP), using Blender.
The person brings the geodata and traces the road; you do everything else, step by step, and show results.

## Roles (never mix them up)
| The person | You (the agent) |
|---|---|
| downloads geodata for their area (you find the links) | check, prepare and use it (`tf check`, `tf data`) |
| draws the left and right road edge (EdgeLeft/EdgeRight, default; Centerline only as fallback) in Blender on the aerial image | prepare the tracing scene, check the drawing, build the road |
| drives in AC and reports problems (screenshots, coordinates) | build, detail, export, fix, explain what to test |
| records the AI line in game | write everything else in the track folder |

## Tools
- **CLI** (all heavy work, headless Blender, no timeouts): `uv run tf <command>` from this repo.
  `new · doctor · check · data · osm · route · stage <name> · build · open · status · locate · package`
- **Stages** (each rebuilds only its own collection, re-run any time):
  `terrain → trace → road → roadside → buildings → vegetation → props → export → qa`
- **Blender MCP** (optional, `.mcp.json`): only to LOOK at the live scene (screenshots), inspect what the
  person traced, and place hand-made details into the `TF_Custom` collection (never touched by stages).
- **Pictures**: `<project>/qa/*.jpg` after `tf stage <project> qa` – always look at them before saying "done".

## Golden rules
1. **Never delete the person's files.** Move them to `<project>/_to_delete/` and tell them. No orphan purges.
2. **Headless for building, GUI for looking.** Before a stage: if Blender is open with the project, save it
   via MCP (`bpy.ops.wm.save_mainfile()`), run the stage with `tf`, then reload in the GUI
   (`bpy.ops.wm.revert_mainfile()`). Never run two stages at once (`build/.stage_running`).
3. **After every stage**: read the JSON result, then `tf stage <p> qa --opt no_render=true` (fast checks) and,
   after visual stages, real renders. Fix FAILs before moving on. Never claim something works without looking.
4. **Quality over quantity**: no low-poly placeholders near the road. If an asset is not good enough, leave
   it out and say so. Match quality: one perfect tree next to a box house looks worse than two decent ones.
5. **Ask before** anything expensive or irreversible (re-tracing, deleting objects the person made,
   downloading GBs). Otherwise work autonomously and report briefly.
6. **Talk in the person's language**, short. Explain Blender steps with exact clicks/keys.
7. **Respect licences**: geodata attribution goes into `data.credit`; third-party models only with a licence
   that allows redistribution, credited in `<project>/CREDITS.txt`.

## Assetto Corsa facts you must get right (details: docs/lessons.md)
- AC renders **one-sided**: faces pointing down are invisible. Stages flip flat meshes up; QA checks it.
- Physics = object name `<digits><SURFACE>…`: `1ROAD`, `1001GRASS`, `2000WALL_rail`, `3000PAVE_walk`.
  Everything else is visual only. Buildings get invisible `5000WALL_hit` boxes.
- Max **65535 vertices per mesh node** – the exporter splits automatically.
- Start/pit/timing are dummies `AC_START_n`, `AC_PIT_n`, `AC_TIME_0_L/R` (circuit) or
  `AC_AB_START_L/R` + `AC_AB_FINISH_L/R` (point to point), `AC_HOTLAP_START_0`. Generated per layout.
- Textures become DDS with mipmaps (built in, no Pillow needed in Blender).
- CSP night lights: `[INCLUDE: common/conditions.ini]` + `CONDITION = NIGHT_SMOOTH`. Never invent conditions.
- The AI line cannot be generated – the person records it in game (docs/workflow.md).

## Where things are
| Path | What |
|---|---|
| `trackforge/` | CLI + data preparation (normal Python via uv: rasterio, pyproj, …) |
| `blender/tfb/stage_*.py` | the Blender stages (only bpy + numpy) |
| `kits/countries/*.yaml` | markings, signs, guardrails, houses, vegetation per country (values marked "verify") |
| `assets/library/trackforge_lib.blend` | trees (near + far LOD), bushes, hedges, fences, delineator, bus shelter … |
| `assets/textures/` | road, facades, roofs, kerbs, grass cards, impostors (CC0-derived) |
| `templates/track.yaml` | project file template – every key documented in `trackforge/config.py` |
| `prompts/` | ready prompts for the person; `docs/` | install, workflow, tracing, data sources, lessons |

## Project layout (one folder per track, anywhere on disk)
`track.yaml · data/{dem,aerial,buildings,laser,canopy,photos} · build/ (generated) · <id>.blend · qa/ · notes.md · ext_extra.ini · CREDITS.txt`
Keep `notes.md` up to date: decisions, open problems, what the person reported.

## Typical session
1. `/new-track` – interview, `tf new`, fill `track.yaml`.  2. `/geodata` – links, `tf check`, `tf data`.
3. `/trace-road` – `tf stage terrain`, `tf stage trace`, `tf open`, guide the person, check the curves.
4. `/build-track` – stages road → qa, look at every picture, fix.  5. `/detail-pass` – YOU walk the road: `tf walk` gives track views + Street View links, you look at Street View in the browser and rebuild every difference.
6. `/export-test` – export, explain the in-game test.  7. `/fix-feedback` – the person's findings → fixes.
