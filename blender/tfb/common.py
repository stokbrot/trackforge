"""Shared helpers for all Blender stages. Only bpy + numpy - no extra packages needed inside Blender.

Coordinates: local metres, +X east, +Y north, Z up (see build/geo.json). Every stage owns one or more
collections and rebuilds them completely, so stages can be re-run in any order without leftovers.
Materials carry custom properties read by the exporter:
  tf_lod = [lod_in, lod_out] metres (0 = always)   tf_shadow = 0/1   tf_kind = road|marking|terrain|tree_near|...
  tf_shader = AC shader override                    tf_vars = {ksAmbient: .., ...}
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector
from mathutils.kdtree import KDTree


def log(*a):
    print("[tf]", *a, flush=True)


# ------------------------------------------------------------------ grids (DEM, ground, canopy)
class Grid:
    """Raster in local coordinates. x0/y0 = top-left corner, row 0 = north."""

    def __init__(self, arr: np.ndarray, meta: dict):
        self.a = arr.astype(np.float32)
        self.x0, self.y0, self.res = float(meta["x0"]), float(meta["y0"]), float(meta["res"])
        self.h, self.w = self.a.shape

    @classmethod
    def load(cls, npy: Path, js: Path):
        return cls(np.load(npy), json.loads(js.read_text()))

    def bounds(self):
        return self.x0, self.y0 - self.h * self.res, self.x0 + self.w * self.res, self.y0

    def sample(self, x, y, nan_outside=False):
        x = np.asarray(x, np.float64); y = np.asarray(y, np.float64)
        c = (x - self.x0) / self.res - 0.5; r = (self.y0 - y) / self.res - 0.5
        out = (c < -0.5) | (r < -0.5) | (c > self.w - 0.5) | (r > self.h - 0.5)
        c = np.clip(c, 0, self.w - 1.0001); r = np.clip(r, 0, self.h - 1.0001)
        c0 = np.floor(c).astype(np.int64); r0 = np.floor(r).astype(np.int64); fc = c - c0; fr = r - r0
        a = self.a
        v = (a[r0, c0] * (1 - fc) * (1 - fr) + a[r0, c0 + 1] * fc * (1 - fr) +
             a[r0 + 1, c0] * (1 - fc) * fr + a[r0 + 1, c0 + 1] * fc * fr)
        if nan_outside:
            v = np.where(out, np.nan, v)
        return v

    def coords(self):
        """Pixel-centre coordinates (X, Y) of the whole grid."""
        xs = self.x0 + (np.arange(self.w) + 0.5) * self.res
        ys = self.y0 - (np.arange(self.h) + 0.5) * self.res
        return np.meshgrid(xs, ys)


# ------------------------------------------------------------------ road profile
class Road:
    """The traced road, sampled every metre (written by stage_road into build/road.npz)."""

    def __init__(self, f: Path):
        d = np.load(f)
        self.P = d["P"]; self.T = d["T"]; self.N = d["NRM"]; self.ZC = d["ZC"]; self.SL = d["SL"]
        self.HL = d["HL"]; self.HR = d["HR"]; self.S = d["S"]; self.cyclic = bool(d["cyclic"]); self.R = d["R"]
        self.n = len(self.P); self.length = float(self.S[-1] + (np.linalg.norm(self.P[0] - self.P[-1]) if self.cyclic else 0))
        self._kd = None

    def kd(self):
        if self._kd is None:
            self._kd = KDTree(self.n)
            for i, (x, y) in enumerate(self.P):
                self._kd.insert((x, y, 0), i)
            self._kd.balance()
        return self._kd

    def nearest(self, x, y):
        """-> (index, lateral offset (+ = left), distance)"""
        co, i, d = self.kd().find((x, y, 0))
        v = np.array([x, y]) - self.P[i]
        return i, float(v @ self.N[i]), d

    def nearest_many(self, X, Y):
        I = np.empty(len(X), np.int64); LAT = np.empty(len(X)); D = np.empty(len(X))
        kd = self.kd()
        for k, (x, y) in enumerate(zip(X, Y)):
            co, i, d = kd.find((x, y, 0)); I[k] = i; D[k] = d
            LAT[k] = (x - self.P[i, 0]) * self.N[i, 0] + (y - self.P[i, 1]) * self.N[i, 1]
        return I, LAT, D

    def surface_z(self, i, lat):
        """Height of the asphalt surface at station i, lateral offset lat (clamped to the asphalt)."""
        o = np.clip(lat, -self.HR[i], self.HL[i])
        return self.ZC[i] + self.SL[i] * o

    def point(self, i, lat, dz=0.0):
        i = int(i) % self.n
        x, y = self.P[i] + self.N[i] * lat
        return Vector((x, y, float(self.surface_z(i, lat)) + dz))

    def index_at(self, s):
        return int(np.clip(np.searchsorted(self.S, s), 0, self.n - 1))


# ------------------------------------------------------------------ context
class Ctx:
    def __init__(self, project: str, opts: dict | None = None):
        self.prj = Path(project).resolve()
        self.build = self.prj / "build"
        cf = self.build / "config.json"
        if not cf.exists():
            raise RuntimeError("build/config.json missing - run the stage through 'tf stage', not directly")
        self.cfg = json.loads(cf.read_text(encoding="utf-8"))
        self.kit = self.cfg["_kit"]
        self.repo = Path(self.cfg["_repo"])
        self.assets = self.repo / "assets"
        self.tid = self.cfg["track"]["id"]
        self.blend_path = self.prj / f"{self.tid}.blend"
        self.opts = opts or {}
        self.geo = json.loads((self.build / "geo.json").read_text()) if (self.build / "geo.json").exists() else None
        self.level = {"medium": 0.6, "high": 1.0, "ultra": 1.5}[self.cfg["detail"]["level"]]
        self.rng = np.random.default_rng(int(self.cfg["detail"].get("seed", 7)))
        self._grids: dict = {}
        self._road = None

    # grids
    def grid(self, name: str) -> Grid | None:
        if name not in self._grids:
            f = self.build / f"{name}.npy"
            j = self.build / f"{name}.json"
            if name == "ground" and not f.exists():
                f = self.build / "dem.npy"; j = self.build / "dem.json"
            self._grids[name] = Grid.load(f, j) if f.exists() and j.exists() else None
        return self._grids[name]

    def ground_z(self, x, y):
        g = self.grid("ground")
        if g is None:
            raise RuntimeError("no terrain data - run 'tf data <project>' first")
        return g.sample(x, y)

    @property
    def road(self) -> Road | None:
        if self._road is None and (self.build / "road.npz").exists():
            self._road = Road(self.build / "road.npz")
        return self._road

    def need_road(self) -> Road:
        if self.road is None:
            raise RuntimeError("no road yet - trace the road (stage 'trace') and run stage 'road' first")
        return self.road

    # sections (from track.yaml) as per-metre arrays
    def section_values(self, key: str, default=None) -> list:
        r = self.need_road()
        out = [default] * r.n
        for s in self.cfg.get("sections", []):
            if key in s:
                a = r.index_at(float(s["from_m"])); b = r.index_at(float(s["to_m"]))
                for i in range(a, b + 1):
                    out[i] = s[key]
        return out

    def osm(self) -> dict | None:
        f = self.build / "osm.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None

    def tex(self, name: str) -> str:
        for d in (self.prj / "textures", self.assets / "textures", self.build):
            p = d / name
            if p.exists():
                return str(p)
        raise FileNotFoundError(f"texture {name} not found (assets/textures or <project>/textures)")


# ------------------------------------------------------------------ scene helpers
def collection(name: str, clear: bool = False, parent=None, hidden: bool = False):
    c = bpy.data.collections.get(name)
    if c is None:
        c = bpy.data.collections.new(name)
        (parent or bpy.context.scene.collection).children.link(c)
    if clear:
        for o in list(c.all_objects):
            me = o.data if o.type == "MESH" else None
            bpy.data.objects.remove(o, do_unlink=True)
            if me is not None and me.users == 0:
                bpy.data.meshes.remove(me)
        for ch in list(c.children):
            bpy.data.collections.remove(ch)
    if hidden:
        c.hide_render = True; c.hide_viewport = True
    return c


def mesh(name: str, V, F, coll, uv=None, mats=(), face_mat=None, smooth=False):
    """V (n,3); F (m,k) array or list of index lists; uv per loop (sum(k),2) in face-loop order."""
    V = np.asarray(V, np.float32)
    if isinstance(F, np.ndarray):
        F = F.astype(np.int32); lt = np.full(len(F), F.shape[1], np.int32); flat = F.ravel()
    else:
        lt = np.array([len(f) for f in F], np.int32); flat = np.fromiter((i for f in F for i in f), np.int32, int(lt.sum()))
    me = bpy.data.meshes.new(name)
    me.vertices.add(len(V)); me.vertices.foreach_set("co", V.ravel())
    me.loops.add(len(flat)); me.loops.foreach_set("vertex_index", flat)
    me.polygons.add(len(lt))
    me.polygons.foreach_set("loop_start", np.concatenate([[0], np.cumsum(lt)[:-1]]).astype(np.int32))
    if face_mat is not None:
        me.polygons.foreach_set("material_index", np.asarray(face_mat, np.int32))
    me.update(calc_edges=True)
    if uv is not None:
        me.uv_layers.new(name="UVMap").data.foreach_set("uv", np.asarray(uv, np.float32).ravel())
    if smooth:
        me.polygons.foreach_set("use_smooth", np.ones(len(lt), bool))
    for m in mats:
        me.materials.append(m)
    o = bpy.data.objects.new(name, me)
    coll.objects.link(o)
    return o


def grid_faces(rows: int, cols: int) -> np.ndarray:
    """Quads of a rows x cols vertex grid (row-major), counter-clockwise when rows go +Y and cols go +X."""
    r, c = np.meshgrid(np.arange(rows - 1), np.arange(cols - 1), indexing="ij")
    a = (r * cols + c).ravel()
    return np.stack([a, a + 1, a + cols + 1, a + cols], 1)


def flip_down_faces(o):
    """Make all faces of a (flat-ish) mesh point up - AC renders one-sided, downward faces are invisible."""
    me = o.data
    n = 0
    for p in me.polygons:
        if p.normal.z < 0:
            p.flip(); n += 1
    me.update()
    return n


# ------------------------------------------------------------------ materials
def _img(path: str):
    name = os.path.basename(path)
    im = bpy.data.images.get(name)
    if im is None or bpy.path.abspath(im.filepath) != path:
        im = bpy.data.images.load(path, check_existing=True)
    return im


def set_props(m, lod=(0, 0), shadow=1, kind="", shader=None, vars=None):
    m["tf_lod"] = list(lod); m["tf_shadow"] = int(shadow); m["tf_kind"] = kind
    if shader:
        m["tf_shader"] = shader
    if vars:
        m["tf_vars"] = json.dumps(vars)
    return m


def mat_tex(name: str, diffuse: str, normal: str | None = None, alpha: bool = False, rough: float = 0.8, **props):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree; nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial"); b = nt.nodes.new("ShaderNodeBsdfPrincipled")
    b.inputs["Roughness"].default_value = rough
    t = nt.nodes.new("ShaderNodeTexImage"); t.image = _img(diffuse)
    nt.links.new(t.outputs["Color"], b.inputs["Base Color"])
    if alpha:
        nt.links.new(t.outputs["Alpha"], b.inputs["Alpha"])
        if hasattr(m, "blend_method"):
            m.blend_method = "CLIP" if bpy.app.version < (4, 2) else m.blend_method
        if hasattr(m, "surface_render_method"):
            m.surface_render_method = "DITHERED"
    if normal:
        tn = nt.nodes.new("ShaderNodeTexImage"); tn.image = _img(normal); tn.image.colorspace_settings.name = "Non-Color"
        nm = nt.nodes.new("ShaderNodeNormalMap"); nt.links.new(tn.outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], b.inputs["Normal"])
    nt.links.new(b.outputs["BSDF"], out.inputs["Surface"])
    set_props(m, **props)
    return m


def mat_rgb(name: str, rgb, **props):
    """Plain colour (the exporter writes an 8x8 texture for it)."""
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    b = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if b is None:
        m.node_tree.nodes.clear()
        out = m.node_tree.nodes.new("ShaderNodeOutputMaterial"); b = m.node_tree.nodes.new("ShaderNodeBsdfPrincipled")
        m.node_tree.links.new(b.outputs["BSDF"], out.inputs["Surface"])
    b.inputs["Base Color"].default_value = (*rgb[:3], 1)
    m.diffuse_color = (*rgb[:3], 1)
    set_props(m, **props)
    return m


# ------------------------------------------------------------------ asset library
LIB_COLL = "TF_LIBRARY"


def lib(name: str):
    """Object from assets/library/trackforge_lib.blend (appended once, kept in a hidden collection)."""
    o = bpy.data.objects.get(name)
    if o is not None and o.users_collection and o.users_collection[0].name == LIB_COLL:
        return o
    c = collection(LIB_COLL, hidden=True)
    # append the WHOLE library once: shared materials/textures are then loaded only once
    with bpy.data.libraries.load(_lib_file(), link=False) as (src, dst):
        if name not in src.objects:
            raise KeyError(f"asset '{name}' not in library ({_lib_file()})")
        dst.objects = [n for n in src.objects if bpy.data.objects.get(n) is None]
    for ob in dst.objects:
        if ob is not None:
            c.objects.link(ob); ob.location = (0, 0, 0)
    o = bpy.data.objects.get(name)
    return o


REPO = Path(__file__).resolve().parents[2]


def _lib_file() -> str:
    return str(REPO / "assets" / "library" / "trackforge_lib.blend")


def lib_names() -> list[str]:
    with bpy.data.libraries.load(_lib_file(), link=False) as (src, dst):
        return list(src.objects)


def instance(src, name: str, loc, coll, rot_z: float = 0.0, scale=1.0, rot=None):
    o = bpy.data.objects.new(name, src.data)
    o.location = loc
    o.rotation_euler = rot if rot is not None else (0, 0, rot_z)
    o.scale = (scale, scale, scale) if np.isscalar(scale) else scale
    coll.objects.link(o)
    return o


def hide_from_export(coll):
    coll["tf_no_export"] = 1


def smoothstep(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def poisson_points(rng, x0, y0, x1, y1, spacing, accept=None, max_n=200000):
    """Roughly evenly spread random points (jittered grid) - fast and good enough for vegetation."""
    xs = np.arange(x0, x1, spacing); ys = np.arange(y0, y1, spacing)
    X, Y = np.meshgrid(xs, ys)
    X = X.ravel() + rng.uniform(0, spacing, X.size); Y = Y.ravel() + rng.uniform(0, spacing, Y.size)
    if accept is not None:
        k = accept(X, Y); X, Y = X[k], Y[k]
    if len(X) > max_n:
        sel = rng.choice(len(X), max_n, replace=False); X, Y = X[sel], Y[sel]
    return X, Y


def points_in_poly(X, Y, poly) -> np.ndarray:
    """Even-odd rule, vectorised. poly (n,2)."""
    poly = np.asarray(poly); inside = np.zeros(len(X), bool)
    xj, yj = poly[-1]
    for xi, yi in poly:
        cond = ((yi > Y) != (yj > Y)) & (X < (xj - xi) * (Y - yi) / ((yj - yi) + 1e-12) + xi)
        inside ^= cond; xj, yj = xi, yi
    return inside


def polyline_dist(X, Y, pts) -> np.ndarray:
    """Distance of points to a polyline (n,2)."""
    P = np.asarray(pts, np.float64); d = np.full(len(X), np.inf)
    for a, b in zip(P[:-1], P[1:]):
        ab = b - a; L2 = float(ab @ ab) + 1e-12
        t = np.clip(((X - a[0]) * ab[0] + (Y - a[1]) * ab[1]) / L2, 0, 1)
        d = np.minimum(d, np.hypot(X - a[0] - t * ab[0], Y - a[1] - t * ab[1]))
    return d


def angle_of(v) -> float:
    return math.atan2(v[1], v[0])
