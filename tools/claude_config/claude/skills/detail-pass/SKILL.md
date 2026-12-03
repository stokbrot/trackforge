---
name: detail-pass
description: Make the track match reality - use the person's photos, Street View / Mapillary descriptions and local knowledge to set sections (villages, sidewalks, guardrails, walls, speed limits, markings), tune the country kit and add hand-made details. Use when the base track is built and the person wants it more realistic or more like the real place.
argument-hint: "[project folder] [place or topic]"
---

# Detail pass

1. Collect references: `<project>/data/photos/` (the person's own photos - ask them to take some!),
   descriptions, Mapillary (open imagery, CC-BY-SA: https://www.mapillary.com/app/?lat=..&lng=..&z=17 - the person
   can look and describe; you may look via a browser tool if available). Google Street View: only as the person's
   own reference, never copy images into the track.
2. Translate what you see into **sections** in `track.yaml` (metres along the road - use `uv run tf locate <p> LAT,LON`):
   ```yaml
   sections:
     - {from_m: 0, to_m: 450, village: true, sidewalk: both, name: "Doberschau", speed_limit: 50}
     - {from_m: 1210, to_m: 1330, guardrail: right}
     - {from_m: 2050, to_m: 2110, markings: none}
     - {from_m: 3000, to_m: 3060, wall: left, width_m: 5.2}
     - {from_m: 2400, to_m: 3100, trees: both, tree_species: oak, tree_spacing_m: 12}   # avenue
   ```
   Trees from the aerial image are conservative (leafless winter photos are hard). Avenues and hedgerows along the
   road are best set as sections; a canopy height raster (nDSM/DOM, `data/canopy`) gives the most exact result.
   Re-run `road` (widths/markings/sidewalks) and the later stages.
3. Country kit wrong (line pattern, guardrail colour, delineators)? Fix `kits/countries/<cc>.yaml` and remove the
   "verify" comment for values you confirmed - that improves the kit for everybody (suggest a pull request).
4. Unique things (a special building, a monument, the person's house, easter eggs): build or import them with
   Blender MCP into the collection **TF_Custom** (stages never touch it). Real-world objects from Sketchfab etc. only
   with a licence that allows redistribution, credit them in `CREDITS.txt`. Prefer leaving something out over a
   crude procedural version.
5. Show before/after pictures (qa `--opt 'at=[...]'` at the changed places).
