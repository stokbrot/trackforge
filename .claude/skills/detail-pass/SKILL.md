---
name: detail-pass
description: Make the track match reality by walking along it yourself - open Street View in the browser station by station, compare with the track's own view from the same spot, write down every difference and rebuild it until it looks like the real place. Use when the base track is built and the person wants it more realistic or more like the real place.
argument-hint: "[project folder] [stations or topic]"
---

# Detail pass - you walk the road and rebuild it

You do the looking. The person only adds what no camera shows (and may give own photos).

## 1. Prepare the walk
```
uv run tf walk <project> --every 50            # or --at 1200,1250 for specific stations
```
Writes `qa/walk/<station>.jpg` (the TRACK seen from the driver's seat at that station, in driving direction) and
`qa/walk/walk.md` with a **Street View link per station** (already at the right spot and heading).
Nothing is downloaded from Google.

## 2. Walk it in the browser (use the preferred browser)
Per station, in order along the road:
1. Open the station's Street View link. Look straight ahead like a driver, then left and right, a few metres
   forward/back if something is hidden. Take screenshots only to LOOK; do **not** save them into the project
   or the repo. No coverage or old imagery? Say so, try a few metres further, or ask the person for a photo.
2. Read `qa/walk/<station>.jpg` and compare. Make notes in words, with metres, in `qa/walk/notes.md`:
   `station | what differs | fix`. Check in this order (driving feel first):
   - **road**: width, narrowings, bays, kerbs vs. soft shoulder, crossfall, patches, edge/centre lines,
     dashed vs. solid, crossings, crests/dips (horizon height)
   - **edges**: guardrail (type/colour/side/start/end), walls, fences, hedges, ditches, delineators, sidewalks,
     driveways, bus stops
   - **surroundings**: houses (distance, colour, roof, gable to the road?), trees (species, avenue, density),
     forest edges, fields vs. meadow
   - **furniture**: signs (type, side), lamps (type, spacing), poles + wires, mailboxes, benches, crosses
   - **colour/light**: asphalt brightness, grass colour - tune the kit textures, not single objects
3. If the whole picture is offset the same way at every station, the traced edges are shifted - tell the person
   where to move them. One bad station is usually a bad Street View position - ignore it.
Optional extra sources when Street View is missing or outdated: the person's own photos in `data/photos/`
(geotagged) or open imagery - `uv run tf walk <project> --source photos|mapillary|panoramax` puts the real photo
left of the render (Mapillary needs a free token in `track.yaml` → `walk.mapillary_token`; its detected signs and
street lamps are placed automatically).

## 3. Rebuild
- Everything along the road → `sections` in `track.yaml` (see templates/track.yaml for all keys):
  ```yaml
  sections:
    - {from_m: 0, to_m: 450, village: true, sidewalk: both, name: "Doberschau", speed_limit: 50}
    - {from_m: 1210, to_m: 1330, guardrail: right}
    - {from_m: 2050, to_m: 2110, markings: none}
    - {from_m: 3000, to_m: 3060, wall: left, width_m: 5.2}
    - {from_m: 2400, to_m: 3100, trees: both, tree_species: oak, tree_spacing_m: 12}
  ```
- Country-wide differences (line pattern, guardrail colour, delineators, signs) → `kits/countries/<cc>.yaml`,
  remove the `verify` mark for values you confirmed (suggest a pull request - it helps everybody).
- Width/shape wrong everywhere → the trace is the problem (move EdgeLeft/EdgeRight).
- Unique things (church, bridge, chapel, a special house) → model them with Blender MCP in the collection
  **TF_Custom** (stages never touch it), matched to what you saw: size, proportions, materials from
  `assets/textures`. Real detail or leave it out - never a crude block. Models from Sketchfab etc. only with a
  licence that allows redistribution, credited in `CREDITS.txt`.
- Re-run only what changed: `road` → `roadside`, `buildings`, `vegetation`, `props` as needed → `export`.

## 4. Verify
`uv run tf walk <project> --render-only --names <changed stations>`, look at the new view and at Street View again.
Repeat until the track view could be mistaken for the real one at a glance (layout, objects, colours - not photo
realism). Then let the `track-reviewer` sub-agent do an independent pass over `qa/walk/`.

## 5. Report
3-5 before/after pictures, the list of changes, and only the questions a camera can't answer
("is the hedge at 900 m still there?").
