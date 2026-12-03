"""Tests that run without Blender: DDS encoder, kn5 writer/reader round trip, config loading."""
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "blender"))
sys.path.insert(0, str(ROOT))

from tfb import dds, kn5  # noqa: E402


def test_dds_roundtrip_header():
    a = np.random.default_rng(0).random((64, 32, 4)).astype(np.float32)
    d = dds.encode(a, alpha=True)
    assert d[:4] == b"DDS " and d[84:88] == b"DXT5"
    assert len(d) == 128 + sum(max(1, (64 >> k) // 4) * max(1, (32 >> k) // 4) * 16 for k in range(4))


def test_kn5_roundtrip(tmp_path):
    co = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], np.float32)
    nrm = np.tile([0, 0, 1], (4, 1)).astype(np.float32)
    uv = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], np.float32)
    tri = np.array([[0, 1, 2], [0, 2, 3]])
    node, nv, nt = kn5.mesh_node("1ROAD", co, nrm, uv, tri, 0)
    tex = ("t.dds", dds.encode(np.ones((4, 4, 4), np.float32), False))
    mat = kn5.material("asphalt", "ksPerPixel", False, [("ksAmbient", 0.3)], [("txDiffuse", "t.dds")])
    f = tmp_path / "x.kn5"
    kn5.write(str(f), [tex], [mat], "x", [kn5.dummy("AC_START_0", (0, 0, 0)), node])
    s = kn5.read_summary(str(f))
    assert s["meshes"] == 1 and s["tris"] == 2 and s["dummies"] == ["x", "AC_START_0"]
    assert s["normals_up_frac"]["1ROAD"] == 1.0          # Blender +Z becomes AC +Y


def test_config_defaults(tmp_path):
    from trackforge import config as C
    (tmp_path / "track.yaml").write_text("track: {id: t1, country: de}\nroad: {width_m: 5.5}\n")
    cfg, warn = C.load(tmp_path)
    assert cfg["road"]["width_m"] == 5.5 and cfg["road"]["shoulder_m"] == 1.0
    assert cfg["_kit"]["markings"]["center"]["pattern"] == [6, 12]
