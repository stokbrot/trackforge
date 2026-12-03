"""Data preparation (runs in normal Python, NOT in Blender).

Reads whatever the user put into data/ (any format GDAL/rasterio reads, CityGML, LAS/LAZ, vector files),
brings everything into the project CRS and writes simple, normalised files into build/:

  build/geo.json              project CRS + local origin
  build/dem.npy  + dem.json   terrain height grid (float32, row 0 = north), local coordinates
  build/aerial/t_<ix>_<iy>.jpg  orthophoto tiles aligned to area.tile_m  (+ aerial.json)
  build/canopy.npy + canopy.json   optional tree height grid
  build/buildings.json        optional buildings (LoD2 surfaces or footprints)
  build/road_dem.npy + .json  optional precise road surface from laser points (after the road is traced)

The Blender stages only read these files (numpy + images), so Blender needs no extra Python packages.
"""
from __future__ import annotations

import json
import math
import re
import zipfile
from pathlib import Path

import numpy as np

from . import config as C
from .geo import Geo

RASTER_SKIP = {".tfw", ".jgw", ".pgw", ".tifw", ".wld", ".prj", ".aux", ".ovr", ".md", ".txt", ".pdf",
               ".html", ".htm", ".zip", ".json", ".gml", ".gfs", ".xsd", ".dbf", ".shx", ".shp", ".cpg",
               ".qmd", ".las", ".laz", ".xml", ".csv", ".kml", ".kmz", ".gpkg", ".geojson", ".7z"}
MAX_DEM_PIXELS = 40_000_000


def log(*a):
    print("[data]", *a, flush=True)


# ------------------------------------------------------------------ helpers
def unzip_all(project: Path):
    """Unzips every .zip below data/ next to itself (once). Users download zips - they should not have to unpack."""
    data = project / "data"
    if not data.exists():
        return
    for _ in range(3):
        new = False
        for z in data.rglob("*.zip"):
            target = z.with_suffix("")
            if target.exists():
                continue
            log("unzipping", z.name)
            with zipfile.ZipFile(z) as f:
                f.extractall(target)
            new = True
        if not new:
            break


def _xyz_to_tif(f: Path, cache: Path, crs: str | None) -> Path:
    """Fallback for XYZ text grids GDAL refuses (unsorted lines)."""
    import rasterio
    from rasterio.transform import from_origin
    out = cache / (f.stem + "_xyz.tif")
    if out.exists() and out.stat().st_mtime > f.stat().st_mtime:
        return out
    a = np.loadtxt(f, usecols=(0, 1, 2), dtype=np.float64, delimiter=None, comments="#")
    xs = np.unique(a[:, 0]); ys = np.unique(a[:, 1])
    res = float(np.median(np.diff(xs)))
    w = int(round((xs.max() - xs.min()) / res)) + 1; h = int(round((ys.max() - ys.min()) / res)) + 1
    g = np.full((h, w), np.nan, np.float32)
    j = np.round((a[:, 0] - xs.min()) / res).astype(int); i = np.round((ys.max() - a[:, 1]) / res).astype(int)
    g[i, j] = a[:, 2]
    tr = from_origin(xs.min() - res / 2, ys.max() + res / 2, res, res)
    with rasterio.open(out, "w", driver="GTiff", width=w, height=h, count=1, dtype="float32", crs=crs,
                       transform=tr, nodata=np.nan, compress="deflate") as dst:
        dst.write(g, 1)
    return out


def open_rasters(files: list[Path], target_crs, cache: Path, fallback_crs=None, kind="raster"):
    """Opens rasters, reprojects on the fly (WarpedVRT) to target_crs. Returns list of datasets."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT
    out = []
    for f in files:
        suf = f.suffix.lower()
        if suf in RASTER_SKIP and not (kind == "dem" and suf in (".txt", ".csv")):
            continue
        try:
            src = rasterio.open(f)
        except Exception:
            if f.suffix.lower() in (".xyz", ".txt", ".asc") and kind == "dem":
                try:
                    src = rasterio.open(_xyz_to_tif(f, cache, fallback_crs))
                except Exception as e:  # noqa: BLE001
                    log(f"skipping {f.name}: {e}")
                    continue
            else:
                continue
        crs = src.crs or (fallback_crs and rasterio.crs.CRS.from_user_input(fallback_crs))
        if crs is None:
            raise C.ConfigError(f"{f.name} has no coordinate system. Set data.crs in track.yaml (e.g. EPSG:25832).")
        if target_crs is not None and crs != target_crs or src.crs is None:
            src = WarpedVRT(src, src_crs=crs, crs=target_crs or crs, resampling=Resampling.bilinear)
        out.append(src)
    return out


def _union_bounds(ds):
    b = np.array([d.bounds for d in ds])
    return float(b[:, 0].min()), float(b[:, 1].min()), float(b[:, 2].max()), float(b[:, 3].max())


def detect_crs(cfg: dict):
    import rasterio
    if cfg["data"]["crs"] and cfg["data"]["crs"] != "auto":
        return rasterio.crs.CRS.from_user_input(cfg["data"]["crs"])
    for key in ("dem", "aerial"):
        for f in C.resolve_paths(cfg, key):
            try:
                with rasterio.open(f) as s:
                    if s.crs:
                        return s.crs
            except Exception:  # noqa: BLE001
                continue
    raise C.ConfigError("Could not detect the coordinate system of your data. Set data.crs in track.yaml, e.g. EPSG:25832.")


def road_bounds(build: Path):
    """Bounds (local) of the traced road, if the road stage already ran."""
    f = build / "road_centerline.json"
    if not f.exists():
        return None
    P = np.array(json.loads(f.read_text())["points"])
    return float(P[:, 0].min()), float(P[:, 1].min()), float(P[:, 0].max()), float(P[:, 1].max())


# ------------------------------------------------------------------ DEM
def prepare_dem(cfg: dict, build: Path, crs) -> Geo:
    from rasterio.fill import fillnodata
    from rasterio.merge import merge
    files = C.resolve_paths(cfg, "dem")
    if not files:
        raise C.ConfigError("No terrain (DEM) files found. Put them into data/dem/ (GeoTIFF, ASC, XYZ ...) - see docs/data-sources.md")
    ds = open_rasters(files, crs, build / "cache", cfg["data"]["crs"] if cfg["data"]["crs"] != "auto" else None, "dem")
    if not ds:
        raise C.ConfigError("None of the files in data/dem could be read as a raster.")
    b = _union_bounds(ds)
    old = build / "geo.json"
    if old.exists():
        geo = Geo.load(old)
    else:
        geo = Geo(crs.to_string(), (round((b[0] + b[2]) / 2, -2), round((b[1] + b[3]) / 2, -2)))
    # limit to road + buffer + far zone once the road is known
    rb = road_bounds(build)
    if rb:
        far = float(cfg["area"]["buffer_m"]) * 3
        ox, oy = geo.origin
        b = (max(b[0], rb[0] + ox - far), max(b[1], rb[1] + oy - far), min(b[2], rb[2] + ox + far), min(b[3], rb[3] + oy + far))
    res = max(abs(ds[0].res[0]), 0.5)
    while (b[2] - b[0]) / res * (b[3] - b[1]) / res > MAX_DEM_PIXELS:
        res *= 1.5
    log(f"DEM: {len(ds)} file(s), {(b[2]-b[0])/1000:.1f} x {(b[3]-b[1])/1000:.1f} km at {res:.2f} m")
    arr, tr = merge(ds, bounds=b, res=(res, res), nodata=np.nan, dtype="float32", indexes=[1])
    a = arr[0].astype(np.float32)
    bad = ~np.isfinite(a) | (a < -500) | (a > 9000)
    if bad.any():
        if bad.mean() > 0.6:
            raise C.ConfigError("More than 60% of the terrain area has no data - are DEM and aerial for the same place?")
        a[bad] = np.nan
        a = fillnodata(np.nan_to_num(a, nan=0.0), mask=(~bad).astype(np.uint8), max_search_distance=400)
        log(f"DEM: filled {bad.mean()*100:.1f}% holes")
    x0, y0 = geo.to_local(tr.c, tr.f)
    np.save(build / "dem.npy", a.astype(np.float32))
    (build / "dem.json").write_text(json.dumps({"x0": x0, "y0": y0, "res": res, "w": a.shape[1], "h": a.shape[0],
                                                "zmin": float(np.nanmin(a)), "zmax": float(np.nanmax(a))}, indent=2))
    geo.save(build / "geo.json")
    return geo


# ------------------------------------------------------------------ aerial
def _to_rgb8(arr: np.ndarray) -> np.ndarray:
    a = arr[:3] if arr.shape[0] >= 3 else np.repeat(arr[:1], 3, 0)
    if a.dtype != np.uint8:
        a = a.astype(np.float32)
        valid = a[a > 0]
        lo, hi = (np.percentile(valid, 0.5), np.percentile(valid, 99.5)) if valid.size else (0, 1)
        a = np.clip((a - lo) / max(hi - lo, 1e-6) * 255, 0, 255)
    return np.transpose(a, (1, 2, 0)).astype(np.uint8)


def prepare_aerial(cfg: dict, build: Path, crs, geo: Geo):
    from PIL import Image
    from rasterio.enums import Resampling
    from rasterio.merge import merge
    files = C.resolve_paths(cfg, "aerial")
    if not files:
        log("no aerial images - terrain will use plain ground textures (see docs/data-sources.md)")
        return None
    ds = open_rasters(files, crs, build / "cache", cfg["data"]["crs"] if cfg["data"]["crs"] != "auto" else None)
    if not ds:
        log("aerial: no readable rasters")
        return None
    dem = json.loads((build / "dem.json").read_text())
    T = float(cfg["area"]["tile_m"])
    ab = _union_bounds(ds)
    # area = DEM grid extent (local), intersected with aerial
    lx0, ly1 = dem["x0"], dem["y0"]; lx1 = lx0 + dem["w"] * dem["res"]; ly0 = ly1 - dem["h"] * dem["res"]
    ax0, ay0 = geo.to_local(ab[0], ab[1]); ax1, ay1 = geo.to_local(ab[2], ab[3])
    x0, x1, y0, y1 = max(lx0, ax0), min(lx1, ax1), max(ly0, ay0), min(ly1, ay1)
    if x0 >= x1 or y0 >= y1:
        raise C.ConfigError("Aerial images and terrain do not overlap - wrong files or wrong data.crs?")
    native = abs(ds[0].res[0])
    want = T / native
    px = int(min(cfg["area"]["aerial_px_per_tile"], 2 ** round(math.log2(max(want, 64)))))
    out = build / "aerial"; out.mkdir(exist_ok=True)
    tiles = []
    for ix in range(int(math.floor(x0 / T)), int(math.ceil(x1 / T))):
        for iy in range(int(math.floor(y0 / T)), int(math.ceil(y1 / T))):
            f = out / f"t_{ix}_{iy}.jpg"
            if not f.exists():
                bx0, by0 = geo.to_proj(ix * T, iy * T)
                arr, _ = merge(ds, bounds=(bx0, by0, bx0 + T, by0 + T), res=(T / px, T / px), nodata=0,
                               resampling=Resampling.bilinear, indexes=[1, 2, 3] if ds[0].count >= 3 else [1])
                rgb = _to_rgb8(arr)
                if (rgb.max(axis=2) == 0).mean() > 0.97:
                    continue
                Image.fromarray(rgb).save(f, quality=90)
            tiles.append([ix, iy])
    (build / "aerial.json").write_text(json.dumps({"tile_m": T, "px": px, "native_res": native, "tiles": tiles}, indent=2))
    log(f"aerial: {len(tiles)} tiles of {T:.0f} m at {px} px ({T/px:.2f} m/px, source {native:.2f} m/px)")
    return tiles


# ------------------------------------------------------------------ canopy (optional)
def prepare_canopy(cfg: dict, build: Path, crs, geo: Geo):
    from rasterio.merge import merge
    files = C.resolve_paths(cfg, "canopy")
    if not files:
        return None
    ds = open_rasters(files, crs, build / "cache", None)
    if not ds:
        return None
    dem = json.loads((build / "dem.json").read_text())
    ox, oy = geo.origin
    b = (dem["x0"] + ox, dem["y0"] - dem["h"] * dem["res"] + oy, dem["x0"] + dem["w"] * dem["res"] + ox, dem["y0"] + oy)
    arr, tr = merge(ds, bounds=b, res=(1.0, 1.0), nodata=0, dtype="float32", indexes=[1])
    a = np.nan_to_num(arr[0]).astype(np.float32)
    if a.max() > 200:      # looks like a DSM (absolute heights) -> subtract terrain
        from rasterio.warp import Resampling, reproject
        d = np.load(build / "dem.npy"); dd = np.zeros_like(a)
        reproject(d, dd, src_transform=_dem_transform(dem, geo), src_crs=crs, dst_transform=tr, dst_crs=crs, resampling=Resampling.bilinear)
        a = np.clip(a - dd, 0, 60)
    x0, y0 = geo.to_local(tr.c, tr.f)
    np.save(build / "canopy.npy", a)
    (build / "canopy.json").write_text(json.dumps({"x0": x0, "y0": y0, "res": 1.0, "w": a.shape[1], "h": a.shape[0]}))
    log(f"canopy: {a.shape[1]}x{a.shape[0]} m, {(a > 3).mean()*100:.0f}% above 3 m")
    return True


def _dem_transform(dem, geo):
    from rasterio.transform import from_origin
    return from_origin(dem["x0"] + geo.origin[0], dem["y0"] + geo.origin[1], dem["res"], dem["res"])


# ------------------------------------------------------------------ buildings (optional)
GML_NS = {"gml": "http://www.opengis.net/gml"}


def _poslist(el) -> np.ndarray | None:
    txt = el.text.split() if el is not None and el.text else []
    if not txt:
        return None
    dim = int(el.get("srsDimension", 3))
    a = np.array(txt, np.float64)
    return a.reshape(-1, dim)[:, :3] if dim >= 3 else None


def _citygml(f: Path, geo: Geo, crs) -> list[dict]:
    from lxml import etree
    out = []
    tr = None
    for _, b in etree.iterparse(str(f), events=("end",), tag="{*}Building", huge_tree=True):
        parts = []
        for surf_tag, kind in (("WallSurface", "wall"), ("RoofSurface", "roof"), ("GroundSurface", "ground")):
            for s in b.iter("{*}" + surf_tag):
                for pl in s.iter("{*}posList"):
                    p = _poslist(pl)
                    if p is not None and len(p) >= 3:
                        parts.append((kind, p))
        if not parts:                                   # LoD1 solid / LoD2 without thematic surfaces
            for pl in b.iter("{*}posList"):
                p = _poslist(pl)
                if p is None or len(p) < 3:
                    continue
                nz = np.cross(p[1] - p[0], p[2] - p[0]); n = np.linalg.norm(nz)
                kind = "wall" if n > 0 and abs(nz[2] / n) < 0.3 else ("roof" if p[:, 2].mean() > np.percentile(p[:, 2], 50) else "ground")
                parts.append((kind, p))
        if parts:
            if tr is None:
                srs = next((e.get("srsName") for e in b.iter() if e.get("srsName")), None)
                tr = geo.transformer_from(_srs_epsg(srs) or crs) or False
            bid = b.get("{http://www.opengis.net/gml}id") or b.get("id") or f"b{len(out)}"
            ps = []
            for kind, p in parts:
                if tr:
                    x, y = tr.transform(p[:, 0], p[:, 1]); p = np.c_[x, y, p[:, 2]]
                lx, ly = geo.to_local(p[:, 0], p[:, 1])
                ps.append({"type": kind, "pts": np.round(np.c_[lx, ly, p[:, 2]], 3).tolist()})
            out.append({"id": bid, "source": "citygml", "parts": ps})
        b.clear()
    return out


def _srs_epsg(srs: str | None):
    if not srs:
        return None
    m = re.search(r"EPSG[:/]+(?:\d+/)?(\d{4,5})", srs)
    return f"EPSG:{m.group(1)}" if m else None


def _footprints(f: Path, geo: Geo) -> list[dict]:
    import pyogrio
    import shapely
    from pyproj import CRS
    info = pyogrio.read_info(f)
    tr = geo.transformer_from(CRS.from_user_input(info["crs"])) if info.get("crs") else None
    meta, geoms, fields = None, None, None
    res = pyogrio.raw.read(f)
    meta, fids, geoms, field_data = res[0], res[1], res[2], res[3]
    names = list(meta["fields"])
    out = []
    for k, wkb in enumerate(geoms):
        if wkb is None:
            continue
        g = shapely.from_wkb(wkb)
        props = {n: field_data[i][k] for i, n in enumerate(names)}
        h = _num(props, ("height", "HEIGHT", "hoehe", "Hoehe", "measuredHeight", "h_mean", "building_height"))
        lv = _num(props, ("building:levels", "levels", "storeys", "floors", "geschosse"))
        for poly in getattr(g, "geoms", [g]):
            if poly.geom_type != "Polygon":
                continue
            xy = np.array(poly.exterior.coords)[:, :2]
            if tr:
                x, y = tr.transform(xy[:, 0], xy[:, 1]); xy = np.c_[x, y]
            lx, ly = geo.to_local(xy[:, 0], xy[:, 1])
            out.append({"id": f"{f.stem}_{k}", "source": "footprint", "footprint": np.round(np.c_[lx, ly], 3).tolist(),
                        "height": h, "levels": lv, "roof": str(props.get("roof:shape") or props.get("roof") or "")})
    return out


def _num(props, keys):
    for k in keys:
        v = props.get(k)
        try:
            if v is not None and str(v).strip() != "":
                return float(str(v).split(";")[0].replace(",", ".").replace("m", ""))
        except ValueError:
            pass
    return None


def prepare_buildings(cfg: dict, build: Path, crs, geo: Geo):
    files = C.resolve_paths(cfg, "buildings")
    out = []
    for f in files:
        s = f.suffix.lower()
        try:
            if s in (".gml", ".xml", ".citygml"):
                out += _citygml(f, geo, crs)
            elif s in (".geojson", ".json", ".shp", ".gpkg", ".kml", ".fgb"):
                out += _footprints(f, geo)
        except Exception as e:  # noqa: BLE001
            log(f"buildings: could not read {f.name}: {e}")
    if not out:
        return None
    (build / "buildings.json").write_text(json.dumps({"buildings": out}), encoding="utf-8")
    log(f"buildings: {len(out)} ({sum(b['source'] == 'citygml' for b in out)} 3D, {sum(b['source'] == 'footprint' for b in out)} footprints)")
    return len(out)


# ------------------------------------------------------------------ laser (optional, after tracing)
def prepare_laser(cfg: dict, build: Path, crs, geo: Geo, corridor_m: float = 12.0, cell: float = 0.5):
    files = [f for f in C.resolve_paths(cfg, "laser") if f.suffix.lower() in (".las", ".laz")]
    if not files:
        return None
    cl = build / "road_centerline.json"
    if not cl.exists():
        log("laser: trace the road and run the road stage first - the laser data is only used along the road")
        return None
    import laspy
    import shapely
    P = np.array(json.loads(cl.read_text())["points"])[:, :2]
    corr = shapely.buffer(shapely.LineString(P), corridor_m)
    x0, y0, x1, y1 = corr.bounds
    w = int((x1 - x0) / cell) + 1; h = int((y1 - y0) / cell) + 1
    S = np.zeros((h, w), np.float64); N = np.zeros((h, w), np.int32)
    for f in files:
        with laspy.open(f) as r:
            for pts in r.chunk_iterator(2_000_000):
                cls = np.asarray(pts.classification)
                sel = cls == 2
                if not sel.any():
                    continue
                X = np.asarray(pts.x)[sel]; Y = np.asarray(pts.y)[sel]; Z = np.asarray(pts.z)[sel]
                lx, ly = geo.to_local(X, Y)
                m = (lx >= x0) & (lx < x1) & (ly >= y0) & (ly < y1)
                j = ((lx[m] - x0) / cell).astype(int); i = ((y1 - ly[m]) / cell).astype(int)
                np.add.at(S, (i, j), Z[m]); np.add.at(N, (i, j), 1)
    g = np.where(N > 0, S / np.maximum(N, 1), np.nan).astype(np.float32)
    inside = shapely.contains_xy(corr, *np.meshgrid(x0 + (np.arange(w) + 0.5) * cell, y1 - (np.arange(h) + 0.5) * cell))
    g[~inside] = np.nan
    np.save(build / "road_dem.npy", g)
    (build / "road_dem.json").write_text(json.dumps({"x0": x0, "y0": y1, "res": cell, "w": w, "h": h}))
    log(f"laser: road surface grid {w}x{h} at {cell} m, {np.isfinite(g).mean()*100:.0f}% filled")
    return True


# ------------------------------------------------------------------ main entry
def prepare(cfg: dict, only: set[str] | None = None) -> dict:
    project = Path(cfg["_project"])
    build = C.build_dir(cfg)
    (build / "cache").mkdir(exist_ok=True)
    unzip_all(project)
    crs = detect_crs(cfg)
    log("project CRS:", crs.to_string())
    rep = {"crs": crs.to_string()}
    want = (lambda k: only is None or k in only)
    if want("dem") or not (build / "dem.npy").exists():
        geo = prepare_dem(cfg, build, crs)
    else:
        geo = Geo.load(build / "geo.json")
    rep["origin_latlon"] = geo.to_json()["origin_latlon"]
    if want("aerial"):
        rep["aerial_tiles"] = len(prepare_aerial(cfg, build, crs, geo) or [])
    if want("canopy"):
        rep["canopy"] = bool(prepare_canopy(cfg, build, crs, geo))
    if want("buildings"):
        rep["buildings"] = prepare_buildings(cfg, build, crs, geo) or 0
    if want("laser"):
        rep["laser"] = bool(prepare_laser(cfg, build, crs, geo))
    if cfg["data"].get("osm") and want("osm"):
        from . import osm
        try:
            rep["osm"] = osm.fetch(cfg, build, geo)
        except Exception as e:  # noqa: BLE001
            log(f"OSM download failed ({e}) - continuing without OSM extras")
            rep["osm"] = None
    C.write_resolved(cfg)
    return rep
