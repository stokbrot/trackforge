---
name: trace-road
description: Prepare Blender so the person can draw the road on the aerial image, guide them through it, check their curves, then build the road. Use after the geodata is prepared and before the road exists, or when the road shape must be corrected.
argument-hint: "[project folder]"
---

# Tracing the road (the person draws, you prepare and check)

Why the person draws: aerial images show the road edges clearly to a human; automatic detection misses
bends under trees, parking bays, patched edges. A careful 30–45 minutes of tracing decides the whole track. Default = the person draws BOTH asphalt edges
(EdgeLeft + EdgeRight): ~3 minutes more than a centre line, but exact position, width and crossfall. Do not push the
Centerline; it is only a fallback and an OSM `tf route` guide, and is ignored once both edges exist.

1. `uv run tf stage <project> terrain` (preview terrain with aerial tiles) and `uv run tf stage <project> trace`.
   Optional head start: `uv run tf route <project> --via LAT,LON --via LAT,LON [--closed]` *before* `trace`
   creates a rough Centerline guide from OpenStreetMap (ignored once both edges are drawn).
2. `uv run tf open <project>` and explain (docs/tracing.md has the full text + pictures):
   - Collection **TF_Trace**: `EdgeLeft` (blue) + `EdgeRight` (red) - REQUIRED by default, the left/right asphalt edge, both in
     driving direction; `Centerline` (white) - fallback only; `MarkCenter` - optional, only where the real road has a centre line.
   - Select EdgeLeft → Tab → click the existing point → **Ctrl + right-click** along the road every 5–15 m
     (closer in bends), always in **driving direction**. Then the same with EdgeRight. Circuit: select all points of each curve (A) → **Alt+C** (close).
   - Snapping to the ground is on. Zoom: wheel, pan: Shift + middle mouse. Top view: Numpad 7.
   - Save with **Ctrl+S**, then tell you "fertig/done".
3. Check the drawing with Blender MCP (or run `uv run tf stage <project> road` and read the result):
   - Road length plausible? Left/right not swapped (the road stage errors out clearly if so)? Both edges the same length? Closed for a circuit? Sharp kinks (QA "very sharp kink")?
   - Take a top-down screenshot with MCP around suspicious places and compare with the aerial.
4. `uv run tf stage <project> road`, then `uv run tf stage <project> qa --opt 'at=[...]'` at 3–4 interesting places.
5. Show the person 2–3 pictures and the road length. Ask: "Does the shape match?" before building the rest.

Edits later: the person can move points any time; re-run `road` (it rebuilds everything that depends on it,
then re-run the later stages).
