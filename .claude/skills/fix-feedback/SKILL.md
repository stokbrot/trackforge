---
name: fix-feedback
description: Turn the person's in-game feedback (coordinates, Google Maps links, screenshots, descriptions) into concrete fixes, re-export and verify. Use whenever the person reports problems after driving the track.
argument-hint: "[project folder] [feedback]"
---

# Fix feedback

1. For every reported place: `uv run tf locate <p> LAT,LON` → metres along the road + side. Write a numbered list
   in `notes.md` (place, problem, planned fix).
2. Look at it: `uv run tf stage <p> qa --opt 'at=[<metres>, ...]'` and compare with the person's screenshot.
3. Decide the fix level: track.yaml (sections, widths, detail) → stage re-run; tracing error → ask the person to
   move the curve points (tell them exactly where: metres, side); asset/placement → stage code or TF_Custom.
4. Re-run only the affected stages, then `export` + `qa` again and show the same views (before/after).
5. Reply with a short list: fixed / not fixed (why) / needs the person (what exactly). Then suggest 3–5 further
   realism improvements and ask which they want - never add things silently.
