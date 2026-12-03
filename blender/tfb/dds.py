"""DDS writer in pure numpy (Blender has no Pillow): BC1 (DXT1, opaque) / BC3 (DXT5, alpha) with a full mip chain.
Endpoints from the principal axis of each 4x4 block - good quality for photos, fast enough for 2k textures."""
from __future__ import annotations

import hashlib
import os
import struct

import numpy as np


def _blocks(img: np.ndarray) -> np.ndarray:
    h, w, c = img.shape
    return img.reshape(h // 4, 4, w // 4, 4, c).transpose(0, 2, 1, 3, 4).reshape(-1, 16, c)


def _to565(c):
    r = np.clip(np.round(c[..., 0] * 31), 0, 31).astype(np.uint16)
    g = np.clip(np.round(c[..., 1] * 63), 0, 63).astype(np.uint16)
    b = np.clip(np.round(c[..., 2] * 31), 0, 31).astype(np.uint16)
    return (r << 11) | (g << 5) | b


def _from565(v):
    return np.stack([((v >> 11) & 31) / 31.0, ((v >> 5) & 63) / 63.0, (v & 31) / 31.0], -1)


def _bc1_colour(B: np.ndarray) -> np.ndarray:
    """B (n,16,3) float 0..1 -> (n,8) uint8 colour blocks, always 4-colour mode."""
    n = len(B)
    mean = B.mean(1, keepdims=True); X = B - mean
    cov = np.einsum("nki,nkj->nij", X, X)
    v = np.ones((n, 3)) / np.sqrt(3)
    for _ in range(6):
        v = np.einsum("nij,nj->ni", cov, v); v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)
    t = np.einsum("nki,ni->nk", X, v)
    tmin, tmax = t.min(1), t.max(1)
    inset = (tmax - tmin) / 16
    c0 = np.clip(mean[:, 0] + v * (tmax - inset)[:, None], 0, 1); c1 = np.clip(mean[:, 0] + v * (tmin + inset)[:, None], 0, 1)
    e0, e1 = _to565(c0), _to565(c1)
    swap = e0 < e1
    e0, e1 = np.where(swap, e1, e0), np.where(swap, e0, e1)
    p0, p1 = _from565(e0), _from565(e1)
    pal = np.stack([p0, p1, (2 * p0 + p1) / 3, (p0 + 2 * p1) / 3], 1)          # (n,4,3)
    d = ((B[:, :, None, :] - pal[:, None, :, :]) ** 2).sum(-1)                   # (n,16,4)
    idx = d.argmin(-1).astype(np.uint32)
    idx[e0 == e1] = 0
    bits = (idx << (2 * np.arange(16, dtype=np.uint32))).sum(1).astype(np.uint32)
    out = np.zeros((n, 8), np.uint8)
    out[:, 0:2] = e0.astype("<u2").view(np.uint8).reshape(n, 2)
    out[:, 2:4] = e1.astype("<u2").view(np.uint8).reshape(n, 2)
    out[:, 4:8] = bits.astype("<u4").view(np.uint8).reshape(n, 4)
    return out


def _bc3_alpha(A: np.ndarray) -> np.ndarray:
    """A (n,16) float 0..1 -> (n,8) uint8 alpha blocks (8-value mode)."""
    n = len(A)
    a0 = np.round(A.max(1) * 255).astype(np.int32); a1 = np.round(A.min(1) * 255).astype(np.int32)
    k = np.arange(8)
    w0 = np.array([7, 0, 6, 5, 4, 3, 2, 1]); w1 = 7 - w0
    pal = (a0[:, None] * w0 + a1[:, None] * w1) / 7.0                            # (n,8)
    d = np.abs(A[:, :, None] * 255 - pal[:, None, :])
    idx = d.argmin(-1).astype(np.uint64)
    idx[a0 == a1] = 0
    bits = (idx << (3 * np.arange(16, dtype=np.uint64))).sum(1)
    out = np.zeros((n, 8), np.uint8)
    out[:, 0] = a0; out[:, 1] = a1
    b6 = bits.astype("<u8").view(np.uint8).reshape(n, 8)[:, :6]
    out[:, 2:8] = b6
    return out


def _mip(img):
    h, w, c = img.shape
    return img.reshape(h // 2, 2, w // 2, 2, c).mean((1, 3))


def encode(rgba: np.ndarray, alpha: bool) -> bytes:
    """rgba: (h, w, 4) float 0..1, row 0 = TOP, power-of-two sizes >= 4. Returns a complete .dds file."""
    h, w, _ = rgba.shape
    levels = []; cur = rgba.astype(np.float32)
    while True:
        B = _blocks(cur)
        col = _bc1_colour(B[:, :, :3])
        data = np.concatenate([_bc3_alpha(B[:, :, 3]), col], 1) if alpha else col
        levels.append(data.tobytes())
        if cur.shape[0] <= 4 or cur.shape[1] <= 4:
            break
        cur = _mip(cur)
    four = b"DXT5" if alpha else b"DXT1"
    hdr = struct.pack("<4s7I44s2I4s10I", b"DDS ", 124, 0x1 | 0x2 | 0x4 | 0x1000 | 0x20000 | 0x80000, h, w,
                      len(levels[0]), 0, len(levels), b"\0" * 44, 32, 0x4, four, 0, 0, 0, 0, 0,
                      0x1000 | 0x400000 | 0x8, 0, 0, 0, 0)
    return hdr + b"".join(levels)


def pot(n: int, mx: int) -> int:
    p = 4
    while p * 2 <= n:
        p *= 2
    if n - p > p * 2 - n and p * 2 <= mx:
        p *= 2
    return max(4, min(p, mx))


def from_blender_image(im, maxsize: int, cache_dir: str, key_extra: str = "") -> tuple[bytes, bool]:
    """Blender image -> DDS bytes (cached on disk by file + size + mtime)."""
    import bpy
    src = bpy.path.abspath(im.filepath) if im.filepath else ""
    st = os.stat(src) if src and os.path.exists(src) else None
    key = hashlib.md5(f"{im.name}|{src}|{st.st_mtime_ns if st else 0}|{st.st_size if st else 0}|{maxsize}|{key_extra}".encode()).hexdigest()[:16]
    os.makedirs(cache_dir, exist_ok=True)
    cp = os.path.join(cache_dir, key + ".dds")
    if os.path.exists(cp):
        d = open(cp, "rb").read()
        return d, d[84:88] == b"DXT5"
    w0, h0 = im.size
    if w0 == 0 or h0 == 0:
        im.reload(); w0, h0 = im.size
    w, h = pot(w0, maxsize), pot(h0, maxsize)
    work = im
    if (w, h) != (w0, h0):
        work = im.copy(); work.scale(w, h)
    a = np.empty(w * h * 4, np.float32); work.pixels.foreach_get(a)
    if work is not im:
        bpy.data.images.remove(work)
    a = a.reshape(h, w, 4)[::-1]                                     # Blender rows are bottom-up
    if im.colorspace_settings.name not in ("Non-Color", "Raw", "Linear") and im.is_float:
        a[..., :3] = np.where(a[..., :3] <= 0.0031308, a[..., :3] * 12.92, 1.055 * np.power(np.clip(a[..., :3], 0, None), 1 / 2.4) - 0.055)
    alpha = bool((a[..., 3] < 0.98).mean() > 0.001)
    d = encode(np.clip(a, 0, 1), alpha)
    open(cp, "wb").write(d)
    return d, alpha


def from_array(a: np.ndarray, alpha: bool | None = None) -> bytes:
    """(h, w, 4) float array, row 0 = top."""
    if alpha is None:
        alpha = bool((a[..., 3] < 0.98).any())
    return encode(np.clip(a, 0, 1), alpha)
