"""Stage 'export': the scene -> a complete Assetto Corsa track folder (no ksEditor needed).

  <ac>/content/tracks/<id>/<id>.kn5         geometry, materials, DDS textures (+ start/pit dummies if one layout)
  one layout : models.ini, data/, ui/ui_track.json, map.png
  several    : <id>_<layout>.kn5 (dummies), models_<layout>.ini, <layout>/data/, <layout>/map.png, ui/<layout>/
  data/surfaces.ini, map.ini, cameras_0.ini (replay), extension/ext_config.ini (CSP: grass, rain, trees, lights)

Physics meshes (name starts with digits + ROAD/GRASS/KERB/WALL/SAND/PAVE) become their own nodes.
Everything else is merged per material into tiles (60 m for near trees, 150 m otherwise) with the LOD
distances / shadow flags stored on the materials (tf_lod, tf_shadow)."""
import collections
import json
import math
import os
import re
import shutil
import time
from pathlib import Path

import bpy
import numpy as np
from mathutils import Euler, Vector

from . import dds, kn5
from .common import LIB_COLL, log

PHYS = re.compile(r"^\d+(ROAD|GRASS|KERB|WALL|SAND|PAVE)")
SKIP_COLLS = {LIB_COLL, "TF_Trace", "TF_Helpers"}
BIG_KINDS = {"road", "terrain", "marking", "sidewalk", "shoulder"}
DARK = 0.85
safe = lambda x: re.sub(r"[^A-Za-z0-9_]+", "_", re.sub(r"\.\d+$", "", x)).strip("_") or "x"  # noqa: E731

DEFAULT_VARS = {
    "road": {"ksAmbient": 0.19, "ksDiffuse": 0.22, "ksSpecular": 0.10, "ksSpecularEXP": 35},
    "terrain": {"ksAmbient": 0.24, "ksDiffuse": 0.30, "ksSpecular": 0.0, "ksSpecularEXP": 1},
    "marking": {"ksAmbient": 0.26, "ksDiffuse": 0.32, "ksSpecular": 0.06, "ksSpecularEXP": 25},
    "alpha": {"ksAmbient": 0.26, "ksDiffuse": 0.36, "ksSpecular": 0.0, "ksSpecularEXP": 1},
    "default": {"ksAmbient": 0.27, "ksDiffuse": 0.34, "ksSpecular": 0.05, "ksSpecularEXP": 20},
}


# ------------------------------------------------------------------ materials
def _upstream_images(nt, socket):
    out, seen, st = [], set(), [l.from_node for l in nt.links if l.to_socket == socket]
    while st:
        n = st.pop(0)
        if n.name in seen:
            continue
        seen.add(n.name)
        if n.type == "TEX_IMAGE" and n.image:
            out.append(n)
        st += [l.from_node for l in nt.links if l.to_node == n]
    return out


def _mapping(node, nt):
    for l in nt.links:
        if l.to_node == node and l.to_socket.name == "Vector" and l.from_node.type == "MAPPING":
            n = l.from_node
            sx, sy = list(n.inputs["Scale"].default_value)[:2]; lx, ly = list(n.inputs["Location"].default_value)[:2]
            r = n.inputs["Rotation"].default_value[2]; c, s_ = math.cos(r), math.sin(r)
            return np.array([[c * sx, -s_ * sy], [s_ * sx, c * sy]], np.float32), np.array([lx, ly], np.float32)
    return None


def material_spec(m) -> dict:
    kind = m.get("tf_kind", "")
    lod = list(m.get("tf_lod", [0, 0])); shadow = int(m.get("tf_shadow", 1))
    nt = m.node_tree if m.use_nodes else None
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None) if nt else None
    dif = nrm = None; alpha = False; uvx = None
    if bsdf:
        imgs = [n for n in _upstream_images(nt, bsdf.inputs["Base Color"]) if not re.search(r"(nor|_nm|normal|rough|arm|_ao)", n.image.name, re.I)]
        dif = imgs[0] if imgs else None
        ni = _upstream_images(nt, bsdf.inputs["Normal"])
        nrm = ni[0] if ni else None
        alpha = bsdf.inputs["Alpha"].is_linked
        if dif is not None:
            uvx = _mapping(dif, nt)
    shader = m.get("tf_shader") or ("ksPerPixelAT" if alpha else ("ksPerPixelNM" if nrm is not None else "ksPerPixel"))
    if alpha and nrm is not None:
        nrm = None
    base = DEFAULT_VARS["alpha"] if alpha else DEFAULT_VARS.get(kind, DEFAULT_VARS["default"])
    vars_ = {k: (v * DARK if k in ("ksAmbient", "ksDiffuse") else v) for k, v in base.items()}
    if "tf_vars" in m:
        vars_.update(json.loads(m["tf_vars"]))
    col = tuple(bsdf.inputs["Base Color"].default_value) if bsdf else tuple(m.diffuse_color)
    return {"name": safe(m.name), "kind": kind, "lod": lod, "shadow": shadow, "shader": shader, "alpha": alpha,
            "dif": dif.image if dif is not None else None, "nrm": nrm.image if nrm is not None else None, "uvx": uvx,
            "color": col, "vars": vars_}


# ------------------------------------------------------------------ geometry
def _export_objects():
    out = []
    for o in bpy.context.scene.objects:
        if o.type != "MESH" or not o.data.polygons:
            continue
        cols = o.users_collection
        if any(c.name in SKIP_COLLS or c.get("tf_no_export") for c in cols):
            continue
        hidden = bool(o.get("tf_export_hidden"))
        if not hidden and (o.hide_render or any(c.hide_render for c in cols)):
            continue
        out.append(o)
    return out


_CACHE: dict = {}


def _mesh_local(me):
    k = me.name_full
    if k in _CACHE:
        return _CACHE[k]
    me.calc_loop_triangles()
    nt = len(me.loop_triangles)
    tl = np.empty(nt * 3, np.int32); me.loop_triangles.foreach_get("loops", tl); tl = tl.reshape(-1, 3)
    tm = np.empty(nt, np.int32); me.loop_triangles.foreach_get("material_index", tm)
    vi = np.empty(len(me.loops), np.int32); me.loops.foreach_get("vertex_index", vi)
    co = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)[vi]
    cn = np.empty(len(me.loops) * 3, np.float32); me.corner_normals.foreach_get("vector", cn); cn = cn.reshape(-1, 3)
    uv = np.zeros(len(me.loops) * 2, np.float32)
    if me.uv_layers:
        (me.uv_layers.active or me.uv_layers[0]).data.foreach_get("uv", uv)
    d = (co, cn, uv.reshape(-1, 2), tl, tm)
    if len(_CACHE) > 400:
        _CACHE.clear()
    _CACHE[k] = d
    return d


def _world(o, mat_slot, uvx):
    co, cn, uv, tl, tm = _mesh_local(o.data)
    sel = tm == mat_slot
    if not sel.any():
        return None
    tri = tl[sel]
    used = np.unique(tri)
    remap = np.full(len(co), -1, np.int64); remap[used] = np.arange(len(used))
    M = np.array(o.matrix_world, np.float32)
    c = co[used] @ M[:3, :3].T + M[:3, 3]
    N = np.linalg.inv(M[:3, :3]).T
    n = cn[used] @ N.T; n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-8)
    u = uv[used]
    if uvx is not None:
        u = u @ uvx[0].T + uvx[1]
    if np.linalg.det(M[:3, :3]) < 0:
        tri = tri[:, ::-1]
    return c, n, u, remap[tri]


def _emit(out, name, parts, mat_id, shadow, lod_in, lod_out, renderable, stats, depth=0):
    co = np.concatenate([p[0] for p in parts]); n = np.concatenate([p[1] for p in parts]); uv = np.concatenate([p[2] for p in parts])
    offs = np.cumsum([0] + [len(p[0]) for p in parts[:-1]])
    tri = np.concatenate([p[3] + o for p, o in zip(parts, offs)])
    try:
        b, nv, nt = kn5.mesh_node(name, co, n, uv, tri, mat_id, shadow, lod_in, lod_out, renderable)
        out.write(b); stats["meshes"] += 1; stats["verts"] += nv; stats["tris"] += nt
        return 1
    except ValueError:
        cen = co[tri].mean(1); ax = int(np.argmax(np.ptp(cen, 0))); med = np.median(cen[:, ax])
        a = cen[:, ax] <= med
        k = 0
        for j, sel in enumerate((a, ~a)):
            if sel.any():
                k += _emit(out, f"{name}_{j}", [(co, n, uv, tri[sel])], mat_id, shadow, lod_in, lod_out, renderable, stats, depth + 1)
        return k


# ------------------------------------------------------------------ dummies / layouts
def _frame(road, i, direction):
    i = int(i) % road.n
    f = road.T[i] * direction
    return road.P[i], road.ZC[i], f, road.N[i] * direction            # centre, height, forward, left


def _rot(f):
    return np.array(Euler((math.pi / 2, 0, math.atan2(f[0], -f[1])), "XYZ").to_matrix(), np.float32)


def _back(road, i, metres, direction):
    return (int(i) - int(round(metres)) * direction) % road.n


def layout_dummies(ctx, road, lay):
    direction = -1 if lay.get("reverse") else 1
    typ = lay.get("type", "auto")
    circuit = road.cyclic if typ == "auto" else typ == "circuit"
    a = road.index_at(float(lay.get("start_m") or 0))
    out = []

    def edge_pair(prefix, i):
        p, z, f, left = _frame(road, i, direction)
        HL = road.HL[i % road.n] if direction > 0 else road.HR[i % road.n]
        HR = road.HR[i % road.n] if direction > 0 else road.HL[i % road.n]
        pl = np.r_[p + left * HL, z + 1.0]; pr = np.r_[p - left * HR, z + 1.0]
        return [(prefix + "_L", pl, _rot(f)), (prefix + "_R", pr, _rot(f))]

    side = -1 if ctx.kit.get("driving_side", "right") == "right" else 1
    if circuit:
        out += edge_pair("AC_TIME_0", a)
        grid0 = _back(road, a, 12, direction)
    else:
        out += edge_pair("AC_AB_START", a)
        b = road.index_at(float(lay["end_m"])) if lay.get("end_m") is not None else (road.n - 15 if direction > 0 else 15)
        out += edge_pair("AC_AB_FINISH", b)
        grid0 = _back(road, a, 30, direction)
    nb = int(lay.get("pit_boxes", 4))
    for k in range(nb):
        i = _back(road, grid0, 9 * k, direction); p, z, f, left = _frame(road, i, direction)
        lat = (1.6 if k % 2 == 0 else -1.6)
        out.append((f"AC_START_{k}", np.r_[p + left * lat, road.surface_z(i, lat * direction) + 0.1], _rot(f)))
    pit0 = _back(road, grid0, 9 * nb + 25, direction)
    for k in range(nb):
        i = _back(road, pit0, 9 * k, direction); p, z, f, left = _frame(road, i, direction)
        lat = side * -1.6 * (1 if k % 2 == 0 else 0.3)
        out.append((f"AC_PIT_{k}", np.r_[p + left * lat, road.surface_z(i, lat * direction) + 0.1], _rot(f)))
    i = _back(road, a, 160, direction); p, z, f, left = _frame(road, i, direction)
    out.append(("AC_HOTLAP_START_0", np.r_[p, z + 0.1], _rot(f)))
    length = road.length if circuit else abs((road.index_at(float(lay["end_m"])) if lay.get("end_m") is not None else road.n - 15) - a) * 1.0
    run = "point to point"
    if circuit:
        P = road.P; area = 0.5 * np.sum(P[:, 0] * np.roll(P[:, 1], -1) - np.roll(P[:, 0], -1) * P[:, 1]) * direction
        run = "counter-clockwise" if area > 0 else "clockwise"
    return out, {"circuit": circuit, "length": length, "run": run, "start": a, "direction": direction}


# ------------------------------------------------------------------ track files
SURFACES = [("ROAD", 0.99, 0, "", 0, 1, 0, 0, 0), ("PAVE", 0.95, 0, "", 0, 1, 0, 0, 0),
            ("KERB", 0.93, 0, "", 1, 1, 0.003, 0.4, 0.6), ("GRASS", 0.60, 0.10, "grass.wav", 1, 0, 0.03, 0.5, 0.15),
            ("SAND", 0.60, 0.50, "sand.wav", 1, 0, 0.04, 0.5, 0.2), ("WALL", 0.20, 0, "", 0, 0, 0, 0, 0)]


def surfaces_ini():
    L = []
    for i, (k, fr, dmp, wav, dirt, valid, sh, sl, vg) in enumerate(SURFACES):
        L += [f"[SURFACE_{i}]", f"KEY={k}", f"FRICTION={fr}", f"DAMPING={dmp}", f"WAV={wav}", "WAV_PITCH=0",
              "FF_EFFECT=" + ("1" if k == "KERB" else "NULL"), f"DIRT_ADDITIVE={dirt}", f"IS_VALID_TRACK={valid}",
              "BLACK_FLAG_TIME=0", f"SIN_HEIGHT={sh}", f"SIN_LENGTH={sl}", "IS_PITLANE=0",
              f"VIBRATION_GAIN={vg}", f"VIBRATION_LENGTH={sl}", ""]
    return "\n".join(L)


def _save_png(path, rgba):
    h, w = rgba.shape[:2]
    im = bpy.data.images.new("_tf_tmp", w, h, alpha=True)
    im.pixels.foreach_set(np.clip(rgba[::-1], 0, 1).astype(np.float32).ravel())
    im.filepath_raw = str(path); im.file_format = "PNG"; im.save(); bpy.data.images.remove(im)


def map_files(road, folder: Path, a=None, b=None):
    """map.png (white road on transparent) + map.ini. AC map pixel = (world + OFFSET) / SCALE_FACTOR."""
    P = road.P.copy(); P[:, 1] = -P[:, 1]                               # AC z = -Blender y
    mn = P.min(0) - 30; mx = P.max(0) + 30
    scale = max(1.0, float(max(mx - mn)) / 1500.0)
    w, h = int((mx[0] - mn[0]) / scale) + 1, int((mx[1] - mn[1]) / scale) + 1
    img = np.zeros((h, w, 4), np.float32)
    rad = max(1, int(4 / scale))
    idx = range(road.n) if a is None else [(a + k) % road.n for k in range(int((b - a) % road.n) + 1)]
    for k in idx:
        u, v = int((P[k, 0] - mn[0]) / scale), int((P[k, 1] - mn[1]) / scale)
        img[max(v - rad, 0):v + rad + 1, max(u - rad, 0):u + rad + 1] = 1
    folder.mkdir(parents=True, exist_ok=True)
    _save_png(folder / "map.png", img)
    return (f"[PARAMETERS]\nWIDTH={w}\nHEIGHT={h}\nMARGIN=20\nSCALE_FACTOR={scale:.4f}\n"
            f"X_OFFSET={-mn[0]:.3f}\nZ_OFFSET={-mn[1]:.3f}\nDRAWING_SIZE=10\nMAX_SIZE=1600\n")


def outline_png(road, path, a=None, b=None):
    P = road.P; mn, mx = P.min(0), P.max(0); s = 460 / max(mx - mn)
    img = np.zeros((512, 512, 4), np.float32)
    idx = range(road.n) if a is None else [(a + k) % road.n for k in range(int((b - a) % road.n) + 1)]
    for k in idx:
        u, v = int(26 + (P[k, 0] - mn[0]) * s), int(26 + (mx[1] - P[k, 1]) * s)
        img[max(v - 3, 0):v + 4, max(u - 3, 0):u + 4] = 1
    _save_png(path, img)


def cameras_ini(ctx, road, info, every=230.0, side_off=8.0, height=3.2):
    d = info["direction"]; n = road.n
    L = info["length"]; cams = []; s = every / 2; k = 0
    while s < L - every * 0.3:
        i = (info["start"] + int(s) * d) % n
        f = road.T[i] * d; side = 1 if k % 2 == 0 else -1
        H = road.HL[i] if side > 0 else road.HR[i]
        p = road.P[i] + road.N[i] * side * (H + side_off)
        z = float(ctx.ground_z([p[0]], [p[1]])[0]) + height
        tgt = np.r_[road.P[i] - f * 30, road.ZC[i]]; v = tgt - np.r_[p, z]; v /= np.linalg.norm(v)
        cams.append((np.r_[p, z], v, max(0.0, (s - every * 0.75) / L), min(1.0, (s + every * 0.25) / L)))
        s += every; k += 1
    out = ["[HEADER]", "VERSION=3", f"CAMERA_COUNT={len(cams)}", "SET_NAME=TV1", ""]
    for j, (p, v, a0, a1) in enumerate(cams):
        a0 = 0.0 if j == 0 else cams[j - 1][3]; a1 = 1.0 if j == len(cams) - 1 else a1
        ac = lambda q: (q[0], q[2], -q[1])  # noqa: E731
        out += [f"[CAMERA_{j}]", f"NAME=cam_{j:02d}", "POSITION=%.3f,%.3f,%.3f" % ac(p), "FORWARD=%.4f,%.4f,%.4f" % ac(v), "UP=0,1,0",
                "MIN_FOV=8", "MAX_FOV=48", f"IN_POINT={a0:.4f}", f"OUT_POINT={a1:.4f}", "SHADOW_SPLIT0=50", "SHADOW_SPLIT1=200",
                "SHADOW_SPLIT2=600", "NEAR_PLANE=0.3", "FAR_PLANE=6000", "MIN_EXPOSURE=0", "MAX_EXPOSURE=10000", "DOF_FACTOR=10",
                "DOF_RANGE=10000", "DOF_FOCUS=0", "DOF_MANUAL=0", "SPLINE=", "SPLINE_ROTATION=0", "FOV_GAMMA=0",
                "SPLINE_ANIMATION_LENGTH=0", "IS_FIXED=0", ""]
    return "\n".join(out)


def ext_config(ctx, specs):
    names = [s["name"] for s in specs]
    by = lambda *k: [s["name"] for s in specs if s["kind"] in k]  # noqa: E731
    trees = [s["name"] for s in specs if s["alpha"] and s["kind"] in ("tree_near", "tree_far", "tree_card", "bush", "grass", "")]
    lc = ctx.cfg["lighting"]
    L = [f"; Custom Shaders Patch config - written by stokbrot trackforge (stage export). Put your own additions into",
         f"; <project>/ext_extra.ini - it is appended below and survives re-exports.",
         "[ABOUT]", f"AUTHOR = {ctx.cfg['track']['author']}", "VERSION = 1.0", "",
         "[BASIC]", "IGNORE_OTHER_CONFIGS = 0", "",
         "[GRASS_FX]", "GRASS_MATERIALS = " + ", ".join(by("terrain")),
         "OCCLUDING_MATERIALS = " + ", ".join(by("road", "shoulder", "marking", "sidewalk", "kerb", "decal")),
         "ORIGINAL_GRASS_MATERIALS = ", "SHAPE_SIZE = 1.2", "SHAPE_TIDY = 0.2", "SHAPE_CUT = 0.3", "SHAPE_WIDTH = 1.1", "",
         "[RAIN_FX]", "PUDDLES_MATERIALS = " + ", ".join(by("road")),
         "SOAKING_MATERIALS = " + ", ".join(by("road", "shoulder", "sidewalk", "kerb", "marking", "decal")),
         "SMOOTH_MATERIALS = " + ", ".join(by("road", "decal")), "ROUGH_MATERIALS = " + ", ".join(by("terrain", "shoulder")),
         "LINES_MATERIALS = " + ", ".join(by("marking")), ""]
    if trees:
        L += ["[SHADER_REPLACEMENT_0TREES]", "MATERIALS = " + ", ".join(trees), "SHADER = ksPerPixelAT", "CULL_MODE = NONE", ""]
    lf = ctx.build / "lights.json"
    lamps = json.loads(lf.read_text())["lamps"] if lf.exists() else []
    if lamps and lc.get("night_lights", True):
        col = ", ".join(str(c) for c in lc["lamp_color"])
        L += ["[INCLUDE: common/conditions.ini]", ""]
        for j, (x, y, z) in enumerate(lamps):
            L += [f"[LIGHT_{j}]", f"POSITION = {x:.2f}, {z - 0.1:.2f}, {-y:.2f}", "DIRECTION = 0, -1, 0", "SPOT = 140",
                  "SPOT_SHARPNESS = 0.4", f"RANGE = {lc['lamp_range_m']}", "RANGE_GRADIENT_OFFSET = 0.2", f"COLOR = {col}",
                  "FADE_AT = 450", "FADE_SMOOTH = 60", "SPECULAR_MULT = 0.6", "CONDITION = NIGHT_SMOOTH", ""]
        if "lamp_glass" in names:
            L += ["[MATERIAL_ADJUSTMENT_0]", "MATERIALS = lamp_glass", "KEY_0 = ksEmissive", "VALUE_0 = 30, 24, 16",
                  "CONDITION = NIGHT_SMOOTH", ""]
    extra = ctx.prj / "ext_extra.ini"
    if extra.exists():
        L += ["; ---- from ext_extra.ini", extra.read_text(encoding="utf-8")]
    return "\n".join(L) + "\n", len(lamps)


# ------------------------------------------------------------------ main
def run(ctx, opts):
    t0 = time.time()
    road = ctx.need_road()
    cfg = ctx.cfg; tid = ctx.tid
    acf = Path(cfg["ac"]["folder"]); trk = acf / "content" / "tracks" / tid
    if not (acf / "content" / "tracks").exists():
        trk = ctx.prj / "export" / tid
        log(f"AC folder not found - exporting to {trk}")
    trk.mkdir(parents=True, exist_ok=True)
    objs = _export_objects()
    # materials in use
    used = {}
    for o in objs:
        for k, sl in enumerate(o.material_slots or []):
            if sl.material and sl.material.name not in used:
                used[sl.material.name] = sl.material
    specs = {mn: material_spec(m) for mn, m in used.items()}
    names = {}
    for mn, sp in specs.items():                            # unique AC material names
        base = sp["name"]; nm = base; j = 1
        while nm in names.values():
            nm = f"{base}_{j}"; j += 1
        sp["name"] = nm; names[mn] = nm
    # textures
    maxpx = int(cfg["budget"]["max_texture_px"]); cache = str(ctx.build / "dds_cache")
    textures, texname = [], {}
    for mn, sp in specs.items():
        res = []
        for slot, im in (("txDiffuse", sp["dif"]), ("txNormal", sp["nrm"])):
            if im is None:
                continue
            key = im.name
            if key not in texname:
                big = sp["kind"] in BIG_KINDS
                try:
                    data, has_a = dds.from_blender_image(im, min(maxpx, 2048 if big else 1024), cache)
                except Exception as e:  # noqa: BLE001
                    log(f"texture {im.name} failed ({e}) - using grey"); data = dds.from_array(np.full((4, 4, 4), 0.5, np.float32), False)
                tn = safe(os.path.splitext(im.name)[0]) + ".dds"
                while tn in [t[0] for t in textures]:
                    tn = tn[:-4] + "_x.dds"
                textures.append((tn, data)); texname[key] = tn
            res.append((slot, texname[key]))
        if not any(r[0] == "txDiffuse" for r in res):
            tn = f"col_{sp['name']}.dds"
            a = np.ones((4, 4, 4), np.float32); a[..., :3] = [max(0, min(1, c)) ** (1 / 2.2) for c in sp["color"][:3]]
            textures.append((tn, dds.from_array(a, False))); res.insert(0, ("txDiffuse", tn))
        if sp["shader"] == "ksPerPixelNM" and not any(r[0] == "txNormal" for r in res):
            sp["shader"] = "ksPerPixel"
        sp["res"] = res
    order = sorted(specs)
    mid = {mn: i for i, mn in enumerate(order)}
    mats_bin = []
    for mn in order:
        sp = specs[mn]; v = sp["vars"]
        var = [("ksAmbient", v.get("ksAmbient", 0.3)), ("ksDiffuse", v.get("ksDiffuse", 0.3)), ("ksSpecular", v.get("ksSpecular", 0)),
               ("ksSpecularEXP", v.get("ksSpecularEXP", 10)), ("ksEmissive", v.get("ksEmissive", 0)), ("ksAlphaRef", 0.5 if sp["alpha"] else 0)]
        mats_bin.append(kn5.material(sp["name"], sp["shader"], sp["alpha"], var, sp["res"]))
    # geometry
    blob_path = ctx.build / "_nodes.bin"; stats = collections.Counter()
    groups = collections.defaultdict(list)
    with open(blob_path, "wb") as out:
        for o in objs:
            hidden = bool(o.get("tf_export_hidden"))
            phys = bool(PHYS.match(o.name)) and not o.get("tf_no_physics")
            slots = [(k, sl.material.name) for k, sl in enumerate(o.material_slots) if sl.material] or []
            if phys:
                parts_by = [(k, mn) for k, mn in slots]
                for j, (k, mn) in enumerate(parts_by):
                    w = _world(o, k, specs[mn]["uvx"])
                    if w is None:
                        continue
                    nm = o.name if len(parts_by) == 1 else f"{o.name}_SUB{j}"
                    sp = specs[mn]
                    _emit(out, nm, [w], mid[mn], (sp["shadow"] and not hidden), 0, 0, not hidden and sp["kind"] != "hidden", stats)
                    stats["physics"] += 1
                continue
            bb = np.array([o.matrix_world @ Vector(c) for c in o.bound_box]); c = bb.mean(0)
            for k, mn in slots:
                sp = specs[mn]
                tile = 60.0 if sp["kind"] in ("tree_near", "grass") else 150.0
                groups[(mn, int(math.floor(c[0] / tile)), int(math.floor(c[1] / tile)))].append((o, k))
        for (mn, tx, ty), items in sorted(groups.items()):
            sp = specs[mn]; parts = []; loops = 0; chunk = 0
            for o, k in items:
                w = _world(o, k, sp["uvx"])
                if w is None:
                    continue
                if loops + len(w[3]) * 3 > 180000 and parts:
                    _emit(out, f"{sp['name']}_{tx}_{ty}_{chunk}", parts, mid[mn], sp["shadow"], sp["lod"][0], sp["lod"][1], sp["kind"] != "hidden", stats)
                    parts = []; loops = 0; chunk += 1
                parts.append(w); loops += len(w[3]) * 3
            if parts:
                _emit(out, f"{sp['name']}_{tx}_{ty}_{chunk}", parts, mid[mn], sp["shadow"], sp["lod"][0], sp["lod"][1], sp["kind"] != "hidden", stats)
    _CACHE.clear()
    # dummies + layouts
    lays = cfg["track"]["layouts"]
    multi = len(lays) > 1
    lay_info = {}
    dummies_main = []
    for lay in lays:
        dm, info = layout_dummies(ctx, road, lay); lay_info[lay["id"]] = (dm, info)
        if not multi:
            dummies_main = dm
    dum_bin = [kn5.dummy(n, p, R) for n, p, R in dummies_main]
    node_bytes = blob_path.read_bytes()
    main = trk / f"{tid}.kn5"; tmp = main.with_suffix(".tmp")
    n_children = stats["meshes"] + len(dum_bin)
    kn5.write(str(tmp), textures, mats_bin, tid, dum_bin + [node_bytes])
    # kn5.write counts children by list length - patch the real count
    _patch_children(tmp, n_children)
    if main.exists():
        main.unlink()
    tmp.rename(main); blob_path.unlink(missing_ok=True)
    # track folder files
    geo = ctx.geo or {}
    latlon = geo.get("origin_latlon", [0, 0])
    credit = "; ".join(x for x in (cfg["data"].get("credit", ""), "OpenStreetMap contributors (ODbL)" if (ctx.build / "osm.json").exists() else "",
                                    "Mapillary map features (CC BY-SA 4.0)" if (ctx.build / "walk" / "features.json").exists() and cfg.get("walk", {}).get("use_features", True) else "") if x)
    surf = surfaces_ini()
    ext, nlights = ext_config(ctx, list(specs.values()))
    (trk / "extension").mkdir(exist_ok=True); (trk / "extension" / "ext_config.ini").write_text(ext)
    # files from an earlier export with a different layout set -> <project>/_to_delete (never deleted silently)
    retire = ctx.prj / "_to_delete" / f"export_{time.strftime('%Y%m%d_%H%M%S')}"
    def _retire(p):
        if p.exists():
            retire.mkdir(parents=True, exist_ok=True); shutil.move(str(p), str(retire / p.relative_to(trk).as_posix().replace("/", "__")))
    ids = {l["id"] for l in lays}
    for f in list(trk.glob("models*.ini")) + list(trk.glob(f"{tid}_*.kn5")):
        _retire(f)
    if multi:
        for rel in ("data", "map.png", "ui/ui_track.json", "ui/outline.png", "ui/preview.png"):
            _retire(trk / rel)
    for d in [d for d in trk.iterdir() if d.is_dir() and d.name not in ("ai", "data", "ui", "extension", "skins", "texture") and (d / "data").exists()]:
        if not multi or d.name not in ids:
            _retire(d)
    for d in [d for d in (trk / "ui").iterdir() if d.is_dir()] if (trk / "ui").exists() else []:
        if not multi or d.name not in ids:
            _retire(d)
    for lay in lays:
        dm, info = lay_info[lay["id"]]
        if multi:
            data_dir, ui_dir, map_dir = trk / lay["id"] / "data", trk / "ui" / lay["id"], trk / lay["id"]
            kn5.write(str(trk / f"{tid}_{lay['id']}.kn5"), [], [], f"{tid}_{lay['id']}", [kn5.dummy(n, p, R) for n, p, R in dm])
            (trk / f"models_{lay['id']}.ini").write_text(f"[MODEL_0]\nFILE={tid}.kn5\nPOSITION=0,0,0\nROTATION=0,0,0\n\n"
                                                         f"[MODEL_1]\nFILE={tid}_{lay['id']}.kn5\nPOSITION=0,0,0\nROTATION=0,0,0\n")
        else:
            data_dir, ui_dir, map_dir = trk / "data", trk / "ui", trk
        data_dir.mkdir(parents=True, exist_ok=True); ui_dir.mkdir(parents=True, exist_ok=True)
        (data_dir / "surfaces.ini").write_text(surf)
        a = info["start"]
        b = None if info["circuit"] else (road.index_at(float(lay["end_m"])) if lay.get("end_m") is not None else road.n - 15)
        (data_dir / "map.ini").write_text(map_files(road, map_dir, a if b is not None else None, b))
        (data_dir / "cameras_0.ini").write_text(cameras_ini(ctx, road, info))
        outline_png(road, ui_dir / "outline.png", a if b is not None else None, b)
        prev = ctx.prj / "qa" / "preview.png"
        if prev.exists():
            shutil.copy2(prev, ui_dir / "preview.png")
        ui = {"name": lay.get("name") or cfg["track"]["name"] if multi else cfg["track"]["name"],
              "description": "\n".join(x for x in (cfg["track"].get("description") or "", f"Data: {credit}" if credit else "", "Built with stokbrot trackforge (github.com/stokbrot/trackforge).") if x),
              "tags": list(dict.fromkeys(cfg["track"]["tags"] + (["circuit"] if info["circuit"] else ["point to point"]))),
              "geotags": [f"{latlon[0]:.5f}", f"{latlon[1]:.5f}"], "country": ctx.kit.get("name", ""), "city": cfg["track"].get("city", ""),
              "length": str(int(round(info["length"]))), "width": str(round(float(np.median(road.HL + road.HR)), 1)),
              "pitboxes": str(int(lay.get("pit_boxes", 4))), "run": info["run"], "author": cfg["track"]["author"],
              "version": "1.0", "url": cfg["track"].get("url", ""), "year": int(time.strftime("%Y"))}
        if multi and not lay.get("name"):
            ui["name"] = f"{cfg['track']['name']} - {lay['id']}"
        (ui_dir / "ui_track.json").write_text(json.dumps(ui, indent=2, ensure_ascii=False), encoding="utf-8")
    (trk / "ai").mkdir(exist_ok=True)
    if multi:
        for lay in lays:
            (trk / lay["id"] / "ai").mkdir(parents=True, exist_ok=True)
    budget = cfg["budget"]
    warn = []
    if stats["tris"] > budget["max_tris_million"] * 1e6:
        warn.append(f"{stats['tris']/1e6:.1f} M triangles > budget {budget['max_tris_million']} M")
    if stats["meshes"] > budget["max_meshes"]:
        warn.append(f"{stats['meshes']} meshes > budget {budget['max_meshes']}")
    res = {"folder": str(trk), "kn5_MB": round(main.stat().st_size / 1e6, 1), "meshes": stats["meshes"], "physics_nodes": stats["physics"],
           "tris": stats["tris"], "verts": stats["verts"], "materials": len(order), "textures": len(textures),
           "layouts": [l["id"] for l in lays], "lights": nlights, "warnings": warn, "seconds": round(time.time() - t0)}
    (ctx.build / "export_report.json").write_text(json.dumps(res, indent=2))
    return res


def _patch_children(path, n):
    """kn5.write wrote len(children) for the root - here children were [dummies..., blob] so fix the count."""
    import struct
    b = bytearray(open(path, "rb").read()); p = 6 + 8
    def I():
        nonlocal p; v = struct.unpack_from("<i", b, p)[0]; p += 4; return v
    def S():
        nonlocal p; k = I(); p += k
    for _ in range(I()):
        I(); S(); k = I(); p += k
    for _ in range(I()):
        S(); S(); p += 2; I()
        for _ in range(I()):
            S(); p += 40
        for _ in range(I()):
            S(); I(); S()
    I(); S()
    struct.pack_into("<i", b, p, n)
    open(path, "wb").write(bytes(b))
