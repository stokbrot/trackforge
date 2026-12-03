"""Entry point for headless Blender:  blender -b <track>.blend --python blender/run_stage.py -- <project> <stage> [opts-json]
Also works with the bpy Python module:  python -I blender/run_stage.py -- <project> <stage>"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
if len(argv) < 2:
    sys.exit("usage: run_stage.py -- <project> <stage> [opts-json]")

from tfb import runner  # noqa: E402

ok = runner.run(argv[0], argv[1], json.loads(argv[2]) if len(argv) > 2 and argv[2] else {})
sys.exit(0 if ok else 1)
