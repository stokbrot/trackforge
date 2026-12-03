# Tracing the road (you draw, the agent builds)

The agent prepares a Blender file with the terrain and the aerial photo and helper curves in the
collection **TF_Trace**. You draw the road once - carefully - because everything else is built on it.

**Draw the two asphalt edges. It costs about 3 more minutes than a centre line and is much more accurate:**
the road position, the exact width in every metre (narrowing, bays, widening at junctions) and the
crossfall all come from your two lines. The centre is calculated as their middle.

| Curve | Colour | Needed? | What to draw |
|---|---|---|---|
| `EdgeLeft` | blue | **yes (recommended)** | the left asphalt edge, in driving direction |
| `EdgeRight` | red | **yes (recommended)** | the right asphalt edge, same direction |
| `Centerline` | white | only as a fallback | the middle of the road - used only if you do NOT draw both edges. Leave it empty or delete it. |
| `MarkCenter` | yellow | optional | only where the real road HAS a centre line (else it is painted everywhere the kit says) |

If you used `tf route` (OpenStreetMap), a `Centerline` already exists as a rough guide - once both edges exist it is ignored.

## Steps
1. `uv run tf open <project>` (or open `<project>/<id>.blend` in Blender).
2. Top view: **Numpad 7**. Zoom: mouse wheel. Pan: **Shift + middle mouse**. The aerial photo is on the terrain.
3. In the Outliner (top right) click **EdgeLeft** (blue). Press **Tab** (edit mode). Click the existing point.
4. **Ctrl + right-click** on the left asphalt edge ahead → a new point. Continue along the road in **driving direction**,
   one point every **5–15 m**, more in bends (a smooth curve needs 4–6 points per bend).
5. Mistake? **Ctrl+Z**. Move a point: select it, **G**, move, click. Delete: **X**.
6. Circuit: select all points (**A**) and press **Alt+C** (closes the loop). Point-to-point: leave it open.
7. **Tab**, click **EdgeRight** (red) in the Outliner, **Tab** again and do the same along the right edge - **same direction**.
   Both lines should start and end at roughly the same place along the road.
8. **Tab** (back to object mode), **Ctrl+S** (save). Tell Claude "done".

Tips
- Snapping to the terrain is switched on - the points sit on the ground automatically.
- Draw on the *asphalt edge* (where the paint/kerb begins), not the shoulder. Shoulders and verges are added by the agent.
- Left/right is seen in **driving direction**. If EdgeLeft and EdgeRight are swapped, the road stage stops with a clear message.
- Trees cover the road? Draw where the road continues on both sides, the agent smooths it.
- Junctions: draw only YOUR route; side roads are added automatically from OpenStreetMap.
- Later changes are fine: move points, save, and ask Claude to rebuild the road.
- Only have a centre line (quick test)? That works too - set the width in `track.yaml` (`road.width_m`) and draw `Centerline`.
