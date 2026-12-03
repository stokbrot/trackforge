"""trackforge command line.  Run with:  uv run tf <command> ...   (or: python -m trackforge.cli ...)

  tf new <folder> --id my_road --name "My Road" --country de   create a project folder
  tf doctor [project]                                          check Blender, AC folder, assets
  tf check <project> [--json]                                  validate track.yaml + list the geodata found
  tf data <project> [--only dem,aerial,buildings,canopy,laser,osm]   prepare geodata -> build/
  tf osm <project> [--force]                                   (re)download OpenStreetMap extras
  tf route <project> --via LAT,LON --via LAT,LON [--closed]    OSM route as starting curve for tracing
  tf stage <project> <stage> [--opt key=value ...]             run one Blender stage headless
  tf build <project> [--from road] [--to export]               run several stages in order
  tf open <project>                                            open the project in Blender (GUI)
  tf status <project>                                          what has been done so far
  tf locate <project> LAT,LON [...]                            where is that on the road (metres, side)
  tf walk <project> [--every 50]                               track views + Street View links to compare (qa/walk)
  tf package <project>                                         zip the AC track folder for sharing
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
import zipfile
from pathlib import Path

from . import blender_run as B
from . import config as C

REPO = C.REPO


def _cfg(project):
    cfg, warn = C.load(project)
    for w in warn:
        print("warning:", w)
    return cfg


def cmd_new(a):
    p = Path(a.folder).resolve()
    if (p / "track.yaml").exists():
        sys.exit(f"{p} already has a track.yaml")
    p.mkdir(parents=True, exist_ok=True)
    t = (REPO / "templates" / "track.yaml").read_text(encoding="utf-8")
    tid = a.id or "".join(c if c.isalnum() else "_" for c in p.name.lower()).strip("_") or "my_track"
    t = t.replace("id: my_road", f"id: {tid}").replace('name: "My Road"', f'name: "{a.name or p.name}"')
    t = t.replace("country: de", f"country: {a.country.lower()}")
    if a.ac:
        t = t.replace('folder: "C:/Program Files (x86)/Steam/steamapps/common/assettocorsa"', f'folder: "{Path(a.ac).as_posix()}"')
    (p / "track.yaml").write_text(t, encoding="utf-8")
    for d, hint in (("dem", "terrain heights: GeoTIFF / ASC / XYZ (1-2 m resolution ideal)"),
                    ("aerial", "orthophotos: GeoTIFF / JPG+world file / JP2 (0.1-0.4 m/px ideal)"),
                    ("buildings", "optional: CityGML LoD2 (.gml/.xml) or footprints (.geojson/.shp/.gpkg)"),
                    ("laser", "optional: LAS/LAZ point cloud (precise road surface)"),
                    ("canopy", "optional: nDSM / canopy height raster (tree heights)"),
                    ("photos", "optional: your own reference photos of the road (jpg) - the agent compares against them")):
        (p / "data" / d).mkdir(parents=True, exist_ok=True)
        (p / "data" / d / "_PUT_FILES_HERE.txt").write_text(hint + "\nZIP files are unpacked automatically.\n", encoding="utf-8")
    (p / "notes.md").write_text(f"# {a.name or p.name}\n\nWorking notes (the agent keeps this up to date).\n", encoding="utf-8")
    (p / ".gitignore").write_text("build/\n*.blend1\ndata/\ndist/\n", encoding="utf-8")
    print(f"created {p}\nnext: put your geodata into {p / 'data'} (see docs/data-sources.md), then: tf check {p}")


def cmd_doctor(a):
    ok = True
    try:
        b = B.find_blender(C.load(a.project)[0] if a.project else None)
        print("blender:", b)
    except C.ConfigError as e:
        ok = False; print("blender: MISSING -", e)
    lib = REPO / "assets" / "library"
    have = sorted(x.name for x in lib.glob("*.blend")) if lib.exists() else []
    print("asset library:", ", ".join(have) if have else "MISSING - run: uv run python assets/fetch_assets.py")
    ok &= bool(have)
    if a.project:
        cfg, warn = C.load(a.project)
        for w in warn:
            print("warning:", w)
        acf = Path(cfg["ac"]["folder"])
        print("assetto corsa:", acf, "OK" if (acf / "content" / "tracks").exists() else "NOT FOUND")
        csp = acf / "extension" / "config"
        print("custom shaders patch:", "OK" if csp.exists() else "not found (install CSP - lights, grass and tree shaders need it)")
    print("OK" if ok else "problems found")


def _raster_info(files):
    import rasterio
    out = []
    for f in files:
        try:
            with rasterio.open(f) as s:
                out.append({"file": f.name, "crs": s.crs.to_string() if s.crs else None, "res": round(abs(s.res[0]), 3),
                            "size": [s.width, s.height], "bounds": [round(v, 1) for v in s.bounds], "bands": s.count, "dtype": s.dtypes[0]})
        except Exception:  # noqa: BLE001
            continue
    return out


def cmd_check(a):
    from . import data as D
    cfg = _cfg(a.project)
    D.unzip_all(Path(cfg["_project"]))
    rep = {"project": cfg["_project"], "track_id": cfg["track"]["id"], "country_kit": cfg["_kit"]["_code"], "data": {}}
    for k in ("dem", "aerial", "buildings", "laser", "canopy"):
        files = [f for f in C.resolve_paths(cfg, k) if not f.name.startswith("_PUT_FILES")]
        info = {"files": len(files)}
        if k in ("dem", "aerial", "canopy"):
            ri = _raster_info(files)
            info["rasters"] = len(ri)
            if ri:
                info["crs"] = sorted({r["crs"] for r in ri if r["crs"]}) or ["none - set data.crs"]
                info["resolution_m"] = sorted({r["res"] for r in ri})
                b = [r["bounds"] for r in ri]
                info["extent_km"] = [round((max(x[2] for x in b) - min(x[0] for x in b)) / 1000, 2),
                                     round((max(x[3] for x in b) - min(x[1] for x in b)) / 1000, 2)]
                info["bounds"] = [min(x[0] for x in b), min(x[1] for x in b), max(x[2] for x in b), max(x[3] for x in b)]
        rep["data"][k] = info
    d, ae = rep["data"]["dem"], rep["data"]["aerial"]
    todo = []
    if not d.get("rasters"):
        todo.append("terrain (DEM) missing -> data/dem (see docs/data-sources.md)")
    if not ae.get("rasters"):
        todo.append("aerial images missing -> data/aerial (strongly recommended: needed for tracing and ground texture)")
    if d.get("bounds") and ae.get("bounds") and d.get("crs") == ae.get("crs"):
        bd, ba = d["bounds"], ae["bounds"]
        ov = max(0, min(bd[2], ba[2]) - max(bd[0], ba[0])) * max(0, min(bd[3], ba[3]) - max(bd[1], ba[1]))
        area = (bd[2] - bd[0]) * (bd[3] - bd[1])
        rep["aerial_covers_dem_pct"] = round(100 * ov / area) if area else 0
        if area and ov / area < 0.5:
            todo.append("aerial covers less than half of the terrain area")
    build = Path(cfg["_project"]) / "build"
    rep["prepared"] = {k: (build / f).exists() for k, f in (("dem", "dem.npy"), ("aerial", "aerial.json"), ("buildings", "buildings.json"),
                                                           ("osm", "osm.json"), ("road", "road_centerline.json"))}
    rep["blend"] = B.blend_path(cfg).exists()
    rep["todo"] = todo
    if a.json:
        print(json.dumps(rep, indent=2))
    else:
        print(json.dumps(rep, indent=2))
        print("\nNEXT:", todo[0] if todo else ("tf data " + a.project if not rep["prepared"]["dem"] else "tf stage <project> terrain / trace"))


def cmd_data(a):
    from . import data as D
    cfg = _cfg(a.project)
    only = set(a.only.split(",")) if a.only else None
    print(json.dumps(D.prepare(cfg, only), indent=2))


def cmd_osm(a):
    from . import osm
    from .geo import Geo
    cfg = _cfg(a.project)
    build = C.build_dir(cfg)
    print(json.dumps(osm.fetch(cfg, build, Geo.load(build / "geo.json"), force=a.force), indent=2))


def cmd_route(a):
    from . import osm
    from .geo import Geo
    cfg = _cfg(a.project)
    build = C.build_dir(cfg)
    geo = Geo.load(build / "geo.json")
    if not (build / "osm.json").exists():
        osm.fetch(cfg, build, geo)
    wps = [tuple(float(v) for v in s.split(",")) for s in a.via]
    print(json.dumps(osm.route(build, geo, wps, a.closed), indent=2))
    print("next: tf stage <project> trace   (creates an editable curve from the route)")


def _opts(lst):
    o = {}
    for kv in lst or []:
        k, _, v = kv.partition("=")
        try:
            o[k] = json.loads(v)
        except json.JSONDecodeError:
            o[k] = v
    return o


def cmd_stage(a):
    cfg = _cfg(a.project)
    r = B.run_stage(cfg, a.stage, _opts(a.opt))
    print(json.dumps(r, indent=2))
    sys.exit(0 if r["ok"] else 1)


def cmd_build(a):
    cfg = _cfg(a.project)
    order = B.BUILD_ORDER
    i0 = order.index(a.from_) if a.from_ else 0
    i1 = order.index(a.to) + 1 if a.to else len(order)
    for st in order[i0:i1]:
        print(f"== {st}", flush=True)
        r = B.run_stage(cfg, st)
        print(json.dumps(r, indent=2), flush=True)
        if not r["ok"]:
            sys.exit(1)


def cmd_open(a):
    B.open_gui(_cfg(a.project))


def cmd_status(a):
    cfg = _cfg(a.project)
    f = C.build_dir(cfg) / "stage_results.json"
    print(json.dumps(json.loads(f.read_text()) if f.exists() else {}, indent=2))


def cmd_locate(a):
    """lat,lon (or x,y with --local) -> metres along the road, side, distance. For the person's feedback."""
    import numpy as np
    from .geo import Geo
    cfg = _cfg(a.project); build = C.build_dir(cfg)
    if not (build / "road.npz").exists():
        sys.exit("road not built yet")
    d = np.load(build / "road.npz"); P, N, S = d["P"], d["NRM"], d["S"]
    out = []
    for q in a.points:
        u, v = (float(x) for x in q.split(","))
        x, y = (u, v) if a.local else Geo.load(build / "geo.json").ll_to_local(u, v)
        i = int(np.argmin(np.hypot(P[:, 0] - x, P[:, 1] - y)))
        lat = float((np.array([x, y]) - P[i]) @ N[i])
        out.append({"input": q, "local": [round(x, 1), round(y, 1)], "station_m": float(S[i]),
                    "side": "left" if lat > 0 else "right", "offset_m": round(abs(lat), 1),
                    "distance_to_centre_m": round(float(np.hypot(P[i, 0] - x, P[i, 1] - y)), 1)})
    print(json.dumps(out, indent=2))


def cmd_walk(a):
    """Walk along the road: track render from the driver's seat every N m + Street View link per station (qa/walk/walk.md)."""
    from . import walk as W
    cfg = _cfg(a.project)
    if not a.render_only:
        srcs = a.source or []
        at = [float(x) for s in (a.at or []) for x in s.split(",")]
        r = W.fetch(cfg, every=a.every, sources=srcs, at=at or None, max_age_years=a.max_age)
        for n in r["notes"]:
            print(n)
        print(f"{len(r['poses'])} stations ({sum(1 for p in r['poses'] if p['ref'])} with photos) - rendering the track views ...")
    opts = {"walk": True, "engine": a.engine}
    if a.names:
        opts["names"] = a.names.split(",")
    r = B.run_stage(cfg, "qa", opts)
    if not r["ok"]:
        print(json.dumps(r, indent=2)); sys.exit(1)
    made = W.compose(cfg)
    print(f"{len(made)} comparison pictures: {Path(cfg['_project']) / 'qa' / 'walk'}  (index: walk.md)")


def cmd_package(a):
    cfg = _cfg(a.project)
    src = C.ac_track_dir(cfg)
    if not (src / f"{cfg['track']['id']}.kn5").exists():
        sys.exit("track not exported yet: tf stage <project> export")
    dist = Path(cfg["_project"]) / "dist"; dist.mkdir(exist_ok=True)
    z = dist / f"{cfg['track']['id']}_{time.strftime('%Y%m%d')}.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as f:
        for p in src.rglob("*"):
            if p.is_file() and not p.name.endswith((".tmp", ".bak")):
                f.write(p, Path(cfg["track"]["id"]) / p.relative_to(src))
    print(f"{z}  ({z.stat().st_size/1e6:.0f} MB) - unpack into assettocorsa/content/tracks/")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tf", description="stokbrot trackforge - real roads to Assetto Corsa (baked by stokbrot)")
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("new"); p.add_argument("folder"); p.add_argument("--id"); p.add_argument("--name"); p.add_argument("--country", default="generic"); p.add_argument("--ac")
    p.set_defaults(f=cmd_new)
    p = sp.add_parser("doctor"); p.add_argument("project", nargs="?"); p.set_defaults(f=cmd_doctor)
    p = sp.add_parser("check"); p.add_argument("project"); p.add_argument("--json", action="store_true"); p.set_defaults(f=cmd_check)
    p = sp.add_parser("data"); p.add_argument("project"); p.add_argument("--only"); p.set_defaults(f=cmd_data)
    p = sp.add_parser("osm"); p.add_argument("project"); p.add_argument("--force", action="store_true"); p.set_defaults(f=cmd_osm)
    p = sp.add_parser("route"); p.add_argument("project"); p.add_argument("--via", action="append", required=True); p.add_argument("--closed", action="store_true"); p.set_defaults(f=cmd_route)
    p = sp.add_parser("stage"); p.add_argument("project"); p.add_argument("stage", choices=B.STAGES); p.add_argument("--opt", action="append"); p.set_defaults(f=cmd_stage)
    p = sp.add_parser("build"); p.add_argument("project"); p.add_argument("--from", dest="from_", choices=B.BUILD_ORDER); p.add_argument("--to", choices=B.BUILD_ORDER); p.set_defaults(f=cmd_build)
    p = sp.add_parser("open"); p.add_argument("project"); p.set_defaults(f=cmd_open)
    p = sp.add_parser("status"); p.add_argument("project"); p.set_defaults(f=cmd_status)
    p = sp.add_parser("locate"); p.add_argument("project"); p.add_argument("points", nargs="+", help="LAT,LON (or X,Y with --local)")
    p.add_argument("--local", action="store_true"); p.set_defaults(f=cmd_locate)
    p = sp.add_parser("walk", help="track views from the driver's seat + Street View links (qa/walk/)")
    p.add_argument("project"); p.add_argument("--every", type=float, default=50.0, help="metres between views")
    p.add_argument("--source", action="append", choices=["photos", "mapillary", "panoramax"], help="optional: also place real photos next to the render (default: only render + Street View link)")
    p.add_argument("--at", action="append", help="only these stations, e.g. --at 1200,1250")
    p.add_argument("--max-age", type=float, help="ignore imagery older than N years")
    p.add_argument("--render-only", action="store_true", help="keep the photos, only re-render the track views")
    p.add_argument("--names", help="with --render-only: only these views, e.g. 01200,01250")
    p.add_argument("--engine", default="BLENDER_EEVEE_NEXT")
    p.set_defaults(f=cmd_walk)
    p = sp.add_parser("package"); p.add_argument("project"); p.set_defaults(f=cmd_package)
    a = ap.parse_args(argv)
    try:
        a.f(a)
    except C.ConfigError as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
