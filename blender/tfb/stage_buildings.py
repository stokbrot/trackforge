"""Stage 'buildings': houses from build/buildings.json (CityGML LoD2/LoD1 surfaces or footprints) and/or
OpenStreetMap footprints (build/osm.json) within detail.buildings_max_dist_m of the road.

LoD2 surfaces are used as they are (real roof shapes). Footprints are extruded: rectangles get a gabled roof
along the long side, other shapes a flat roof. Facades use tiled window-bay textures (one bay = one window,
one floor per tile), roofs get tiles along the slope, a darker plinth runs around the base.
Buildings are visual only; every building gets an invisible collision box (nnnnWALL_hit)."""
import hashlib
import math

import bpy
import numpy as np

from .common import collection, log, mat_tex, mat_rgb, mesh, polyline_dist

COLL = "TF_Buildings"


def _h(s, n):
    return int(hashlib.md5(str(s).encode()).hexdigest()[:8], 16) % n


def _materials(ctx):
    facades = [mat_tex(f"facade_{i}", ctx.tex(f"facade_{i}.jpg"), ctx.tex(f"facade_{i}_nm.jpg"), lod=(0, 0), shadow=1,
                       kind="building", vars={"ksAmbient": 0.26, "ksDiffuse": 0.32, "ksSpecular": 0.04}) for i in range(1, 9)]
    roofs = [mat_tex("roof_red", ctx.tex("roof_red.jpg"), lod=(0, 0), shadow=1, kind="building"),
             mat_tex("roof_dark", ctx.tex("roof_dark.jpg"), lod=(0, 0), shadow=1, kind="building")]
    flat = mat_rgb("roof_flat", (0.28, 0.28, 0.28), lod=(0, 0), shadow=1, kind="building")
    plinth = mat_tex("plinth", ctx.tex("concrete_old.jpg"), lod=(0, 300), shadow=1, kind="building")
    hit = mat_rgb("hidden_wall", (0.5, 0.5, 0.5), lod=(0, 0), shadow=0, kind="hidden")
    return facades, roofs, flat, plinth, hit


class Builder:
    def __init__(self, ctx):
        self.V, self.F, self.UV, self.M = [], [], [], []
        self.floor = float(ctx.kit["houses"].get("floor_height_m", 2.9)); self.bay = float(ctx.kit["houses"].get("window_spacing_m", 3.0))

    def poly(self, pts, uv, mi):
        b = len(self.V); self.V += [tuple(p) for p in pts]; self.F.append(list(range(b, b + len(pts)))); self.UV += uv; self.M.append(mi)

    def wall(self, a, b, z0, z1, mi, zbase, plain=False):
        L = math.dist(a, b)
        if L < 0.05:
            return
        u1 = L / self.bay
        if plain or L < 2.2:
            u0, u1 = 0.02, 0.02 + min(L, 1.0) * 0.1        # window-free plaster strip of the texture
        else:
            u0 = (u1 % 1) / 2 * -1                          # centre the window bays on the wall
            u1 = u0 + u1
        v0, v1 = (z0 - zbase) / self.floor, (z1 - zbase) / self.floor
        self.poly([(a[0], a[1], z0), (b[0], b[1], z0), (b[0], b[1], z1), (a[0], a[1], z1)],
                  [(u0, v0), (u1, v0), (u1, v1), (u0, v1)], mi)

    def roof(self, pts, mi):
        P = np.array(pts, float)
        n = np.cross(P[1] - P[0], P[2] - P[0])
        if np.linalg.norm(n) < 1e-9:
            n = np.array([0, 0, 1.0])
        n /= np.linalg.norm(n)
        if n[2] < 0:
            P = P[::-1]; n = -n
        c = np.cross(n, [0, 0, 1]); c = c / np.linalg.norm(c) if np.linalg.norm(c) > 1e-6 else np.array([1.0, 0, 0])
        s = np.cross(n, c)
        self.poly(P, [(float(p @ c) / 3.0, float(p @ s) / 3.0) for p in P], mi)


def _obb(xy):
    """Oriented bounding box of a footprint: centre, long axis unit vector, half lengths (long, short), fill ratio."""
    best = None
    area = 0.5 * abs(np.dot(xy[:, 0], np.roll(xy[:, 1], -1)) - np.dot(xy[:, 1], np.roll(xy[:, 0], -1)))
    for a, b in zip(xy, np.roll(xy, -1, 0)):
        d = b - a; L = np.hypot(*d)
        if L < 0.5:
            continue
        u = d / L; v = np.array([-u[1], u[0]])
        pu, pv = xy @ u, xy @ v
        A = np.ptp(pu) * np.ptp(pv)
        if best is None or A < best[0]:
            c = u * (pu.min() + pu.max()) / 2 + v * (pv.min() + pv.max()) / 2
            best = (A, c, u, v, np.ptp(pu) / 2, np.ptp(pv) / 2)
    A, c, u, v, hu, hv = best
    if hv > hu:
        u, v, hu, hv = v, -u, hv, hu
    return c, u, v, hu, hv, area / max(A, 1e-6)


def footprint_building(B, ctx, xy, height, levels, roofshape, key, mats):
    facades, roofs, flat, plinth, _ = mats
    xy = np.asarray(xy, float)
    if len(xy) > 3 and np.allclose(xy[0], xy[-1]):
        xy = xy[:-1]
    if len(xy) < 3:
        return False
    area = 0.5 * (np.dot(xy[:, 0], np.roll(xy[:, 1], -1)) - np.dot(xy[:, 1], np.roll(xy[:, 0], -1)))
    if area < 0:
        xy = xy[::-1]; area = -area
    if area < 12:
        return False                                          # sheds / garages too small to matter
    zg = ctx.ground_z(xy[:, 0], xy[:, 1]); zb = float(zg.min()) - 0.3
    fl = B.floor
    if height and height > 2.5:
        eave = float(height) * (0.7 if (roofshape or "gabled") != "flat" else 1.0)
    elif levels:
        eave = float(levels) * fl
    else:
        eave = (2 if area < 400 else 1) * fl if area < 1500 else 7.0
    fi, ri = _h(key, 8), (0 if _h(key + "r", 10) < 7 else 1)
    mfac = 0 + fi; mroof = 8 + ri; mflat = 10; mpl = 11
    c, u, v, hu, hv, fill = _obb(xy)
    gable = roofshape in ("", "gabled", "pitched", None) and fill > 0.85 and len(xy) <= 8 and hv <= 9 and area < 900
    top = float(zg.max()) + eave
    if gable:
        corners = [c - u * hu - v * hv, c + u * hu - v * hv, c + u * hu + v * hv, c - u * hu + v * hv]
        pitch = math.radians(38 + _h(key + "p", 12))
        ridge = top + hv * math.tan(pitch)
        o = 0.35                                             # roof overhang
        a0, a1, a2, a3 = corners
        B.wall(a0, a1, zb, top, mfac, zb); B.wall(a2, a3, zb, top, mfac, zb)
        B.wall(a1, a2, zb, top, mfac, zb); B.wall(a3, a0, zb, top, mfac, zb)
        m12, m30 = (a1 + a2) / 2, (a3 + a0) / 2
        for p, q, m in ((a1, a2, m12), (a3, a0, m30)):       # gable triangles (plain plaster)
            B.poly([(p[0], p[1], top), (q[0], q[1], top), (m[0], m[1], ridge)], [(0.02, 0.0), (0.12, 0.0), (0.07, 0.3)], mfac)
        e0 = a0 - u * o - v * o; e1 = a1 + u * o - v * o; e2 = a2 + u * o + v * o; e3 = a3 - u * o + v * o
        r1, r0 = m12 + u * o, m30 - u * o
        dz = o * math.tan(pitch)
        B.roof([(*e0, top - dz), (*e1, top - dz), (*r1, ridge), (*r0, ridge)], mroof)
        B.roof([(*e2, top - dz), (*e3, top - dz), (*r0, ridge), (*r1, ridge)], mroof)
    else:
        for a, b in zip(xy, np.roll(xy, -1, 0)):
            B.wall(a, b, zb, top, mfac, zb)
        B.poly([(x, y, top) for x, y in xy], [(x / 4, y / 4) for x, y in xy], mflat)
    # plinth band 2 cm outside the wall
    cen = xy.mean(0)
    for a, b in zip(xy, np.roll(xy, -1, 0)):
        da = (a - cen) / max(np.hypot(*(a - cen)), 1e-6) * 0.02; db = (b - cen) / max(np.hypot(*(b - cen)), 1e-6) * 0.02
        L = math.dist(a, b)
        B.poly([(*(a + da), zb), (*(b + db), zb), (*(b + db), zb + 0.75), (*(a + da), zb + 0.75)], [(0, 0), (L / 2, 0), (L / 2, 0.37), (0, 0.37)], mpl)
    return True


def lod2_building(B, ctx, parts, key):
    zs = np.concatenate([np.array(p["pts"])[:, 2] for p in parts])
    ground = [p for p in parts if p["type"] == "ground"]
    zb = float(min(zs.min(), min(np.array(p["pts"])[:, 2].min() for p in ground) if ground else zs.min()))
    fi, ri = _h(key, 8), 0 if _h(key + "r", 10) < 7 else 1
    for p in parts:
        P = np.array(p["pts"], float)
        if len(P) > 3 and np.allclose(P[0], P[-1]):
            P = P[:-1]
        if len(P) < 3:
            continue
        if p["type"] == "wall":
            # walls: UV in metres along the wall direction / height
            d = P[:, :2] - P[0, :2]; dirv = P[np.argmax(np.hypot(*d.T)), :2] - P[0, :2]
            L = np.hypot(*dirv)
            if L < 1e-3:
                continue
            dirv /= L
            uu = d @ dirv
            width = np.ptp(uu)
            if width < 2.2:
                uv = [(0.02 + (x - uu.min()) * 0.05, (z - zb) / B.floor) for x, z in zip(uu, P[:, 2])]
            else:
                off = ((width / B.bay) % 1) / 2
                uv = [((x - uu.min()) / B.bay - off, (z - zb) / B.floor) for x, z in zip(uu, P[:, 2])]
            b0 = len(B.V); B.V += [tuple(v) for v in P]; B.F.append(list(range(b0, b0 + len(P)))); B.UV += uv; B.M.append(fi)
        elif p["type"] == "roof":
            B.roof(P, 8 + ri)
    return True


def run(ctx, opts):
    road = ctx.need_road()
    coll = collection(COLL, clear=True)
    mats = _materials(ctx)
    facades, roofs, flat, plinth, hit = mats
    maxd = float(ctx.cfg["detail"]["buildings_max_dist_m"])
    items = []
    f = ctx.build / "buildings.json"
    import json
    if f.exists():
        items += json.loads(f.read_text(encoding="utf-8"))["buildings"]
    osm = ctx.osm()
    if osm and osm.get("buildings"):
        have = np.array([np.mean(np.array(b["footprint"] if "footprint" in b else [q[:2] for p in b["parts"] for q in p["pts"]]), 0)
                         for b in items]) if items else np.zeros((0, 2))
        for b in osm["buildings"]:
            c = np.mean(np.array(b["footprint"]), 0)
            if len(have) and np.hypot(*(have - c).T).min() < 6:
                continue                                         # already in the user's data
            items.append(b)
    B = Builder(ctx); hits = []; n = 0; skipped = 0
    allm = facades + roofs + [flat, plinth]
    for b in items:
        if "footprint" in b:
            fp = np.array(b["footprint"], float)
        else:
            fp = np.array([q[:2] for p in b["parts"] if p["type"] in ("ground", "wall") for q in p["pts"]], float)
        if len(fp) < 3:
            continue
        c = fp.mean(0)
        i, lat, d = road.nearest(*c)
        if d > maxd:
            skipped += 1; continue
        if d < max(road.HL[i], road.HR[i]) + 1.0:
            skipped += 1; continue                               # bad data on the road itself
        key = b.get("id", str(c))
        ok = lod2_building(B, ctx, b["parts"], key) if "parts" in b and any(p["type"] == "roof" for p in b["parts"]) else \
            footprint_building(B, ctx, fp, b.get("height"), b.get("levels"), b.get("roof", ""), key, mats)
        if ok:
            n += 1
            cc, u, v, hu, hv, _ = _obb(fp)
            zg = float(ctx.ground_z([cc[0]], [cc[1]])[0])
            hits.append((cc, u, v, hu, hv, zg))
        if len(B.V) > 400_000:
            _flush(B, coll, allm); B = Builder(ctx)
    _flush(B, coll, allm)
    if hits:
        V, F = [], []
        for cc, u, v, hu, hv, zg in hits:
            k = len(V)
            for z in (zg - 2, zg + 4):
                for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                    p = cc + u * hu * su + v * hv * sv; V.append((p[0], p[1], z))
            F += [[k + j, k + (j + 1) % 4, k + 4 + (j + 1) % 4, k + 4 + j] for j in range(4)]
            F += [[k + 4 + j, k + 4 + (j + 1) % 4, k + (j + 1) % 4, k + j] for j in range(4)]     # both sides
        o = mesh("5000WALL_hit", V, F, coll, mats=[hit]); o.hide_render = True; o["tf_export_hidden"] = 1
    log(f"buildings: {n} built, {skipped} outside range / on the road")
    return {"buildings": n, "skipped": skipped, "with_lod2": sum(1 for b in items if "parts" in b)}


def _flush(B, coll, mats):
    if not B.F:
        return
    k = len([o for o in coll.objects if o.name.startswith("buildings_")])
    o = mesh(f"buildings_{k}", B.V, B.F, coll, uv=B.UV, mats=mats, face_mat=B.M)
    o.data.update()
