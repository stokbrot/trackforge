"""Street-level walk along the road: the track rendered from the driver's seat every N metres + a Street View link per station.
Optionally real photos at the same positions (own photos / Mapillary / Panoramax) are placed next to the render.

Sources (any combination, best first):
  photos      the person's own geotagged photos/frames in <project>/data/photos (EXIF GPS, optional compass)
  mapillary   open street-level imagery (CC BY-SA 4.0), free token from mapillary.com/dashboard/developers
              -> positions corrected by structure-from-motion, plus detected objects (signs, lamps, poles ...)
  panoramax   open street-level imagery (mostly CC BY-SA / etalab), no token
Google Street View is never downloaded or stored: every station gets a link that Claude opens in the browser to LOOK at it.

Writes build/walk/walk.json, build/walk/ref/*.jpg, build/walk/features.json (mapillary objects).
The qa stage with opts {"walk": true} renders build/walk/render/*.jpg from the same poses, then
compose() makes qa/walk/<station>.jpg = real | render, side by side, with station + source in the label.
"""
from __future__ import annotations

import io
import json
import math
import os
import time
from pathlib import Path

import numpy as np

UA = {"User-Agent": "stokbrot-trackforge (github.com/stokbrot/trackforge)"}
OUT_W, OUT_H = 1280, 720


# ---------------------------------------------------------------- geometry helpers
class RoadLite:
    def __init__(self, f: Path):
        d = np.load(f)
        self.P, self.T, self.N, self.S = d["P"], d["T"], d["NRM"], d["S"]
        self.HL, self.HR, self.cyclic = d["HL"], d["HR"], bool(d["cyclic"])

    def nearest(self, x, y):
        d = np.hypot(self.P[:, 0] - x, self.P[:, 1] - y); i = int(np.argmin(d))
        lat = float((np.array([x, y]) - self.P[i]) @ self.N[i])
        return i, lat, float(d[i])

    def index_at(self, s):
        return int(np.clip(np.searchsorted(self.S, s), 0, len(self.S) - 1))


def _north_offset(geo, x, y):
    """Grid convergence: angle (rad) between grid north (+Y) and true north at local x,y."""
    lat, lon = geo.local_to_ll(x, y)
    x2, y2 = geo.ll_to_local(lat + 0.001, lon)
    return math.atan2(x2 - x, y2 - y)


def compass_to_dir(geo, x, y, compass_deg):
    """Compass heading (0 = true north, clockwise) -> unit vector in local metres."""
    a = math.radians(compass_deg) + _north_offset(geo, x, y)
    return [math.sin(a), math.cos(a)]


def dir_to_compass(geo, x, y, d):
    return (math.degrees(math.atan2(d[0], d[1]) - _north_offset(geo, x, y))) % 360


def _ang(a, b):
    return math.degrees(math.acos(max(-1.0, min(1.0, a[0] * b[0] + a[1] * b[1]))))


# ---------------------------------------------------------------- images
def _get(url, params=None, timeout=60, tries=3):
    import requests
    for k in range(tries):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=timeout)
            if r.status_code == 429:
                time.sleep(5 * (k + 1)); continue
            r.raise_for_status()
            return r
        except Exception:
            if k == tries - 1:
                raise
            time.sleep(2 * (k + 1))


def equirect_to_persp(img, yaw_deg, fov_deg=90.0, w=OUT_W, h=OUT_H, pitch_deg=0.0):
    """Cut a pinhole view out of a 360° equirectangular panorama. yaw relative to the panorama's centre column."""
    from PIL import Image
    src = np.asarray(img.convert("RGB")); H, W = src.shape[:2]
    f = (w / 2) / math.tan(math.radians(fov_deg) / 2)
    u, v = np.meshgrid(np.arange(w) - w / 2 + 0.5, np.arange(h) - h / 2 + 0.5)
    x, y, z = u, -v, np.full_like(u, f)                                       # camera: x right, y up, z forward
    p = math.radians(pitch_deg)
    y, z = y * math.cos(p) + z * math.sin(p), -y * math.sin(p) + z * math.cos(p)
    lon = np.arctan2(x, z) + math.radians(yaw_deg); lat = np.arctan2(y, np.hypot(x, z))
    cx = ((lon / (2 * math.pi) + 0.5) % 1.0) * W; cy = (0.5 - lat / math.pi) * H
    out = src[np.clip(cy.astype(int), 0, H - 1), np.clip(cx.astype(int), 0, W - 1)]
    return Image.fromarray(out)


def _fit(img, w=OUT_W, h=OUT_H):
    """Centre-crop a perspective photo to 16:9 (keeps the horizontal field of view when it is wider than 16:9)."""
    iw, ih = img.size
    if iw / ih > w / h:
        nw = int(ih * w / h); img = img.crop(((iw - nw) // 2, 0, (iw - nw) // 2 + nw, ih))
        return img.resize((w, h)), nw / iw
    nh = int(iw * h / w); img = img.crop((0, (ih - nh) // 2, iw, (ih - nh) // 2 + nh))
    return img.resize((w, h)), 1.0


# ---------------------------------------------------------------- sources
def _exif_photos(prj: Path, geo):
    from PIL import Image, ExifTags
    out = []
    for p in sorted((prj / "data" / "photos").rglob("*")):
        if p.suffix.lower() not in (".jpg", ".jpeg", ".png", ".heic", ".webp"):
            continue
        try:
            im = Image.open(p); ex = im.getexif(); gps = ex.get_ifd(ExifTags.IFD.GPSInfo)
        except Exception:
            continue
        if not gps or 2 not in gps:
            continue

        def dms(v, ref):
            d = float(v[0]) + float(v[1]) / 60 + float(v[2]) / 3600
            return -d if ref in ("S", "W") else d
        lat, lon = dms(gps[2], gps.get(1, "N")), dms(gps[4], gps.get(3, "E"))
        x, y = geo.ll_to_local(lat, lon)
        comp = float(gps[17]) if 17 in gps else None                            # GPSImgDirection
        exif2 = ex.get_ifd(ExifTags.IFD.Exif)
        f35 = exif2.get(41989)                                                  # FocalLengthIn35mmFilm
        fov = 2 * math.degrees(math.atan(18 / float(f35))) if f35 else 65.0
        pano = im.size[0] == 2 * im.size[1]
        out.append({"source": "photos", "id": p.name, "path": str(p), "x": x, "y": y, "compass": comp,
                    "fov": 360.0 if pano else fov, "pano": pano, "captured": str(ex.get(306, "")),
                    "credit": "own photo", "license": "own", "h_m": 1.6})
    return out


def _bboxes(road, geo, pad=40.0, max_deg=0.009):
    """Road split into lat/lon boxes small enough for the APIs (Mapillary: < 0.01 deg² per request)."""
    ll = np.array([geo.local_to_ll(x, y) for x, y in road.P[::10]])
    boxes = []; start = 0
    for k in range(1, len(ll) + 1):
        seg = ll[start:k]
        if k == len(ll) or np.ptp(seg[:, 0]) > max_deg * 0.8 or np.ptp(seg[:, 1]) > max_deg * 0.8:
            seg = ll[start:max(k, start + 1)]
            pl = pad / 111000; pn = pad / (111000 * math.cos(math.radians(seg[:, 0].mean())))
            boxes.append((seg[:, 1].min() - pn, seg[:, 0].min() - pl, seg[:, 1].max() + pn, seg[:, 0].max() + pl))
            start = max(k - 1, start + 1)
    return boxes


def _mapillary(road, geo, token):
    imgs, feats = {}, {}
    for b in _bboxes(road, geo):
        bb = ",".join(f"{v:.6f}" for v in b)
        r = _get("https://graph.mapillary.com/images", {
            "access_token": token, "bbox": bb, "limit": 2000,
            "fields": "id,computed_geometry,geometry,computed_compass_angle,compass_angle,captured_at,is_pano,"
                      "thumb_2048_url,camera_parameters,camera_type,width,height,creator"})
        for it in r.json().get("data", []):
            g = (it.get("computed_geometry") or it.get("geometry") or {}).get("coordinates")
            if not g:
                continue
            x, y = geo.ll_to_local(g[1], g[0])
            comp = it.get("computed_compass_angle", it.get("compass_angle"))
            pano = bool(it.get("is_pano")) or it.get("camera_type") in ("spherical", "equirectangular")
            cp = it.get("camera_parameters") or []
            fov = 2 * math.degrees(math.atan(0.5 / cp[0])) if cp and cp[0] else 70.0
            imgs[it["id"]] = {"source": "mapillary", "id": it["id"], "url": it.get("thumb_2048_url"), "x": x, "y": y,
                              "compass": comp, "pano": pano, "fov": 360.0 if pano else fov,
                              "captured": time.strftime("%Y-%m-%d", time.gmtime((it.get("captured_at") or 0) / 1000)),
                              "credit": "Mapillary" + (f" / {it['creator'].get('username')}" if it.get("creator") else ""),
                              "license": "CC BY-SA 4.0", "h_m": 2.0}
        r = _get("https://graph.mapillary.com/map_features", {
            "access_token": token, "bbox": bb, "limit": 2000,
            "fields": "id,object_value,object_type,geometry,aligned_direction,first_seen_at,last_seen_at"})
        for it in r.json().get("data", []):
            g = (it.get("geometry") or {}).get("coordinates")
            if not g:
                continue
            x, y = geo.ll_to_local(g[1], g[0])
            i, lat, d = road.nearest(x, y)
            if d > 30:
                continue
            fd = it.get("aligned_direction")
            feats[it["id"]] = {"id": it["id"], "value": it.get("object_value"), "type": it.get("object_type"),
                               "x": round(x, 2), "y": round(y, 2), "station_m": float(road.S[i]),
                               "side": "left" if lat > 0 else "right", "offset_m": round(abs(lat), 1),
                               "faces": compass_to_dir(geo, x, y, fd) if fd is not None else None,
                               "last_seen": it.get("last_seen_at")}
    return list(imgs.values()), list(feats.values())


def _panoramax(road, geo, api="https://api.panoramax.xyz/api"):
    out = {}
    for b in _bboxes(road, geo, max_deg=0.02):
        r = _get(f"{api}/search", {"bbox": ",".join(f"{v:.6f}" for v in b), "limit": 1000})
        for f in r.json().get("features", []):
            g = (f.get("geometry") or {}).get("coordinates"); pr = f.get("properties", {})
            if not g:
                continue
            x, y = geo.ll_to_local(g[1], g[0])
            fov = float((pr.get("pers:interior_orientation") or {}).get("field_of_view") or 70)
            a = f.get("assets", {})
            url = (a.get("hd") or a.get("sd") or a.get("thumb") or {}).get("href")
            out[f["id"]] = {"source": "panoramax", "id": f["id"], "url": url, "x": x, "y": y,
                            "compass": pr.get("view:azimuth"), "pano": fov >= 359, "fov": fov,
                            "captured": str(pr.get("datetime", ""))[:10],
                            "credit": "Panoramax" + (f" / {pr['geovisio:producer']}" if pr.get("geovisio:producer") else ""),
                            "license": pr.get("license", "see panoramax.xyz"), "h_m": 2.0}
    return list(out.values())


# ---------------------------------------------------------------- main
def google_link(lat, lon, compass):
    return (f"https://www.google.com/maps/@?api=1&map_action=pano&viewpoint={lat:.6f},{lon:.6f}"
            f"&heading={compass:.0f}&pitch=0&fov=90")


def fetch(cfg: dict, every: float = 50.0, sources=(), at=None,
          radius: float = 15.0, max_age_years: float | None = None, reverse_ok: bool = True) -> dict:
    from PIL import Image
    from .geo import Geo
    prj = Path(cfg["_project"]); build = prj / "build"
    if not (build / "road.npz").exists():
        raise SystemExit("road not built yet - run: tf stage <project> road")
    geo = Geo.load(build / "geo.json"); road = RoadLite(build / "road.npz")
    wdir = build / "walk"; (wdir / "ref").mkdir(parents=True, exist_ok=True)
    wc = cfg.get("walk", {}) or {}
    cands, feats, notes = [], [], []
    if "photos" in sources:
        ph = _exif_photos(prj, geo); cands += ph; notes.append(f"photos: {len(ph)} geotagged")
    if "mapillary" in sources:
        tok = os.environ.get("MAPILLARY_TOKEN") or wc.get("mapillary_token")
        if tok:
            try:
                im, feats = _mapillary(road, geo, tok); cands += im
                notes.append(f"mapillary: {len(im)} images, {len(feats)} objects")
            except Exception as e:
                notes.append(f"mapillary failed: {e}")
        else:
            notes.append("mapillary: no token (set MAPILLARY_TOKEN or walk.mapillary_token in track.yaml)")
    if "panoramax" in sources:
        try:
            px = _panoramax(road, geo, wc.get("panoramax_api", "https://api.panoramax.xyz/api")); cands += px
            notes.append(f"panoramax: {len(px)} images")
        except Exception as e:
            notes.append(f"panoramax failed: {e}")

    # keep candidates on/near the road
    pool = []
    for c in cands:
        i, lat, d = road.nearest(c["x"], c["y"])
        H = road.HL[i] if lat > 0 else road.HR[i]
        if abs(lat) > H + 6:                                                      # not taken from the road
            continue
        c["i"], c["lat"] = i, lat; pool.append(c)
    stations = [float(s) for s in at] if at else list(np.arange(every / 2, road.S[-1], every))
    prio = {"photos": 0, "mapillary": 1, "panoramax": 2}
    year_now = time.gmtime().tm_year
    poses = []
    for s in stations:
        k = road.index_at(s); T = road.T[k]
        best = None
        for c in pool:
            ds = abs(road.S[c["i"]] - s)
            if road.cyclic:
                ds = min(ds, road.S[-1] - ds)
            if ds > radius:
                continue
            fwd = [float(T[0]), float(T[1])]
            if c["pano"]:
                look, back = fwd, False
            elif c["compass"] is None:
                look, back = fwd, False                                           # own photo without compass: assume driving direction
            else:
                d = compass_to_dir(geo, c["x"], c["y"], float(c["compass"]))
                a = _ang(d, fwd)
                if a < 40:
                    look, back = d, False
                elif reverse_ok and a > 140:
                    look, back = d, True                                         # looking against driving direction
                else:
                    continue
            try:
                age = year_now - int(str(c["captured"])[:4])
            except ValueError:
                age = 5
            if max_age_years and age > max_age_years:
                continue
            score = ds + 4 * prio[c["source"]] + 1.5 * age + (25 if back else 0) + abs(c["lat"]) * 0.5
            if best is None or score < best[0]:
                best = (score, c, look, back)
        if not best:
            continue
        _, c, look, back = best
        name = f"{int(round(s)):05d}" + ("_back" if back else "")
        ref = wdir / "ref" / f"{name}.jpg"
        try:
            if c["source"] == "photos":
                img = Image.open(c["path"])
            else:
                img = Image.open(io.BytesIO(_get(c["url"]).content))
            img = img.convert("RGB")
            if c["pano"]:
                comp0 = float(c["compass"] or 0)                                  # centre column of the panorama
                want = dir_to_compass(geo, c["x"], c["y"], look)
                img = equirect_to_persp(img, want - comp0, 90.0); fov = 90.0
            else:
                img, keep = _fit(img); fov = 2 * math.degrees(math.atan(math.tan(math.radians(c["fov"]) / 2) * keep))
            img.save(ref, quality=88)
        except Exception as e:
            notes.append(f"{name}: image failed ({e})"); continue
        lat_ll, lon_ll = geo.local_to_ll(c["x"], c["y"])
        comp = dir_to_compass(geo, c["x"], c["y"], look)
        poses.append({"name": name, "station_m": round(float(road.S[c["i"]]), 1), "x": round(c["x"], 2), "y": round(c["y"], 2),
                      "dir": [round(look[0], 4), round(look[1], 4)], "fov": round(fov, 1), "h_m": c["h_m"],
                      "against_driving": back, "source": c["source"], "id": c["id"], "captured": c["captured"],
                      "credit": c["credit"], "license": c["license"], "ref": f"ref/{name}.jpg",
                      "google": google_link(lat_ll, lon_ll, comp), "latlon": [round(lat_ll, 6), round(lon_ll, 6)]})
    # every other station: the track's own view from the driver's seat + a Street View link for Claude/the person to LOOK at
    side = -1 if (cfg.get("_kit") or {}).get("driving_side", "right") == "right" else 1
    missing = [s for s in stations if not any(abs(p["station_m"] - s) <= radius for p in poses)]
    links = []
    for s in missing:
        k = road.index_at(s); H = road.HL[k] if side > 0 else road.HR[k]
        x, y = road.P[k] + road.N[k] * side * H * 0.5; d = [float(road.T[k][0]), float(road.T[k][1])]
        la, lo = geo.local_to_ll(x, y); g = google_link(la, lo, dir_to_compass(geo, x, y, d))
        name = f"{int(round(s)):05d}"
        poses.append({"name": name, "station_m": round(float(road.S[k]), 1), "x": round(float(x), 2), "y": round(float(y), 2),
                      "dir": [round(d[0], 4), round(d[1], 4)], "fov": 80.0, "h_m": 1.4, "against_driving": False,
                      "source": "none", "id": "", "captured": "", "credit": "", "license": "", "ref": None,
                      "google": g, "latlon": [round(la, 6), round(lo, 6)]})
        links.append({"station_m": round(s), "google": g})
    poses.sort(key=lambda p: p["station_m"])
    res = {"poses": poses, "no_imagery": links, "notes": notes, "every_m": every}
    (wdir / "walk.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    if feats:
        (wdir / "features.json").write_text(json.dumps({"source": "Mapillary map features (CC BY-SA 4.0)",
                                                        "features": sorted(feats, key=lambda f: f["station_m"])}, indent=1))
    return res


def compose(cfg: dict) -> list[str]:
    """qa/walk/<name>.jpg = real (left) | trackforge render (right), labelled."""
    from PIL import Image, ImageDraw
    prj = Path(cfg["_project"]); wdir = prj / "build" / "walk"; out = prj / "qa" / "walk"; out.mkdir(parents=True, exist_ok=True)
    data = json.loads((wdir / "walk.json").read_text(encoding="utf-8"))
    made, md = [], ["# Walk along the road - compare the track with the real road (Street View link per station)", ""]
    for p in data["poses"]:
        b = wdir / "render" / f"{p['name']}.jpg"
        a = wdir / p["ref"] if p.get("ref") else None
        if not b.exists():
            continue
        B = Image.open(b).convert("RGB").resize((960, 540))
        if a is not None and a.exists():
            A = Image.open(a).convert("RGB").resize((960, 540))
            C = Image.new("RGB", (1920, 580), (20, 18, 16)); C.paste(A, (0, 40)); C.paste(B, (960, 40))
            d = ImageDraw.Draw(C)
            d.text((10, 12), f"{p['station_m']:.0f} m  {'(looking back)' if p['against_driving'] else ''}  REAL: {p['source']} {p['captured']}  {p['credit']}", fill=(240, 220, 190))
            d.text((970, 12), "TRACKFORGE render (same position, direction, field of view)", fill=(233, 169, 91))
        else:
            C = Image.new("RGB", (960, 580), (20, 18, 16)); C.paste(B, (0, 40)); d = ImageDraw.Draw(C)
            d.text((10, 12), f"{p['station_m']:.0f} m  TRACKFORGE view from the driver's seat - compare with Street View at the link in walk.md", fill=(233, 169, 91))
        f = out / f"{p['name']}.jpg"; C.save(f, quality=85); made.append(f.name)
        md += [f"## {p['station_m']:.0f} m", f"![{p['name']}]({f.name})", f"[Street View here]({p['google']})", ""]
    (out / "walk.md").write_text("\n".join(md), encoding="utf-8")
    return made
