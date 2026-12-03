# Tracing the road (you draw, the agent builds)

The agent prepares a Blender file with the terrain and the aerial photo and four helper curves in the
collection **TF_Trace**. You draw the road once - carefully - because everything else is built on it.

| Curve | Colour | Needed? | What to draw |
|---|---|---|---|
| `Centerline` | white | **yes** (or both edges) | the middle of the road, in driving direction |
| `EdgeLeft` | blue | optional | left asphalt edge → exact widths |
| `EdgeRight` | red | optional | right asphalt edge |
| `MarkCenter` | yellow | optional | only where the real road HAS a centre line (else it is painted everywhere the kit says) |

If you used `tf route` (OpenStreetMap), `Centerline` already exists - you only correct it.

## Steps
1. `uv run tf open <project>` (or open `<project>/<id>.blend` in Blender).
2. Top view: **Numpad 7**. Zoom: mouse wheel. Pan: **Shift + middle mouse**. The aerial photo is on the terrain.
3. In the Outliner (top right) click **Centerline**. Press **Tab** (edit mode). Click the existing point.
4. **Ctrl + right-click** on the road ahead → a new point. Continue along the road, one point every
   **5–15 m**, more in bends (a smooth curve needs 4–6 points per bend). Always in **driving direction**.
5. Mistake? **Ctrl+Z**. Move a point: select it, **G**, move, click. Delete: **X**.
6. Circuit: select all points (**A**) and press **Alt+C** (closes the loop). Point-to-point: leave it open.
7. Optional edges: same with `EdgeLeft` / `EdgeRight` along the asphalt edges (same direction!).
8. **Tab** (back to object mode), **Ctrl+S** (save). Tell Claude "done".

Tips
- Snapping to the terrain is switched on - the points sit on the ground automatically.
- Trees cover the road? Draw where the road continues on both sides, the agent smooths it.
- Junctions: draw only YOUR route; side roads are added automatically from OpenStreetMap.
- Later changes are fine: move points, save, and ask Claude to rebuild the road.
