# Installation (Windows; macOS/Linux work the same way)

You need, once:

| What | Why | Get it |
|---|---|---|
| **Assetto Corsa** + **Content Manager** + **Custom Shaders Patch (CSP)** | the game; CSP is required for lights, grass, rain, tree shading | Steam · acstuff.club (CM) · CSP via Content Manager → Settings → Custom Shaders Patch |
| **Blender 4.2 or newer** (5.x recommended) | builds the 3D scene (runs mostly in the background) | blender.org |
| **Claude Code** | the agent | installer + instructions: https://code.claude.com/docs/en/setup – needs a Claude Pro/Max plan (or API key) |
| **uv** | runs the Python part, installs everything else automatically | PowerShell: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 \| iex"` |
| **Git** | to download (clone) this repository | git-scm.com (or GitHub Desktop) |
| *optional* **MCP for Blender** | lets Claude look at your live Blender scene and take screenshots | `uvx mcp-for-blender setup` (installs the add-on + configures Claude), then in Blender: N-panel → MCP for Blender → Connect |

Then:

```powershell
git clone https://github.com/stokbrot/trackforge.git
cd trackforge
uv sync                      # installs the Python packages (rasterio, pyproj, ...) into .venv
uv run tf doctor             # checks Blender + asset library
claude                       # start Claude Code inside the repo, then type:  /new-track
```

Claude Code reads `CLAUDE.md` and the skills in `.claude/skills/` automatically. The Blender MCP server is
configured in `.mcp.json` (Claude asks once whether to enable it).

### Blender not found?
Set it in your project's `track.yaml`:
```yaml
blender:
  executable: "C:/Program Files/Blender Foundation/Blender 5.2/blender.exe"
```
