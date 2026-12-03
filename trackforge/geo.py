"""Coordinate handling. All geodata is brought into ONE projected metric CRS (the project CRS) and then shifted
by a round origin so Blender works with small numbers: local = projected - origin. +X east, +Y north, Z up (metres)."""
from __future__ import annotations

import json
from pathlib import Path

from pyproj import CRS, Transformer


class Geo:
    def __init__(self, crs: str, origin: tuple[float, float], z_offset: float = 0.0):
        self.crs = CRS.from_user_input(crs)
        if not self.crs.is_projected:
            raise ValueError(f"Project CRS {crs} is not projected (metres). Use the national grid or UTM, e.g. EPSG:25832.")
        self.origin = (float(origin[0]), float(origin[1]))
        self.z_offset = float(z_offset)
        self._to_ll = Transformer.from_crs(self.crs, "EPSG:4326", always_xy=True)
        self._from_ll = Transformer.from_crs("EPSG:4326", self.crs, always_xy=True)

    # projected <-> local
    def to_local(self, x, y):
        return x - self.origin[0], y - self.origin[1]

    def to_proj(self, lx, ly):
        return lx + self.origin[0], ly + self.origin[1]

    # lat/lon <-> local
    def ll_to_local(self, lat, lon):
        x, y = self._from_ll.transform(lon, lat)
        return self.to_local(x, y)

    def local_to_ll(self, lx, ly):
        lon, lat = self._to_ll.transform(*self.to_proj(lx, ly))
        return lat, lon

    def transformer_from(self, src_crs) -> Transformer | None:
        src = CRS.from_user_input(src_crs)
        if src == self.crs:
            return None
        return Transformer.from_crs(src, self.crs, always_xy=True)

    def to_json(self) -> dict:
        lat, lon = self.local_to_ll(0, 0)
        return {"crs": self.crs.to_string(), "crs_name": self.crs.name, "origin": list(self.origin),
                "z_offset": self.z_offset, "origin_latlon": [lat, lon]}

    def save(self, path: Path):
        path.write_text(json.dumps(self.to_json(), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "Geo":
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(d["crs"], d["origin"], d.get("z_offset", 0.0))


def utm_epsg_for(lat: float, lon: float) -> str:
    zone = int((lon + 180) // 6) + 1
    return f"EPSG:{(32600 if lat >= 0 else 32700) + zone}"
