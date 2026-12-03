---
name: new-track
description: Start a new Assetto Corsa track of a real road - short interview, create the project folder and track.yaml. Use when the person wants to build a new track or says where their road is.
argument-hint: "[road / place / Google Maps link]"
---

# New track

Goal: a project folder with a filled-in `track.yaml`, and the person knows exactly which data to download.

1. **Interview** (one message, max 6 questions, skip what $ARGUMENTS already answers):
   - Which road? Start/finish (Google Maps links, coordinates or street names). Circuit or point-to-point?
     Several layouts (e.g. full loop + sprint)?
   - Country / region (decides kit + data sources).
   - Where should the project folder live? Where is Assetto Corsa installed (`…/steamapps/common/assettocorsa`)?
   - Detail wishes: villages, special places, things they know well (they often live there).
   - Name, author name for the credits.
2. Run `uv run tf doctor` (Blender found? assets present?). Fix problems first (docs/install.md).
3. `uv run tf new "<folder>" --id <id> --name "<Name>" --country <iso2> --ac "<ac folder>"`
   Country kits exist for: de at ch nl gb fr us jp (others: generic - mention that values get verified later).
4. Fill `track.yaml`: layouts (type, start_m/end_m can be refined after tracing), `track.city`, `description`, `tags`,
   `road.width_m` (typical width of this road class), `detail.level` (high is default).
   Sections need metres along the road -> add them later in /detail-pass.
5. Write `notes.md`: what the person said, special wishes, open questions.
6. Hand over to `/geodata`: tell them which data to download for their country (docs/data-sources.md).
   If the country is not listed, use the `geodata-scout` agent to research the official open-data portals.

Never invent coordinates. If a link is given, extract lat/lon from it; if unclear, ask.
