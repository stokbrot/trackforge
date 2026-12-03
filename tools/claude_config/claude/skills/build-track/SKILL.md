---
name: build-track
description: Build all track stages after the road exists (roadside, buildings, vegetation, props, export, QA), look at every result and fix problems. Use when the road is traced and the person wants the full track, or after changing track.yaml.
argument-hint: "[project folder] [--from stage]"
---

# Build the track

Run each stage separately so you can react:
```
uv run tf stage <p> roadside     # kerbs, sidewalks, guardrails, walls, delineators, wear, side roads
uv run tf stage <p> buildings    # LoD2 / footprints within detail.buildings_max_dist_m
uv run tf stage <p> vegetation   # trees (canopy / OSM / aerial), forests, grass cards
uv run tf stage <p> props        # lamps (+ night lights), bus stops, signs, poles, fences, hedges, walls
uv run tf stage <p> export       # kn5 + track folder in AC
uv run tf stage <p> qa           # checks + driver's-view pictures in <p>/qa/
```
After each stage:
1. Read the JSON result. Zero where you expected something (no buildings, no trees)? Find out why
   (data missing? `detail` settings? distance limits?) before continuing.
2. After `export`: run `qa`, open `qa/report.md`, look at EVERY picture (`Read` the jpgs). Typical things to catch:
   floating/buried objects, trees on the road, houses cut by the road, missing markings, bright/dark materials,
   z-fighting stripes, empty areas where the aerial shows a village or forest.
3. Fix in this order: data/config (`track.yaml`) → re-run the stage; only if needed edit the stage code
   (keep changes general, never hard-code this one track) or place hand-made things in `TF_Custom` via MCP.
4. Budget: export warns above `budget.max_tris_million` / `max_meshes`. Reduce `detail.level`,
   `trees_max_dist_m`, `buildings_max_dist_m` rather than deleting things by hand.

For a deep independent review, delegate to the `track-reviewer` agent with the project path and what the
person cares about most. Finish with `/export-test`.
