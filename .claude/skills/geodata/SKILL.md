---
name: geodata
description: Find, check and prepare the geodata (terrain DEM, aerial photos, optional buildings/laser/canopy) for a trackforge project. Use when data is missing, files were just downloaded, or 'tf check'/'tf data' fails.
argument-hint: "[project folder]"
---

# Geodata

The person downloads the data themselves (licences, portals with forms). You make it easy:

1. **Tell them what to get** for their area: see `docs/data-sources.md` (country table). Needed: terrain (DEM/DGM,
   1–2 m ideal) and aerial photos (orthophoto, 0.1–0.4 m/px ideal). Nice to have: LoD2 buildings (CityGML),
   laser points (LAZ, for a precise road surface), canopy height (nDSM).
   Area = the road + ~400 m around it (more for long views). Give them the exact tile names / a bbox when the portal
   uses a tile grid (compute it from their coordinates). If the country is not in the table, delegate to the
   `geodata-scout` agent.
2. They put files (zip is fine) into `<project>/data/dem`, `data/aerial`, `data/buildings`, `data/laser`, `data/canopy`.
3. `uv run tf check <project> --json` → read it:
   - no CRS → ask which system the portal uses (usually written on the download page) → `data.crs` in track.yaml
   - aerial and DEM in different CRS is fine (reprojected), but both must cover the road
   - `aerial_covers_dem_pct` < 90 → they missed tiles: tell them which side is missing
4. `uv run tf data <project>` (minutes for big areas). Then, if `data.osm` is true, `uv run tf osm <project>`.
5. Put the attribution into `data.credit` (portal licence text, e.g. "© GeoBasis-DE / LGB, dl-de/by-2-0").
6. Continue with `/trace-road`.

No good open aerial imagery in their country? Tracing still works on any image the person may legally use for
reference, but the terrain texture then comes from generic ground textures - say so honestly.
