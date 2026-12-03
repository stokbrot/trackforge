"""Stage 'props': street furniture. Sources: OpenStreetMap points/lines near the road + track.yaml sections + country kit.
  street lamps (OSM highway=street_lamp, else every street_lamp.spacing_m in village sections) -> night lights
  bus stops (OSM) -> shelter + sign;   traffic signs (OSM traffic_sign / maxspeed, sections speed_limit)
  town signs at the start/end of every village section (kit town_sign, section 'name' or track.city)
  utility poles + wires (OSM power=pole / minor_line);  fences, hedges, walls (OSM barrier=*)
Light positions go to build/lights.json for the CSP night lighting written by the export stage."""
import json
import math
import re

import bpy
import numpy as np

from .common import LIB_COLL, collection, instance, lib, log, mat_rgb, mat_tex, mesh, polyline_dist

COLL = "TF_Props"
NEAR = 60.0             # only things within this distance of the road


def _box(V, F, c, ax, ay, sx, sy, z0, z1):
    """Box with centre c (x,y), axes ax/ay (unit 2D), half sizes sx/sy, from z0 to z1."""
    b = len(V)
    for z in (z0, z1):
        for u, v in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            V.append((c[0] + ax[0] * sx * u + ay[0] * sy * v, c[1] + ax[1] * sx * u + ay[1] * sy * v, z))
    F += [[b + j, b + (j + 1) % 4, b + 4 + (j + 1) % 4, b + 4 + j] for j in range(4)] + [[b + 4, b + 5, b + 6, b + 7]]


def _cyl(V, F, c, r, z0, z1, n=8):
    b = len(V)
    for z in (z0, z1):
        for k in range(n):
            a = 2 * math.pi * k / n; V.append((c[0] + r * math.cos(a), c[1] + r * math.sin(a), z))
    F += [[b + k, b + (k + 1) % n, b + n + (k + 1) % n, b + n + k] for k in range(n)] + [[b + n + k for k in range(n)]]


def _lamp_model(ctx):
    """A simple modern street lamp (pole + arm + head), built once into the hidden library collection."""
    o = bpy.data.objects.get("tf_lamp")
    if o:
        return o
    h = float(ctx.kit["street_lamp"].get("height_m", 7.5))
    V, F, FM = [], [], []
    _cyl(V, F, (0, 0), 0.07, 0, h, 8); FM += [0] * (len(F) - len(FM))
    _box(V, F, (0.55, 0), (1, 0), (0, 1), 0.6, 0.03, h - 0.06, h); FM += [0] * (len(F) - len(FM))
    _box(V, F, (1.15, 0), (1, 0), (0, 1), 0.32, 0.13, h - 0.16, h - 0.02); FM += [0] * (len(F) - len(FM))
    _box(V, F, (1.15, 0), (1, 0), (0, 1), 0.27, 0.10, h - 0.17, h - 0.16); FM += [1] * (len(F) - len(FM))
    m0 = mat_rgb("lamp_pole", (0.35, 0.37, 0.38), lod=(0, 600), shadow=1, kind="prop", vars={"ksSpecular": 0.2})
    m1 = mat_rgb("lamp_glass", (0.85, 0.85, 0.80), lod=(0, 600), shadow=0, kind="lamp_glass")
    o = mesh("tf_lamp", V, F, collection(LIB_COLL, hidden=True), mats=[m0, m1], face_mat=FM)
    o["head"] = [1.15, 0.0, h - 0.2]
    return o


def _pole_model():
    o = bpy.data.objects.get("tf_utility_pole")
    if o:
        return o
    V, F = [], []
    _cyl(V, F, (0, 0), 0.12, -0.5, 8.5, 7); _box(V, F, (0, 0), (1, 0), (0, 1), 0.8, 0.05, 8.0, 8.12)
    m = mat_tex("wood_pole", bpy.path.abspath(str(_tex("wood_fence_dark.png"))), lod=(0, 700), shadow=1, kind="prop")
    return mesh("tf_utility_pole", V, F, collection(LIB_COLL, hidden=True), mats=[m])


def _tex(name):
    from .common import REPO
    return REPO / "assets" / "textures" / name


def _text_mesh(txt, size, coll, name, mat):
    cu = bpy.data.curves.new(name, "FONT"); cu.body = txt; cu.size = size; cu.align_x = "CENTER"; cu.align_y = "CENTER"
    tmp = bpy.data.objects.new(name, cu); coll.objects.link(tmp)
    dg = bpy.context.evaluated_depsgraph_get(); me = bpy.data.meshes.new_from_object(tmp.evaluated_get(dg))
    bpy.data.objects.remove(tmp); bpy.data.curves.remove(cu)
    me.materials.append(mat)
    return me


def _sign(ctx, coll, kind, value, pos, facing, k):
    """kind: speed | town | give_way | stop. facing = unit 2D vector the sign face points to."""
    red = mat_rgb("sign_red", (0.65, 0.05, 0.05), lod=(0, 350), shadow=1, kind="sign")
    white = mat_rgb("sign_white", (0.85, 0.85, 0.85), lod=(0, 350), shadow=1, kind="sign")
    black = mat_rgb("sign_black", (0.03, 0.03, 0.03), lod=(0, 250), shadow=0, kind="sign")
    grey = mat_rgb("sign_back", (0.45, 0.46, 0.47), lod=(0, 350), shadow=1, kind="sign")
    tk = ctx.kit["town_sign"]
    yellow = mat_rgb("sign_town", tk.get("color", (0.95, 0.8, 0.1)), lod=(0, 350), shadow=1, kind="sign")
    z0 = float(ctx.ground_z([pos[0]], [pos[1]])[0]) - 0.3
    V, F, FM = [], [], []
    _cyl(V, F, pos, 0.03, z0, z0 + 2.6, 6); FM += [3] * (len(F) - len(FM))
    fx, fy = facing; ax = (-fy, fx)
    zc = z0 + 2.3 + (0.0 if kind != "town" else 0.0)
    cx, cy = pos[0] + fx * 0.04, pos[1] + fy * 0.04

    def disc(rad, n, off, mi, rot=0.0):
        b = len(V)
        for j in range(n):
            a = 2 * math.pi * j / n + rot
            V.append((cx + fx * off + ax[0] * rad * math.cos(a), cy + fy * off + ax[1] * rad * math.cos(a), zc + rad * math.sin(a)))
        F.append(list(range(b, b + n))); FM.append(mi)               # front: counter-clockwise seen from 'facing'
        F.append(list(range(b, b + n))[::-1]); FM.append(4)         # back side, grey

    def rect(w, h, off, mi):
        b = len(V)
        for u, v in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            V.append((cx + fx * off + ax[0] * w * u, cy + fy * off + ax[1] * w * u, zc + h * v))
        F.append([b, b + 1, b + 2, b + 3]); FM.append(mi); F.append([b + 3, b + 2, b + 1, b]); FM.append(4)
    text = None
    if kind == "speed":
        disc(0.32, 24, 0.0, 0); disc(0.25, 24, 0.004, 1); text = (str(value), 0.26)
    elif kind == "give_way":
        disc(0.45, 3, 0.0, 0, rot=-math.pi / 2); disc(0.33, 3, 0.004, 1, rot=-math.pi / 2)
    elif kind == "stop":
        disc(0.32, 8, 0.0, 0, rot=math.pi / 8); text = ("STOP", 0.16)
    elif kind == "town":
        zc = z0 + 2.0; rect(0.75, 0.38, 0.0, 5); text = (str(value)[:18], 0.16 if len(str(value)) < 11 else 0.11)
    o = mesh(f"sign_{k}", V, F, coll, mats=[red, white, black, grey, grey, yellow], face_mat=FM)
    if text:
        me = _text_mesh(text[0], text[1], coll, f"signtxt_{k}", black if kind != "stop" else white)
        t = bpy.data.objects.new(f"signtxt_{k}", me); coll.objects.link(t)
        t.location = (cx + fx * 0.012, cy + fy * 0.012, zc)
        t.rotation_euler = (math.pi / 2, 0, math.atan2(fy, fx) + math.pi / 2)
    return o


def features(ctx):
    """Objects Mapillary detected in street-level imagery (build/walk/features.json, written by `tf walk`)."""
    f = ctx.build / "walk" / "features.json"
    if not f.exists() or not ctx.cfg.get("walk", {}).get("use_features", True):
        return []
    return json.loads(f.read_text(encoding="utf-8")).get("features", [])


def lamps(ctx, coll, road):
    osm = ctx.osm() or {"points": []}
    pts = [p["pt"] for p in osm["points"] if p["kind"] == "street_lamp"]
    for f in features(ctx):                                     # Mapillary street lights not yet in OSM
        if f["value"] == "object--street-light" and all(math.dist((f["x"], f["y"]), q) > 10 for q in pts):
            pts.append([f["x"], f["y"]])
    village = np.array([bool(v) for v in ctx.section_values("village", False)])
    if not pts and village.any() and ctx.cfg["detail"].get("street_lamps") != "none":
        sp = int(ctx.kit["street_lamp"].get("spacing_m", 35))
        side = -1 if ctx.kit.get("driving_side", "right") == "right" else 1
        for i in range(0, road.n, sp):
            if village[i]:
                H = road.HL[i] if side > 0 else road.HR[i]
                pts.append(list(road.P[i] + road.N[i] * side * (H + 1.2)))
    src = _lamp_model(ctx); lights = []; n = 0
    for x, y in pts:
        i, lat, d = road.nearest(x, y)
        if d > NEAR:
            continue
        H = road.HL[i] if lat > 0 else road.HR[i]
        if abs(lat) < H + 0.6:                                    # mapped on the road -> move to the edge
            lat = math.copysign(H + 1.0, lat or 1); x, y = road.P[i] + road.N[i] * lat
        z = float(ctx.ground_z([x], [y])[0]) - 0.1
        to_road = -np.sign(lat) * road.N[i]
        ang = math.atan2(to_road[1], to_road[0])
        instance(src, f"lamp_{n}", (x, y, z), coll, rot_z=ang)
        hx, hy, hz = src["head"]; c, s = math.cos(ang), math.sin(ang)
        lights.append([x + c * hx - s * hy, y + s * hx + c * hy, z + hz]); n += 1
    (ctx.build / "lights.json").write_text(json.dumps({"lamps": lights}))
    return n


def bus_stops(ctx, coll, road):
    osm = ctx.osm()
    if not osm:
        return 0
    try:
        shelter = lib("bus_shelter")
    except KeyError:
        return 0
    n = 0; done = []
    for p in osm["points"]:
        if p["kind"] != "bus_stop":
            continue
        x, y = p["pt"]; i, lat, d = road.nearest(x, y)
        if d > 25 or any(math.dist((x, y), q) < 30 for q in done):
            continue
        side = 1 if lat > 0 else -1; H = road.HL[i] if side > 0 else road.HR[i]
        q = road.P[i] + road.N[i] * side * (H + 3.2)
        z = float(ctx.ground_z([q[0]], [q[1]])[0])
        ang = math.atan2(road.T[i, 1], road.T[i, 0]) + (math.pi if side < 0 else 0)
        if p["tags"].get("shelter", "yes") != "no":
            instance(shelter, f"bus_shelter_{n}", (q[0], q[1], z), coll, rot_z=ang)
        done.append((x, y)); n += 1
    return n


def signs(ctx, coll, road):
    rs = ctx.kit.get("driving_side", "right")
    side = -1 if rs == "right" else 1
    k = 0; out = {"speed": 0, "town": 0, "other": 0}

    def place(i, kind, val, opposite=False):
        nonlocal k
        sd = side * (-1 if opposite else 1); H = road.HL[i] if sd > 0 else road.HR[i]
        p = road.P[i] + road.N[i] * sd * (H + float(ctx.cfg["road"]["shoulder_m"]) + 0.6)
        facing = -road.T[i] if not opposite else road.T[i]
        _sign(ctx, coll, kind, val, p, facing, k); k += 1
    # village sections -> town signs (both directions) + speed limits
    for s in ctx.cfg.get("sections", []):
        if s.get("village"):
            a, b = road.index_at(float(s["from_m"])), road.index_at(float(s["to_m"]))
            name = s.get("name") or ctx.cfg["track"].get("city") or ctx.cfg["track"]["name"]
            place(a, "town", name); place(b, "town", name, opposite=True); out["town"] += 2
        if s.get("speed_limit"):
            a = road.index_at(float(s["from_m"])); place(a, "speed", int(s["speed_limit"])); out["speed"] += 1
    osm = ctx.osm()
    if osm and ctx.cfg["detail"].get("signs") != "none":
        for p in osm["points"]:
            if p["kind"] not in ("traffic_sign", "stop", "give_way"):
                continue
            x, y = p["pt"]; i, lat, d = road.nearest(x, y)
            if d > 20:
                continue
            ts = str(p["tags"].get("traffic_sign", "")) + ";" + str(p["tags"].get("maxspeed", ""))
            m = re.search(r"(?:274|maxspeed|R2-1)[-:\[]?(\d{2,3})|;(\d{2,3})$", ts)
            kind, val = (("speed", int(m.group(1) or m.group(2))) if m else
                         ("stop", None) if p["kind"] == "stop" or "206" in ts or "R1-1" in ts else
                         ("give_way", None) if p["kind"] == "give_way" or "205" in ts else (None, None))
            if not kind:
                continue
            fwd = p["tags"].get("direction", "forward") != "backward"
            place(i, kind, val, opposite=not fwd); out["speed" if kind == "speed" else "other"] += 1
    # Mapillary-detected signs (positions from many photos; skip ones already placed from sections/OSM nearby)
    placed = []
    for f in features(ctx):
        v = str(f.get("value") or "")
        m = re.match(r"regulatory--maximum-speed-limit-(\d{2,3})--", v)
        kind, val = (("speed", int(m.group(1))) if m else ("stop", None) if v.startswith("regulatory--stop--")
                     else ("give_way", None) if v.startswith("regulatory--yield--") else (None, None))
        if not kind or any(abs(f["station_m"] - s) < 25 for s in placed):
            continue
        i = road.index_at(f["station_m"])
        fd = f.get("faces")
        opposite = bool(fd) and (fd[0] * road.T[i, 0] + fd[1] * road.T[i, 1]) > 0   # face looks along driving direction -> for oncoming traffic
        place(i, kind, val, opposite=opposite); placed.append(f["station_m"]); out["speed" if kind == "speed" else "other"] += 1
        out["mapillary"] = out.get("mapillary", 0) + 1
    return out


def lines(ctx, coll, road):
    osm = ctx.osm()
    if not osm or ctx.cfg["detail"].get("fences_walls") == "none":
        return {}
    res = {"fence_m": 0, "hedge_m": 0, "wall_m": 0, "power_poles": 0}
    fence = lib("fence_metal_2m"); hedge = lib("hedge_4m")
    m_wall = mat_tex("stone_wall", str(_tex("stone_wall.jpg")), str(_tex("stone_wall_nm.jpg")), lod=(0, 600), shadow=1, kind="wall")
    WV, WF, WU = [], [], []
    n = 0
    for ln in osm["lines"]:
        P = np.array(ln["pts"], float)
        if len(P) < 2:
            continue
        I, LAT, D = road.nearest_many(P[:, 0], P[:, 1])
        if D.min() > NEAR:
            continue
        d = np.r_[0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
        kind = ln["kind"]
        if kind in ("fence", "hedge"):
            src, step = (fence, 2.0) if kind == "fence" else (hedge, 3.6)
            for s in np.arange(step / 2, d[-1], step):
                x, y = np.interp(s, d, P[:, 0]), np.interp(s, d, P[:, 1])
                i, lat, dd = road.nearest(x, y)
                if dd > NEAR or abs(lat) < max(road.HL[i], road.HR[i]) + 1.0:
                    continue
                j = min(np.searchsorted(d, s), len(P) - 1); t = P[j] - P[j - 1] if j else P[1] - P[0]
                instance(src, f"{kind}_{n}", (x, y, float(ctx.ground_z([x], [y])[0]) - 0.05), coll, rot_z=math.atan2(t[1], t[0])); n += 1
                res[f"{kind}_m"] += step
        elif kind in ("wall", "retaining_wall", "city_wall"):
            h = 1.6 if kind == "retaining_wall" else 1.2
            S = np.arange(0, d[-1] + 0.01, 1.0)
            X, Y = np.interp(S, d, P[:, 0]), np.interp(S, d, P[:, 1]); Z = ctx.ground_z(X, Y)
            tx, ty = np.gradient(X), np.gradient(Y); nn_ = np.hypot(tx, ty) + 1e-9; nx, ny = -ty / nn_ * 0.15, tx / nn_ * 0.15
            b = len(WV)
            for x, y, z, ox, oy in zip(X, Y, Z, nx, ny):
                WV += [(x + ox, y + oy, z - 0.3), (x + ox, y + oy, z + h), (x - ox, y - oy, z + h), (x - ox, y - oy, z - 0.3)]
            for j in range(len(S) - 1):
                a0, a1 = b + 4 * j, b + 4 * j + 4
                for q in range(3):
                    WF.append([a0 + q, a1 + q, a1 + q + 1, a0 + q + 1]); WU += [(S[j] / 2, q / 3), (S[j + 1] / 2, q / 3), (S[j + 1] / 2, (q + 1) / 3), (S[j] / 2, (q + 1) / 3)]
            res["wall_m"] += d[-1]
    if WF:
        o = mesh("osm_walls", WV, WF, coll, uv=WU, mats=[m_wall])
    # utility poles + wires
    poles = [p["pt"] for p in osm["points"] if p["kind"] == "pole"]
    poles = [q for q in poles if road.nearest(*q)[2] < 150]
    if poles:
        src = _pole_model(); PP = []
        for k, (x, y) in enumerate(poles):
            z = float(ctx.ground_z([x], [y])[0]); instance(src, f"pole_{k}", (x, y, z), coll, rot_z=0.0); PP.append((x, y, z))
        res["power_poles"] = len(PP)
        wires = []
        for ln in osm["lines"]:
            if ln["kind"] not in ("minor_line", "line"):
                continue
            Q = np.array(ln["pts"])
            for a, b in zip(Q[:-1], Q[1:]):
                pa = [p for p in PP if math.dist(p[:2], a) < 2]; pb = [p for p in PP if math.dist(p[:2], b) < 2]
                if pa and pb:
                    wires.append((pa[0], pb[0]))
        if wires:
            m = mat_rgb("wire", (0.08, 0.08, 0.08), lod=(0, 250), shadow=0, kind="wire")
            V, F = [], []
            for a, b in wires:
                for off in (-0.6, 0.6):
                    L = math.dist(a[:2], b[:2]); n_ = max(4, int(L / 4)); dx, dy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
                    px, py = -dy * off, dx * off; base = len(V)
                    for t in np.linspace(0, 1, n_ + 1):
                        z = a[2] + (b[2] - a[2]) * t + 8.1 - 4 * 0.02 * L * t * (1 - t) * 0.6
                        x, y = a[0] + (b[0] - a[0]) * t + px, a[1] + (b[1] - a[1]) * t + py
                        V += [(x, y, z - 0.012), (x, y, z + 0.012)]
                    F += [[base + 2 * j, base + 2 * j + 2, base + 2 * j + 3, base + 2 * j + 1] for j in range(n_)]
            mesh("power_wires", V, F, coll, mats=[m])
    return res


def run(ctx, opts):
    road = ctx.need_road()
    coll = collection(COLL, clear=True)
    for o in [o for o in bpy.data.objects if o.name.startswith(("tf_lamp", "tf_utility_pole")) and not o.users_collection]:
        bpy.data.objects.remove(o)
    res = {"lamps": lamps(ctx, coll, road), "bus_stops": bus_stops(ctx, coll, road), "signs": signs(ctx, coll, road),
           "lines": lines(ctx, coll, road)}
    log(f"props: {res}")
    return res
