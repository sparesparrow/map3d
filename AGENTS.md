# AGENTS.md

map3d turns structured data into 3D maps (WebXR for PICO and Quest) and 2D maps. `README.md` says what each file does; `CHANGELOG.md` holds the 0.1.0 release checklist.

## Parts

| Path | What | CI |
|---|---|---|
| `map3d/`, `mcp/`, `engine/`, `tests/` | Python builders, map server, MCP server, viewer pages | `tests.yml` on every pull request |
| `pico-wifi/` | PICO 4 Ultra app, Godot 4.6.3 | `pico-wifi.yml`: headless tests and an APK, only when the folder changes |
| `nfc-phone/` | Android phone app that sends NFC events to `pico-wifi` | `nfc-phone.yml`, only when the folder changes |
| `skill/map3d/` | the Claude Code skill and its evals | none |

`map3d/` uses only the standard library, so the CLI runs without installing anything: `python3 -m map3d.cli`. Pillow is optional.

## Tests

```sh
python3 -m venv mcp/.venv
mcp/.venv/bin/pip install "mcp>=2,<3" "pytest>=9,<10" "playwright==1.66.1" pillow
MAP3D_CHROMIUM=/path/to/chromium mcp/.venv/bin/python -m pytest -q -rs tests
```

- In the cloud environment the Python is `~/.venvs/map3d/bin/python` and the browser `/opt/pw-browsers/chromium`.
- Read the skip list. Without Playwright the browser tests are skipped and the run still passes. Only the test that needs `sparetools-wifi-sensing` is expected to skip.
- `skill/map3d/evals/run.sh [CASE]` starts real Claude sessions on the user's account. It needs `bubblewrap`, `socat` and `iproute2`.
- Godot tests in `pico-wifi/tests/`: run them under `timeout`, because a script error hangs instead of exiting, and treat any `ERROR` line as a failure, because Godot can still exit 0.

## Conventions

- A new or changed map tool touches the builder, `map3d/cli.py`, `mcp/server.py`, `skill/map3d/SKILL.md` and `README.md`.
- Pages in `engine/` are self-contained HTML files; libraries come from cdnjs.
- The map server fetches only URLs stored in the map and blocks private addresses, also after redirects. Keep that when you change `map3d/serve.py`.
- Maps can hold private file paths and texts. Ask before publishing one.
- Say "tried on the headset" only when someone wore it. Passing CI does not show that.
- The user tags and publishes releases.
