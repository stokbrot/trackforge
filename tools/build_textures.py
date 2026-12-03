"""Maintainer tool: builds assets/textures/ from the Doberschau texture set (CC0-derived / procedural)."""
import os, sys
import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = sys.argv[1:]
OUT = os.path.join(REPO, "assets", "textures"); os.makedirs(OUT, exist_ok=True)

def src(n):
    for d in SRC:
        p = os.path.join(d, n)
        if os.path.exists(p): return Image.open(p)
    raise FileNotFoundError(n)

def jpg(im, name, size=None, q=90):
    im = im.convert("RGB")
    if size and max(im.size) > size: im = im.resize((size, size), Image.LANCZOS)
    im.save(os.path.join(OUT, name), quality=q, optimize=True)

def png(im, name, size=None):
    if size and max(im.size) > size: im = im.resize((size, size * im.size[1] // im.size[0]), Image.LANCZOS)
    im.save(os.path.join(OUT, name), optimize=True)

def normal_from(im, strength=2.5, size=1024):
    g = np.asarray(im.convert("L").resize((size, size), Image.LANCZOS), np.float32) / 255.0
    dx = (np.roll(g, -1, 1) - np.roll(g, 1, 1)) * strength; dy = (np.roll(g, -1, 0) - np.roll(g, 1, 0)) * strength
    n = np.dstack([-dx, dy, np.ones_like(g)]); n /= np.linalg.norm(n, axis=2, keepdims=True)
    return Image.fromarray(((n * 0.5 + 0.5) * 255).astype(np.uint8))

def noise(n, scale, seed):
    r = np.random.default_rng(seed); f = np.fft.fftfreq(n)
    a = np.real(np.fft.ifft2(np.fft.fft2(r.normal(0, 1, (n, n))) * np.exp(-(f[None, :] ** 2 + f[:, None] ** 2) * scale)))
    return (a - a.min()) / (np.ptp(a) + 1e-9)

a2 = src("asphalt_02_diff.jpg")
jpg(a2, "asphalt_worn.jpg", 2048)
jpg(normal_from(a2, 3.0), "asphalt_nm.jpg", q=92)
new = ImageEnhance.Contrast(ImageEnhance.Brightness(a2).enhance(0.72)).enhance(0.75); jpg(new, "asphalt_new.jpg", 2048)
jpg(src("gehweg_asphalt.png"), "asphalt_old.jpg", 2048)
jpg(src("gehweg_asphalt.png"), "sidewalk_asphalt.jpg", 1024)
jpg(src("asphalt_flick.png"), "asphalt_patch.jpg", 1024)
jpg(src("asphalt_bitumen.png"), "asphalt_seal.jpg")
jpg(src("granit_bord.png"), "curb_granite.jpg")
jpg(src("bus_pflaster.png"), "pavers.jpg")
jpg(src("beton_alt.png"), "concrete_old.jpg")
png(src("holzzaun_dunkel.png"), "wood_fence_dark.png")
jpg(src("naturstein_mauer.png"), "stone_wall.jpg"); jpg(src("naturstein_mauer_nm.png"), "stone_wall_nm.jpg", q=92)
for i in range(1, 9):
    jpg(src(f"fassade_v{i}.png"), f"facade_{i}.jpg"); jpg(src(f"fassade_v{i}_nm.png"), f"facade_{i}_nm.jpg", q=92)
jpg(src("dach_braun.png"), "roof_red.jpg"); jpg(src("dach_anthrazit.png"), "roof_dark.jpg")
png(src("grass_atlas.png"), "grass_atlas.png")
png(src("imp_baum.png"), "imp_forest.png")
# markings: white paint with grain and slight wear
N = 512; n1 = noise(N, 40000, 1); n2 = noise(N, 400, 2)
v = 0.86 - 0.10 * n1 - 0.08 * (n2 > 0.75)
jpg(Image.fromarray((np.dstack([v, v, v * 0.98]) * 255).clip(0, 255).astype(np.uint8)), "markings.jpg")
# shoulder: gravel / soil / sparse grass mix
N = 1024; g = np.asarray(a2.convert("RGB").resize((N, N)), np.float32) / 255
soil = np.array([0.42, 0.36, 0.27]); grass = np.array([0.30, 0.36, 0.17])
m = noise(N, 30000, 5)[..., None]; s = noise(N, 3e5, 6)[..., None]
col = g.mean(2, keepdims=True) * 1.15 * (0.55 + 0.45 * s) * soil / soil.mean()
col = col * (1 - np.clip((m - 0.45) * 3, 0, 1)) + grass * (0.7 + 0.5 * s) * np.clip((m - 0.45) * 3, 0, 1)
jpg(Image.fromarray((col.clip(0, 1) * 255).astype(np.uint8)), "shoulder.jpg")
os.makedirs(os.path.join(OUT, "signs", "de"), exist_ok=True)
for n in ("vz250", "vz625"):
    try: png(src(n + ".png"), os.path.join("signs", "de", n + ".png"))
    except FileNotFoundError: pass
tot = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(OUT) for f in fs)
print(len(os.listdir(OUT)), "files", tot // 1024, "KB")
