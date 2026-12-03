"""Stage 'qa': automatic checks + pictures for the agent (and you) to judge the track.

Writes <project>/qa/:
  view_<metres>.jpg   driver's view every qa.driver_views_every_m (opts: {"at": [m, ...]} for specific places)
  overview.jpg        top view of the whole track
  preview.png         a nice view for the AC menu (copied into ui/ by the next export)
  report.md / report.json   all findings (FAIL = must fix, WARN = look at it)
Checks: downward faces on driving surfaces and decals, trees/buildings standing on the road, missing textures,
exported kn5 (nodes, physics normals, triangle/mesh budget, dummies), track folder completeness."""
import json
import math
import os
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

from . import kn5
from .common import log


def _checks(ctx, road):
    out = []
    add = lambda lvl, msg: out.append({"level": lvl, "msg": msg})  # noqa: E731
    # 1. downward faces on flat things
    for cname in ("TF_Road", "TF_Roadside"):
        c = bpy.data.collections.get(cname)
        for o in (c.objects if c else []):
            if o.type != "MESH" or o.name.startswith(("guardrail", "delineator")) or "WALL" in o.name:
                continue
            nz = np.array([p.normal.z for p in o.data.polygons])
            if len(nz) and (nz < -0.5).mean() > 0.01:
                add("FAIL", f"{o.name}: {(nz < -0.5).mean()*100:.0f}% faces point down (invisible in AC)")
    # 2. trees / buildings on the road
    tc = bpy.data.collections.get("TF_Trees")
    if tc:
        bad = 0
        for o in tc.objects:
            i, lat, d = road.nearest(o.location.x, o.location.y)
            if abs(lat) < max(road.HL[i], road.HR[i]) + 0.5 and d < 20:
                bad += 1
        if bad:
            add("FAIL", f"{bad} trees stand on the asphalt")
    bc = bpy.data.collections.get("TF_Buildings")
    hit = bc.objects.get("5000WALL_hit") if bc else None
    if hit:
        V = np.array([v.co for v in hit.data.vertices])
        for k in range(0, len(V), 8):
            c = V[k:k + 4, :2].mean(0); i, lat, d = road.nearest(*c)
            hw = np.abs(V[k:k + 4, :2] - c).max()
            if abs(lat) < max(road.HL[i], road.HR[i]) + 0.3 + min(hw, 3) and d < 25:
                add("WARN", f"building at ({c[0]:.0f}, {c[1]:.0f}) touches the road edge - check (cut it, or delete in Blender)")
    # 3. images
    for im in bpy.data.images:
        if im.source == "FILE" and im.users and im.filepath and not im.packed_file:
            if not os.path.exists(bpy.path.abspath(im.filepath)):
                add("FAIL", f"missing texture file: {im.filepath}")
    # 4. road geometry sanity
    dz = np.abs(np.diff(road.ZC))
    if dz.max() > 0.35:
        k = int(np.argmax(dz)); add("WARN", f"steep height jump {dz.max():.2f} m per metre at {road.S[k]:.0f} m - check terrain / laser data there")
    curv = np.abs(np.diff(np.unwrap(np.arctan2(road.T[:, 1], road.T[:, 0]))))
    if curv.max() > 0.25:
        k = int(np.argmax(curv)); add("WARN", f"very sharp kink at {road.S[k]:.0f} m (radius < 4 m) - check the traced curve there")
    w = road.HL + road.HR
    if w.min() < 3:
        add("WARN", f"road narrower than 3 m at {road.S[int(np.argmin(w))]:.0f} m")
    return out


def _export_checks(ctx, out):
    add = lambda lvl, msg: out.append({"level": lvl, "msg": msg})  # noqa: E731
    rep_f = ctx.build / "export_report.json"
    if not rep_f.exists():
        add("INFO", "not exported yet - run stage export, then qa again for the kn5 checks")
        return {}
    rep = json.loads(rep_f.read_text())
    trk = Path(rep["folder"]); tid = ctx.tid
    f = trk / f"{tid}.kn5"
    if not f.exists():
        add("FAIL", f"{f} missing"); return rep
    s = kn5.read_summary(str(f))
    for nm, frac in s["normals_up_frac"].items():
        if any(k in nm for k in ("ROAD", "GRASS", "PAVE")) and "WALL" not in nm and frac < 0.9:
            add("FAIL", f"kn5 node {nm}: only {frac*100:.0f}% normals up")
    for w in rep.get("warnings", []):
        add("WARN", w)
    lays = ctx.cfg["track"]["layouts"]
    need = ["AC_START_0", "AC_PIT_0", "AC_HOTLAP_START_0"]
    dummies = set(s["dummies"])
    if len(lays) > 1:
        for lay in lays:
            lf = trk / f"{tid}_{lay['id']}.kn5"
            dummies = set(kn5.read_summary(str(lf))["dummies"]) if lf.exists() else set()
            for d in need:
                if d not in dummies:
                    add("FAIL", f"layout {lay['id']}: dummy {d} missing")
    else:
        for d in need:
            if d not in dummies:
                add("FAIL", f"dummy {d} missing in kn5")
    if not any((trk / "ai").glob("*.ai")):
        add("INFO", "no AI line yet - record it in game (see docs/workflow.md, 'AI line')")
    rep["kn5"] = {k: s[k] for k in ("version", "textures", "meshes", "verts", "tris")}
    return rep


def _camera(name, loc, target, lens=24):
    cd = bpy.data.cameras.get(name) or bpy.data.cameras.new(name); cd.lens = lens; cd.clip_end = 8000; cd.clip_start = 0.1
    cd.sensor_fit = "HORIZONTAL"; cd.sensor_width = 36.0
    o = bpy.data.objects.get(name) or bpy.data.objects.new(name, cd)
    if o.name not in bpy.context.scene.collection.objects:
        bpy.context.scene.collection.objects.link(o)
    o.location = loc; o.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.camera = o
    return o


def _render(path, w, h, engine):
    sc = bpy.context.scene
    for e in (engine, "BLENDER_EEVEE_NEXT", "BLENDER_EEVEE", "BLENDER_WORKBENCH"):
        try:
            sc.render.engine = e; break
        except TypeError:
            continue
    sc.render.resolution_x, sc.render.resolution_y = w, h; sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = "JPEG" if str(path).endswith(".jpg") else "PNG"
    if sc.render.engine == "CYCLES":
        sc.cycles.samples = 16
    if sc.render.engine == "BLENDER_WORKBENCH":                 # fast preview (no GPU / CI)
        sc.display.shading.light = "STUDIO"; sc.display.shading.color_type = "TEXTURE"
    sc.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)


def run(ctx, opts):
    road = ctx.need_road()
    qa = ctx.prj / "qa"; qa.mkdir(exist_ok=True)
    findings = _checks(ctx, road)
    rep = _export_checks(ctx, findings)
    hidden = []
    for c in bpy.data.collections:
        if c.name in ("TF_Trace", "TF_Helpers") and not c.hide_render:
            c.hide_render = True; hidden.append(c)
    w, h = ctx.cfg["qa"]["resolution"]; eng = opts.get("engine", "BLENDER_EEVEE_NEXT")
    pics = []
    if opts.get("walk"):                                   # same pose as the real photos from `tf walk`
        wj = ctx.build / "walk" / "walk.json"
        poses = json.loads(wj.read_text(encoding="utf-8"))["poses"] if wj.exists() else []
        only = set(str(x) for x in opts.get("names", []))
        rd = ctx.build / "walk" / "render"; rd.mkdir(parents=True, exist_ok=True)
        for p in poses:
            if only and p["name"] not in only:
                continue
            i, lat, _ = road.nearest(p["x"], p["y"])
            H = road.HL[i] if lat > 0 else road.HR[i]
            z = float(road.surface_z(i, lat)) if abs(lat) <= H + 0.5 else float(ctx.ground_z([p["x"]], [p["y"]])[0])
            loc = (p["x"], p["y"], z + float(p.get("h_m", 2.0)))
            tgt = (p["x"] + p["dir"][0] * 50, p["y"] + p["dir"][1] * 50, loc[2] - 0.3)
            lens = 18.0 / math.tan(math.radians(float(p["fov"])) / 2)
            _camera("TF_QA_walk", loc, tgt, lens=lens)
            _render(rd / f"{p['name']}.jpg", 1280, 720, eng); pics.append(f"walk/{p['name']}")
        opts = dict(opts, no_render=True)
    if not opts.get("no_render"):
        every = float(opts.get("every", ctx.cfg["qa"]["driver_views_every_m"]))
        at = opts.get("at") or list(np.arange(every / 2, road.length, every))
        side = -1 if ctx.kit.get("driving_side", "right") == "right" else 1
        for s in at[: int(opts.get("max_views", 40))]:
            i = road.index_at(float(s)); j = (i + 25) % road.n
            H = road.HL[i] if side > 0 else road.HR[i]
            loc = road.point(i, side * H * 0.45, dz=1.15); tgt = road.point(j, side * H * 0.3, dz=0.9)
            _camera("TF_QA_cam", loc, tgt)
            p = qa / f"view_{int(s):05d}.jpg"; _render(p, w, h, eng); pics.append(p.name)
        # overview
        P = road.P; c = P.mean(0); ext = float(max(np.ptp(P, 0))) * 0.65 + 50
        cam = _camera("TF_QA_top", (c[0], c[1] - ext * 0.6, float(road.ZC.max()) + ext), (c[0], c[1], float(road.ZC.mean())), lens=28)
        _render(qa / "overview.jpg", w, h, eng); pics.append("overview.jpg")
        # preview for the AC menu: a bend with something around it
        curv = np.abs(np.gradient(np.unwrap(np.arctan2(road.T[:, 1], road.T[:, 0]))))
        k = int(np.argmax(np.convolve(curv, np.ones(40), "same")))
        k0 = (k - 45) % road.n
        loc = road.point(k0, (road.HL[k0] + 6) * -side, dz=2.2); _camera("TF_QA_prev", loc, road.point(k, 0, dz=1.0), lens=35)
        _render(qa / "preview.png", 1600, 900, eng); pics.append("preview.png")
        for o in [o for o in bpy.data.objects if o.name.startswith("TF_QA_")]:
            bpy.data.objects.remove(o)
    for c in hidden:
        c.hide_render = False
    lv = {"FAIL": 0, "WARN": 1, "INFO": 2}
    findings.sort(key=lambda f: lv[f["level"]])
    res = {"fail": sum(f["level"] == "FAIL" for f in findings), "warn": sum(f["level"] == "WARN" for f in findings),
           "findings": findings, "pictures": pics, "export": rep.get("kn5") if rep else None}
    (qa / "report.json").write_text(json.dumps(res, indent=2, default=str))
    md = ["# QA report", "", f"**{res['fail']} FAIL, {res['warn']} WARN**", ""] + [f"- **{f['level']}** {f['msg']}" for f in findings]
    md += ["", "## Pictures", ""] + [f"![{p}]({p})" for p in pics]
    (qa / "report.md").write_text("\n".join(md), encoding="utf-8")
    log(f"qa: {res['fail']} FAIL, {res['warn']} WARN, {len(pics)} pictures in {qa}")
    return {k: v for k, v in res.items() if k != "findings"} | {"top_findings": findings[:12]}
