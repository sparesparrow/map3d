# map3d

Categorised, interactive 3D maps (WebXR, Meta Quest) of complex structured data: folder trees, GitHub
repositories, thoughts and notes, streams of issues or messages.

- `engine/map3d.html`: the viewer (three.js r128); `__MAP3D_DATA__` is replaced by the map JSON. Reader card, listen, ☆ picks, page previews.
- `engine/map2d.html`: the same data as a classic 2D tree map (d3 7.8.5), written when `two_d` is on.
- `engine/wifi3d.html` + `map3d/wifi.py`: live Wi-Fi around the measuring radio (the PICO's own over adb, or `iwlist`): access points sized and coloured by RSSI, a pulsing volume where RSSI variance says something moves (sparetools-wifi-sensing `MotionDetector`). Served at `/<token>/wifi`; `map3d.cli wifi` saves the same readings as an ordinary map.
- `pico-wifi/`: standalone PICO 4 Ultra app (Godot 4.6.3). Walk the room with passthrough on; coloured points mark the connected network's signal where you were. A/X hides them, holding B/Y clears. CI builds the APK.
- `map3d/core.py`: builders (`build_directory`, `build_github`, `build_items`, `build_prompts` for an mcp-prompts library), validation, storage, rendering, selection, settings. Stdlib only.
- `map3d/cli.py`: `python3 -m map3d.cli dir|github|items|prompts|selection|config|categories|list`.
- `map3d/serve.py`: local server for the Quest (adb localhost :8791, LAN https :8792 under a secret path), inbox that opens newly sent maps, voice API (TTS, STT, quick commands, warm `claude -p`), image proxy, page previews and screenshots, selection API, `/m2d/NAME` 2D pages.
- `mcp/server.py`: MCP server `map3d` (tools `map_directory`, `map_github`, `map_items`, `map_prompts`, `map_categories`, `map_selection`, `map_config`, `map_send`, `map_list`).
  Registered with `claude mcp add --scope user map3d -- /root/map3d/mcp/.venv/bin/python /root/map3d/mcp/server.py`.
- `skill/map3d/`: the Claude Code skill (symlinked from `~/.claude/skills/map3d`).
- `tests/`: `mcp/.venv/bin/python -m pytest -q tests`.

Maps are stored in `~/.local/share/map3d/` (override with `MAP3D_HOME`).

Changes and the release plan: `CHANGELOG.md`.
