"""map3d core: build categorised tree maps from directories, GitHub repos or arbitrary items,
store them as JSON and render them into one self-contained WebXR HTML page.

Stdlib only, so the CLI runs with any python3; the MCP server wraps these functions.

Data format (see skill/map3d/references/data-format.md):
  {"title", "subtitle", "statuses": {key: {label, color, dashed?}}, "tags": {key: {label, color}},
   "root": {"title", "children": [node...]}, "links": [[id_a, id_b, "dashed"?]...]}
  node = {"id"?, "title", "body"?, "meta"?, "status"?, "tag"?, "url"?, "color"?, "children"?: [node...],
          "image"?: http(s) URL | data:image/... | file:/abs/path (served maps only),
          "detail"?: long text for the reader card, "fields"?: [[label, value]...] or {label: value}}
In the viewer, children of the current node that have children become columns; leaves share a column.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import time
from collections import Counter, OrderedDict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENGINE = ROOT / "engine" / "map3d.html"
ENGINE_2D = ROOT / "engine" / "map2d.html"
ENGINE_GRAPH = ROOT / "engine" / "graph3d.html"
STORE = Path(os.environ.get("MAP3D_HOME", Path.home() / ".local" / "share" / "map3d"))
PALETTE = ["#f2b705", "#60a5fa", "#a78bfa", "#fb923c", "#4ade80", "#22d3ee", "#f472b6", "#facc15",
           "#2dd4bf", "#c084fc", "#f87171", "#a3e635"]
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


# ---------------------------------------------------------------- storage and rendering

def _check_name(name: str) -> str:
    if not NAME_RE.match(name or ""):
        raise ValueError(f"invalid map name {name!r}: use letters, digits, '.', '_' or '-' (max 64)")
    return name


def map_paths(name: str) -> tuple[Path, Path]:
    _check_name(name)
    return STORE / "maps" / f"{name}.json", STORE / "html" / f"{name}.html"


CONFIG_DEFAULTS = {"two_d": False, "artifact": "none"}
ARTIFACT_CHOICES = ("none", "2d", "3d", "both")


def get_config() -> dict:
    """two_d: also render a classic 2D tree map (html2d/<name>.html) with every save.
    artifact: which page Claude should publish as a claude.ai Artifact after building a map."""
    cfg = dict(CONFIG_DEFAULTS)
    try:
        cfg.update({k: v for k, v in json.loads((STORE / "config.json").read_text()).items() if k in CONFIG_DEFAULTS})
    except (OSError, json.JSONDecodeError):
        pass
    if os.environ.get("MAP3D_2D"):
        cfg["two_d"] = os.environ["MAP3D_2D"].lower() in ("1", "on", "true", "yes")
    return cfg


def set_config(key: str, value) -> dict:
    if key not in CONFIG_DEFAULTS:
        raise ValueError(f"unknown setting {key!r}: {', '.join(CONFIG_DEFAULTS)}")
    if key == "two_d":
        value = value if isinstance(value, bool) else str(value).lower() in ("1", "on", "true", "yes", "ano")
    elif str(value) not in ARTIFACT_CHOICES:
        raise ValueError(f"artifact must be one of {', '.join(ARTIFACT_CHOICES)}")
    try:
        cur = json.loads((STORE / "config.json").read_text())
    except (OSError, json.JSONDecodeError):
        cur = {}
    cur[key] = value if key == "two_d" else str(value)
    if key == "artifact" and cur[key] in ("2d", "both"):
        cur["two_d"] = True  # publishing a 2D page needs it rendered
    STORE.mkdir(parents=True, exist_ok=True)
    (STORE / "config.json").write_text(json.dumps(cur, indent=1))
    return get_config()


def artifact_page(page: str) -> str:
    """The claude.ai Artifact viewer wraps a page in its own <!doctype>/<html>/<head>/<body> skeleton (charset,
    viewport, safe-area padding), so the published file starts at <title> and leaves those tags out."""
    page = re.sub(r"(?is)<!doctype[^>]*>|</?html[^>]*>|</?head>|</?body[^>]*>|<meta charset[^>]*>|<meta name=\"viewport\"[^>]*>", "", page)
    return page.replace("<title>", '<meta name="claude:viewport-fit-sides" content="cover">\n<title>', 1).strip() + "\n"


def map_path_2d(name: str) -> Path:
    _check_name(name)
    return STORE / "html2d" / f"{name}.html"


def save(name: str, data: dict) -> dict:
    """Validate, store the JSON, render the HTML (and the 2D page when configured). Returns paths and stats."""
    validate(data)
    ensure_ids(data)
    jp, hp = map_paths(name)
    jp.parent.mkdir(parents=True, exist_ok=True)
    hp.parent.mkdir(parents=True, exist_ok=True)
    data.setdefault("updated", datetime.now(timezone.utc).isoformat(timespec="seconds"))
    jp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    hp.write_text(render_html(data))
    out = {"name": name, "json": str(jp), "html": str(hp)}
    cfg = get_config()
    if cfg["two_d"]:
        p2 = map_path_2d(name)
        p2.parent.mkdir(parents=True, exist_ok=True)
        page2d = render_html(data, engine=ENGINE_2D)
        p2.write_text(page2d)
        out["html_2d"] = str(p2)
        if cfg["artifact"] in ("2d", "both"):
            pa = p2.with_suffix(".artifact.html")
            pa.write_text(artifact_page(page2d))
            out["artifact_2d"] = str(pa)
    if cfg["artifact"] in ("3d", "both"):
        pa3 = hp.with_suffix(".artifact.html")
        pa3.write_text(artifact_page(hp.read_text()))
        out["artifact_3d"] = str(pa3)
    if cfg["artifact"] != "none":
        out["artifact"] = cfg["artifact"]
    return {**out, **stats(data)}


def ensure_ids(data: dict) -> None:
    """Give every node an id (its index path) so the page and the voice server can refer to it."""
    data["root"].setdefault("id", "root")
    seen = set(_all_ids(data["root"]))

    def walk(n, prefix):
        for i, c in enumerate(n.get("children") or []):
            if c.get("id") is None:
                cid = f"{prefix}.{i}"
                while cid in seen:
                    cid += "_"
                c["id"] = cid
                seen.add(cid)
            walk(c, str(c["id"]))

    walk(data["root"], "p")


def load(name: str) -> dict:
    jp, _ = map_paths(name)
    if not jp.exists():
        raise FileNotFoundError(f"no map named {name!r} (see map_list)")
    return json.loads(jp.read_text())


def render_html(data: dict, server: dict | None = None, engine: Path | None = None) -> str:
    """server: {base, map, seq} when the page is served by map3d.serve (enables voice and live switching).
    engine: ENGINE (3D, default) or ENGINE_2D (classic tree map); both read the same data."""
    tpl = (engine or (ENGINE_GRAPH if data.get("kind") == "graph" else ENGINE)).read_text()
    # JSON inside <script type="application/json">: escape '<', '>' and '&' so no text can close the tag.
    blob = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    title = html.escape(str(data.get("title") or "Mapa 3D"))
    srv = json.dumps(server).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026") if server else "null"
    return tpl.replace("__MAP3D_TITLE__", title).replace("__MAP3D_SERVER__", srv).replace("__MAP3D_DATA__", blob)


def list_maps() -> list[dict]:
    out = []
    for jp in sorted((STORE / "maps").glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            d = json.loads(jp.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        _, hp = map_paths(jp.stem)
        out.append({"name": jp.stem, "title": d.get("title"), "updated": d.get("updated"), "html": str(hp), **stats(d)})
    return out


def categories(name: str, examples: int = 3) -> dict:
    """Group paths of a stored map with item counts and example titles (for consistent stream batches)."""
    data = load(name)
    out = []

    def walk(n, path):
        ch = n.get("children") or []
        groups = [c for c in ch if c.get("_group") or c.get("children")]
        leaves = [c for c in ch if not (c.get("_group") or c.get("children"))]
        if path:
            out.append({"group": " > ".join(path), "items": len(leaves), "examples": [c["title"] for c in leaves[:examples]]})
        for g in groups:
            walk(g, path + [g["title"]])

    walk(data["root"], [])
    return {"name": name, "title": data.get("title"), "statuses": list((data.get("statuses") or {}).keys()),
            "tags": list((data.get("tags") or {}).keys()), "groups": out}


def validate(data: dict) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("root"), dict):
        raise ValueError("map needs a 'root' node")
    seen: set[str] = set()

    def walk(n, depth):
        if depth > 40:
            raise ValueError("tree deeper than 40 levels")
        if not isinstance(n, dict) or not str(n.get("title", "")).strip():
            raise ValueError(f"every node needs a non-empty title: {str(n)[:80]}")
        if n.get("id") is not None:
            i = str(n["id"])
            if i in seen:
                raise ValueError(f"duplicate node id {i!r}")
            seen.add(i)
        if n.get("url") and not re.match(r"^https?://", str(n["url"])):
            raise ValueError(f"url must be http(s): {n['url']!r}")
        img = n.get("image")
        if img is not None and not IMAGE_RE.match(str(img)):
            raise ValueError(f"image must be an http(s) URL, data:image/png|jpeg|gif|webp;base64 or file:/absolute/path: {str(img)[:80]!r}")
        if img is not None and len(str(img)) > MAX_DATA_IMAGE:
            raise ValueError(f"inline image over {MAX_DATA_IMAGE // 1000} kB; use a URL or a file: path")
        if n.get("detail") is not None and len(str(n["detail"])) > MAX_DETAIL:
            raise ValueError(f"detail over {MAX_DETAIL} characters")
        if n.get("fields") is not None:
            f = n["fields"]
            if not (isinstance(f, list) and all(isinstance(r, (list, tuple)) and len(r) == 2 for r in f)) or len(f) > 32:
                raise ValueError("fields must be up to 32 [label, value] pairs (or a dict before build_items)")
        for c in n.get("children") or []:
            walk(c, depth + 1)

    walk(data["root"], 0)
    for link in data.get("links") or []:
        if not (isinstance(link, (list, tuple)) and len(link) >= 2):
            raise ValueError(f"link must be [id_a, id_b] or [id_a, id_b, 'dashed']: {link!r}")


IMAGE_RE = re.compile(r"^(https?://\S+|data:image/(png|jpeg|gif|webp);base64,[A-Za-z0-9+/=\s]+|file:/\S.*)$")
MAX_DATA_IMAGE = 400_000
MAX_DETAIL = 60_000


def norm_fields(f) -> list[list[str]] | None:
    """{label: value} or [[label, value]...] → [[str, str]...]; drops empty values."""
    if f in (None, "", [], {}):
        return None
    if isinstance(f, dict):
        f = list(f.items())
    if not isinstance(f, (list, tuple)):
        raise ValueError("fields must be a dict or a list of [label, value] pairs")
    out = []
    for row in f:
        if not (isinstance(row, (list, tuple)) and len(row) == 2):
            raise ValueError(f"field must be [label, value]: {row!r}")
        if row[1] not in (None, ""):
            out.append([str(row[0]), ", ".join(map(str, row[1])) if isinstance(row[1], (list, tuple)) else str(row[1])])
    return out or None


def media_refs(data: dict) -> dict:
    """Every url and image in a map: the server previews and proxies only these."""
    urls, images = set(), set()

    def walk(n):
        if n.get("url"):
            urls.add(str(n["url"]))
        if n.get("image"):
            images.add(str(n["image"]))
        for c in n.get("children") or []:
            walk(c)

    walk(data["root"])
    return {"urls": urls, "images": images}


def stats(data: dict) -> dict:
    nodes = leaves = depth_max = 0
    status = Counter()

    def walk(n, depth):
        nonlocal nodes, leaves, depth_max
        nodes += 1
        depth_max = max(depth_max, depth)
        if n.get("status"):
            status[n["status"]] += 1
        ch = n.get("children") or []
        if not ch:
            leaves += 1
        for c in ch:
            walk(c, depth + 1)

    walk(data["root"], 0)
    top = data["root"].get("children") or []
    return {"nodes": nodes - 1, "leaves": leaves, "depth": depth_max, "top_level": len(top),
            "status_counts": dict(status)}


def _color_defs(defs: dict | None, used: list[str]) -> dict:
    """Fill in label/colour for every status or tag key that is used but not defined."""
    out = dict(defs or {})
    for i, k in enumerate(k for k in OrderedDict.fromkeys(used) if k):
        if k not in out:
            out[k] = {"label": str(k), "color": PALETTE[(i + 3) % len(PALETTE)]}
        else:
            out[k].setdefault("label", str(k))
            out[k].setdefault("color", PALETTE[(i + 3) % len(PALETTE)])
    return out


# ---------------------------------------------------------------- items (thoughts, notes, a stream)

def _norm_path(group) -> list[str]:
    if group is None or group == "":
        return []
    if isinstance(group, str):
        return [p.strip() for p in group.split(" > ") if p.strip()]
    return [str(p).strip() for p in group if str(p).strip()]


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:48] or "x"


def build_items(items: list[dict], title: str, subtitle: str = "", root_title: str | None = None,
                statuses: dict | None = None, tags: dict | None = None, links: list | None = None,
                base: dict | None = None) -> dict:
    """Place items into a category tree. Each item: {title, body?, group (str 'A > B' or list), status?,
    tag?, url?, meta?, id?, image?, detail?, fields?, links?: [other ids], children?}. With `base`, items are merged into an
    existing map (append): same group path → same column; an item whose id already exists is replaced."""
    if base and base.get("kind") == "graph":
        raise ValueError("this map is a graph, items cannot be appended to it: build it again with map_graph")
    if base and base.get("kind") == "table":
        raise ValueError("this map is a table, items cannot be appended to it: build it again with map_table")
    data = base or {"title": title, "subtitle": subtitle, "root": {"title": root_title or title, "children": []}, "links": []}
    if title:
        data["title"] = title
    if subtitle:
        data["subtitle"] = subtitle
    root = data["root"]
    by_id: dict[str, tuple[list, int]] = {}

    def index(n):
        for i, c in enumerate(n.get("children") or []):
            if c.get("id") is not None:
                by_id[str(c["id"])] = (n["children"], i)
            index(c)

    index(root)
    used_status, used_tags = [], []
    for it in items:
        if not str(it.get("title", "")).strip():
            raise ValueError(f"item without title: {str(it)[:80]}")
        node = {k: it[k] for k in ("id", "title", "body", "meta", "status", "tag", "url", "color", "image", "detail", "children") if it.get(k) not in (None, "", [])}
        if norm_fields(it.get("fields")):
            node["fields"] = norm_fields(it.get("fields"))
        if node.get("id") is None:
            digest = hashlib.sha1((str(it["title"]) + "\n" + str(it.get("body", ""))).encode()).hexdigest()[:8]
            node["id"] = "i-" + _slug(str(it["title"]))[:32] + "-" + digest
        node["id"] = str(node["id"])
        used_status.append(node.get("status"))
        used_tags.append(node.get("tag"))
        if node["id"] in by_id:  # replace in place
            lst, i = by_id[node["id"]]
            lst[i] = node
            continue
        parent = root
        for part in _norm_path(it.get("group")) or ["Nezařazené"]:
            parent.setdefault("children", [])
            nxt = next((c for c in parent["children"] if c.get("children") is not None and c["title"] == part and c.get("_group")), None)
            if nxt is None:
                nxt = {"id": "g-" + _slug("-".join([parent.get("id", "root"), part])), "title": part, "children": [], "_group": True}
                parent["children"].append(nxt)
            parent = nxt
        parent["children"].append(node)
        by_id[node["id"]] = (parent["children"], len(parent["children"]) - 1)
        for other in it.get("links") or []:
            data.setdefault("links", []).append([node["id"], str(other)])
    for link in links or []:
        data.setdefault("links", []).append([str(link[0]), str(link[1])] + ([link[2]] if len(link) > 2 else []))
    # group bodies: a count, biggest groups first
    def finish(n):
        ch = n.get("children") or []
        groups = [c for c in ch if c.get("_group")]
        for g in groups:
            finish(g)
            g["body"] = f"{_count_leaves(g)} položek"
        n["children"] = sorted(groups, key=lambda g: -_count_leaves(g)) + [c for c in ch if not c.get("_group")]
    finish(root)
    data["statuses"] = _color_defs(statuses or data.get("statuses"), used_status + list((data.get("statuses") or {}).keys()))
    data["tags"] = _color_defs(tags or data.get("tags"), used_tags + list((data.get("tags") or {}).keys()))
    ids = set(_all_ids(root))
    data["links"] = [l for l in OrderedDict((json.dumps(l), l) for l in data.get("links") or []).values() if str(l[0]) in ids and str(l[1]) in ids]
    return data


def _count_leaves(n) -> int:
    ch = n.get("children") or []
    return sum(_count_leaves(c) if c.get("_group") else 1 for c in ch)


def _all_ids(n):
    for c in n.get("children") or []:
        if c.get("id") is not None:
            yield str(c["id"])
        yield from _all_ids(c)


# ---------------------------------------------------------------- directories

KINDS = {
    "code": {".py", ".js", ".ts", ".tsx", ".jsx", ".kt", ".java", ".c", ".h", ".cc", ".cpp", ".hpp", ".rs", ".go", ".sh",
             ".rb", ".php", ".swift", ".cs", ".lua", ".ino", ".gradle", ".kts", ".html", ".css", ".scss", ".vue", ".sql"},
    "docs": {".md", ".rst", ".txt", ".pdf", ".doc", ".docx", ".odt", ".tex", ".adoc"},
    "data": {".json", ".yaml", ".yml", ".csv", ".tsv", ".xml", ".toml", ".ini", ".db", ".sqlite", ".parquet", ".fbs", ".proto", ".xlsx"},
    "media": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".mp3", ".wav", ".flac", ".ogg", ".mp4", ".mkv", ".mov", ".webm", ".ico"},
    "archive": {".zip", ".tar", ".gz", ".tgz", ".xz", ".7z", ".apk", ".deb", ".whl", ".jar", ".iso", ".img"},
}
KIND_TAGS = {"code": {"label": "Kód", "color": "#60a5fa"}, "docs": {"label": "Texty", "color": "#4ade80"},
             "data": {"label": "Data", "color": "#22d3ee"}, "media": {"label": "Média", "color": "#a78bfa"},
             "archive": {"label": "Archivy", "color": "#fb923c"}, "other": {"label": "Ostatní", "color": "#a39b86"},
             "mixed": {"label": "Smíšené", "color": "#cfc7b0"}}
AGE_STATUS = {"fresh": {"label": "Změna do 7 dnů", "color": "#f2b705"}, "recent": {"label": "Do 3 měsíců", "color": "#cfc7b0"},
              "old": {"label": "Starší", "color": "#6b6450", "dashed": True}}
DEFAULT_IGNORE = [".git", "node_modules", "__pycache__", ".venv", "venv", ".gradle", ".cache", ".mypy_cache", ".pytest_cache",
                  ".tox", ".idea", "build", "dist", ".next", "target", ".DS_Store"]


THUMB_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}


def _kind(name: str) -> str:
    ext = os.path.splitext(name)[1].lower()
    for k, exts in KINDS.items():
        if ext in exts:
            return k
    return "other"


def _human(n: float) -> str:
    for unit in ("B", "kB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)


def _age(mtime: float, now: float) -> str:
    days = (now - mtime) / 86400
    return "fresh" if days <= 7 else "recent" if days <= 90 else "old"


def build_directory(path: str, depth: int = 3, max_children: int = 40, include_hidden: bool = False,
                    ignore: list[str] | None = None, time_budget: float = 60.0) -> dict:
    """Walk a directory into a map. Directories become drillable nodes down to `depth`; each node's body
    says how many files and how much space it holds; tag = dominant file kind; status = how recently it
    changed. Only names, sizes and times are read, never file contents."""
    base = Path(path).expanduser().resolve()
    if not base.is_dir():
        raise NotADirectoryError(str(base))
    ign = set(DEFAULT_IGNORE if ignore is None else ignore)
    now, deadline = time.time(), time.time() + time_budget
    truncated = {"hit": False}

    def scan(p: Path, level: int) -> dict:
        files = dirs = size = 0
        newest = 0.0
        kinds = Counter()
        children = []
        try:
            entries = list(os.scandir(p))
        except OSError:
            entries = []
        for e in entries:
            if (not include_hidden and e.name.startswith(".")) or e.name in ign:
                continue
            if time.time() > deadline:
                truncated["hit"] = True
                break
            try:
                if e.is_symlink():
                    continue
                if e.is_dir(follow_symlinks=False):
                    sub = scan(Path(e.path), level + 1)
                    files += sub["_files"]; dirs += 1 + sub["_dirs"]; size += sub["_size"]
                    newest = max(newest, sub["_mtime"]); kinds.update(sub["_kinds"])
                    children.append(sub)
                elif e.is_file(follow_symlinks=False):
                    st = e.stat(follow_symlinks=False)
                    k = _kind(e.name)
                    files += 1; size += st.st_size; newest = max(newest, st.st_mtime); kinds[k] += st.st_size or 1
                    leaf = {"title": e.name, "_size": st.st_size, "_mtime": st.st_mtime, "_file": True,
                            "tag": k, "status": _age(st.st_mtime, now),
                            "meta": f"{_human(st.st_size)} · {datetime.fromtimestamp(st.st_mtime):%Y-%m-%d}",
                            "fields": [["Velikost", _human(st.st_size)], ["Změněno", f"{datetime.fromtimestamp(st.st_mtime):%Y-%m-%d %H:%M}"],
                                       ["Druh", KIND_TAGS[k]["label"]], ["Cesta", e.path]]}
                    if os.path.splitext(e.name)[1].lower() in THUMB_EXTS and 0 < st.st_size <= 40_000_000:
                        leaf["image"] = "file:" + str(Path(e.path).resolve())
                    children.append(leaf)
            except OSError:
                continue
        node = {"title": p.name or str(p), "_files": files, "_dirs": dirs, "_size": size, "_mtime": newest, "_kinds": kinds}
        dom = kinds.most_common(2)
        node["tag"] = "other" if not dom else dom[0][0] if len(dom) == 1 or dom[0][1] > 2 * dom[1][1] else "mixed"
        node["status"] = _age(newest, now) if newest else "old"
        node["body"] = f"{files} souborů, {dirs} složek, {_human(size)}"
        node["meta"] = f"naposledy {datetime.fromtimestamp(newest):%Y-%m-%d}" if newest else ""
        node["fields"] = [["Souborů", str(files)], ["Složek", str(dirs)], ["Velikost", _human(size)],
                          ["Naposledy", f"{datetime.fromtimestamp(newest):%Y-%m-%d}" if newest else "—"],
                          ["Druhy", ", ".join(f"{KIND_TAGS[k]['label']} {_human(v)}" for k, v in kinds.most_common(4))], ["Cesta", str(p)]]
        if level < depth and children:
            children.sort(key=lambda c: -c["_size"])  # biggest first; folders before files
            dirs_first = [c for c in children if not c.get("_file")] + [c for c in children if c.get("_file")]
            if len(dirs_first) > max_children:
                keep, rest = dirs_first[: max_children - 1], dirs_first[max_children - 1:]
                rest_size = sum(c["_size"] for c in rest)
                keep.append({"title": f"+{len(rest)} dalších", "body": f"{_human(rest_size)} celkem: " + ", ".join(c["title"] for c in rest[:8]) + (", …" if len(rest) > 8 else ""),
                             "tag": "mixed", "_size": rest_size, "_file": True})
                dirs_first = keep
            node["children"] = dirs_first
        return node

    tree = scan(base, 0)

    def clean(n, prefix):
        n["id"] = prefix
        for k in [k for k in n if k.startswith("_")]:
            n.pop(k)
        for i, c in enumerate(n.get("children") or []):
            clean(c, f"{prefix}/{c['title']}" if not c["title"].startswith("+") else f"{prefix}/+{i}")

    clean(tree, str(base))
    tree["title"] = base.name or str(base)
    sub = f"{base} · do hloubky {depth}" + (" · zkráceno časovým limitem" if truncated["hit"] else "")
    return {"title": f"Složka {tree['title']}", "subtitle": sub, "statuses": AGE_STATUS, "tags": KIND_TAGS,
            "root": tree, "links": []}


# ---------------------------------------------------------------- GitHub

GH_FIELDS = "name,nameWithOwner,description,primaryLanguage,updatedAt,pushedAt,isArchived,isFork,isPrivate,stargazerCount,url,repositoryTopics,diskUsage"
ACTIVITY = {"active": {"label": "Aktivní (30 dní)", "color": "#f2b705"}, "quiet": {"label": "Klidné (rok)", "color": "#cfc7b0"},
            "sleeping": {"label": "Spící (přes rok)", "color": "#6b6450", "dashed": True},
            "archived": {"label": "Archiv", "color": "#f87171", "dashed": True}}
VIS = {"private": {"label": "Soukromé", "color": "#fb923c"}, "public": {"label": "Veřejné", "color": "#4ade80"},
       "fork": {"label": "Fork", "color": "#a78bfa"}}


def gh_repo_list(owner: str | None, limit: int) -> list[dict]:
    if not shutil.which("gh"):
        raise RuntimeError("gh CLI not found")
    cmd = ["gh", "repo", "list"] + ([owner] if owner else []) + ["--limit", str(limit), "--json", GH_FIELDS]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        raise RuntimeError(f"gh repo list failed: {p.stderr.strip()[:400]}")
    return json.loads(p.stdout)


def build_github(repos: list[dict], owner: str, group_by: str = "language", include_forks: bool = False,
                 include_archived: bool = True, categories: dict[str, str] | None = None) -> dict:
    """categories: repo name → group path ('A' or 'A > B'), chosen by the caller (e.g. Claude reading the
    descriptions); repos not listed fall back to group_by."""
    categories = categories or {}
    now = datetime.now(timezone.utc)
    items, topics_of = [], {}
    for r in repos:
        if r.get("isFork") and not include_forks:
            continue
        if r.get("isArchived") and not include_archived:
            continue
        pushed = r.get("pushedAt") or r.get("updatedAt") or ""
        try:
            days = (now - datetime.fromisoformat(pushed.replace("Z", "+00:00"))).days
        except ValueError:
            days = 9999
        act = "archived" if r.get("isArchived") else "active" if days <= 30 else "quiet" if days <= 365 else "sleeping"
        lang = (r.get("primaryLanguage") or {}).get("name") or "Bez jazyka"
        topics = [t["name"] if isinstance(t, dict) else str(t) for t in (r.get("repositoryTopics") or [])]
        if r["name"] in categories or (r.get("nameWithOwner") or "") in categories:
            group = categories.get(r["name"]) or categories[r["nameWithOwner"]]
        elif group_by == "topic":
            group = topics[0] if topics else "Bez tématu"
        elif group_by == "activity":
            group = ACTIVITY[act]["label"]
        elif group_by == "owner":
            group = (r.get("nameWithOwner") or "/").split("/")[0]
        else:
            group = lang
        meta = [lang, f"★ {r.get('stargazerCount', 0)}", f"push {pushed[:10]}" if pushed else ""]
        if topics:
            meta.append("#" + " #".join(topics[:5]))
        topics_of[r.get("nameWithOwner") or r["name"]] = topics
        nwo = r.get("nameWithOwner") or f"{owner}/{r['name']}"
        fields = [["Jazyk", lang], ["Hvězdy", str(r.get("stargazerCount", 0))], ["Poslední push", pushed[:10]],
                  ["Viditelnost", "soukromé" if r.get("isPrivate") else "veřejné"], ["Fork", "ano" if r.get("isFork") else ""],
                  ["Archiv", "ano" if r.get("isArchived") else ""], ["Témata", ", ".join(topics)],
                  ["Velikost", _human((r.get("diskUsage") or 0) * 1024) if r.get("diskUsage") else ""]]
        items.append({"id": nwo, "title": r["name"], "body": r.get("description") or "",
                      "meta": " · ".join(m for m in meta if m), "url": r.get("url"), "group": group,
                      "image": f"https://opengraph.githubassets.com/1/{nwo}", "fields": fields,
                      "status": act, "tag": "fork" if r.get("isFork") else "private" if r.get("isPrivate") else "public"})
    how = "obsahu" if categories else {"language": "jazyka", "topic": "tématu", "activity": "aktivity", "owner": "vlastníka"}.get(group_by, group_by)
    sub = f"{len(items)} repozitářů · podle {how}"
    data = build_items(items, title=f"GitHub {owner}", subtitle=sub, root_title=owner, statuses=ACTIVITY, tags=VIS)
    # links: repos that share a topic, within reason (at most 3 per repo)
    by_topic: dict[str, list[str]] = {}
    for it in items:
        for t in topics_of.get(it["id"], []):
            by_topic.setdefault(t, []).append(it["id"])
    if group_by != "topic":
        per = Counter()
        for ids in by_topic.values():
            if 2 <= len(ids) <= 6:
                for a, b in zip(ids, ids[1:]):
                    if per[a] < 3 and per[b] < 3:
                        data["links"].append([a, b]); per[a] += 1; per[b] += 1
    return data


# ---------------------------------------------------------------- mcp-prompts library

PROMPT_STATUS = {"in-profile": {"label": "V profilu", "color": "#f2b705"},
                 "no-profile": {"label": "V žádném profilu", "color": "#6b6450", "dashed": True}}
PROMPT_TAGS = {"template": {"label": "Šablona", "color": "#60a5fa"}, "prompt": {"label": "Prompt", "color": "#4ade80"},
               "extra": {"label": "Vlastní složka", "color": "#a78bfa"}}


def _matches(entry: str, p: dict, group: str) -> bool:
    """Same rule as mcp-prompts' matchesEntry: an id, a group (and its subgroups) or tag:<name>."""
    if entry.startswith("tag:"):
        return entry[4:] in (p.get("tags") or [])
    return entry == p["id"] or entry == group or group.startswith(entry + "/")


def _in_profile(prof: dict, p: dict, group: str) -> bool:
    if any(_matches(e, p, group) for e in prof.get("exclude") or []):
        return False
    sel = prof.get("templates" if p.get("isTemplate") else "prompts", "all")
    if sel == "all":
        return True
    if sel == "none" or not isinstance(sel, list):
        return False
    return any(_matches(e, p, group) for e in sel)


def read_prompt_library(path: str, extra_dirs: list[str] | None = None) -> tuple[list[dict], dict]:
    """(prompts, profiles). Each prompt gets _group (directory relative to the library, '/'-joined) and _file;
    prompts from extra_dirs get _extra. Files that are not valid prompts are skipped, as the server does."""
    base = Path(path).expanduser().resolve()
    if not base.is_dir():
        raise NotADirectoryError(str(base))
    out, seen = [], set()
    for root, extra in [(base, False)] + [(Path(d).expanduser().resolve(), True) for d in extra_dirs or []]:
        for f in sorted(root.rglob("*.json")):
            if f.name in ("profiles.json", "index.json") or any(part.startswith(".") or part == "node_modules" for part in f.relative_to(root).parts):
                continue
            try:
                p = json.loads(f.read_text())
            except (OSError, json.JSONDecodeError, UnicodeDecodeError):
                continue
            if not isinstance(p, dict) or not p.get("id") or not isinstance(p.get("content"), str) or p["id"] in seen:
                continue
            seen.add(p["id"])
            rel = f.parent.relative_to(root).as_posix()
            p["_group"] = (root.name + ("/" + rel if rel != "." else "")) if extra else ("" if rel == "." else rel)
            p["_file"], p["_extra"] = str(f), extra
            out.append(p)
    profiles = {}
    pf = base / "profiles.json"
    if pf.exists():
        try:
            profiles = json.loads(pf.read_text()).get("profiles") or {}
        except (OSError, json.JSONDecodeError):
            profiles = {}
    return out, profiles


def build_prompts(path: str, group_by: str = "category", categories: dict[str, str] | None = None,
                  extra_dirs: list[str] | None = None, title: str = "") -> dict:
    """Map an mcp-prompts library. group_by: 'category' (its directories), 'profile' (each profile's prompts;
    a prompt in several profiles appears in each, ids 'PROFILE::id'), or pass categories {id: 'A > B'} to sort
    by subject. Status says whether any profile installs the prompt; tag says template or plain prompt; links
    join prompts whose text names another prompt's id."""
    prompts, profiles = read_prompt_library(path, extra_dirs)
    categories = categories or {}
    ids = {p["id"] for p in prompts}
    prof_of = {p["id"]: [n for n, pr in profiles.items() if not p["_extra"] and _in_profile(pr, p, p["_group"])] for p in prompts}
    id_re = re.compile(r"(?<![\w-])(" + "|".join(sorted((re.escape(i) for i in ids if len(i) >= 6), key=len, reverse=True)) + r")(?![\w-])") if ids else None
    items, links = [], []
    for p in prompts:
        md = p.get("metadata") or {}
        lang = p.get("lang") or md.get("language") or ""
        variables = [v if isinstance(v, str) else (v.get("name") if isinstance(v, dict) else str(v)) for v in p.get("variables") or []]
        profs = prof_of[p["id"]]
        desc, content = str(p.get("description") or ""), p["content"]
        detail = (desc + "\n\n" if len(desc) > 400 else "") + "# Obsah promptu\n\n" + content  # short descriptions are the body already
        if len(detail) > MAX_DETAIL - 100:
            detail = detail[: MAX_DETAIL - 100] + "\n\n… (zkráceno)"
        fields = [["Id", p["id"]], ["Skupina", p["_group"] or "—"], ["Profily", ", ".join(profs) or "žádný"],
                  ["Druh", "šablona" if p.get("isTemplate") else "prompt"], ["Proměnné", ", ".join(variables)],
                  ["Tagy", ", ".join(map(str, p.get("tags") or []))], ["Jazyk", lang], ["Verze", str(p.get("version") or "")],
                  ["Kategorie", str(p.get("category") or "")], ["Změněno", str(p.get("updatedAt") or "")[:10]],
                  ["Délka", f"{len(content)} znaků"], ["Soubor", p["_file"]]]
        if p.get("agentConfig"):
            ac = p["agentConfig"]
            fields.append(["Agent", ", ".join(f"{k}: {v}" for k, v in ac.items() if isinstance(v, (str, int, float)))[:200]])
        meta = " · ".join(x for x in [f"{len(variables)} proměnných" if variables else "", lang, f"v{p['version']}" if p.get("version") else ""] if x)
        item = {"title": p.get("name") or p["id"], "body": desc[:400], "detail": detail, "fields": fields, "meta": meta,
                "status": "in-profile" if profs else "no-profile", "tag": "extra" if p["_extra"] else "template" if p.get("isTemplate") else "prompt"}
        refs = sorted({m for m in id_re.findall(desc + "\n" + content) if m != p["id"]}) if id_re else []
        if group_by == "profile" and not categories:
            for prof in profs or ["Bez profilu"]:
                items.append({**item, "id": f"{prof}::{p['id']}", "group": prof})
        else:
            group = categories.get(p["id"]) or " > ".join((p["_group"] or "(kořen)").split("/"))
            items.append({**item, "id": p["id"], "group": group})
            links += [[p["id"], r] for r in refs]
    how = "obsahu" if categories else {"profile": "profilů", "category": "složek"}.get(group_by, group_by)
    data = build_items(items, title=title or "Prompty " + next((x for x in Path(path).expanduser().resolve().parts[::-1] if x not in ("prompts", "data")), "knihovna"),
                       subtitle=f"{len(prompts)} promptů · {len(profiles)} profilů · podle {how}", root_title="Knihovna promptů",
                       statuses=PROMPT_STATUS, tags=PROMPT_TAGS, links=links)
    for g in data["root"].get("children") or []:  # a profile column says what the profile is for
        if group_by == "profile" and g.get("_group") and g["title"] in profiles:
            g["body"] = f"{_count_leaves(g)} položek · " + str(profiles[g["title"]].get("description") or "")
    data["profiles"] = {n: {"description": pr.get("description", ""), "prompts": pr.get("prompts", "all"), "templates": pr.get("templates", "all")}
                        for n, pr in profiles.items()}
    data["kind"] = "prompts"
    return data


# ---------------------------------------------------------------- selection (picked in VR, read back by Claude)

def _selection_path(name: str) -> Path:
    _check_name(name)
    return STORE / "selections" / f"{name}.json"


def selected_ids(name: str) -> list[str]:
    f = _selection_path(name)
    try:
        return list(json.loads(f.read_text()).get("ids") or [])
    except (OSError, json.JSONDecodeError):
        return []


def set_selected(name: str, node_id: str, on: bool) -> list[str]:
    ids = [i for i in selected_ids(name) if i != node_id] + ([node_id] if on else [])
    f = _selection_path(name)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({"ids": ids, "updated": datetime.now(timezone.utc).isoformat(timespec="seconds")}))
    tmp.replace(f)
    return ids


def clear_selection(name: str) -> None:
    _selection_path(name).unlink(missing_ok=True)


def selection(name: str) -> dict:
    """What the user picked in the map: ids in pick order, each item's title and group path, and for a prompt
    map a profile snippet ({prompts, templates}) ready for profiles.json or --prompts/--templates."""
    data = load(name)
    where: dict[str, tuple[dict, list[str]]] = {}

    def walk(n, path):
        for c in n.get("children") or []:
            if c.get("id") is not None:
                where[str(c["id"])] = (c, path)
            walk(c, path + [c["title"]])

    walk(data["root"], [])
    ids = [i for i in selected_ids(name) if i in where]
    items = [{"id": i, "title": where[i][0]["title"], "group": " > ".join(where[i][1]), "tag": where[i][0].get("tag"),
              "url": where[i][0].get("url")} for i in ids]
    out = {"name": name, "count": len(ids), "ids": ids, "items": items}
    if data.get("kind") == "prompts":
        plain, tmpl = [], []

        def leaves(n):
            ch = n.get("children") or []
            return [n] if not ch else [x for c in ch for x in leaves(c)]

        for i in ids:  # a picked column (a profile, a folder) brings all its prompts
            for leaf in leaves(where[i][0]):
                pid = str(leaf.get("id")).split("::", 1)[-1]
                lst = tmpl if leaf.get("tag") == "template" else plain
                if pid not in lst:
                    lst.append(pid)
        out["profile"] = {"prompts": plain, "templates": tmpl}
    return out
