"""map3d CLI: same builders as the MCP server, for scripts and for sessions without the server.

  python3 -m map3d.cli dir PATH [--name N] [--depth 3] [--max-children 40] [--hidden]
  python3 -m map3d.cli prompts [PATH] [--group-by category|profile] [--categories FILE] [--extra-dir D]
  python3 -m map3d.cli selection NAME [--clear]     what was picked with ☆ (and a profile snippet for prompt maps)
  python3 -m map3d.cli config [KEY VALUE]           two_d on|off (also render a 2D page), artifact none|2d|3d|both
  python3 -m map3d.cli github [OWNER] [--name N] [--group-by language|topic|activity|owner] [--forks] [--no-archived]
  python3 -m map3d.cli items NAME FILE.json [--append] [--title T] [--subtitle S]   (FILE '-' = stdin;
        JSON is a list of items or {"items": [...], "statuses": {...}, "tags": {...}, "links": [...]})
  python3 -m map3d.cli categories NAME     (group paths of a stored map, before appending a stream batch)
  python3 -m map3d.cli wifi [--source auto|adb:SERIAL|iwlist:IFACE] [--seconds 20] [--name wifi]
        (access points by band, motion from RSSI variance; live 3D view: map3d.serve, page /<token>/wifi)
  python3 -m map3d.cli graph NAME (--src DIR [DIR...] | --file FILE.json | --demo N) [--title T]
        (3D graph: imports between source files, your own {"nodes", "edges"}, or a made-up one to measure the headset)
  python3 -m map3d.cli table NAME FILE [--by COL[:minute|hour|day|month] ...] [--title T]
        (large CSV, JSON lines or log: groups in the map, rows read by map3d.serve when a group is opened;
        without --by the columns are picked, --by with no value puts all rows into one group)
  python3 -m map3d.cli list
  python3 -m map3d.serve send NAME | start | stop | status    (Quest delivery and voice, see map3d/serve.py)
Run from /root/map3d (or set PYTHONPATH). Prints a JSON result with the html path.
"""
from __future__ import annotations

import argparse
import json
import re
import sys

from . import core, graph, table


def _default_name(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", s).strip("-.")[:64] or "map"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="map3d")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dir"); d.add_argument("path"); d.add_argument("--name"); d.add_argument("--depth", type=int, default=3)
    d.add_argument("--max-children", type=int, default=40); d.add_argument("--hidden", action="store_true")
    g = sub.add_parser("github"); g.add_argument("owner", nargs="?"); g.add_argument("--name")
    g.add_argument("--group-by", default="language", choices=["language", "topic", "activity", "owner"])
    g.add_argument("--forks", action="store_true"); g.add_argument("--no-archived", action="store_true"); g.add_argument("--limit", type=int, default=300)
    g.add_argument("--categories", help="JSON file {repo name: 'Group > Sub'}")
    i = sub.add_parser("items"); i.add_argument("name"); i.add_argument("file"); i.add_argument("--append", action="store_true")
    i.add_argument("--title", default=""); i.add_argument("--subtitle", default="")
    c = sub.add_parser("categories"); c.add_argument("name")
    pr = sub.add_parser("prompts"); pr.add_argument("path", nargs="?", default="/root/mcp-prompts/data/prompts"); pr.add_argument("--name")
    pr.add_argument("--group-by", default="category", choices=["category", "profile"]); pr.add_argument("--categories", help="JSON file {prompt id: 'Topic > Sub'}")
    pr.add_argument("--extra-dir", action="append", default=[])
    se = sub.add_parser("selection"); se.add_argument("name"); se.add_argument("--clear", action="store_true")
    cf = sub.add_parser("config"); cf.add_argument("key", nargs="?"); cf.add_argument("value", nargs="?")
    w = sub.add_parser("wifi"); w.add_argument("--source", default="auto"); w.add_argument("--seconds", type=float, default=20)
    w.add_argument("--name", default="wifi")
    gr = sub.add_parser("graph"); gr.add_argument("name"); gr.add_argument("--title", default="")
    src = gr.add_mutually_exclusive_group(required=True)
    src.add_argument("--src", nargs="+"); src.add_argument("--file"); src.add_argument("--demo", type=int)
    t = sub.add_parser("table"); t.add_argument("name"); t.add_argument("file"); t.add_argument("--title", default="")
    t.add_argument("--by", nargs="*", action="extend")
    sub.add_parser("list")
    a = ap.parse_args(argv)
    if a.cmd == "dir":
        data = core.build_directory(a.path, depth=a.depth, max_children=a.max_children, include_hidden=a.hidden)
        res = core.save(a.name or "dir-" + _default_name(data["root"]["title"]), data)
    elif a.cmd == "github":
        repos = core.gh_repo_list(a.owner, a.limit)
        owner = a.owner or (repos[0]["nameWithOwner"].split("/")[0] if repos else "github")
        cats = json.load(open(a.categories)) if a.categories else None
        data = core.build_github(repos, owner, a.group_by, a.forks, not a.no_archived, cats)
        res = core.save(a.name or f"github-{_default_name(owner)}-{'subject' if cats else a.group_by}", data)
    elif a.cmd == "items":
        raw = json.load(sys.stdin if a.file == "-" else open(a.file))
        spec = raw if isinstance(raw, dict) else {"items": raw}
        base = core.load(a.name) if a.append and (core.STORE / "maps" / f"{a.name}.json").exists() else None
        data = core.build_items(spec["items"], title=a.title or spec.get("title") or (base or {}).get("title") or a.name,
                                subtitle=a.subtitle or spec.get("subtitle", ""), statuses=spec.get("statuses"), tags=spec.get("tags"),
                                links=spec.get("links"), base=base)
        res = core.save(a.name, data)
    elif a.cmd == "categories":
        res = core.categories(a.name)
    elif a.cmd == "prompts":
        cats = json.load(open(a.categories)) if a.categories else None
        data = core.build_prompts(a.path, group_by=a.group_by, categories=cats, extra_dirs=a.extra_dir)
        res = core.save(a.name or f"prompts-{'subject' if cats else a.group_by}", data)
    elif a.cmd == "selection":
        res = core.selection(a.name)
        if a.clear:
            core.clear_selection(a.name)
    elif a.cmd == "config":
        res = core.set_config(a.key, a.value) if a.key and a.value is not None else core.get_config()
    elif a.cmd == "graph":
        nodes, edges = (graph.scan_imports(a.src) if a.src else graph.from_file(a.file) if a.file else graph.demo(a.demo))
        res = core.save(a.name, graph.build_graph(nodes, edges, title=a.title or a.name))
    elif a.cmd == "table":
        try:
            res = core.save(a.name, table.build_table(a.file, a.by, title=a.title))
        except (OSError, ValueError) as e:
            print(f"map3d table: {' '.join(str(e).split())}", file=sys.stderr)
            return 1
    elif a.cmd == "wifi":
        from . import wifi
        res = core.save(a.name, wifi.build_wifi(wifi.collect(a.source, a.seconds)))
    else:
        res = core.list_maps()
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
