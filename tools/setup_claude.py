"""One-time helper: copies the Claude Code configuration (skills, agents, settings, MCP) into place.
Only needed if this folder was copied without its hidden files (.claude/, .mcp.json).
Run from the repository root:  python tools/setup_claude.py"""
import shutil
from pathlib import Path

root = Path(__file__).resolve().parent.parent
src = root / "tools" / "claude_config"
shutil.copytree(src / "claude", root / ".claude", dirs_exist_ok=True)
if not (root / ".mcp.json").exists():
    shutil.copy2(src / "mcp.json", root / ".mcp.json")
print("ok:", sorted(p.relative_to(root).as_posix() for p in (root / ".claude").rglob("*") if p.is_file()))
