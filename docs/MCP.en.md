# For AI assistants (MCP)
[中文](MCP.md) | [Home](../README.en.md)

Free, runs on your computer, no key needed. Open the workbench first, then add this (use your own path):

**Claude Code**
```
claude mcp add beatcut -- python3 -B /your/path/app/studio/mcp_server.py
```
If you installed by double-clicking, replace `python3` with the workbench's own Python: `/your/path/.runtime/venv/bin/python` on Mac and Linux, `\your\path\.runtime\venv\Scripts\python.exe` on Windows.

**Other assistants**: add this to the MCP settings file
```json
{"mcpServers": {"beatcut": {"command": "python3", "args": ["-B", "/your/path/app/studio/mcp_server.py"]}}}
```

| Tool | Does |
|---|---|
| `studio_check` | Lists missing software with official links; installs nothing. Works without the workbench open |
| `studio_read` | Reads the project, returns a picture of any second (`what=frame`, `at=3.5`), searches assets (`what=library`, `find=boom`) |
| `studio_edit` | Changes things: bring in files (`asset_add`), storyboard and cards, cuts, captions, effects, templates |
| `studio_render` | Exports and reports progress |

You can simply ask: "What software am I missing?", "Put the comic party background behind me and add a BOOM at the start, with a sound", "Export a vertical version", "Turn these three sentences into moving cards, two seconds each", "Show me the second one".

**Values that change over time:** give an effect `keys`, for example `[{"t": 0, "aperture": 16}, {"t": 1, "aperture": 1.8}]`. `t` runs from 0 (start of the effect) to 1 (end). To blur the background without changing brightness, add `"auto": "yes"` to the camera effect.

**Clips from live streams:** set `fill` to `window` in `output` for a dark backdrop with a small window. Pause on the punchline with `freeze`, add music, then use `freeze_beat` (`asset` is the music file, `least` the shortest pause in seconds) to land it on the beat.

If the workbench is not on port 8765, set `STUDIO_URL`.
