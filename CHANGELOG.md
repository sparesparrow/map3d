# Changelog

## 0.1.0 (planned)

First release. Not yet tagged: the release checklist below must pass first.

### Maps
- Table maps (`map_table(name, path, group_by, title)`, `map3d.cli table`): large CSV/TSV, JSON-lines and log files grouped by up to 3 columns or time buckets; logs have the columns čas, úroveň, vzor, zpráva. A group's rows are read by the map server only when it is opened in the 3D page (click, trigger, buttons or voice) and are not stored in the map or the page. The page does hold the file path and group values (for logs, masked message patterns): ask before publishing it. Not yet tried on a headset.
- Graph maps (`map_graph`, `map3d.cli graph`): nodes and edges or the imports between source files, clustered in 3D, up to 20 000 nodes. Desktop and VR page with selection of neighbours and search. Not yet tried on a headset.
- `pico-wifi/`: a standalone PICO 4 Ultra app that maps the connected network's signal in the room as you walk.
- NFC events in `pico-wifi/`: the new phone app `nfc-phone/` reads or writes a tag and the headset shows it in the room. Not yet tried on a headset or with real tags.
- Live Wi-Fi layer (`/<token>/wifi`, `map3d.cli wifi`): RSSI per access point and through-wall motion from RSSI variance, read by the PICO 4 Ultra's own radio over adb. No CSI yet: sparetools-wifi-sensing has no CSI collector.
- Builders for folder trees (`map_directory`), GitHub accounts (`map_github`), already categorised items and
  streams (`map_items`, `map_categories`, append mode) and mcp-prompts libraries (`map_prompts`).
- Prompt maps: group by subject (`categories`) or by install profile (`group_by=profile`); links between prompts
  that mention each other; prompts in no profile drawn dashed.
- Rich items: `image` (thumbnail), `detail` (long text, Markdown) and `fields` (key/value rows). Directory and
  GitHub maps fill them in (sizes, dates, language, stars, Open Graph image).

### 3D viewer (WebXR, Meta Quest)
- Reader card for the selected panel: full text, fields, scrolling with the thumbstick, grip to move it.
- Listen: chunked TTS (server ElevenLabs or `speechSynthesis`), pause and resume, A button on the Quest.
- Page preview for links: GitHub README or issue with comments, readable page text, or a full-page screenshot.
- ☆ picks: pick panels or whole columns; `map_selection` returns them as an mcp-prompts profile snippet.
- Voice: spoken questions, quick commands (open, back, pick, unpick).

### 2D maps
- `engine/map2d.html`: collapsible d3 tree with search, detail aside, relations, listen and picks.
- Settings (`map_config`, `python3 -m map3d.cli config`): `two_d` writes a 2D page next to every map;
  `artifact` = `none|2d|3d|both` writes an artifact-ready copy to publish on claude.ai.

### Server
- `map_send` names only addresses the server listens on: with `MAP3D_BIND` set to loopback or one address it no longer lists the others.
- `map_send` opens the map in a PICO headset's browser as well as in Quest Browser; a headset is told apart by its maker, so a Pixel 7 (codename `panther`, like the Quest 3S) is no longer taken for one. Not yet tried on a headset.
- Headset inbox over adb (:8793) and LAN https (:8792, secret path).
- Image proxy, previews and screenshots only for URLs stored in the map; private, loopback and link-local
  addresses blocked, also after redirects; disk cache for remote images.

## Release checklist for 0.1.0

1. [ ] Test on a real Quest: WebXR session over LAN https (self-signed certificate, secure context),
       reader card scrolling and grip, listen with A, picks, microphone for voice questions.
2. [ ] Fix whatever step 1 finds; add a test for each fix.
3. [x] `mcp/.venv/bin/python -m pytest -q tests` green.
4. [x] Run the skill evals in `skill/map3d/evals/` (`run.sh`, five cases with the new `prompt-map-and-picks`).
       All graders passed. `github-repos-by-subject` and `issue-stream-append` need your `gh` sign-in, which the eval
       sandbox hides, so their prompts ran outside `run.sh` and the graders were checked by hand; the second one used
       the command line instead of the MCP tools.
5. [ ] Register the `map3d` MCP server on your computer (README, Install) and check that it connects. `prompts-subject`
       and `prompts-profile` were already built through the MCP tools, from a server started in the cloud.
6. [x] Add install notes to the README: requirements (Python 3, tested on 3.13.5; `mcp` package, `gh`, Chromium for
       screenshots, optional Pillow), MCP registration, skill symlink.
7. [x] Add a LICENSE (MIT).
8. [ ] Move this section's heading to `## 0.1.0 (YYYY-MM-DD)`, tag `v0.1.0`, publish the GitHub release
       with these notes.
