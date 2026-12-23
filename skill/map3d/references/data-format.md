# map3d data format

## Items (input to `map_items`)

```json
[
  {"title": "Mapovat proud issues", "group": "Nástroje > Vizualizace", "body": "Kategorie podle obsahu.",
   "status": "idea", "tag": "me", "id": "note-17", "url": "https://github.com/owner/repo/issues/17",
   "meta": "2026-11-30", "links": ["note-12"]}
]
```

| Field | Required | Meaning |
|---|---|---|
| `title` | yes | Panel heading, up to 3 lines shown |
| `group` | no (default "Nezařazené") | `"A"`, `"A > B"` or `["A", "B"]`: the column, and the sub-group you open with ▸ |
| `body` | no | 1–2 sentences; up to 5 lines on the panel, the full text in the detail |
| `meta` | no | Small grey line: date, size, source |
| `status` | no | Key into `statuses`; a filled chip, or a dashed chip and frame when `dashed` |
| `tag` | no | Key into `tags`; an outlined chip |
| `url` | no | http(s) only; "Odkaz ↗" and, on served maps, "↗ Náhled" (readable text or a screenshot of the page) |
| `image` | no | http(s) URL, `data:image/png\|jpeg\|gif\|webp;base64,…` (≤ 400 kB) or `file:/absolute/path` (served maps only); a banner on the panel and a picture in the reader card |
| `detail` | no | Long text (≤ 60 000 characters) for the reader card and for listening; blank lines split paragraphs, `# ` starts a heading |
| `fields` | no | `{"Jazyk": "Python"}` or `[["Jazyk", "Python"]]`: a label/value table in the reader card (≤ 32 rows) |
| `id` | no | Stable id; with `append` an existing id is replaced. Default: a slug of the title plus a hash of title and body |
| `links` | no | Ids of other items; drawn as arcs when both are in the current view |
| `children` | no | Nested items; the panel gets ▸ and opens into them |

`statuses` and `tags`: `{"idea": {"label": "Nápad", "color": "#a78bfa", "dashed": true}}`. Keys that
are used but not defined get their key as the label and a palette colour.

`links` (tool argument): `[["a", "b"], ["a", "c", "dashed"]]`. A dashed link is drawn in pink.

## Stored map (`~/.local/share/map3d/maps/<name>.json`, also what the page embeds)

```json
{"title": "…", "subtitle": "…", "updated": "ISO time",
 "statuses": {…}, "tags": {…}, "links": [["id_a", "id_b"]],
 "root": {"title": "…", "children": [ {"id": "…", "title": "…", "children": [ … ]} ]}}
```

A table map (`kind: "table"`, built by `map_table`, not by hand) also has `"table": {"path", "columns",
"group_by"}`, and its deepest groups have no `children`: `"lazy": true`, `"count": <rows>`, and the filter the
server applies (`"where"`, `"not"`). The 3D page shows `count` on them and asks `GET api/rows?m=NAME&id=ID`
(`{"children": [...]}`, or `{"error": "<message>"}`) when one is opened; a long group ends in another lazy node
"+N dalších". The saved file and page hold the path and the group values, but no rows.

Viewer rule for any node: children that have children become columns (titled by that child), and
leaves share one column ("Ostatní", or the node's own title when it has no sub-groups). A column
wraps every 7 panels. More than 24 groups, or more panels than fit (168 per view), are folded into
"+N" panels that open.

Colours that read well on the dark background: `#f2b705` gold, `#60a5fa` blue, `#a78bfa` violet,
`#fb923c` orange, `#4ade80` green, `#22d3ee` cyan, `#f472b6` pink, `#f87171` red, `#cfc7b0` beige,
`#6b6450` dim (good with `dashed` for "old" or "inactive").

## Selection

Panels picked with ☆ are stored per map in `~/.local/share/map3d/selections/<name>.json`; `map_selection`
returns them in pick order. For a prompt map (`kind: "prompts"`) it also returns
`profile: {"prompts": [...], "templates": [...]}`, expanding a picked column to all its prompts.

## Settings (`~/.local/share/map3d/config.json`, `map_config`)

`{"two_d": true, "artifact": "2d"}`: `two_d` also renders `html2d/<name>.html` (classic tree map);
`artifact` (`none`, `2d`, `3d`, `both`) writes `*.artifact.html` files in the Artifact page format and asks
Claude to publish them. `MAP3D_2D=1` turns `two_d` on for one process.
