"""Runs one stage inside Blender, saves the .blend and records the result in build/stage_results.json."""
import importlib
import json
import shutil
import time
import traceback
from pathlib import Path

import bpy

from .common import Ctx, log

NO_SAVE = {"qa", "export"}       # stages that only read the scene (export only adds nothing permanent)


def run(project: str, stage: str, opts: dict) -> bool:
    t0 = time.time()
    ctx = Ctx(project, opts)
    blend = ctx.blend_path
    if (not bpy.data.filepath or Path(bpy.data.filepath).resolve() != blend.resolve()) and blend.exists():
        bpy.ops.wm.open_mainfile(filepath=str(blend))
        ctx = Ctx(project, opts)
    ok, result, err = False, None, None
    try:
        mod = importlib.import_module(f"tfb.stage_{stage}")
        log(f"stage {stage} ...")
        result = mod.run(ctx, opts)
        ok = True
    except Exception as e:  # noqa: BLE001
        err = f"{type(e).__name__}: {e}"
        traceback.print_exc()
    if ok and stage not in NO_SAVE:
        if blend.exists():
            shutil.copy2(blend, blend.with_suffix(".blend1"))
        bpy.ops.wm.save_as_mainfile(filepath=str(blend), compress=True)
    f = ctx.build / "stage_results.json"
    res = json.loads(f.read_text()) if f.exists() else {}
    res[stage] = {"ok": ok, "result": result, "error": err, "seconds": round(time.time() - t0, 1),
                  "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    f.write_text(json.dumps(res, indent=2, default=str))
    log(f"stage {stage}: {'OK' if ok else 'FAILED - ' + str(err)} ({time.time() - t0:.0f} s)")
    if result is not None:
        log("result: " + json.dumps(result, default=str)[:2000])
    return ok
