"""Project configuration: track.yaml -> validated dict -> build/config.json (read by the Blender stages).

Every key has a default here, so a track.yaml only needs what differs. Unknown keys are reported
(typos are the most common mistake) but never fatal.
"""
from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent

DEFAULTS: dict = {
    "track": {
        "id": "my_track",
        "name": "My Track",
        "author": "",
        "country": "generic",          # kits/countries/<country>.yaml
        "city": "",
        "description": "",
        "tags": ["countryside", "public road"],
        "url": "",
        "layouts": [{"id": "main", "name": None, "type": "auto", "start_m": 0, "end_m": None,
                     "reverse": False, "pit_boxes": 4, "grid": "staggered"}],
    },
    "ac": {"folder": "C:/Program Files (x86)/Steam/steamapps/common/assettocorsa"},
    "blender": {"executable": "auto"},
    "data": {
        "crs": "auto",                 # EPSG of your geodata, e.g. EPSG:25832. auto = read from the files
        "dem": "data/dem",             # terrain: GeoTIFF / ASC / XYZ / anything GDAL reads (file, folder or list)
        "aerial": "data/aerial",       # orthophoto: GeoTIFF / JPG+world file / JP2 / ...
        "buildings": "data/buildings", # optional: CityGML LoD1/LoD2, GeoJSON, Shapefile, GeoPackage
        "laser": "data/laser",         # optional: LAS/LAZ point cloud for a precise road surface
        "canopy": "data/canopy",       # optional: nDSM / canopy height raster (trees)
        "osm": True,                   # optional: OpenStreetMap extras (landuse, tree rows, lamps, signs, barriers)
        "credit": "",                  # attribution text for your data sources (goes into ui_track.json)
    },
    "area": {
        "buffer_m": 400,               # detailed area around the road (terrain + aerial + objects)
        "terrain_grid_m": 2.0,         # terrain mesh resolution near the road
        "terrain_far_grid_m": 8.0,     # resolution further away
        "near_band_m": 120,            # width of the fine terrain band on each side of the road
        "tile_m": 250,                 # terrain / aerial tile size
        "aerial_px_per_tile": 2048,
    },
    "road": {
        "width_m": 6.0,
        "shoulder_m": 1.0,
        "smoothing_m": 20,
        "smoothing_laser_m": 8,
        "max_crossfall": 0.06,
        "terrain_sink_m": 0.25,
        "terrain_blend_m": 25,
        "surface": "asphalt_worn",     # asphalt_new | asphalt_worn | asphalt_old
        "markings": "kit",             # kit | none | edges | center | both
        "wear": "medium",              # none | light | medium | heavy
        "chunk_m": 400,
    },
    "sections": [],                    # [{from_m, to_m, village, sidewalk, guardrail, markings, wall, ...}]
    "detail": {
        "level": "high",               # medium | high | ultra
        "buildings_max_dist_m": 350,
        "trees": "auto",               # auto | none
        "trees_max_dist_m": 400,
        "tree_density": 1.0,
        "conifer_share": "auto",       # auto (from kit) or 0..1
        "grass_cards": True,
        "delineators": "kit",          # kit | none
        "street_lamps": "osm",         # osm | none
        "signs": "osm",                # osm | none
        "fences_walls": "osm",
        "seed": 7,
    },
    "lighting": {"night_lights": True, "lamp_color": [14, 10, 6], "lamp_range_m": 24},
    "walk": {"mapillary_token": "", "panoramax_api": "https://api.panoramax.xyz/api", "use_features": True},
    "budget": {"max_tris_million": 8.0, "max_meshes": 2500, "max_texture_px": 2048},
    "qa": {"driver_views_every_m": 250, "resolution": [1280, 720]},
}

LEVEL_SCALE = {"medium": 0.6, "high": 1.0, "ultra": 1.5}


def _merge(base: dict, over: dict, path: str, unknown: list) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        p = f"{path}.{k}" if path else k
        if k not in base:
            unknown.append(p)
            out[k] = v
        elif isinstance(base[k], dict) and isinstance(v, dict):
            out[k] = _merge(base[k], v, p, unknown)
        else:
            out[k] = v
    return out


class ConfigError(Exception):
    pass


def load(project: str | Path) -> tuple[dict, list[str]]:
    """Returns (config, warnings). project = folder that contains track.yaml (or the file itself)."""
    project = Path(project)
    f = project if project.is_file() else project / "track.yaml"
    if not f.exists():
        raise ConfigError(f"No track.yaml in {project}. Create a project first: tf new <folder>")
    try:
        raw = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise ConfigError(f"track.yaml is not valid YAML: {e}") from None
    unknown: list[str] = []
    cfg = _merge(DEFAULTS, raw, "", unknown)
    root = f.parent.resolve()
    cfg["_project"] = str(root)
    cfg["_repo"] = str(REPO)
    warnings = [f"unknown key '{u}' (typo?)" for u in unknown]
    warnings += validate(cfg)
    cfg["_kit"] = load_kit(cfg["track"]["country"])
    return cfg, warnings


def validate(cfg: dict) -> list[str]:
    w = []
    tid = cfg["track"]["id"]
    if not re.fullmatch(r"[a-z0-9_]+", tid):
        raise ConfigError(f"track.id '{tid}' must be lowercase letters, digits and _ only (it becomes the AC folder name)")
    for lay in cfg["track"]["layouts"]:
        if not re.fullmatch(r"[a-z0-9_]+", str(lay.get("id", ""))):
            raise ConfigError(f"layout id '{lay.get('id')}' must be lowercase letters, digits and _ only")
        if lay.get("type", "auto") not in ("auto", "circuit", "point_to_point"):
            raise ConfigError(f"layout {lay['id']}: type must be auto, circuit or point_to_point")
    if cfg["detail"]["level"] not in LEVEL_SCALE:
        raise ConfigError("detail.level must be medium, high or ultra")
    for s in cfg["sections"]:
        if "from_m" not in s or "to_m" not in s:
            raise ConfigError(f"every entry in sections needs from_m and to_m: {s}")
    if not (2.5 <= float(cfg["road"]["width_m"]) <= 20):
        w.append("road.width_m looks unusual (2.5-20 m expected)")
    acf = Path(cfg["ac"]["folder"])
    if not (acf / "content" / "tracks").exists():
        w.append(f"ac.folder '{acf}' has no content/tracks folder - export will fail until it is set correctly")
    return w


def load_kit(country: str) -> dict:
    kits = REPO / "kits" / "countries"
    base = yaml.safe_load((kits / "generic.yaml").read_text(encoding="utf-8"))
    code = (country or "generic").lower()
    f = kits / f"{code}.yaml"
    if code != "generic" and f.exists():
        unknown: list[str] = []
        base = _merge(base, yaml.safe_load(f.read_text(encoding="utf-8")) or {}, "", unknown)
    base["_code"] = code if f.exists() else "generic"
    return base


def build_dir(cfg: dict) -> Path:
    d = Path(cfg["_project"]) / "build"
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_resolved(cfg: dict) -> Path:
    """Writes build/config.json - the only config the Blender side reads."""
    p = build_dir(cfg) / "config.json"
    p.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    return p


def resolve_paths(cfg: dict, key: str) -> list[Path]:
    """data.<key> may be a file, a folder or a list of both. Returns existing files."""
    v = cfg["data"].get(key)
    if not v or v is True:
        return []
    items = v if isinstance(v, list) else [v]
    out: list[Path] = []
    root = Path(cfg["_project"])
    for it in items:
        p = Path(it)
        if not p.is_absolute():
            p = root / p
        if p.is_dir():
            out += sorted(x for x in p.rglob("*") if x.is_file() and not x.name.startswith((".", "_PUT_FILES")))
        elif p.exists():
            out.append(p)
    return out


def ac_track_dir(cfg: dict) -> Path:
    return Path(cfg["ac"]["folder"]) / "content" / "tracks" / cfg["track"]["id"]
