# map3d

Categorised, interactive 3D maps (WebXR, Meta Quest and PICO) of complex structured data: folder trees, GitHub
repositories, thoughts and notes, streams of issues or messages.

- `engine/map3d.html`: the viewer (three.js r128); `__MAP3D_DATA__` is replaced by the map JSON. Reader card, listen, ☆ picks, page previews.
- `engine/graph3d.html` + `map3d/graph.py`: graphs (nodes and edges, or the imports between source files), clustered and placed in Python, drawn with one call for the nodes and one for the edges. `map_graph`, `map3d.cli graph`.
- `engine/map2d.html`: the same data as a classic 2D tree map (d3 7.8.5), written when `two_d` is on.
- `engine/wifi3d.html` + `map3d/wifi.py`: live Wi-Fi around the measuring radio (the PICO's own over adb, or `iwlist`): access points sized and coloured by RSSI, a pulsing volume where RSSI variance says something moves (sparetools-wifi-sensing `MotionDetector`). Served at `/<token>/wifi`; `map3d.cli wifi` saves the same readings as an ordinary map.
- `pico-wifi/`: standalone PICO 4 Ultra app (Godot 4.6.3). Walk the room with passthrough on; coloured points mark the connected network's signal where you were. A/X hides them, holding B/Y clears. CI builds the APK.
- `nfc-phone/`: Android phone app. Hold an NFC tag to the phone to read it, or write text to it; `pico-wifi` shows the event as waves with a label. The PICO has no NFC, so the phone is the reader. Type the address from the headset's `NFC z telefonu` line into the app; both must be on the same Wi-Fi. Only the tag's type, the size read and the last two bytes of its number are sent.
- `map3d/core.py`: builders (`build_directory`, `build_github`, `build_items`, `build_prompts` for an mcp-prompts library), validation, storage, rendering, selection, settings. Stdlib only.
- `map3d/table.py`: large CSV, JSON-lines and log files (`map_table`, `map3d.cli table`): the map holds groups and counts, `GET api/rows` reads a group's rows from the file when it is opened. Rows are not stored in the map or the page; the file path and the group values (for logs, masked message patterns) are, so ask before publishing it.
- `map3d/cli.py`: `python3 -m map3d.cli dir|github|items|graph|table|prompts|selection|config|categories|list`.
- `map3d/serve.py`: local server for the headset (adb localhost :8793, LAN https :8792 under a secret path), inbox that opens newly sent maps, voice API (TTS, STT, quick commands, warm `claude -p`), image proxy, page previews and screenshots, selection API, table rows API, `/m2d/NAME` 2D pages.
- `mcp/server.py`: MCP server `map3d` (tools `map_directory`, `map_github`, `map_items`, `map_graph`, `map_table`, `map_prompts`, `map_categories`, `map_selection`, `map_config`, `map_send`, `map_list`).
  Registered with `claude mcp add --scope user map3d -- /root/map3d/mcp/.venv/bin/python /root/map3d/mcp/server.py`.
- `skill/map3d/`: the Claude Code skill (symlinked from `~/.claude/skills/map3d`).
- `tests/`: `mcp/.venv/bin/python -m pytest -q tests`. The graph page and the table page are also tried in a browser when Playwright for Python is installed (`MAP3D_CHROMIUM` names the browser).

Maps are stored in `~/.local/share/map3d/` (override with `MAP3D_HOME`).

Changes and the release plan: `CHANGELOG.md`.

## Install

Requirements:

| Needed | For |
|---|---|
| Python 3 (tested on 3.13) | everything; the builders, the CLI and the map server use only the standard library |
| `mcp` package, version 2 or newer (tested with 2.4.1) | the MCP server; version 1 lacks the API it imports |
| `openssl` | the self-signed certificate of the map server (`map_send`) |
| `ip` (package `iproute2`) | finding the network addresses that `map_send` gives you for the headset; without it only the adb address is returned |
| `gh`, signed in (`gh auth login`) | `map_github`, and README and issue previews in the viewer |
| Chromium (`chromium` or `chromium-browser` on `PATH`, or its path in `MAP3D_CHROMIUM`) | page screenshots in the viewer; optional |
| Pillow, in the Python that runs the map server | smaller images and JPEG screenshots; optional, without it the originals are sent |
| `adb` | opening maps on a headset by cable or wireless debugging; optional |

The skill and the examples in this file expect the checkout in `/root/map3d`. With another path, change it in the
commands below; the CLI examples in `skill/map3d/SKILL.md` name it too.

```sh
git clone https://github.com/sparesparrow/map3d /root/map3d
cd /root/map3d
python3 -m venv mcp/.venv
mcp/.venv/bin/pip install "mcp>=2" pillow      # leave pillow out if you do not want it

# MCP server, for all your projects
claude mcp add --scope user map3d -- /root/map3d/mcp/.venv/bin/python /root/map3d/mcp/server.py

# skill
mkdir -p ~/.claude/skills
ln -s /root/map3d/skill/map3d ~/.claude/skills/map3d
```

Start a new Claude Code session and check with `claude mcp list` that `map3d` is connected. Without the MCP server
the same builders run as `python3 -m map3d.cli` from the checkout.

Tests need `node` and, in the same environment, `pytest`: `mcp/.venv/bin/pip install pytest`, then
`mcp/.venv/bin/python -m pytest -q tests`. The skill evals run with `skill/map3d/evals/run.sh [CASE]`; each case is
a real Claude session on your account.

## Licence

MIT, see `LICENSE`.
