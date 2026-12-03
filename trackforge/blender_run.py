"""Runs Blender stages headless: blender -b <project>.blend --python blender/run_stage.py -- <project> <stage> <opts>.

Headless runs have no timeouts and no lost state; the Blender GUI (with an MCP server) is only used to LOOK at
the result and for the user's manual tracing. Protocol (see CLAUDE.md): save the GUI file before a stage,
File > Revert (bpy.ops.wm.revert_mainfile) afterwards.
"""
from __future__ import annotations

import glob
import json
import os
import platform
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import config as C

STAGES = ["setup", "terrain", "trace", "road", "roadside", "buildings", "vegetation", "props", "export", "qa"]
BUILD_ORDER = ["terrain", "road", "roadside", "buildings", "vegetation", "props", "export", "qa"]


def find_blender(cfg: dict | None = None) -> str:
    exe = (cfg or {}).get("blender", {}).get("executable", "auto")
    if exe and exe != "auto":
        if Path(exe).exists():
            return exe
        raise C.ConfigError(f"blender.executable '{exe}' does not exist")
    cands: list[str] = []
    if os.environ.get("BLENDER"):
        cands.append(os.environ["BLENDER"])
    if platform.system() == "Windows":
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", "")):
            cands += sorted(glob.glob(os.path.join(base, "Blender Foundation", "Blender*", "blender.exe")), key=_ver, reverse=True)
        cands += glob.glob(r"C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe")
        cands += sorted(glob.glob(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Blender*", "blender.exe")), key=_ver, reverse=True)
    elif platform.system() == "Darwin":
        cands += ["/Applications/Blender.app/Contents/MacOS/Blender"]
    w = shutil.which("blender")
    if w:
        cands.append(w)
    for c in cands:
        if c and Path(c).exists():
            return c
    raise C.ConfigError("Blender not found. Install Blender 4.2+ (blender.org) or set blender.executable in track.yaml")


def _ver(p: str):
    m = re.search(r"(\d+)\.(\d+)", p)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def blend_path(cfg: dict) -> Path:
    return Path(cfg["_project"]) / f"{cfg['track']['id']}.blend"


def run_stage(cfg: dict, stage: str, opts: dict | None = None, timeout: int = 3 * 3600) -> dict:
    if stage not in STAGES:
        raise C.ConfigError(f"unknown stage '{stage}'. Stages: {', '.join(STAGES)}")
    C.write_resolved(cfg)
    build = C.build_dir(cfg)
    lock = build / ".stage_running"
    if lock.exists() and time.time() - lock.stat().st_mtime < timeout:
        raise C.ConfigError(f"another stage is running ({lock.read_text()}). Delete {lock} if that is wrong.")
    runner = Path(cfg["_repo"]) / "blender" / "run_stage.py"
    blend = blend_path(cfg)
    if os.environ.get("TF_BPY_PYTHON"):            # tests/CI: use the 'bpy' Python module instead of a Blender install
        args = [os.environ["TF_BPY_PYTHON"], "-I", str(runner)]
    else:
        args = [find_blender(cfg), "-b"]
        args.append(str(blend) if blend.exists() else "--factory-startup")
        args += ["--python-exit-code", "1", "--python", str(runner)]
    args += ["--", cfg["_project"], stage, json.dumps(opts or {})]
    lock.write_text(stage)
    t0 = time.time()
    log_f = build / "logs"; log_f.mkdir(exist_ok=True)
    log_path = log_f / f"{time.strftime('%Y%m%d_%H%M%S')}_{stage}.log"
    try:
        with open(log_path, "w", encoding="utf-8", errors="replace") as lf:
            p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
            for line in p.stdout:  # type: ignore[union-attr]
                lf.write(line); lf.flush()
                if line.startswith(("[tf]", "Error", "Traceback", "  File", "    ")) or "Error" in line:
                    print(line, end="", flush=True)
            p.wait(timeout=timeout)
    finally:
        lock.unlink(missing_ok=True)
    res_f = build / "stage_results.json"
    results = json.loads(res_f.read_text()) if res_f.exists() else {}
    r = results.get(stage, {})
    ok = p.returncode == 0 and r.get("ok")
    out = {"stage": stage, "ok": bool(ok), "seconds": round(time.time() - t0, 1), "log": str(log_path), "result": r.get("result")}
    if not ok:
        out["error"] = r.get("error") or f"Blender exited with code {p.returncode} - see {log_path}"
    return out


def open_gui(cfg: dict):
    blender = find_blender(cfg)
    blend = blend_path(cfg)
    if not blend.exists():
        raise C.ConfigError("No .blend yet - run: tf stage <project> setup (or terrain)")
    subprocess.Popen([blender, str(blend)], cwd=cfg["_project"])
