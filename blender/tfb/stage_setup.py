"""Stage 'setup': empty scene with sensible settings (metric, far clip, sun, sky). Run automatically by 'terrain'."""
import bpy

from .common import collection, log


def run(ctx, opts):
    sc = bpy.context.scene
    sc.unit_settings.system = "METRIC"
    sc.render.resolution_x, sc.render.resolution_y = ctx.cfg["qa"]["resolution"]
    for o in [o for o in bpy.data.objects if o.name in ("Cube", "Light", "Camera")]:
        bpy.data.objects.remove(o)
    if "TF_Sun" not in bpy.data.objects:
        ld = bpy.data.lights.new("TF_Sun", "SUN"); ld.energy = 3.5; ld.angle = 0.02
        s = bpy.data.objects.new("TF_Sun", ld); s.rotation_euler = (0.85, 0.15, 0.6)
        collection("TF_Helpers").objects.link(s)
    w = sc.world or bpy.data.worlds.new("World"); sc.world = w
    w.use_nodes = True
    bg = next((n for n in w.node_tree.nodes if n.type == "BACKGROUND"), None)
    if bg:
        bg.inputs["Color"].default_value = (0.55, 0.68, 0.85, 1); bg.inputs["Strength"].default_value = 0.9
    for scr in bpy.data.screens:
        for area in scr.areas:
            if area.type == "VIEW_3D":
                sp = area.spaces.active
                sp.clip_end = 30000; sp.clip_start = 0.1
                sp.shading.type = "MATERIAL"
    for c in ("TF_Terrain", "TF_Road", "TF_Roadside", "TF_Buildings", "TF_Vegetation", "TF_Props", "TF_Helpers", "TF_Custom"):
        collection(c)
    log("scene ready")
    return {"blend": str(ctx.blend_path)}
