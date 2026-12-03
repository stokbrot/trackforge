"""Stage 'vegetation': trees, bushes and grass.

Where trees come from (detail.trees = auto uses all available):
  1. canopy height raster (data/canopy)  -> one tree per local maximum, real heights
  2. OpenStreetMap: single trees, tree rows, forests, scrub, orchards
  3. the aerial image: dark-green canopy pixels near the road (works everywhere, conservative)
LOD set-up (AC): near the road every tree is a detailed model + a low-poly twin that takes over at ~190 m;
further away only the low-poly twin; forests far away become crossed impostor cards.
Grass: CSP GrassFX does the ground; we add tall grass/weed cards along the road edges."""
import math

import bpy
import numpy as np

from .common import (Grid, collection, instance, lib, log, mat_tex, mesh, points_in_poly, polyline_dist)

COLL = "TF_Vegetation"
DECID = {"lime": ["tree_lime_a", "tree_lime_b"], "oak": ["tree_oak_a", "tree_oak_b"], "birch": ["tree_birch"],
         "poplar": ["tree_poplar"], "maple": ["tree_lime_b"], "beech": ["tree_oak_b"], "ash": ["tree_lime_a"],
         "apple": ["tree_oak_b"], "plane": ["tree_lime_a"], "willow": ["tree_lime_b"], "hawthorn": ["tree_oak_b"]}
CONIF = ["fir_card_0", "fir_card_1", "fir_card_2"]
CONIF_NAMES = {"spruce", "fir", "pine", "cedar", "cypress", "larch"}


def _occupancy(ctx, road, bbox, res=2.0):
    """Raster of places where no tree may stand: road corridor + buildings."""
    x0, y0, x1, y1 = bbox
    w, h = int((x1 - x0) / res) + 1, int((y1 - y0) / res) + 1
    occ = np.zeros((h, w), bool)
    keep = float(ctx.cfg["road"]["shoulder_m"]) + 2.5
    for i in range(0, road.n, 2):
        r_ = (max(road.HL[i], road.HR[i]) + keep) / res
        c = (road.P[i, 0] - x0) / res; rr = (road.P[i, 1] - y0) / res
        a, b = int(max(rr - r_, 0)), int(min(rr + r_ + 1, h)); cc0, cc1 = int(max(c - r_, 0)), int(min(c + r_ + 1, w))
        occ[a:b, cc0:cc1] = True
    bc = bpy.data.collections.get("TF_Buildings")
    for o in (bc.objects if bc else []):
        if o.name.startswith("5000WALL_hit"):
            V = np.array([v.co[:2] for v in o.data.vertices])
            for k in range(0, len(V), 8):
                q = V[k:k + 4]
                xs = ((q[:, 0] - x0) / res).astype(int); ys = ((q[:, 1] - y0) / res).astype(int)
                occ[max(ys.min() - 1, 0):min(ys.max() + 2, h), max(xs.min() - 1, 0):min(xs.max() + 2, w)] = True
    return occ, (x0, y0, res)


def _free(occ, meta, X, Y):
    x0, y0, res = meta
    c = ((X - x0) / res).astype(int); r = ((Y - y0) / res).astype(int)
    ok = (c >= 0) & (r >= 0) & (c < occ.shape[1]) & (r < occ.shape[0])
    out = np.zeros(len(X), bool); out[ok] = ~occ[r[ok], c[ok]]
    return out


def _from_canopy(ctx, road, maxd):
    G = ctx.grid("canopy")
    if G is None:
        return []
    a = G.a; minh = 4.0
    pts = []
    k = 3                                                       # local maxima in a 7x7 window
    pad = np.pad(a, k, constant_values=0)
    mx = np.max([pad[k + dy:k + dy + a.shape[0], k + dx:k + dx + a.shape[1]] for dy in range(-k, k + 1) for dx in range(-k, k + 1)], 0)
    rr, cc = np.nonzero((a >= mx) & (a > minh))
    X = G.x0 + (cc + 0.5) * G.res; Y = G.y0 - (rr + 0.5) * G.res
    return [(x, y, float(a[r, c]), "auto") for x, y, r, c in zip(X, Y, rr, cc)]


def _from_osm(ctx, rng, bbox):
    osm = ctx.osm()
    if not osm:
        return [], []
    trees, forests = [], []
    for p in osm["points"]:
        if p["kind"] == "tree":
            lt = p["tags"].get("leaf_type", "")
            trees.append((p["pt"][0], p["pt"][1], None, "conifer" if lt == "needleleaved" else "auto"))
    for ln in osm["lines"]:
        if ln["kind"] == "tree_row":
            P = np.array(ln["pts"]); d = np.r_[0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
            for s in np.arange(rng.uniform(0, 4), d[-1], rng.uniform(7, 10)):
                trees.append((np.interp(s, d, P[:, 0]) + rng.normal(0, 0.5), np.interp(s, d, P[:, 1]) + rng.normal(0, 0.5), None, "auto"))
    for a in osm["areas"]:
        if a["kind"] in ("forest", "scrub", "orchard"):
            forests.append(a)
    return trees, forests


def _box(a, k):
    c = np.cumsum(np.cumsum(np.pad(a, ((k + 1, k), (k + 1, k)), mode="edge"), 0), 1)
    return (c[2 * k + 1:, 2 * k + 1:] - c[:-2 * k - 1, 2 * k + 1:] - c[2 * k + 1:, :-2 * k - 1] + c[:-2 * k - 1, :-2 * k - 1]) / (2 * k + 1) ** 2


def _from_aerial(ctx, road, rng, maxd):
    """Tree crowns in the orthophoto: rough texture (branches, leaves, shadows) that is darker than the
    surrounding fields, in blobs at least ~3 m wide (thin crop rows and field edges are rejected).
    Works for summer AND leafless winter photos; conservative on purpose."""
    import json
    aj = ctx.build / "aerial.json"
    if not aj.exists():
        return []
    A = json.loads(aj.read_text()); T = A["tile_m"]
    out = []
    bx = (road.P[:, 0].min() - maxd, road.P[:, 1].min() - maxd, road.P[:, 0].max() + maxd, road.P[:, 1].max() + maxd)
    sp = max(4.5, 6.5 / max(ctx.cfg["detail"]["tree_density"], 0.2))
    for ix, iy in A["tiles"]:
        x0, y0 = ix * T, iy * T
        if x0 + T < bx[0] or x0 > bx[2] or y0 + T < bx[1] or y0 > bx[3]:
            continue
        f = ctx.build / "aerial" / f"t_{ix}_{iy}.jpg"
        im = bpy.data.images.load(str(f), check_existing=False)
        n = int(T / 0.5)                                       # analyse at 0.5 m/px
        if im.size[0] != n:
            im.scale(n, n)
        px = np.empty(n * n * 4, np.float32); im.pixels.foreach_get(px); bpy.data.images.remove(im)
        lum = px.reshape(n, n, 4)[..., :3].mean(2)            # row 0 = south (Blender)
        m = _box(lum, 3); sd = np.sqrt(np.maximum(_box(lum * lum, 3) - m * m, 0))
        dark = _box(lum, 6) < np.median(lum) - 0.03
        mask = _box(((sd > 0.045) & dark).astype(np.float32), 3) > 0.6
        X, Y = np.meshgrid(x0 + np.arange(sp / 2, T, sp), y0 + np.arange(sp / 2, T, sp))
        X = X.ravel() + rng.uniform(-sp / 3, sp / 3, X.size); Y = Y.ravel() + rng.uniform(-sp / 3, sp / 3, Y.size)
        c = np.clip(((X - x0) / 0.5).astype(int), 0, n - 1); r = np.clip(((Y - y0) / 0.5).astype(int), 0, n - 1)
        sel = mask[r, c]
        out += [(x, y, None, "auto") for x, y in zip(X[sel], Y[sel])]
    return out


def _grass_cards(ctx, road, coll, rng):
    m = mat_tex("grass_card", ctx.tex("grass_atlas.png"), alpha=True, lod=(0, 110), shadow=0, kind="grass",
                vars={"ksAmbient": 0.28, "ksDiffuse": 0.34, "ksSpecular": 0.0})
    village = np.array([bool(v) for v in ctx.section_values("village", False)])
    walk = ctx.section_values("sidewalk", None)
    sh = float(ctx.cfg["road"]["shoulder_m"])
    V, F, UV = [], [], []
    dens = 1.4 * ctx.level
    n = 0
    for i in range(0, road.n):
        if village[i]:
            continue
        for side in (1, -1):
            if walk[i] in ("both", "left" if side > 0 else "right"):
                continue
            for _ in range(rng.poisson(dens)):
                H = road.HL[i] if side > 0 else road.HR[i]
                lat = side * (H + sh + rng.uniform(0.3, 4.5))
                p = road.P[i] + road.N[i] * lat + road.T[i] * rng.uniform(-0.5, 0.5)
                z = float(ctx.ground_z([p[0]], [p[1]])[0]) - 0.05
                sz = rng.uniform(0.5, 1.0); hgt = sz * rng.uniform(0.45, 0.8)
                row = rng.integers(4); v0, v1 = 1 - (row + 1) / 4, 1 - row / 4
                ang = rng.uniform(0, math.pi)
                for a in (ang, ang + math.pi / 2):
                    dx, dy = math.cos(a) * sz / 2, math.sin(a) * sz / 2
                    b = len(V)
                    V += [(p[0] - dx, p[1] - dy, z), (p[0] + dx, p[1] + dy, z), (p[0] + dx, p[1] + dy, z + hgt), (p[0] - dx, p[1] - dy, z + hgt)]
                    F.append([b, b + 1, b + 2, b + 3]); UV += [(0, v0), (1, v0), (1, v1), (0, v1)]
                n += 1
        if len(V) > 200_000:
            mesh(f"grass_cards_{len(coll.objects)}", V, F, coll, uv=UV, mats=[m]); V, F, UV = [], [], []
    if V:
        mesh(f"grass_cards_{len(coll.objects)}", V, F, coll, uv=UV, mats=[m])
    return n


def _impostors(ctx, coll, pts, rng):
    if not pts:
        return 0
    m = mat_tex("imp_forest", ctx.tex("imp_forest.png"), alpha=True, lod=(0, 3500), shadow=0, kind="tree_far",
                vars={"ksAmbient": 0.24, "ksDiffuse": 0.30})
    V, F, UV = [], [], []
    for x, y in pts:
        z = float(ctx.ground_z([x], [y])[0]) - 0.3; h = rng.uniform(12, 22); w = h * rng.uniform(0.6, 0.8)
        a = rng.uniform(0, math.pi); u0 = rng.integers(2) * 0.5
        for aa in (a, a + math.pi / 2):
            dx, dy = math.cos(aa) * w / 2, math.sin(aa) * w / 2
            b = len(V)
            V += [(x - dx, y - dy, z), (x + dx, y + dy, z), (x + dx, y + dy, z + h), (x - dx, y - dy, z + h)]
            F.append([b, b + 1, b + 2, b + 3]); UV += [(u0, 0), (u0 + 0.5, 0), (u0 + 0.5, 1), (u0, 1)]
    mesh("forest_impostors", V, F, coll, uv=UV, mats=[m])
    return len(pts)


def run(ctx, opts):
    road = ctx.need_road()
    coll = collection(COLL, clear=True)
    det = ctx.cfg["detail"]
    if det.get("trees", "auto") == "none":
        return {"trees": 0, "grass_cards": _grass_cards(ctx, road, coll, ctx.rng) if det.get("grass_cards") else 0}
    rng = ctx.rng
    maxd = float(det["trees_max_dist_m"]); near_band = 100.0
    bbox = (road.P[:, 0].min() - maxd, road.P[:, 1].min() - maxd, road.P[:, 0].max() + maxd, road.P[:, 1].max() + maxd)
    occ, meta = _occupancy(ctx, road, bbox)
    cands = _from_canopy(ctx, road, maxd)
    src = {"canopy": len(cands)}
    osm_trees, forests = _from_osm(ctx, rng, bbox)
    cands += osm_trees; src["osm"] = len(osm_trees)
    if not cands or det.get("trees") == "aerial" or (ctx.grid("canopy") is None):
        ae = _from_aerial(ctx, road, rng, min(maxd, 250))
        cands += ae; src["aerial"] = len(ae)
    # forests: fill polygons (near the road with real trees, further away with impostors)
    imp_pts = []
    for fa in forests:
        P = np.array(fa["outer"])
        if len(P) < 3:
            continue
        x0, y0 = P.min(0); x1, y1 = P.max(0)
        if x1 < bbox[0] or x0 > bbox[2] or y1 < bbox[1] or y0 > bbox[3]:
            continue
        sp = 9.0 / max(det["tree_density"], 0.2)
        X, Y = np.meshgrid(np.arange(x0, x1, sp), np.arange(y0, y1, sp))
        X = X.ravel() + rng.uniform(-sp / 2, sp / 2, X.size); Y = Y.ravel() + rng.uniform(-sp / 2, sp / 2, Y.size)
        ins = points_in_poly(X, Y, P)
        X, Y = X[ins], Y[ins]
        if not len(X):
            continue
        I, LAT, D = road.nearest_many(X, Y)
        kind = "conifer" if fa["tags"].get("leaf_type") == "needleleaved" else "auto"
        for x, y, d in zip(X, Y, D):
            if d < 140:
                cands.append((x, y, None, kind if fa["kind"] != "orchard" else "orchard"))
            elif d < 3000:
                imp_pts.append((x, y))
    # avenues: sections {trees: left|right|both, tree_spacing_m: 12, tree_offset_m: 2.5, tree_species: oak}
    avenue = []
    for sec in ctx.cfg.get("sections", []):
        if not sec.get("trees"):
            continue
        a, b = road.index_at(float(sec["from_m"])), road.index_at(float(sec["to_m"]))
        spc = float(sec.get("tree_spacing_m", 12)); off = float(sec.get("tree_offset_m", 2.5))
        sides = {"left": (1,), "right": (-1,), "both": (1, -1)}[sec["trees"]]
        sp_name = sec.get("tree_species")
        for side in sides:
            for i in range(a + int(rng.uniform(0, spc)), b, int(spc)):
                H = road.HL[i] if side > 0 else road.HR[i]
                q = road.P[i] + road.N[i] * side * (H + float(ctx.cfg["road"]["shoulder_m"]) + off + rng.normal(0, 0.3))
                avenue.append((q[0], q[1], None, "avenue:" + (sp_name or "")))
    cands = avenue + cands
    src["avenue"] = len(avenue)
    if not cands:
        log("no tree sources found (no canopy data, no OSM, no aerial)")
    # de-duplicate (min spacing 4 m), keep off road + buildings
    C = np.array([(c[0], c[1]) for c in cands]) if cands else np.zeros((0, 2))
    keep = _free(occ, meta, C[:, 0], C[:, 1]) if len(C) else np.zeros(0, bool)
    for k, c in enumerate(cands):
        if c[3].startswith("avenue"):
            keep[k] = True
    order = rng.permutation(len(C)); taken = {}; final = []
    for k in order:
        if not keep[k]:
            continue
        key = (int(C[k, 0] // 4), int(C[k, 1] // 4))
        if key in taken:
            continue
        taken[key] = 1; final.append(cands[k])
    I, LAT, D = road.nearest_many(np.array([c[0] for c in final]), np.array([c[1] for c in final])) if final else ([], [], [])
    if len(final):
        order = np.argsort(D); final = [final[k] for k in order]; D = np.asarray(D)[order]   # road-side trees first (budget)
    species = ctx.kit["vegetation"].get("species", ["lime", "oak"])
    cshare = det.get("conifer_share", "auto")
    cshare = float(ctx.kit["vegetation"].get("conifer_share", 0.25)) if cshare == "auto" else float(cshare)
    if any(s in CONIF_NAMES for s in species):
        cshare = max(cshare, 0.3)
    dec = [n for s in species for n in DECID.get(s, [])] or ["tree_lime_a", "tree_oak_a"]
    budget_near = int(600 * ctx.level); budget_far = int(3500 * ctx.level)
    tri_budget = float(ctx.cfg["budget"]["max_tris_million"]) * 1e6 * 0.5      # vegetation gets half the budget
    tri_used = 0.0
    tri_cache = {}

    def tris(o):
        if o.name not in tri_cache:
            o.data.calc_loop_triangles(); tri_cache[o.name] = len(o.data.loop_triangles)
        return tri_cache[o.name]
    nn = nf = nc = 0
    tcoll = collection("TF_Trees", clear=True, parent=coll)
    for (x, y, hgt, kind), d in zip(final, D):
        dec_av = None
        if d > maxd:
            imp_pts.append((x, y)); continue
        z = float(ctx.ground_z([x], [y])[0]) - 0.15
        conifer = kind == "conifer" or (kind == "auto" and rng.random() < cshare)
        if kind.startswith("avenue"):
            spn = kind.split(":", 1)[1]
            kind = "auto"; conifer = spn in CONIF_NAMES
            if spn and spn in DECID:
                dec_av = DECID[spn]
        rot = rng.uniform(0, 2 * math.pi)
        if tri_used > tri_budget:
            imp_pts.append((x, y)); continue
        if conifer:
            base = CONIF[rng.integers(len(CONIF))]; src_o = lib(base); tri_used += tris(src_o)
            s = (hgt / src_o.dimensions.z) if hgt else rng.uniform(0.8, 1.2)
            instance(src_o, f"conifer_{nc}", (x, y, z), tcoll, rot_z=rot, scale=float(np.clip(s, 0.5, 1.8))); nc += 1
            continue
        pool = dec_av or dec
        base = pool[rng.integers(len(pool))] if kind != "orchard" else "tree_oak_b"
        far_o = lib(base + "_far")
        s = (hgt / far_o.dimensions.z) if hgt else rng.uniform(0.75, 1.2)
        if kind == "orchard":
            s *= 0.5
        s = float(np.clip(s, 0.35, 1.8))
        if d < near_band and nn < budget_near:
            no = lib(base + "_near"); instance(no, f"tree_near_{nn}", (x, y, z), tcoll, rot_z=rot, scale=s); nn += 1
            tri_used += tris(no)
        if nf < budget_far:
            instance(far_o, f"tree_far_{nf}", (x, y, z), tcoll, rot_z=rot, scale=s); nf += 1; tri_used += tris(far_o)
        else:
            imp_pts.append((x, y))
    if len(imp_pts) > 20000 * ctx.level:
        sel = rng.choice(len(imp_pts), int(20000 * ctx.level), replace=False); imp_pts = [imp_pts[i] for i in sel]
    ni = _impostors(ctx, coll, imp_pts, rng)
    ng = _grass_cards(ctx, road, coll, rng) if det.get("grass_cards") else 0
    res = {"sources": src, "tris_million": round(tri_used / 1e6, 2), "near_trees": nn, "far_trees": nf, "conifers": nc, "impostors": ni, "grass_cards": ng}
    log(f"vegetation: {res}")
    return res
