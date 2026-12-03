"""Assetto Corsa .kn5 (version 6) writer + a small reader for checks.
Conventions (verified against ksEditor output in the Doberschau project):
  AC axes = (x, z, -y) of Blender; triangles keep Blender's CCW order; UV v -> 1 - v; tangent = dP/du;
  dummy matrices row-wise (rows = local axes, last row = position); max 65535 vertices per mesh node."""
from __future__ import annotations

import struct

import numpy as np

C3 = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], np.float32)       # Blender -> AC


def s(x: str) -> bytes:
    b = x.encode("latin1", "replace")
    return struct.pack("<i", len(b)) + b


def material(name: str, shader: str, alpha_test: bool, variables: list[tuple[str, float]], resources: list[tuple[str, str]]) -> bytes:
    b = s(name) + s(shader) + bytes([0, 1 if alpha_test else 0]) + struct.pack("<i", 0)
    b += struct.pack("<i", len(variables))
    for n, a in variables:
        b += s(n) + struct.pack("<10f", a, a, 0, a, 0, 0, a, 0, 0, 0)
    b += struct.pack("<i", len(resources))
    for i, (n, tex) in enumerate(resources):
        b += s(n) + struct.pack("<i", i) + s(tex)
    return b


def dummy(name: str, pos_blender, rot3_blender=None) -> bytes:
    M = np.eye(4, dtype=np.float32)
    R = np.eye(3, dtype=np.float32) if rot3_blender is None else np.asarray(rot3_blender, np.float32)
    M[:3, :3] = (C3 @ R).T
    M[3, :3] = C3 @ np.asarray(pos_blender, np.float32)
    return struct.pack("<i", 1) + s(name) + struct.pack("<i", 0) + bytes([1]) + M.tobytes()


def mesh_node(name, co, nrm, uv, tri, mat_id, cast_shadow=True, lod_in=0.0, lod_out=0.0, renderable=True) -> tuple[bytes, int, int]:
    """co/nrm (n,3) Blender world space per loop, uv (n,2), tri (m,3) indices into co. Dedupes vertices.
    Returns (bytes, vertex_count, triangle_count)."""
    L = tri.ravel()
    key = np.concatenate([np.round(co[L], 4), np.round(nrm[L], 3), np.round(uv[L], 5)], 1).astype(np.float32)
    _, first, inv = np.unique(key.view(np.dtype((np.void, key.dtype.itemsize * key.shape[1]))).ravel(),
                              return_index=True, return_inverse=True)
    inv = inv.ravel(); nv = len(first)
    if nv > 65535:
        raise ValueError(f"{name}: {nv} vertices (max 65535)")
    p = co[L][first] @ C3.T; n = nrm[L][first] @ C3.T
    t_uv = uv[L][first].copy(); t_uv[:, 1] = 1 - t_uv[:, 1]
    idx = inv.reshape(-1, 3).astype(np.int64)
    P0, P1, P2 = p[idx[:, 0]], p[idx[:, 1]], p[idx[:, 2]]
    U0, U1, U2 = t_uv[idx[:, 0]], t_uv[idx[:, 1]], t_uv[idx[:, 2]]
    e1 = P1 - P0; e2 = P2 - P0; d1 = U1 - U0; d2 = U2 - U0
    den = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]; ok = np.abs(den) > 1e-12
    T = np.zeros_like(e1); T[ok] = (e1[ok] * d2[ok, 1:2] - e2[ok] * d1[ok, 1:2]) / den[ok, None]
    acc = np.zeros_like(p)
    for k in range(3):
        np.add.at(acc, idx[:, k], T)
    acc -= n * np.sum(acc * n, 1, keepdims=True)
    ln = np.linalg.norm(acc, axis=1); bad = ln < 1e-8
    acc[~bad] /= ln[~bad, None]
    if bad.any():
        alt = np.cross(n[bad], np.array([0, 1, 0], np.float32)); la = np.linalg.norm(alt, axis=1)
        alt[la < 1e-6] = (1, 0, 0); acc[bad] = alt / np.maximum(np.linalg.norm(alt, axis=1, keepdims=True), 1e-8)
    V = np.concatenate([p, n, t_uv, acc], 1).astype(np.float32)
    c = (p.min(0) + p.max(0)) / 2; r = float(np.linalg.norm(p - c, axis=1).max())
    b = struct.pack("<i", 2) + s(name) + struct.pack("<i", 0) + bytes([1, 1 if cast_shadow else 0, 1, 0])
    b += struct.pack("<i", nv) + V.tobytes()
    b += struct.pack("<i", idx.size) + idx.astype(np.uint16).tobytes()
    b += struct.pack("<iiff4f", mat_id, 0, float(lod_in), float(lod_out), float(c[0]), float(c[1]), float(c[2]), r)
    b += bytes([1 if renderable else 0])
    return b, nv, len(idx)


def write(path: str, textures: list[tuple[str, bytes]], materials: list[bytes], root: str, children: list[bytes]):
    with open(path, "wb") as f:
        f.write(b"sc6969" + struct.pack("<ii", 6, 0))
        f.write(struct.pack("<i", len(textures)))
        for name, data in textures:
            f.write(struct.pack("<i", 1) + s(name) + struct.pack("<i", len(data)) + data)
        f.write(struct.pack("<i", len(materials)))
        for m in materials:
            f.write(m)
        f.write(struct.pack("<i", 1) + s(root) + struct.pack("<i", len(children)) + bytes([1]) + np.eye(4, dtype=np.float32).tobytes())
        for c in children:
            f.write(c)


def read_summary(path: str) -> dict:
    """Parses a kn5 written by this module (or ksEditor v5/v6) and returns counts - used by QA."""
    b = open(path, "rb").read(); p = 6
    def I():
        nonlocal p; v = struct.unpack_from("<i", b, p)[0]; p += 4; return v
    def S():
        nonlocal p; n = I(); x = b[p:p + n].decode("latin1"); p += n; return x
    ver = I()
    if ver > 5:
        I()
    tex = []
    for _ in range(I()):
        I(); nm = S(); n = I(); tex.append((nm, b[p:p + 4])); p += n
    mats = []
    for _ in range(I()):
        nm = S(); sh = S(); p += 2
        if ver > 4:
            I()
        for _ in range(I()):
            S(); p += 40
        res = []
        for _ in range(I()):
            rn = S(); I(); res.append((rn, S()))
        mats.append({"name": nm, "shader": sh, "res": res})
    nodes = {"dummies": [], "meshes": 0, "verts": 0, "tris": 0, "names": [], "normals_up_frac": {}}

    def node():
        nonlocal p
        t = I(); nm = S(); nch = I(); p += 1
        if t == 1:
            p += 64; nodes["dummies"].append(nm)
        else:
            p += 3                                   # cast shadows, visible, transparent
            nv = I(); V = np.frombuffer(b, np.float32, nv * 11, p).reshape(nv, 11); p += nv * 44
            ni = I(); p += ni * 2
            mid, layer, lin, lout = struct.unpack_from("<iiff", b, p); p += 16 + 16 + 1
            nodes["meshes"] += 1; nodes["verts"] += nv; nodes["tris"] += ni // 3; nodes["names"].append(nm)
            ny = V[:, 4]; flat = np.abs(ny) > 0.3                       # ignore vertical faces (kerbs, skirts)
            nodes["normals_up_frac"][nm] = float((ny[flat] > 0).mean()) if flat.any() else 1.0
        for _ in range(nch):
            node()
    node()
    return {"version": ver, "textures": len(tex), "texture_formats": sorted({t[1].decode("latin1", "replace") for t in tex}),
            "materials": mats, **nodes}
