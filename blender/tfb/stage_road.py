"""Stage 'road': builds the driving surface from the user's traced curves (collection TF_Trace).

centre line (middle of the traced EdgeLeft/EdgeRight - recommended - or the Centerline curve) -> stations every metre ->
widths (traced edges / sections width_m / road.width_m) -> heights (laser road surface if present, else DEM),
smoothed, with crossfall -> asphalt + shoulders (physics) + painted markings (country kit + sections) ->
terrain carved under the road (build/ground.npy) -> terrain rebuilt.
Writes build/road.npz (used by every later stage) and build/road_centerline.json."""
import json
import math

import bpy
import numpy as np
from mathutils.kdtree import KDTree

from . import stage_terrain
from .common import collection, flip_down_faces, grid_faces, log, mat_tex, mesh, smoothstep

COLL = "TF_Road"
STEP = 1.0


# ------------------------------------------------------------------ curves
def _curves(prefix):
    out = []
    dg = bpy.context.evaluated_depsgraph_get()
    for o in bpy.data.objects:
        if o.type != "CURVE" or not o.name.startswith(prefix):
            continue
        npts = sum(len(s.bezier_points) + len(s.points) for s in o.data.splines)
        if npts < 2:
            continue
        ev = o.evaluated_get(dg); m = ev.to_mesh()
        P = np.array([o.matrix_world @ v.co for v in m.vertices]); ev.to_mesh_clear()
        cyc = bool(o.data.splines and o.data.splines[0].use_cyclic_u)
        if len(P) >= 2:
            out.append((P, cyc))
    return out


def _resample(P, step, cyclic):
    if cyclic:
        P = np.r_[P, P[:1]]
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P[:, :2], axis=0), axis=1))]
    keep = np.r_[True, np.diff(d) > 1e-6]; P, d = P[keep], d[keep]
    L = d[-1]; n = max(2, int(L / step))
    s = np.linspace(0, L, n + 1)[:-1] if cyclic else np.linspace(0, L, n + 1)
    return np.c_[[np.interp(s, d, P[:, k]) for k in range(P.shape[1])]].T, L


def _smooth(a, win, cyclic, passes=2):
    k = max(1, int(win / STEP / 2))
    for _ in range(passes):
        ext = np.r_[a[-k:], a, a[:k]] if cyclic else np.r_[np.repeat(a[:1], k, 0), a, np.repeat(a[-1:], k, 0)]
        ker = np.ones(2 * k + 1) / (2 * k + 1)
        a = np.apply_along_axis(lambda c: np.convolve(c, ker, mode="valid"), 0, ext) if ext.ndim > 1 else np.convolve(ext, ker, mode="valid")
    return a


def _edge_kd(prefix):
    pts = []
    for P, cyc in _curves(prefix):
        P2, _ = _resample(P[:, :2], 0.5, cyc)
        pts += P2.tolist()
    if not pts:
        return None, None
    kd = KDTree(len(pts))
    for i, p in enumerate(pts):
        kd.insert((p[0], p[1], 0), i)
    kd.balance()
    return kd, np.array(pts)


def centreline(ctx):
    """Edges first: if EdgeLeft AND EdgeRight are traced, the centre is their middle (most accurate, widths come
    for free). Otherwise the Centerline curve is used."""
    L, R = _curves("EdgeLeft"), _curves("EdgeRight")
    cl = _curves("Centerline")
    if L and R:
        (PL, cl_), (PR, cr_) = max(L, key=lambda c: len(c[0])), max(R, key=lambda c: len(c[0]))
        PL, _ = _resample(PL[:, :2], 0.5, cl_); kd, PRr = _edge_kd("EdgeRight")
        near = np.array([PRr[kd.find((p[0], p[1], 0))[1]] for p in PL])
        mids = (PL + near) / 2
        # sanity: the right edge must lie to the right of the left edge's direction of travel
        Tl = np.gradient(PL, axis=0)
        cross = Tl[:, 0] * (near - PL)[:, 1] - Tl[:, 1] * (near - PL)[:, 0]
        if np.median(cross) > 0:
            raise RuntimeError("EdgeLeft lies on the RIGHT side of its drawing direction (or EdgeLeft/EdgeRight are swapped). "
                               "Draw both edges in driving direction: EdgeLeft = left edge, EdgeRight = right edge.")
        P, cyc = mids, cl_ and cr_
        src = "EdgeLeft/EdgeRight"
    elif cl:
        P, cyc = max(cl, key=lambda c: len(c[0]))
        src = "Centerline"
    else:
        raise RuntimeError("Nothing traced yet. Draw 'EdgeLeft' + 'EdgeRight' (recommended) or the 'Centerline' curve in TF_Trace - see docs/tracing.md")
    P = P[:, :2]
    if not cyc and np.hypot(*(P[0] - P[-1])) < 15 and len(P) > 10:
        cyc = True
    if ctx.opts.get("reverse"):
        P = P[::-1]
    P, L = _resample(P, STEP, cyc)
    P = _smooth(P, 5.0, cyc, passes=1)
    P, L = _resample(P, STEP, cyc)
    return P, cyc, L, src


def _measure_width(P, T, NRM, side, H):
    kd, _ = _edge_kd("EdgeLeft" if side > 0 else "EdgeRight")
    if kd is None:
        return H, 0
    meas = np.full(len(P), np.nan)
    for i in range(len(P)):
        for co, _, d in kd.find_n((P[i, 0], P[i, 1], 0), 8):
            v = np.array(co[:2]) - P[i]
            lat = side * float(v @ NRM[i]); along = abs(float(v @ T[i]))
            if 0.8 < lat < 15 and along < 2.0:
                meas[i] = lat
                break
    got = ~np.isnan(meas)
    return meas, int(got.sum())


# ------------------------------------------------------------------ main
def run(ctx, opts):
    cfg, kit = ctx.cfg, ctx.kit
    rc = cfg["road"]
    P, cyc, Ltot, src = centreline(ctx)
    n = len(P)
    T = np.gradient(P, axis=0)
    if cyc:
        T[0] = P[1] - P[-1]; T[-1] = P[0] - P[-2]
    T /= np.linalg.norm(T, axis=1, keepdims=True)
    NRM = np.c_[-T[:, 1], T[:, 0]]                                   # left
    S = np.arange(n) * STEP
    log(f"road from {src}: {Ltot:.0f} m, {'circuit' if cyc else 'point to point'}")

    # widths
    W = np.full(n, float(rc["width_m"]))
    for s in cfg.get("sections", []):
        if "width_m" in s:
            a, b = np.searchsorted(S, s["from_m"]), np.searchsorted(S, s["to_m"])
            W[a:b + 1] = float(s["width_m"])
    W = _smooth(W, 30, cyc)
    HL, HR = W / 2, W / 2
    traced = {}
    for side in (1, -1):
        H = HL if side > 0 else HR
        meas, cnt = _measure_width(P, T, NRM, side, H)
        if cnt:
            got = ~np.isnan(meas)
            filled = _smooth(np.where(got, meas, H), 6, cyc)
            w8 = _smooth(got.astype(float), 15, cyc)
            H[:] = filled * w8 + H * (1 - w8)
        traced["left" if side > 0 else "right"] = cnt
    HL, HR = np.clip(HL, 1.0, 15.0), np.clip(HR, 1.0, 15.0)

    # heights
    dem = ctx.grid("dem")
    rd = ctx.grid("road_dem")
    if dem is None:
        raise RuntimeError("no terrain - run: tf data <project>")
    probe = np.linspace(-1, 1, 7)
    OX = (-HR[:, None] + (HL + HR)[:, None] * (probe[None, :] + 1) / 2)
    X = P[:, 0:1] + NRM[:, 0:1] * OX; Y = P[:, 1:2] + NRM[:, 1:2] * OX
    Z = dem.sample(X.ravel(), Y.ravel()).reshape(X.shape)
    if rd is not None:
        Zr = rd.sample(X.ravel(), Y.ravel(), nan_outside=True).reshape(X.shape)
        Z = np.where(np.isfinite(Zr), Zr, Z)
    mo = OX.mean(1, keepdims=True); mz = Z.mean(1, keepdims=True)
    SL = ((OX - mo) * (Z - mz)).sum(1) / ((OX - mo) ** 2).sum(1)
    ZC = mz[:, 0] - SL * mo[:, 0]
    win = float(rc["smoothing_laser_m"] if rd is not None else rc["smoothing_m"])
    ZC = _smooth(ZC, win, cyc); SL = np.clip(_smooth(SL, max(win, 10), cyc), -rc["max_crossfall"], rc["max_crossfall"])

    # sidewalks replace the shoulder on that side (roadside stage builds kerb + walk)
    sw = [None] * n
    for s in cfg.get("sections", []):
        if s.get("sidewalk"):
            a, b = np.searchsorted(S, s["from_m"]), np.searchsorted(S, s["to_m"])
            for i in range(a, min(b + 1, n)):
                sw[i] = s["sidewalk"]
    no_sh_L = np.array([v in ("left", "both") for v in sw]); no_sh_R = np.array([v in ("right", "both") for v in sw])

    sh = float(rc["shoulder_m"])
    cols = np.linspace(0, 1, 5)
    OFFS = np.c_[-(HR + sh), -HR[:, None] + (HL + HR)[:, None] * cols[None, :], HL + sh]
    G = np.zeros((n, 7, 3))
    G[:, :, :2] = P[:, None, :] + OFFS[:, :, None] * NRM[:, None, :]
    G[:, :, 2] = ZC[:, None] + SL[:, None] * np.clip(OFFS, -HR[:, None], HL[:, None])
    G[:, 0, 2] -= 0.05; G[:, 6, 2] -= 0.05
    R = G[:, 1:6].copy()
    np.savez(ctx.build / "road.npz", P=P, T=T, NRM=NRM, ZC=ZC, SL=SL, HL=HL, HR=HR, S=S, cyclic=cyc, R=R, G=G)
    cl = np.c_[P, ZC][::5]
    (ctx.build / "road_centerline.json").write_text(json.dumps({"points": cl.round(2).tolist(), "length_m": Ltot, "cyclic": cyc}))
    ctx._road = None

    # meshes
    coll = collection(COLL, clear=True)
    surf = {"asphalt_new": "asphalt_new.jpg", "asphalt_old": "asphalt_old.jpg"}.get(rc["surface"], "asphalt_worn.jpg")
    m_as = mat_tex("asphalt", ctx.tex(surf), ctx.tex("asphalt_nm.jpg"), rough=0.75, lod=(0, 0), shadow=1, kind="road",
                   vars={"ksAmbient": 0.19, "ksDiffuse": 0.22, "ksSpecular": 0.10, "ksSpecularEXP": 35})
    m_sh = mat_tex("shoulder", ctx.tex("shoulder.jpg"), rough=0.95, lod=(0, 0), shadow=1, kind="shoulder")
    Gx = np.r_[G, G[:1]] if cyc else G
    Sx = np.r_[S, Ltot] if cyc else S
    OFFx = np.r_[OFFS, OFFS[:1]] if cyc else OFFS
    rows = len(Gx); per = int(rc["chunk_m"] / STEP); k = 1
    nroad = 0
    for s0 in range(0, rows - 1, per):
        s1 = min(s0 + per, rows - 1)
        sub = Gx[s0:s1 + 1]; nr = len(sub)

        def strip(name, c0, c1, mat, uvscale, face_ok=None):
            V = sub[:, c0:c1 + 1].reshape(-1, 3); nc = c1 - c0 + 1
            F = grid_faces(nr, nc)[:, ::-1]
            if face_ok is not None:
                F = F[face_ok[s0:s0 + nr - 1]]
                if len(F) == 0:
                    return None
            lv = F.ravel(); rr, cc = np.divmod(lv, nc)
            uv = np.c_[OFFx[s0 + rr, c0 + cc] / uvscale, Sx[s0 + rr] / uvscale]
            o = mesh(name, V, F, coll, uv=uv, mats=[mat])
            if flip_down_faces(o) > len(F) // 2:
                log(f"warning: {name} had downward faces (fixed)")
            return o

        strip(f"{k}ROAD", 1, 5, m_as, 4.0); nroad += 1
        okR = ~no_sh_R if cyc else ~no_sh_R[:-1]
        okL = ~no_sh_L if cyc else ~no_sh_L[:-1]
        if sh > 0.05:
            strip(f"{100 + 2 * k - 1}GRASS", 0, 1, m_sh, 3.0, okR)
            strip(f"{100 + 2 * k}GRASS", 5, 6, m_sh, 3.0, okL)
        k += 1

    mk = _markings(ctx, P, NRM, ZC, SL, HL, HR, S, cyc, Ltot, coll)
    swk = ctx.kit["sidewalk"]; walk = float(swk["width_m"]) + 0.15; kh = float(swk["kerb_height_m"])
    extL = np.where(no_sh_L, walk, sh); extR = np.where(no_sh_R, walk, sh)
    liftL = np.where(no_sh_L, kh - 0.06, -0.11); liftR = np.where(no_sh_R, kh - 0.06, -0.11)
    carve = _carve(ctx, P, T, NRM, ZC, SL, HL, HR, (extL, extR, liftL, liftR), cyc)
    ctx._grids = {}
    terr = stage_terrain.run(ctx, {})
    return {"length_m": round(Ltot), "cyclic": cyc, "source": src, "width_m": [round(float((HL + HR).min()), 1), round(float((HL + HR).max()), 1)],
            "traced_edges_m": traced, "height_source": "laser" if rd is not None else "dem", "road_chunks": nroad,
            "markings": mk, "carved_cells": carve, "terrain": terr}


# ------------------------------------------------------------------ markings
def _interp(S, A, s, cyc, L):
    if cyc:
        s = np.mod(s, L)
        return np.interp(s, np.r_[S, L], np.r_[A, A[:1]], period=None)
    return np.interp(s, S, A)


def _markings(ctx, P, NRM, ZC, SL, HL, HR, S, cyc, L, coll):
    kit = ctx.kit["markings"]; mode = ctx.cfg["road"]["markings"]
    n = len(P)
    sec_mode = ctx.section_values("markings", None) if ctx.road else [None] * n
    village = ctx.section_values("village", False) if ctx.road else [False] * n
    sec_mode = np.array([m or ("both" if mode == "kit" else mode) for m in sec_mode], dtype=object)
    village = np.array([bool(v) for v in village])
    paint = kit.get("paint", [0.82, 0.82, 0.8]); cpaint = kit.get("center_paint")
    m_w = mat_tex("markings", ctx.tex("markings.jpg"), rough=0.6, lod=(0, 600), shadow=0, kind="marking",
                  vars={"ksAmbient": 0.26, "ksDiffuse": 0.32, "ksSpecular": 0.06})
    mats = [m_w]
    if cpaint:
        from .common import mat_rgb
        mats.append(mat_rgb("markings_yellow", cpaint, lod=(0, 600), shadow=0, kind="marking"))
    lines = []   # (lateral fn(s), width, pattern, enabled mask per station, mat index)
    W = HL + HR
    edge, center = kit["edge"], kit["center"]
    ev, cv = kit.get("edge_village", {}), kit.get("center_village", {})
    for side in (1, -1):
        H = HL if side > 0 else HR
        en = np.isin(sec_mode, ["both", "edges"])
        pat_rural = edge.get("pattern", "solid"); pat_vil = ev.get("pattern", pat_rural)
        off = float(edge.get("offset", 0.25)); w = float(edge.get("width", 0.12))
        lat = side * (H - off - w / 2)
        for pat, sel in ((pat_rural, en & ~village), (pat_vil, en & village)):
            if pat != "none" and sel.any():
                lines.append((lat, w, pat, sel, 0))
    minw = float(center.get("min_road_width", 5.5))
    en = np.isin(sec_mode, ["both", "center"]) & (W >= minw)
    latc = (HL - HR) / 2
    for pat, sel in ((center.get("pattern", [3, 9]), en & ~village), (cv.get("pattern", center.get("pattern")), en & village)):
        if pat != "none" and sel.any():
            lines.append((latc, float(center.get("width", 0.12)), pat, sel, 1 if cpaint else 0))
    V, F, UV, FM = [], [], [], []
    total = 0.0
    for lat, w, pat, sel, mi in lines:
        runs = _runs(sel, S, cyc, L)
        for a, b in runs:
            if pat == "solid":
                dashes = [(a, b)]
            else:
                ln, gp = float(pat[0]), float(pat[1]); per = ln + gp
                k0 = math.floor(a / per)
                dashes = [(max(a, k * per), min(b, k * per + ln)) for k in range(k0, int(b / per) + 1) if min(b, k * per + ln) - max(a, k * per) > 0.3]
            for d0, d1 in dashes:
                ss = np.r_[np.arange(d0, d1, 1.0), d1]
                px = _interp(S, P[:, 0], ss, cyc, L); py = _interp(S, P[:, 1], ss, cyc, L)
                nx = _interp(S, NRM[:, 0], ss, cyc, L); ny = _interp(S, NRM[:, 1], ss, cyc, L)
                nn = np.hypot(nx, ny); nx /= nn; ny /= nn
                la = _interp(S, lat, ss, cyc, L) if isinstance(lat, np.ndarray) else np.full(len(ss), lat)
                zc = _interp(S, ZC, ss, cyc, L); sl = _interp(S, SL, ss, cyc, L)
                base = len(V)
                for j in range(len(ss)):
                    for o in (-w / 2, w / 2):
                        lo = la[j] + o
                        V.append((px[j] + nx[j] * lo, py[j] + ny[j] * lo, zc[j] + sl[j] * lo + 0.012))
                for j in range(len(ss) - 1):
                    a0 = base + 2 * j
                    F.append([a0, a0 + 1, a0 + 3, a0 + 2]); FM.append(mi)
                    UV += [(0, ss[j] / 2), (1, ss[j] / 2), (1, ss[j + 1] / 2), (0, ss[j + 1] / 2)]
                total += d1 - d0
    if V:
        o = mesh("markings", V, F, coll, uv=UV, mats=mats, face_mat=FM)
        flip_down_faces(o)
        # face order above was built assuming left = +offset; make sure all point up
    return {"lines": len(lines), "painted_m": round(total)}


def _runs(sel, S, cyc, L):
    out = []; i = 0; n = len(sel)
    while i < n:
        if sel[i]:
            j = i
            while j + 1 < n and sel[j + 1]:
                j += 1
            out.append((S[i], S[j] + (1.0 if (j == n - 1 and cyc) else 0.0)))
            i = j + 1
        else:
            i += 1
    return out


# ------------------------------------------------------------------ terrain carve
def _carve(ctx, P, T, NRM, ZC, SL, HL, HR, ext, cyc):
    """Terrain under the road: below the asphalt by terrain_sink_m, meets the outer edge of shoulder / sidewalk,
    then blends into the DEM over terrain_blend_m (creates natural cuts and embankments)."""
    extL, extR, liftL, liftR = ext
    dem = ctx.grid("dem")
    rc = ctx.cfg["road"]
    sink, blend = float(rc["terrain_sink_m"]), float(rc["terrain_blend_m"])
    g = dem.a.copy(); res = dem.res
    reach = float(max(HL.max(), HR.max()) + max(extL.max(), extR.max()) + blend + 1)
    cand = np.zeros(g.shape, bool)
    rpx = int(math.ceil(reach / res))
    for x, y in P[::2]:
        c = int((x - dem.x0) / res); r = int((dem.y0 - y) / res)
        cand[max(r - rpx, 0):r + rpx + 1, max(c - rpx, 0):c + rpx + 1] = True
    rr, cc = np.nonzero(cand)
    X = dem.x0 + (cc + 0.5) * res; Y = dem.y0 - (rr + 0.5) * res
    kd = KDTree(len(P))
    for i, (x, y) in enumerate(P):
        kd.insert((x, y, 0), i)
    kd.balance()
    n = len(P); changed = 0
    for k in range(len(X)):
        co, i, d = kd.find((X[k], Y[k], 0))
        if d > reach:
            continue
        vx, vy = X[k] - P[i, 0], Y[k] - P[i, 1]
        along = vx * T[i, 0] + vy * T[i, 1]
        if not cyc and (i in (0, n - 1)) and abs(along) > 1.0:
            continue
        lat = vx * NRM[i, 0] + vy * NRM[i, 1]
        H = HL[i] if lat > 0 else HR[i]
        sh = extL[i] if lat > 0 else extR[i]; lift = liftL[i] if lat > 0 else liftR[i]
        edge_z = ZC[i] + SL[i] * (H if lat > 0 else -H)
        al = abs(lat)
        if al <= H:
            z = ZC[i] + SL[i] * lat - sink
        elif al <= H + sh:
            t2 = min(1.0, (al - H) / 0.3) if lift > 0 else (al - H) / max(sh, 1e-3)
            z = (edge_z - sink) * (1 - t2) + (edge_z + lift) * t2
        else:
            t = float(smoothstep((al - H - sh) / blend))
            z = (1 - t) * (edge_z + lift) + t * g[rr[k], cc[k]]
        g[rr[k], cc[k]] = z
        changed += 1
    np.save(ctx.build / "ground.npy", g)
    (ctx.build / "ground.json").write_text((ctx.build / "dem.json").read_text())
    return changed
