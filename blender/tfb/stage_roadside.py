"""Stage 'roadside': everything directly at the road edge.
  - kerbs + sidewalks (sections sidewalk: left|right|both)              physics PAVE
  - guardrails (sections guardrail + OSM barrier=guard_rail near the road) physics WALL
  - retaining walls (sections wall: left|right)                          physics WALL
  - delineator posts (country kit; not in villages / along guardrails)
  - road wear: darker patches + sealed cracks (road.wear)
  - side road stubs where OSM roads join (data.osm)                      physics ROAD
Everything follows the road surface from build/road.npz."""
import math

import bpy
import numpy as np

from .common import (collection, flip_down_faces, grid_faces, instance, lib, log, mat_rgb, mat_tex, mesh,
                     polyline_dist)

COLL = "TF_Roadside"


def _side_ranges(ctx, key):
    """{side: bool array} for a section key whose value is left|right|both."""
    r = ctx.road; vals = ctx.section_values(key, None)
    L = np.array([v in ("left", "both") for v in vals]); R = np.array([v in ("right", "both") for v in vals])
    return {1: L, -1: R}


def _runs(mask):
    out, i, n = [], 0, len(mask)
    while i < n:
        if mask[i]:
            j = i
            while j + 1 < n and mask[j + 1]:
                j += 1
            out.append((i, j)); i = j + 1
        else:
            i += 1
    return out


def _profile_strip(name, r, i0, i1, side, prof, coll, mats, face_mats, uv_len=2.0):
    """Extrudes a cross-section 'prof' [(lateral from asphalt edge, dz from edge height), ...] along stations i0..i1.
    side +1 = left, -1 = right. Faces between consecutive profile points get face_mats[j]."""
    idx = np.arange(i0, i1 + 1) % r.n
    H = np.where(side > 0, r.HL[idx], r.HR[idx])
    edge_z = r.ZC[idx] + r.SL[idx] * side * H
    V = []
    for k, i in enumerate(idx):
        for lat, dz in prof:
            o = side * (H[k] + lat)
            V.append((r.P[i, 0] + r.N[i, 0] * o, r.P[i, 1] + r.N[i, 1] * o, edge_z[k] + dz))
    nc = len(prof); nr = len(idx)
    F = grid_faces(nr, nc)
    if side > 0:                     # columns run to the left -> flip so faces point up / towards the road
        F = F[:, ::-1]
    lv = F.ravel(); rr, cc = np.divmod(lv, nc)
    acc = np.r_[0, np.cumsum(np.hypot(np.diff([p[0] for p in prof]), np.diff([p[1] for p in prof])))]
    uv = np.c_[acc[cc] / uv_len, (r.S[idx[rr]]) / uv_len]
    fm = np.tile(np.array(face_mats), nr - 1)
    return mesh(name, V, F, coll, uv=uv, mats=mats, face_mat=fm)


def sidewalks(ctx, coll):
    r = ctx.road; kit = ctx.kit["sidewalk"]
    walk = float(kit["width_m"]); kh = float(kit["kerb_height_m"])
    m_k = mat_tex("curb_granite", ctx.tex("curb_granite.jpg"), lod=(0, 400), shadow=1, kind="kerb")
    m_w = mat_tex("sidewalk", ctx.tex("pavers.jpg" if kit.get("surface") == "pavers" else "sidewalk_asphalt.jpg"),
                  lod=(0, 0), shadow=1, kind="sidewalk")
    sides = _side_ranges(ctx, "sidewalk"); n = 0
    prof = [(0.0, -0.01), (0.0, kh), (0.15, kh), (0.15 + walk, kh + 0.02), (0.15 + walk + 0.05, kh - 0.25)]
    for side, mask in sides.items():
        for k, (a, b) in enumerate(_runs(mask)):
            if b - a < 2:
                continue
            o = _profile_strip(f"{3000 + n}PAVE_walk", r, a, b, side, prof, coll, [m_k, m_w], [0, 0, 1, 1], uv_len=1.0)
            n += 1
    return n


def guardrails(ctx, coll):
    r = ctx.road
    sides = _side_ranges(ctx, "guardrail")
    osm = ctx.osm()
    if osm and ctx.cfg["detail"].get("fences_walls") == "osm":       # OSM guard rails within 6 m of the asphalt
        for ln in osm["lines"]:
            if ln["kind"] != "guard_rail":
                continue
            pts = np.array(ln["pts"])
            I, LAT, D = r.nearest_many(pts[:, 0], pts[:, 1])
            for i, lat in zip(I, LAT):
                H = r.HL[i] if lat > 0 else r.HR[i]
                if abs(lat) - H < 6:
                    s = 1 if lat > 0 else -1
                    sides[s][max(0, i - 6):i + 7] = True
    gk = ctx.kit["guardrail"]; col = gk.get("color", [0.62, 0.64, 0.64]); h = float(gk.get("height_m", 0.75))
    m_r = mat_rgb("guardrail_steel", col, lod=(0, 500), shadow=1, kind="prop", vars={"ksSpecular": 0.3, "ksSpecularEXP": 20})
    m_p = mat_rgb("guardrail_post", [c * 0.8 for c in col], lod=(0, 300), shadow=1, kind="prop")
    sh = float(ctx.cfg["road"]["shoulder_m"])
    n = 0; posts = []
    beam = [(0, h - 0.33), (0.04, h - 0.30), (0.02, h - 0.20), (0.05, h - 0.12), (0.02, h - 0.03), (0.0, h)]
    for side, mask in sides.items():
        for a, b in _runs(mask):
            if b - a < 4:
                continue
            off = sh * 0.8 + 0.25
            prof = [(off + x, z) for x, z in beam]
            _profile_strip(f"{2000 + n}WALL_rail", r, a, b, side, prof, coll, [m_r], [0] * (len(prof) - 1), uv_len=4.0)
            # flared/ended ends are skipped for simplicity; posts every 2 m
            for i in range(a, b + 1, int(gk.get("post_spacing_m", 2))):
                H = r.HL[i] if side > 0 else r.HR[i]
                posts.append((r.point(i, side * (H + off + 0.08)), r.T[i]))
            n += 1
    if posts:
        V, F = [], []
        for p, t in posts:
            ang = math.atan2(t[1], t[0]); c, s_ = math.cos(ang), math.sin(ang)
            for dx, dy in ((-0.05, -0.03), (0.05, -0.03), (0.05, 0.03), (-0.05, 0.03)):
                V.append((p.x + c * dx - s_ * dy, p.y + s_ * dx + c * dy, p.z - 0.4))
            for dx, dy in ((-0.05, -0.03), (0.05, -0.03), (0.05, 0.03), (-0.05, 0.03)):
                V.append((p.x + c * dx - s_ * dy, p.y + s_ * dx + c * dy, p.z + h - 0.05))
            b0 = len(V) - 8
            F += [[b0 + j, b0 + (j + 1) % 4, b0 + 4 + (j + 1) % 4, b0 + 4 + j] for j in range(4)] + [[b0 + 4, b0 + 5, b0 + 6, b0 + 7]]
        mesh("guardrail_posts", V, F, coll, mats=[m_p])
    return {"rails": n, "posts": len(posts)}, sides


def walls(ctx, coll):
    r = ctx.road; sides = _side_ranges(ctx, "wall")
    m = mat_tex("stone_wall", ctx.tex("stone_wall.jpg"), ctx.tex("stone_wall_nm.jpg"), lod=(0, 0), shadow=1, kind="wall")
    sh = float(ctx.cfg["road"]["shoulder_m"]); n = 0
    for side, mask in sides.items():
        for a, b in _runs(mask):
            if b - a < 2:
                continue
            prof = [(sh + 0.2, -0.3), (sh + 0.2, 1.8), (sh + 0.6, 1.8)]
            _profile_strip(f"{2500 + n}WALL_wall", r, a, b, side, prof, coll, [m], [0, 0], uv_len=2.0); n += 1
    return n


def delineators(ctx, coll, rail_sides):
    dk = ctx.kit["delineators"]
    if dk.get("model", "none") == "none" or ctx.cfg["detail"].get("delineators") == "none":
        return 0
    r = ctx.road
    try:
        src = lib("delineator_de")
    except KeyError:
        return 0
    village = np.array([bool(v) for v in ctx.section_values("village", False)])
    walk = _side_ranges(ctx, "sidewalk")
    sp = int(dk.get("spacing_m", 50)); off = float(dk.get("offset_m", 0.5)); sh = float(ctx.cfg["road"]["shoulder_m"])
    n = 0
    for side in (1, -1):
        if side > 0 and not dk.get("both_sides", True):
            continue
        for i in range(0, r.n, sp):
            if village[i] or walk[side][i] or rail_sides[side][i]:
                continue
            H = r.HL[i] if side > 0 else r.HR[i]
            p = r.point(i, side * (H + min(off, sh) + 0.05), dz=-0.05)
            ang = math.atan2(r.T[i, 1], r.T[i, 0]) - math.pi / 2 + (math.pi if side > 0 else 0)
            instance(src, f"delineator_{n}", p, coll, rot_z=ang); n += 1
    return n


def wear(ctx, coll):
    level = {"none": 0, "light": 0.5, "medium": 1.0, "heavy": 1.8}[ctx.cfg["road"].get("wear", "medium")]
    if level == 0:
        return {}
    r = ctx.road; rng = np.random.default_rng(int(ctx.cfg["detail"]["seed"]) + 3)
    m_p = mat_tex("asphalt_patch", ctx.tex("asphalt_patch.jpg"), lod=(0, 250), shadow=0, kind="decal")
    m_s = mat_tex("asphalt_seal", ctx.tex("asphalt_seal.jpg"), lod=(0, 180), shadow=0, kind="decal",
                  vars={"ksSpecular": 0.2, "ksSpecularEXP": 30})

    def at(k, t, dz):           # t: 0 = right edge .. 1 = left edge
        i = int(k) % r.n; lat = -r.HR[i] + (r.HL[i] + r.HR[i]) * t
        return tuple(r.point(i, lat, dz))
    out = {}
    for kind, mat, dz in (("patch", m_p, 0.010), ("seal", m_s, 0.007)):
        V, F, UV = [], [], []; k = rng.uniform(10, 60); cnt = 0
        while k < r.n - 20:
            if kind == "patch":
                L = rng.choice([rng.uniform(0.8, 2.5), rng.uniform(2.5, 7.0), rng.uniform(7, 18)], p=[0.45, 0.4, 0.15])
                full = rng.random() < 0.25; lane = rng.integers(2)
                t0, t1 = ((0.04, 0.48) if lane == 0 else (0.52, 0.96)) if full else (lambda c, hw: (c - hw, c + hw))(
                    (0.18 if lane == 0 else 0.82) + rng.normal(0, 0.05), rng.uniform(0.06, 0.16))
                ks = np.linspace(k, k + L, max(2, int(L / 0.7)))
                pa = [at(q, t0, dz) for q in ks]; pb = [at(q, t1, dz) for q in ks]
                k += L + rng.exponential(60 / level)
            else:
                if rng.random() < 0.35:
                    L = rng.uniform(15, 60); ks = np.linspace(k, k + L, int(L / 0.6))
                    tt = 0.5 + np.cumsum(rng.normal(0, 0.003, len(ks))).clip(-0.05, 0.05)
                    pa = [at(q, t - 0.008, dz) for q, t in zip(ks, tt)]; pb = [at(q, t + 0.008, dz) for q, t in zip(ks, tt)]
                    k += L
                else:
                    full = rng.random() < 0.4; t0, t1 = (0.05, 0.95) if full else ((0.05, 0.47) if rng.random() < 0.5 else (0.53, 0.95))
                    tt = np.linspace(t0, t1, 12); kk = k + np.cumsum(rng.normal(0, 0.05, 12))
                    pa = [at(q - 0.035, t, dz) for q, t in zip(kk, tt)]; pb = [at(q + 0.035, t, dz) for q, t in zip(kk, tt)]
                k += rng.exponential(40 / level)
            base = len(V); u = 0.0
            for j, (a, b) in enumerate(zip(pa, pb)):
                V += [a, b]
                if j:
                    u += math.dist(a[:2], pa[j - 1][:2]) / 3.0
                    F.append([base + 2 * j - 2, base + 2 * j - 1, base + 2 * j + 1, base + 2 * j])
                    UV += [(u - math.dist(a[:2], pa[j - 1][:2]) / 3.0, 0), (u - math.dist(a[:2], pa[j - 1][:2]) / 3.0, 1), (u, 1), (u, 0)]
            cnt += 1
        if F:
            o = mesh(f"road_{kind}", V, F, coll, uv=UV, mats=[mat]); flip_down_faces(o)
        out[kind] = cnt
    return out


def side_roads(ctx, coll):
    """Short asphalt stubs where OSM roads join the traced road (they make junctions look real)."""
    osm = ctx.osm()
    if not osm:
        return 0
    r = ctx.road
    m = bpy.data.materials.get("asphalt")
    drivable = {"primary", "secondary", "tertiary", "unclassified", "residential", "service", "living_street", "track", "road"}
    n = 0
    for rd in osm["roads"]:
        hw = rd["tags"].get("highway")
        if hw not in drivable:
            continue
        pts = np.array(rd["pts"], float)
        if rd["tags"].get("surface") in ("gravel", "dirt", "grass", "ground", "unpaved", "compacted", "sand"):
            continue
        I, LAT, D = r.nearest_many(pts[:, 0], pts[:, 1])
        Hh = (r.HL[I] + r.HR[I]) / 2
        if (D < Hh + 2).mean() > 0.5:
            continue                                    # this OSM way IS the traced road
        j = int(np.argmin(D - Hh))
        if D[j] - Hh[j] > 6:
            continue                                    # does not touch the road
        seqs = [pts[j:]] if j == 0 else [pts[j::-1]] if j == len(pts) - 1 else [pts[j:], pts[j::-1]]
        w = {"track": 3.0, "service": 3.5}.get(hw, 5.0) / 2
        for seq in seqs:
            if len(seq) < 2:
                continue
            d = np.r_[0, np.cumsum(np.hypot(*np.diff(seq, axis=0).T))]
            s = np.arange(0, min(60.0, d[-1]), 1.0)
            X = np.interp(s, d, seq[:, 0]); Y = np.interp(s, d, seq[:, 1])
            I2, LAT2, D2 = r.nearest_many(X, Y)
            out_ = np.nonzero(D2 > (np.where(LAT2 > 0, r.HL[I2], r.HR[I2]) + 0.3))[0]
            if len(out_) == 0:
                continue
            k0 = out_[0]; X, Y, s = X[k0:], Y[k0:], s[k0:] - s[k0]
            keep = s <= 40
            X, Y, s = X[keep], Y[keep], s[keep]
            if len(s) < 6:
                continue
            tx, ty = np.gradient(X), np.gradient(Y); nn = np.hypot(tx, ty) + 1e-9; nx, ny = -ty / nn, tx / nn
            i0, lat0 = int(I2[k0]), float(LAT2[k0])
            z0 = float(r.surface_z(i0, lat0)) - 0.005
            V = []
            for k in range(len(s)):
                t = min(1.0, s[k] / 8.0)
                for o in (-w, w):
                    x, y = X[k] + nx[k] * o, Y[k] + ny[k] * o
                    zg = float(ctx.ground_z([x], [y])[0]) + 0.07
                    V.append((x, y, z0 * (1 - t) + zg * t))
            F = [[2 * k, 2 * k + 1, 2 * k + 3, 2 * k + 2] for k in range(len(s) - 1)]
            UV = [(u, v) for k in range(len(s) - 1) for (u, v) in ((0, s[k] / 4), (w / 2, s[k] / 4), (w / 2, s[k + 1] / 4), (0, s[k + 1] / 4))]
            o = mesh(f"{4000 + n}ROAD_side", V, F, coll, uv=UV, mats=[m] if m else [])
            flip_down_faces(o); n += 1
    return n


def run(ctx, opts):
    ctx.need_road()
    coll = collection(COLL, clear=True)
    res = {"sidewalks": sidewalks(ctx, coll)}
    res["guardrails"], rail_sides = guardrails(ctx, coll)
    res["walls"] = walls(ctx, coll)
    res["delineators"] = delineators(ctx, coll, rail_sides)
    res["wear"] = wear(ctx, coll)
    res["side_roads"] = side_roads(ctx, coll) if ctx.cfg["data"].get("osm") else 0
    log(f"roadside: {res}")
    return res
