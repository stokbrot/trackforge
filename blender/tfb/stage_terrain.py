"""Stage 'terrain': terrain tiles from build/ground.npy (DEM, carved under the road once the road exists),
textured with the aerial tiles. Fine mesh near the road, coarse further out, a far ring without physics,
an invisible wall around the drivable area. Before the road exists it builds a quick preview for tracing."""
import math

import bpy
import numpy as np

from . import stage_setup
from .common import collection, grid_faces, log, mat_rgb, mat_tex, mesh, set_props

COLL = "TF_Terrain"


def _tile_material(ctx, ix, iy, has_aerial):
    if has_aerial:
        f = ctx.build / "aerial" / f"t_{ix}_{iy}.jpg"
        if f.exists():
            return mat_tex(f"terrain_{ix}_{iy}".replace("-", "m"), str(f), rough=0.95, lod=(0, 0), shadow=1, kind="terrain",
                           vars={"ksAmbient": 0.24, "ksDiffuse": 0.30, "ksSpecular": 0.0})
    m = bpy.data.materials.get("terrain_plain")
    if m is None:
        m = mat_tex("terrain_plain", ctx.tex("shoulder.jpg"), rough=0.95, lod=(0, 0), shadow=1, kind="terrain")
        m["tf_uv_world"] = 12.0
    return m


def _tile(ctx, G, x0, y0, T, res, name, mat, coll, skirt=2.0, uv_world=None):
    gx0, gy0, gx1, gy1 = G.bounds()
    ax0, ay0, ax1, ay1 = max(x0, gx0), max(y0, gy0), min(x0 + T, gx1), min(y0 + T, gy1)
    if ax1 - ax0 < res or ay1 - ay0 < res:
        return None
    nx = max(2, int(round((ax1 - ax0) / res)) + 1); ny = max(2, int(round((ay1 - ay0) / res)) + 1)
    xs = np.linspace(ax0, ax1, nx); ys = np.linspace(ay0, ay1, ny)
    X, Y = np.meshgrid(xs, ys)
    Z = G.sample(X.ravel(), Y.ravel()).reshape(ny, nx)
    V = np.c_[X.ravel(), Y.ravel(), Z.ravel()]
    F = grid_faces(ny, nx)
    lv = F.ravel()
    uvf = (lambda P: P[:, :2] / uv_world) if uv_world else (lambda P: np.c_[(P[:, 0] - x0) / T, (P[:, 1] - y0) / T])
    o = mesh(name, V, F, coll, uv=uvf(V[lv]), mats=[mat], smooth=True)
    # skirt: a 2 m curtain along the tile border hides cracks between tiles of different resolution.
    # Separate object without physics, so the drivable terrain has no hidden vertical edges.
    ring = np.r_[np.arange(nx), np.arange(1, ny) * nx + nx - 1, (ny - 1) * nx + np.arange(nx - 2, -1, -1), np.arange(ny - 2, 0, -1) * nx]
    k = len(ring); top = V[ring]
    SV = np.r_[top, top - [0, 0, skirt]]
    a = np.arange(k); b = (a + 1) % k
    SF = np.stack([b, a, a + k, b + k], 1)
    sk = mesh(f"skirt_{name}", SV, SF, coll, uv=uvf(SV[SF.ravel()]), mats=[mat])
    sk["tf_no_physics"] = 1
    return o


def run(ctx, opts):
    if "TF_Terrain" not in bpy.data.collections:
        stage_setup.run(ctx, opts)
    G = ctx.grid("ground")
    if G is None:
        raise RuntimeError("no terrain grid - run: tf data <project>")
    coll = collection(COLL, clear=True)
    for m in [m for m in bpy.data.materials if m.name.startswith("terrain_") and m.users == 0]:
        bpy.data.materials.remove(m)
    A = ctx.cfg["area"]; T = float(A["tile_m"])
    fine, far = float(A["terrain_grid_m"]), float(A["terrain_far_grid_m"])
    fine = max(fine, G.res, T / 240.0)                         # stay below 65k vertices per tile
    has_aerial = (ctx.build / "aerial.json").exists()
    road = ctx.road
    gx0, gy0, gx1, gy1 = G.bounds()
    if road is None:
        bx = (gx0, gy0, gx1, gy1); res_pre = max(far, (gx1 - gx0) / 1500)
        log(f"no road yet - preview terrain at {res_pre:.1f} m for tracing")
    else:
        buf = float(A["buffer_m"])
        bx = (road.P[:, 0].min() - buf, road.P[:, 1].min() - buf, road.P[:, 0].max() + buf, road.P[:, 1].max() + buf)
    stats = {"tiles": 0, "far_tiles": 0, "verts": 0}
    k = 0
    outer = (max(gx0, bx[0] - 2 * float(A["buffer_m"])), max(gy0, bx[1] - 2 * float(A["buffer_m"])),
             min(gx1, bx[2] + 2 * float(A["buffer_m"])), min(gy1, bx[3] + 2 * float(A["buffer_m"])))
    for ix in range(int(math.floor(outer[0] / T)), int(math.ceil(outer[2] / T))):
        for iy in range(int(math.floor(outer[1] / T)), int(math.ceil(outer[3] / T))):
            x0, y0 = ix * T, iy * T
            inside = not (x0 + T < bx[0] or x0 > bx[2] or y0 + T < bx[1] or y0 > bx[3])
            mat = _tile_material(ctx, ix, iy, has_aerial)
            uvw = mat.get("tf_uv_world")
            if road is None:
                o = _tile(ctx, G, x0, y0, T, res_pre, f"{1000 + k}GRASS", mat, coll, uv_world=uvw)
            elif inside:
                cx, cy = x0 + T / 2, y0 + T / 2
                d = np.hypot(road.P[:, 0] - cx, road.P[:, 1] - cy).min() - T * 0.71
                res = fine if d < float(A["near_band_m"]) else max(far, fine)
                o = _tile(ctx, G, x0, y0, T, res, f"{1000 + k}GRASS", mat, coll, uv_world=uvw)
            else:
                o = _tile(ctx, G, x0, y0, T, max(far * 2, 16.0), f"terrain_far_{ix}_{iy}", mat, coll, uv_world=uvw)
                if o is not None:
                    o["tf_no_physics"] = 1; stats["far_tiles"] += 1
            if o is not None:
                k += 1; stats["tiles"] += 1; stats["verts"] += len(o.data.vertices)
    # invisible wall around the drivable area (cars cannot drive off the world)
    if road is not None:
        x0, y0, x1, y1 = bx
        P = np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
        V, F = [], []
        for a, b in zip(P, np.roll(P, -1, 0)):
            L = np.hypot(*(b - a)); n = max(1, int(L / 50))
            for t0, t1 in zip(np.linspace(0, 1, n + 1)[:-1], np.linspace(0, 1, n + 1)[1:]):
                pa, pb = a + (b - a) * t0, a + (b - a) * t1
                za, zb = G.sample([pa[0], pb[0]], [pa[1], pb[1]])
                i = len(V); V += [(*pa, za - 5), (*pb, zb - 5), (*pb, zb + 40), (*pa, za + 40)]
                F += [[i, i + 1, i + 2, i + 3], [i + 3, i + 2, i + 1, i]]
        m = set_props(mat_rgb("hidden_wall", (0.5, 0.5, 0.5)), lod=(0, 0), shadow=0, kind="hidden")
        o = mesh("9000WALL_edge", V, F, coll, mats=[m]); o.hide_render = True; o["tf_export_hidden"] = 1
    log(f"terrain: {stats}")
    return stats
