---
name: export-test
description: Export the track to Assetto Corsa and tell the person exactly what to test in game (incl. AI line recording, night lights, rain, sharing). Use when the person wants to drive the track or share it.
argument-hint: "[project folder]"
---

# Export and test

1. `uv run tf stage <p> export` then `uv run tf stage <p> qa`. No FAILs allowed. Summarise: kn5 size, triangles,
   layouts, lights, warnings.
2. Tell the person what to do in game (Content Manager recommended, CSP required):
   - Pick the track/layout, practice session, drive one full lap/run.
   - Check: start position facing the right way, no invisible walls, no holes, markings visible,
     houses/trees not floating, night (time 22:00) → street lamps on, rain (CSP weather) → puddles on asphalt.
   - **AI line** (cannot be generated, must be driven): enable developer apps (Content Manager → Settings →
     Assetto Corsa → System → "Developer apps"), practice session, open the built-in **AI** app → "Start recording",
     drive one clean, flowing lap (not on the limit) → stop → exit the session and wait (AC saves in the background).
     Rename `ai/fast_lane.ai.candidate` (multi-layout: `<layout>/ai/`) to `fast_lane.ai`. Pit lane: same with
     "Start pits" → `pit_lane.ai`. Track borders: the free "AI Line Helper" app (esotic, overtake.gg) records
     side lines. Without an AI line single-player practice/hotlap still works.
   - Report problems as: Google Maps link or coordinates + screenshot + what is wrong.
3. Sharing: `uv run tf package <p>` → zip in `<p>/dist/`; the friend unzips into `assettocorsa/content/tracks/`.
   Needs CSP. Keep `CREDITS.txt` in the zip, respect non-commercial licences of third-party models.
