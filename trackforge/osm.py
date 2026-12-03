"""OpenStreetMap extras (optional, needs internet). Everything here only ADDS detail - the user's own geodata
and the traced road always win. Data (c) OpenStreetMap contributors, ODbL - credited in ui_track.json.

build/osm.json:
  roads     [{id, tags, pts}]               all highways (side roads, route hint)
  areas     [{kind, tags, outer, inners}]   landuse / natural / leisure polygons
  lines     [{kind, tags, pts}]             barriers (guard_rail, wall, fence, hedge ...), tree rows, power lines
  points    [{kind, tags, pt}]              trees, lamps, bus stops, signs, poles, benches ...
  buildings [{id, footprint, height, levels, roof, tags}]
"""
from __future__ import annotations

import heapq
import json
import math
import time
from pathlib import Path

import numpy as np
import requests

from .geo import Geo

ENDPOINTS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
             "https://maps.mail.ru/osm/tools/overpass/api/interpreter"]
DRIVABLE = {"motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential", "service",
            "living_street", "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link", "track", "road"}

QUERY = """[out:json][timeout:180];
(
  way["highway"]({b});
  way["landuse"]({b}); way["natural"]({b}); way["leisure"~"park|garden|pitch|playground"]({b});
  relation["landuse"]({b}); relation["natural"~"wood|water|scrub|wetland"]({b});
  way["barrier"]({b});
  way["building"]({b});
  way["power"~"^(line|minor_line)$"]({b});
  way["waterway"]({b});
  node["natural"="tree"]({b});
  node["highway"~"street_lamp|bus_stop|traffic_signals|crossing|stop|give_way|milestone"]({b});
  node["traffic_sign"]({b});
  node["power"~"^(pole|tower)$"]({b});
  node["man_made"~"utility_pole|mast"]({b});
  node["amenity"~"bench|waste_basket|post_box|recycling|telephone"]({b});
  node["public_transport"="platform"]({b});
);
out geom qt;"""


def log(*a):
    print("[osm]", *a, flush=True)


def _bbox_ll(build: Path, geo: Geo, margin: float):
    dem = json.loads((build / "dem.json").read_text())
    x0, y1 = dem["x0"], dem["y0"]; x1 = x0 + dem["w"] * dem["res"]; y0 = y1 - dem["h"] * dem["res"]
    lats, lons = [], []
    for x, y in ((x0 - margin, y0 - margin), (x1 + margin, y1 + margin), (x0 - margin, y1 + margin), (x1 + margin, y0 - margin)):
        la, lo = geo.local_to_ll(x, y); lats.append(la); lons.append(lo)
    return min(lats), min(lons), max(lats), max(lons)


def _download(q: str) -> dict:
    last = None
    for ep in ENDPOINTS:
        for attempt in range(2):
            try:
                r = requests.post(ep, data={"data": q}, timeout=240, headers={"User-Agent": "trackforge/0.1 (AC track builder)"})
                if r.status_code == 200:
                    return r.json()
                last = f"{ep}: HTTP {r.status_code}"
                time.sleep(5 * (attempt + 1))
            except requests.RequestException as e:
                last = f"{ep}: {e}"
    raise RuntimeError(f"Overpass not reachable ({last})")


def fetch(cfg: dict, build: Path, geo: Geo, force: bool = False) -> dict:
    out_f = build / "osm.json"
    if out_f.exists() and not force:
        d = json.loads(out_f.read_text(encoding="utf-8"))
        return {k: len(v) for k, v in d.items() if isinstance(v, list)}
    s, w, n, e = _bbox_ll(build, geo, 50)
    log(f"downloading OpenStreetMap {s:.4f},{w:.4f} .. {n:.4f},{e:.4f}")
    raw = _download(QUERY.format(b=f"{s},{w},{n},{e}"))
    tr = lambda la, lo: [round(v, 2) for v in geo.ll_to_local(la, lo)]  # noqa: E731
    out = {"roads": [], "areas": [], "lines": [], "points": [], "buildings": [], "credit": "(c) OpenStreetMap contributors, ODbL"}
    for el in raw.get("elements", []):
        t = el.get("tags", {})
        if el["type"] == "node":
            kind = _point_kind(t)
            if kind:
                out["points"].append({"kind": kind, "tags": t, "pt": tr(el["lat"], el["lon"])})
        elif el["type"] == "way" and "geometry" in el:
            pts = [tr(g["lat"], g["lon"]) for g in el["geometry"] if g]
            if len(pts) < 2:
                continue
            closed = pts[0] == pts[-1] and len(pts) >= 4
            if "building" in t and closed:
                out["buildings"].append({"id": f"osm_{el['id']}", "source": "osm", "footprint": pts[:-1], "tags": t,
                                         "height": _f(t.get("height")), "levels": _f(t.get("building:levels")),
                                         "roof": t.get("roof:shape", "")})
            elif "highway" in t:
                out["roads"].append({"id": el["id"], "tags": t, "pts": pts})
            elif "barrier" in t or t.get("natural") == "tree_row" or "power" in t or "waterway" in t:
                kind = t.get("barrier") or ("tree_row" if t.get("natural") == "tree_row" else t.get("power") or "waterway")
                out["lines"].append({"kind": kind, "tags": t, "pts": pts})
            elif closed:
                kind = _area_kind(t)
                if kind:
                    out["areas"].append({"kind": kind, "tags": t, "outer": pts[:-1], "inners": []})
        elif el["type"] == "relation":
            kind = _area_kind(t)
            if not kind:
                continue
            outers, inners = [], []
            for m in el.get("members", []):
                if m.get("type") != "way" or "geometry" not in m:
                    continue
                pts = [tr(g["lat"], g["lon"]) for g in m["geometry"] if g]
                (inners if m.get("role") == "inner" else outers).append(pts)
            for ring in _join_rings(outers):
                out["areas"].append({"kind": kind, "tags": t, "outer": ring, "inners": _join_rings(inners)})
    out_f.write_text(json.dumps(out), encoding="utf-8")
    rep = {k: len(v) for k, v in out.items() if isinstance(v, list)}
    log("saved", rep)
    return rep


def _f(v):
    try:
        return float(str(v).split(";")[0].replace(",", ".").replace(" m", "").replace("m", ""))
    except (TypeError, ValueError):
        return None


def _point_kind(t: dict) -> str | None:
    if t.get("natural") == "tree":
        return "tree"
    hw = t.get("highway")
    if hw in ("street_lamp", "bus_stop", "traffic_signals", "crossing", "stop", "give_way", "milestone"):
        return hw
    if "traffic_sign" in t:
        return "traffic_sign"
    if t.get("power") in ("pole", "tower") or t.get("man_made") in ("utility_pole", "mast"):
        return "pole" if t.get("power") != "tower" else "tower"
    if t.get("amenity") in ("bench", "waste_basket", "post_box", "recycling", "telephone"):
        return t["amenity"]
    if t.get("public_transport") == "platform":
        return "bus_stop"
    return None


def _area_kind(t: dict) -> str | None:
    lu, na, le = t.get("landuse"), t.get("natural"), t.get("leisure")
    if lu == "forest" or na == "wood":
        return "forest"
    if na == "scrub" or na == "heath":
        return "scrub"
    if lu in ("orchard", "vineyard"):
        return lu
    if lu in ("farmland",):
        return "farmland"
    if lu in ("meadow", "grass", "village_green") or na == "grassland" or le in ("park", "pitch", "playground", "garden"):
        return "grass"
    if lu in ("residential", "farmyard", "allotments", "cemetery", "commercial", "retail"):
        return "settlement"
    if lu == "industrial":
        return "industrial"
    if na in ("water", "wetland") or lu in ("reservoir", "basin"):
        return "water"
    return None


def _join_rings(ways: list[list]) -> list[list]:
    """Joins open way pieces of a multipolygon into closed rings (good enough for landuse)."""
    rings, pending = [], [w[:] for w in ways if len(w) >= 2]
    while pending:
        cur = pending.pop(0)
        changed = True
        while cur[0] != cur[-1] and changed:
            changed = False
            for i, w in enumerate(pending):
                if w[0] == cur[-1]:
                    cur += w[1:]
                elif w[-1] == cur[-1]:
                    cur += w[::-1][1:]
                elif w[-1] == cur[0]:
                    cur = w + cur[1:]
                elif w[0] == cur[0]:
                    cur = w[::-1] + cur[1:]
                else:
                    continue
                pending.pop(i); changed = True
                break
        if len(cur) >= 4:
            rings.append(cur[:-1] if cur[0] == cur[-1] else cur)
    return rings


# ------------------------------------------------------------------ route hint
def route(build: Path, geo: Geo, waypoints_ll: list[tuple[float, float]], closed: bool = False) -> dict:
    """Shortest path through OSM roads via the given (lat, lon) waypoints -> build/route_hint.json.
    The trace stage turns this into an editable curve - the user then corrects it on the aerial image."""
    d = json.loads((build / "osm.json").read_text(encoding="utf-8"))
    nodes: dict[tuple, int] = {}
    xy: list = []
    adj: dict[int, list] = {}

    def nid(p):
        k = (round(p[0], 1), round(p[1], 1))
        if k not in nodes:
            nodes[k] = len(xy); xy.append(p); adj[nodes[k]] = []
        return nodes[k]

    for r in d["roads"]:
        if r["tags"].get("highway") not in DRIVABLE:
            continue
        ids = [nid(p) for p in r["pts"]]
        oneway = r["tags"].get("oneway") == "yes"
        for a, b in zip(ids, ids[1:]):
            L = math.dist(xy[a], xy[b])
            adj[a].append((b, L))
            if not oneway:
                adj[b].append((a, L))
    if not xy:
        raise RuntimeError("no drivable OSM roads in the area")
    XY = np.array(xy)
    wps = [geo.ll_to_local(la, lo) for la, lo in waypoints_ll]
    if closed:
        wps.append(wps[0])
    snap = [int(np.argmin(np.hypot(XY[:, 0] - x, XY[:, 1] - y))) for x, y in wps]
    path: list[int] = []
    for a, b in zip(snap, snap[1:]):
        dist = {a: 0.0}; prev = {}; pq = [(0.0, a)]
        while pq:
            dd, u = heapq.heappop(pq)
            if u == b:
                break
            if dd > dist.get(u, 1e18):
                continue
            for v, L in adj[u]:
                nd = dd + L
                if nd < dist.get(v, 1e18):
                    dist[v] = nd; prev[v] = u; heapq.heappush(pq, (nd, v))
        if b not in dist:
            raise RuntimeError("waypoints are not connected through OSM roads - add a waypoint in between")
        seg = [b]
        while seg[-1] != a:
            seg.append(prev[seg[-1]])
        seg = seg[::-1]
        path += seg if not path else seg[1:]
    pts = XY[path].tolist()
    L = float(np.sum(np.hypot(*np.diff(np.array(pts), axis=0).T)))
    (build / "route_hint.json").write_text(json.dumps({"points": pts, "closed": closed, "length_m": L}), encoding="utf-8")
    return {"points": len(pts), "length_m": round(L)}
