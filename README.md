<p align="center"><img src="docs/img/logo.svg" alt="stokbrot trackforge" width="460"></p>

# stokbrot trackforge 🍞

**Fresh-baked Assetto Corsa tracks of real roads – together with Claude.**
You bring the geodata and draw the road on an aerial photo. Claude (Claude Code) builds everything else in Blender:
terrain, asphalt, markings, kerbs, guardrails, houses, trees, street lamps, signs – and exports a ready-to-drive
AC track with CSP lighting, rain and grass, replay cameras and layouts. No ksEditor needed.

![Doberschau in Blender](docs/img/doberschau_blender.jpg)
*The Doberschau circuit (Saxony) – the project trackforge grew out of.*

## How it works

| You | Claude |
|---|---|
| Say which road (link / coordinates) | Interviews you, creates the project, picks the country kit |
| Download open geodata (terrain + aerial photos) | Tells you exactly what and where, checks and prepares it |
| Draw the left and right road edge in Blender on the aerial photo (30–45 min) | Prepares the scene, checks your drawing, builds the road |
| Optional: take photos along the road | Walks the road in Street View, compares it with its own renders and rebuilds every difference |
| Drive in Assetto Corsa, report problems | Builds roadside, buildings, vegetation, props, exports, looks at every QA picture, fixes |
| Record the AI line in game | Writes everything else (kn5, ui, map, cameras, surfaces, CSP config) |

Everything heavy runs as **headless Blender stages** (no timeouts, reproducible, re-runnable):

```
terrain → trace → road → roadside → buildings → vegetation → props → export → qa
```

![QA pictures](docs/img/qa_views.jpg)
*Automatic QA views from a test project: village with sidewalks and lamps, tree row, guardrail, retaining wall.*

## Quick start

```powershell
git clone https://github.com/stokbrot/trackforge.git
cd trackforge
uv sync
claude          # then type /new-track
```
Needs Assetto Corsa + Content Manager + CSP, Blender 4.2+, Claude Code, uv, Git – see [docs/install.md](docs/install.md)
and the step-by-step [tutorial](#tutorial-your-first-track-in-8-steps) below.

## Tutorial: your first track in 8 steps

Plan one evening for the setup and about 2–3 hours of actual work for a village road of a few kilometres.
Claude talks you through every step – this is the overview so you know what is coming.

### 0 · Install (once, ~20 min)
Install Assetto Corsa + Content Manager + CSP, Blender 4.2+, Claude Code, uv and Git ([details](docs/install.md)). Then:
```powershell
git clone https://github.com/stokbrot/trackforge.git
cd trackforge
uv sync
python tools\setup_claude.py     # copies .claude/ and .mcp.json into place (only needed if they are missing)
uv run tf doctor                 # must find Blender and the asset library
claude                           # start the agent inside the repo
```

### 1 · Start a project – type `/new-track`
Claude asks a few questions: which road (Google Maps link or coordinates), circuit or point-to-point, country,
where AC and your project folder are, what matters most to you. It creates `track.yaml` and picks the
[country kit](kits/countries) (markings, delineators, guardrails, houses, trees of that country).

### 2 · Get the geodata – type `/geodata`
You download, Claude tells you exactly what and where. Minimum: **terrain (DEM, 1 m is great)** and **aerial photos
(20 cm is great)**. Optional: 3D buildings (LoD2/CityGML), laser scans (LAZ), canopy height, OpenStreetMap.
Drop the files (zips are fine) into `<project>/data/`. Claude runs `tf check` and `tf data` and tells you what is missing.
Can't find data for your region? Ask – the `geodata-scout` sub-agent searches for it ([sources](docs/data-sources.md)).

### 3 · Draw the road – type `/trace-road`
This is the one thing only you can do well, because you can see the road on the photo. You draw the **two asphalt
edges** (left and right) – about 3 minutes more than a centre line, but the result is much more accurate: exact road
position, exact width in every metre, correct crossfall. Claude opens a Blender scene with terrain and aerial photo
and the curves `EdgeLeft` (blue) and `EdgeRight` (red). You:

1. Open the scene (`uv run tf open <project>`), look from the top (**Numpad 7**). The aerial photo lies on the terrain.
2. Click **EdgeLeft** in the Outliner, press **Tab**, **Ctrl + right-click** along the left asphalt edge in driving
   direction – one point every 5–15 m, 4–6 points per bend. **Ctrl+Z** undoes, **G** moves, **X** deletes.
3. Press **Tab**, click **EdgeRight** and do the same on the right edge, same direction.
4. Circuit: select all points of each curve (**A**) and **Alt+C** to close the loop. Then **Tab**, **Ctrl+S**, tell Claude *"done"*.
   Claude checks smoothness, width and position and says if a spot looks off. Full guide: [docs/tracing.md](docs/tracing.md).

Optional: `uv run tf route <project> --via LAT,LON --via LAT,LON` makes an OpenStreetMap line as a rough guide.
A single centre line also works as a quick fallback, but the edges always win when both exist.

### 4 · Build – type `/build-track`
Claude runs the stages one after the other (headless Blender, no timeouts):
`terrain → road → roadside → buildings → vegetation → props → export → qa`.
After every stage it looks at the result and fixes problems itself. A village road of 5 km takes a few minutes
to ~30 minutes depending on data. You can watch with `uv run tf status <project>` or open the scene with `uv run tf open <project>`.

### 5 · Make it real – type `/detail-pass`
Now Claude walks the road itself. `tf walk` renders the track from the driver's seat every 50 m and gives a
**Street View link per station**. Claude opens Street View in the browser, looks like a driver (ahead, left, right),
compares it with the track's own view and writes down every difference – road width, kerbs, markings, guardrails,
walls, hedges, houses, trees, signs, lamps – then rebuilds it: sections in `track.yaml`, country-kit fixes and
hand-modelled landmarks (church, bridge, chapel …) in Blender. It renders again and compares until both match.
Nothing is downloaded from Google; Claude only looks.

No Street View on your road, or too old? Put geotagged photos into `<project>/data/photos/` (phone with location
on, from the driver's seat) or use open imagery ([Mapillary](https://www.mapillary.com), [Panoramax](https://panoramax.fr):
`tf walk <project> --source mapillary`) – the real photo then appears next to the render.

You add what no camera shows: *"the hedge at 900 m is gone"*, *"that house is my grandma's, make it nice"*.

### 6 · Test in the game – type `/export-test`
Claude exports into your AC folder and tells you what to check. In Content Manager: select the track, drive a few
laps (day, night, rain). Worth testing: the road surface and kerbs feel right, no invisible walls, night lights, grass.
**AI line:** drive one lap with the AI app *Start recording*, rename `fast_lane.ai.candidate` to `fast_lane.ai`
(Claude explains it – it cannot be generated).

### 7 · Report what you found – type `/fix-feedback`
*"At the bridge there is an invisible wall"*, *"the left kerb is too high at the church"*. If you know the spot on the map,
paste the coordinates – `tf locate` converts them to a station on the road. Claude fixes, re-exports, you test again.
Repeat until you are happy. The independent `track-reviewer` sub-agent can give a second, critical opinion first.

### 8 · Share
`uv run tf package <project>` creates a zip. Your friend unpacks it into `assettocorsa/content/tracks/` – done.
Credit the geodata licence (written into the track description automatically).

> **Tips**
> - Re-running a stage is always safe. Your drawn edges and your `track.yaml` are never overwritten.
> - Too heavy for your GPU? Lower `budget.max_tris_million` in `track.yaml` and rebuild vegetation.
> - Something odd? Say it in plain words (any language) – Claude finds the position and the stage that caused it.
> - Prefer one big prompt over slash commands? Use [prompts/00_START_HERE.md](prompts/00_START_HERE.md).

## Skills (slash commands)

| Command | What happens |
|---|---|
| `/new-track` | interview → project folder + `track.yaml` |
| `/geodata` | which data, where to download it, checks + preparation |
| `/trace-road` | Blender scene for drawing the road, guidance, checks, road build |
| `/build-track` | all stages, looks at every result, fixes |
| `/detail-pass` | Claude walks the road in Street View, compares with the track → rebuilds every difference |
| `/export-test` | export + exactly what to test in game (incl. AI line) |
| `/fix-feedback` | your in-game findings → fixes → re-export |

Sub-agents: `track-reviewer` (independent critical QA), `geodata-scout` (finds open data for any region).

## Command line (used by Claude, works without it too)

```
uv run tf new <folder> --id my_road --name "My Road" --country de --ac "<ac folder>"
uv run tf check <project>          # what data is there, CRS, coverage
uv run tf data <project>           # prepare geodata -> build/
uv run tf route <project> --via LAT,LON --via LAT,LON   # optional: OSM line as tracing start
uv run tf stage <project> <stage>  # one Blender stage, headless
uv run tf build <project> --from road --to qa
uv run tf walk <project> --every 50  # track views + Street View link per station (detail pass)
uv run tf locate <project> LAT,LON # where on the road (metres, side) - for feedback
uv run tf package <project>        # zip for sharing
```

## What's inside

| Folder | |
|---|---|
| `trackforge/` | CLI, config, geodata preparation (rasterio, pyproj, CityGML, LAS/LAZ, OSM) |
| `blender/tfb/` | Blender stages (bpy + numpy only), pure-numpy DDS encoder, kn5 writer |
| `kits/countries/` | road rules per country: markings, delineators, guardrails, signs, houses, trees (de at ch nl gb fr us jp + generic) |
| `assets/` | packed asset library (trees with near/far LOD, bushes, hedges, fences, …) + CC0 textures |
| `.claude/` | skills, sub-agents, permissions · `CLAUDE.md` = the agent's manual · `.mcp.json` = Blender MCP |
| `docs/` | install, workflow, tracing, data sources, lessons, checklist |
| `prompts/` | ready-to-paste prompts · `examples/doberschau/` real configuration |

## Honest limits

- **Assetto Corsa + CSP only.** The Blender scene is generic, other exporters are welcome as contributions.
- **Real roads** (country roads, villages, mountain roads) are the focus. Race circuits, rally stages, city circuits
  and fictional tracks are planned as presets; the stages are written so they can be added.
- **Data quality decides.** With 1 m terrain + 20 cm aerials (most of Europe, USA) results are great; with 30 m
  global terrain the road is smooth but surroundings are coarse. Not every country has free aerial photos.
- **AI line** must be driven in game (2 minutes, explained by `/export-test`).
- **Country kits** contain values marked `verify` – they are checked against your photos and improved over time.
- Tested on Windows with Blender 5.2 and AC 1.16 + CSP. Rendering QA pictures needs a GPU for speed.

## Contributing

Most valuable: verified country kits (`kits/countries/*.yaml`), good CC0 assets for the library
(`tools/build_library.py`), stage improvements that work for *every* road. Run `uv run pytest` before a PR.

## Licence

Code: MIT. Assets: CC0 / public domain – see [assets/LICENSES.md](assets/LICENSES.md).
Geodata you download has its own licence – credit it (`data.credit` is written into the track's description).
Assetto Corsa is a trademark of Kunos Simulazioni; this project is not affiliated with Kunos or Anthropic.

---
<p align="center">Baked with 🍞 by <b>stokbrot</b></p>
