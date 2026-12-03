"""Maintainer tool: builds assets/library/trackforge_lib.blend from the Doberschau asset blends.
Run:  python -I tools/build_library.py <src_blend_dir> <texture_dir> [<texture_dir> ...]   (bpy module or blender -b -P)
All textures are CC0 (Poly Haven / ambientCG derived) or procedurally generated; they are packed into the .blend."""
import os, sys, re, bpy, numpy as np

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
SRC, TEXDIRS = args[0], args[1:]

PICK = {
  "track_assets.blend": {
    "lib_birke_NEAR": "tree_birch_near", "lib_birke_FAR2": "tree_birch_far",
    "lib_linden_a_NEAR": "tree_lime_a_near", "lib_linden_a_FAR2": "tree_lime_a_far",
    "lib_linden_b_NEAR": "tree_lime_b_near", "lib_linden_b_FAR2": "tree_lime_b_far",
    "lib_oak_a_NEAR": "tree_oak_a_near", "lib_oak_a_FAR2": "tree_oak_a_far",
    "lib_oak_b_NEAR": "tree_oak_b_near", "lib_oak_b_FAR2": "tree_oak_b_far",
    "lib_pappel_NEAR": "tree_poplar_near", "lib_pappel_FAR2": "tree_poplar_far",
    "lib_bush_a_LOD0": "bush_a", "lib_bush_b_LOD0": "bush_b", "lib_hedge_4m_LOD0": "hedge_4m",
    "lib_fence_lattice_2m": "fence_lattice_2m", "lib_fence_metal_2m": "fence_metal_2m",
    "lib_curb_granite_2m": "curb_granite_2m", "lib_leitpfosten": "delineator_de", "lib_manhole_cover": "manhole_cover",
    "lib_busstop_shelter_doberschau": "bus_shelter",
    "lib_fir_card_0": "fir_card_0", "lib_fir_card_1": "fir_card_1", "lib_fir_card_2": "fir_card_2",
  },
  "dorf_assets.blend": {
    "fir_a_LOD0": "tree_fir_a_near", "fir_a_LOD1": "tree_fir_a_far", "fir_b_LOD0": "tree_fir_b_near", "fir_b_LOD1": "tree_fir_b_far",
    "fir_c_LOD0": "tree_fir_c_near", "fir_c_LOD1": "tree_fir_c_far",
    "thuja_hedge_6m": "hedge_thuja_6m", "thuja_shrub_big": "shrub_thuja_big", "thuja_shrub_small": "shrub_thuja_small",
    "palisade_red_2m": "palisade_2m",
  },
  "veg_cards.blend": {"linden_card_0": "tree_card_0", "linden_card_1": "tree_card_1", "linden_card_2": "tree_card_2",
                      "linden_card_3": "tree_card_3", "bush_card_0": "bush_card_0", "bush_card_1": "bush_card_1"},
}
# LOD (in, out) metres, cast shadow, kind - read by the export stage
def mat_props(name):
    n = name.lower()
    if re.search(r"_far$|impostor|_imp$", n): return (185, 1300, 0, "tree_far")
    if n.startswith(("leaf_card", "bark_card", "fir_card")): return (0, 2500, 0, "tree_card")
    if n.startswith(("leaf_bush", "bark_shrub", "thuja")): return (0, 350, 1, "bush")
    if n.startswith(("leaf", "bark", "fir_branches", "fir_twigs", "fir_dead", "rinde", "laub")): return (0, 200, 1, "tree_near")
    if n.startswith(("prop_reflector",)): return (0, 250, 0, "prop")
    if n.startswith(("prop_", "pflanz", "palisade", "glass", "al_dark", "wood_bench", "halle")): return (0, 350, 1, "prop")
    return (0, 450, 1, "prop")

def find_tex(fp):
    base = os.path.basename(bpy.path.abspath(fp)).replace("\\", "/").split("/")[-1]
    cands = [base, re.sub(r"_2k(?=\.)", "", base)]
    if base.startswith("leaf_atlas"): cands.append("leaf_atlas_linden.png")
    for d in TEXDIRS:
        for c in cands:
            if os.path.exists(os.path.join(d, c)): return os.path.join(d, c)
    return None

bpy.ops.wm.read_factory_settings(use_empty=True)
coll = bpy.data.collections.new("TRACKFORGE_LIB"); bpy.context.scene.collection.children.link(coll)
for f, pick in PICK.items():
    with bpy.data.libraries.load(os.path.join(SRC, f), link=False) as (src, dst):
        dst.objects = [n for n in src.objects if n in pick]
    for o in dst.objects:
        if o is None: continue
        o.name = pick[o.name.split(".")[0]] if o.name.split(".")[0] in pick else o.name
        o.parent = None
        coll.objects.link(o)
missing = []
TMP = os.path.join(REPO, "build_tmp"); os.makedirs(TMP, exist_ok=True)
for im in list(bpy.data.images):
    if im.packed_file: continue
    p = find_tex(im.filepath)
    if not p:
        missing.append((im.name, im.filepath))
        for m in bpy.data.materials:                       # unused maps (roughness) - drop the node
            if m.node_tree:
                for n in [n for n in m.node_tree.nodes if n.type == "TEX_IMAGE" and n.image == im]:
                    m.node_tree.nodes.remove(n)
        bpy.data.images.remove(im); continue
    im.filepath = p; im.reload()
    if p.lower().endswith(".exr") or max(im.size) > 2048:   # EXR / huge -> 1024 PNG
        im.scale(min(1024, im.size[0]), min(1024, im.size[1]))
        q = os.path.join(TMP, os.path.splitext(os.path.basename(p))[0] + ".png")
        im.filepath_raw = q; im.file_format = "PNG"; im.save(); im.filepath = q; im.reload()
# --- de-duplicate images and materials that came from several source files (".001" copies)
import numpy as _np
def _base(n): return re.sub(r"\.\d{3}$", "", n)
for coll_ in (bpy.data.images, bpy.data.materials):
    first = {}
    for d in sorted(coll_, key=lambda d: d.name):
        b = _base(d.name)
        if b in first and d != first[b]:
            d.user_remap(first[b])
        else:
            first.setdefault(b, d)
    for d in [d for d in coll_ if d.users == 0]:
        coll_.remove(d)
# drop maps AC never uses (ARM / roughness) and store opaque images as JPEG, max 1024 px (2048 for leaf atlases)
for m in bpy.data.materials:
    if m.node_tree:
        for n in [n for n in m.node_tree.nodes if n.type == "TEX_IMAGE" and n.image and re.search(r"(_arm|rough)", n.image.name, re.I)]:
            m.node_tree.nodes.remove(n)
for im in [i for i in bpy.data.images if i.users == 0]:
    bpy.data.images.remove(im)
for im in list(bpy.data.images):
    if not im.has_data:
        im.reload()
    w, h = im.size
    if w == 0:
        continue
    px = _np.empty(w * h * 4, _np.float32); im.pixels.foreach_get(px)
    has_alpha = bool((px[3::4] < 0.98).any())
    lim = 2048 if re.match(r"(leaf|laub)", im.name) else 1024
    if max(w, h) > lim:
        im.scale(min(w, lim), min(h, lim * h // w))
    ext = ".png" if has_alpha else ".jpg"
    q = os.path.join(TMP, re.sub(r"[^A-Za-z0-9_]+", "_", _base(im.name)) + ext)
    im.filepath_raw = q; im.file_format = "PNG" if has_alpha else "JPEG"
    bpy.context.scene.render.image_settings.quality = 90
    im.save(); im.filepath = q; im.reload()
for m in bpy.data.materials:
    lin, lout, sh, kind = mat_props(m.name)
    m["tf_lod"] = [lin, lout]; m["tf_shadow"] = sh; m["tf_kind"] = kind
# place in a row, origin stays at the base
for i, o in enumerate(sorted(coll.objects, key=lambda o: o.name)):
    o.location = (i * 12.0, 0, 0); o.rotation_euler = (0, 0, 0)
    o.asset_mark() if hasattr(o, "asset_mark") else None
bpy.ops.file.pack_all()
out = os.path.join(REPO, "assets", "library", "trackforge_lib.blend")
bpy.ops.wm.save_as_mainfile(filepath=out, compress=True)
print("SAVED", out, os.path.getsize(out) // 1024, "KB")
print("objects:", sorted(o.name for o in coll.objects))
print("missing textures:", missing)
for o in sorted(coll.objects, key=lambda o: o.name):
    me = o.data; print(f"  {o.name:22s} {len(me.polygons):6d} polys  dims {tuple(round(v, 2) for v in o.dimensions)}  mats {[m.name for m in me.materials]}")
