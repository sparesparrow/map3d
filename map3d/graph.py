"""Graph maps: nodes and edges, grouped and placed in 3D here so the headset only has to draw.

A graph is stored as an ordinary map (groups -> nodes, edges as "links") with kind "graph" and a "pos" on
every node, so map_list, map_categories and the 2D page work on it too. Stdlib only."""
from __future__ import annotations

import ast
import functools
import json
import math
import os
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from . import core

MAX_NODES = 20_000
MAX_EDGES = 60_000
MAX_GROUPS = 60
FORCE_LIMIT = 200  # groups up to this size get a force layout, bigger ones a ball with the hubs in the middle
OTHER = "Ostatní"
NODE_KEYS = ("title", "body", "meta", "status", "tag", "url", "detail")


# ---------------------------------------------------------------- grouping and layout

def communities(ids: list[str], adj: dict[str, set[str]]) -> dict[str, str]:
    """Louvain (greedy modularity) in a fixed order, so the same graph always gives the same groups."""
    index = {n: k for k, n in enumerate(sorted(ids))}
    links: list[Counter] = [Counter() for _ in index]
    for n, k in index.items():
        for m in adj[n]:
            links[k][index[m]] += 1
    member = list(range(len(index)))  # original node -> node of the current, ever smaller graph
    total = sum(sum(c.values()) for c in links)
    while total:
        weight = [sum(c.values()) for c in links]
        com = list(range(len(links)))
        inside = weight[:]  # total weight of each community
        moved_any = False
        for _ in range(12):
            moved = False
            for i in range(len(links)):
                near: Counter = Counter()
                for j, w in links[i].items():
                    if j != i:
                        near[com[j]] += w
                old = com[i]
                inside[old] -= weight[i]
                best, gain = old, near[old] - inside[old] * weight[i] / total
                for c in sorted(near):
                    g = near[c] - inside[c] * weight[i] / total
                    if g > gain + 1e-12:
                        best, gain = c, g
                inside[best] += weight[i]
                com[i] = best
                moved |= best != old
            moved_any |= moved
            if not moved:
                break
        if not moved_any:
            break
        renumber = {c: k for k, c in enumerate(sorted(set(com)))}
        merged: list[Counter] = [Counter() for _ in renumber]
        for i, row in enumerate(links):
            for j, w in row.items():
                merged[renumber[com[i]]][renumber[com[j]]] += w
        member = [renumber[com[m]] for m in member]
        links = merged
    return {n: str(member[k]) for n, k in index.items()}


def _sphere(n: int) -> list[list[float]]:
    """n points spread evenly on the unit sphere (Fibonacci)."""
    out = []
    for k in range(n):
        y = 1 - 2 * (k + 0.5) / n
        r, a = math.sqrt(max(0.0, 1 - y * y)), k * 2.399963229728653
        out.append([r * math.cos(a), y, r * math.sin(a)])
    return out


def _force(n: int, edges: list[tuple[int, int, float]], iterations: int) -> list[list[float]]:
    """Fruchterman-Reingold in 3D, starting from a sphere; the result fits the unit ball."""
    if n == 1:
        return [[0.0, 0.0, 0.0]]
    pos = _sphere(n)
    k = 1.6 / n ** (1 / 3)
    for step in range(iterations):
        disp = [[0.0, 0.0, 0.0] for _ in range(n)]
        for a in range(n):
            ax, ay, az = pos[a]
            for b in range(a + 1, n):
                dx, dy, dz = ax - pos[b][0], ay - pos[b][1], az - pos[b][2]
                f = k * k / (dx * dx + dy * dy + dz * dz + 1e-6)
                disp[a][0] += dx * f; disp[a][1] += dy * f; disp[a][2] += dz * f
                disp[b][0] -= dx * f; disp[b][1] -= dy * f; disp[b][2] -= dz * f
        for a, b, w in edges:
            d = [pos[a][i] - pos[b][i] for i in range(3)]
            f = math.sqrt(sum(x * x for x in d)) / k * w
            for i in range(3):
                disp[a][i] -= d[i] * f
                disp[b][i] += d[i] * f
        limit = 0.2 * (1 - step / iterations) + 0.01
        for a in range(n):
            for i in range(3):
                disp[a][i] -= pos[a][i] * 0.05 / k  # gravity keeps unconnected nodes close
            length = math.sqrt(sum(x * x for x in disp[a])) or 1.0
            move = min(length, limit) / length
            for i in range(3):
                pos[a][i] += disp[a][i] * move
    top = max(math.sqrt(sum(x * x for x in p)) for p in pos) or 1.0
    return [[x / top for x in p] for p in pos]


def layout(groups: list[list[str]], edges: list[tuple[str, str]], degree: dict[str, int]) -> dict[str, list[float]]:
    """Place the groups by how many edges join them, then the nodes inside each group. Fits the unit ball."""
    group_of = {i: g for g, members in enumerate(groups) for i in members}
    between: Counter = Counter()
    inside: dict[int, list[tuple[str, str]]] = defaultdict(list)
    for a, b in edges:
        ga, gb = group_of[a], group_of[b]
        if ga == gb:
            inside[ga].append((a, b))
        else:
            between[(min(ga, gb), max(ga, gb))] += 1
    most = max(between.values(), default=1)
    centers = _force(len(groups), [(a, b, 0.2 + 0.8 * w / most) for (a, b), w in between.items()], 150)
    radius = [len(m) ** (1 / 3) for m in groups]
    # scale the centres to the size of the group balls, then push only the pairs that still overlap
    want = 1.4 * sum(r ** 3 for r in radius) ** (1 / 3)
    centers = [[x * want for x in c] for c in centers]
    for _ in range(60):
        moved = False
        for a in range(len(groups)):
            for b in range(a + 1, len(groups)):
                d = math.dist(centers[a], centers[b])
                short = (radius[a] + radius[b]) * 1.15 - d
                if short > 1e-3:
                    way = [(centers[b][j] - centers[a][j]) / d for j in range(3)] if d > 1e-6 else _sphere(len(groups))[b]
                    for j in range(3):
                        centers[a][j] -= way[j] * short / 2
                        centers[b][j] += way[j] * short / 2
                    moved = True
        if not moved:
            break
    pos = {}
    for g, members in enumerate(groups):
        ordered = sorted(members, key=lambda i: (-degree[i], i))
        n = len(ordered)
        if n <= FORCE_LIMIT:
            at = {i: k for k, i in enumerate(ordered)}
            local = _force(n, [(at[a], at[b], 1.0) for a, b in inside[g]], 60)
        else:
            rnd = random.Random(g)
            shell = _sphere(n)
            rnd.shuffle(shell)
            local = [[x * ((k + 1) / n) ** (1 / 3) for x in p] for k, p in enumerate(shell)]
        for i, p in zip(ordered, local):
            pos[i] = [centers[g][j] + p[j] * radius[g] for j in range(3)]
    mid = [sum(p[j] for p in pos.values()) / len(pos) for j in range(3)]
    top = max(math.dist(p, mid) for p in pos.values()) or 1.0
    return {i: [round((p[j] - mid[j]) / top, 4) for j in range(3)] for i, p in pos.items()}


# ---------------------------------------------------------------- building

def _id(value) -> str:
    return "" if value is None else str(value).strip()


def _free(wanted: str, taken) -> str:
    while wanted in taken:
        wanted += "_"
    return wanted


def build_graph(nodes: list[dict] | None = None, edges: list | None = None, title: str = "Graf",
                subtitle: str = "") -> dict:
    """nodes: [{id, title?, group?, body?, meta?, status?, tag?, url?, detail?}]; edges: [[id_a, id_b]].
    A node that only an edge names is added with its id as the title. Nodes without a group are grouped by
    how they are connected."""
    by_id: dict[str, dict] = {}
    for n in nodes or []:
        nid = _id(n.get("id")) or _id(n.get("title"))  # 0 is an id too
        if not nid:
            raise ValueError(f"graph node needs an id or a title: {str(n)[:80]}")
        by_id[nid] = n
    pairs = []
    seen = set()
    for e in edges or []:
        if not (isinstance(e, (list, tuple)) and len(e) >= 2):
            raise ValueError(f"edge must be [id_a, id_b]: {e!r}")
        a, b = _id(e[0]), _id(e[1])
        if not (a and b):
            raise ValueError(f"edge must be [id_a, id_b]: {e!r}")
        for x in (a, b):
            by_id.setdefault(x, {})
        if a != b and (a, b) not in seen and (b, a) not in seen:  # drawn once, also when both name each other
            seen.add((a, b))
            pairs.append((a, b))
    if not by_id:
        raise ValueError("graph has no nodes")
    if len(by_id) > MAX_NODES or len(pairs) > MAX_EDGES:
        raise ValueError(f"graph too big: {len(by_id)} nodes, {len(pairs)} edges (limit {MAX_NODES} and {MAX_EDGES}); "
                         "map a smaller part or merge nodes into packages first")
    adj: dict[str, set[str]] = {i: set() for i in by_id}
    for a, b in pairs:
        adj[a].add(b)
        adj[b].add(a)
    degree = {i: len(v) for i, v in adj.items()}
    titles = {i: str(n.get("title") or i) for i, n in by_id.items()}
    found = communities(list(by_id), adj)
    members: dict[str, list[str]] = defaultdict(list)
    for i in by_id:
        members[found[i]].append(i)
    names = {}
    for key, ids in members.items():  # a community is named after its best connected node
        hub = max(ids, key=lambda i: (degree[i], i))
        name = titles[hub] if len(ids) > 1 else OTHER
        if name != OTHER and name in names.values():  # two hubs with one title stay two groups
            name = f"{name} ({hub})"
        names[key] = name
    grouped: dict[str, list[str]] = defaultdict(list)
    for i, n in by_id.items():
        grouped[str(n.get("group") or names[found[i]])].append(i)
    order = sorted(grouped, key=lambda g: (g == OTHER, -len(grouped[g]), g))
    if len(order) > MAX_GROUPS:  # the smallest groups are pooled
        kept = [g for g in order if g != OTHER][:MAX_GROUPS - 1]
        grouped[OTHER] = [i for g in order if g not in kept for i in grouped[g]]
        order = kept + [OTHER]
    pos = layout([grouped[g] for g in order], pairs, degree)
    children = []
    for k, g in enumerate(order):
        leaves = []
        for i in sorted(grouped[g], key=lambda i: (-degree[i], titles[i])):
            node = {key: by_id[i][key] for key in NODE_KEYS if by_id[i].get(key) not in (None, "")}
            if "detail" in node:
                node["detail"] = str(node["detail"])
            node.update(id=i, title=titles[i], pos=pos[i])
            leaves.append(node)
        children.append({"id": _free(f"group:{k}", by_id), "title": g, "body": f"{len(leaves)} položek", "_group": True,
                         "color": core.PALETTE[k % len(core.PALETTE)], "children": leaves})
    used = [n for c in children for n in c["children"]]
    return {"kind": "graph", "title": title, "subtitle": subtitle or f"{len(used)} uzlů, {len(pairs)} vazeb",
            "statuses": core._color_defs(None, [n.get("status") for n in used]),
            "tags": core._color_defs(None, [n.get("tag") for n in used]),
            "root": {"id": _free("root", by_id), "title": title, "children": children}, "links": [list(p) for p in pairs]}


# ---------------------------------------------------------------- imports between source files

PY_EXT = {".py"}
JS_EXT = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
# import x from 'a' (also over several lines), import 'a', export {x} from 'a', require('a'), import('a')
JS_IMPORT = re.compile(r"""^[ \t]*(?:import|export)\b[^'"`;=()]*?\bfrom\s*['"]([^'"\n]+)['"]|^[ \t]*import\s*['"]([^'"\n]+)['"]"""
                       r"""|\b(?:require|import)\(\s*['"]([^'"\n]+)['"]\s*\)""", re.M)
GD_IMPORT = re.compile(r"""(?:preload|load)\(\s*"res://([^"]+)"\s*\)|^extends\s+"res://([^"]+)\"""", re.M)
GD_CLASS = re.compile(r"^class_name\s+(\w+)", re.M)
MAX_SOURCE = 1_000_000
PACKAGES = "Balíčky"
JSON_STRING = r'"(?:\\.|[^"\\\n])*"'


def _sources(root: Path):
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in core.DEFAULT_IGNORE and d != "addons" and not d.startswith("."))
        for f in sorted(files):
            p = Path(folder) / f
            if p.suffix in PY_EXT or p.suffix in JS_EXT or p.suffix == ".gd":
                if not p.is_symlink() and p.stat().st_size <= MAX_SOURCE:
                    yield p


def _py_imports(text: str):
    """(names, level) for every imported thing, best name first: `from a import b` is a.b if that is a module, else a."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                yield [a.name], 0
        elif isinstance(n, ast.ImportFrom):
            base = n.module or ""
            for a in n.names:
                yield [f"{base}.{a.name}".strip("."), base], n.level


def _ts_config(folder: Path) -> tuple[str | None, dict] | None:
    """(baseUrl, paths) of the tsconfig.json or jsconfig.json in this folder, None if there is no readable one."""
    for name in ("tsconfig.json", "jsconfig.json"):
        try:
            text = (folder / name).read_text("utf-8-sig")
            # both files may hold comments and trailing commas; strings are matched first and kept
            for junk in (r"//[^\n]*|/\*(?s:.*?)\*/", r",(?=\s*[}\]])"):
                text = re.sub(f"({JSON_STRING})|{junk}", lambda m: m[1] or "", text)
            options = json.loads(text).get("compilerOptions") or {}
            base, paths = options.get("baseUrl"), options.get("paths") or {}
            return (base if isinstance(base, str) else None,
                    {k: [t for t in v if isinstance(t, str)] for k, v in paths.items() if isinstance(v, list)})
        except (OSError, ValueError, AttributeError, RecursionError):
            continue
    return None


def _alias_targets(spec: str, folder: Path, root: Path, config) -> list[Path]:
    """Where a non-relative JS/TS import may point inside the project, best first."""
    above = [folder, *folder.parents][:len(folder.relative_to(root).parts) + 1]  # up to the scanned folder
    where, base, paths = next(((d, *c) for d in above if (c := config(d))), (root, None, {}))
    matches = []
    for pattern in paths:
        head, star, tail = pattern.partition("*")
        if spec == pattern or star and len(spec) >= len(head + tail) and spec.startswith(head) and spec.endswith(tail):
            matches.append((not star, len(head), pattern, spec[len(head):len(spec) - len(tail)]))
    if matches:  # an exact name beats a wildcard, then the longest prefix wins
        *_, pattern, middle = max(matches)
        return [where / (base or "") / t.replace("*", middle) for t in paths[pattern]]
    found = [where / base / spec] if base is not None else []
    if spec.startswith(("@/", "~/")):
        package = next((d for d in above if (d / "package.json").is_file()), root)
        found += [package / "src" / spec[2:], package / spec[2:]]
    return found


def scan_imports(paths: list[str]) -> tuple[list[dict], list[list[str]]]:
    """Source files of one or more projects (Python, JavaScript/TypeScript, GDScript) and what they import.
    Reads file contents. Returns (nodes, edges); third-party packages are nodes too."""
    nodes: dict[str, dict] = {}
    edges: list[list[str]] = []
    roots = [Path(given).expanduser().resolve() for given in paths]
    config = functools.cache(_ts_config)  # for this scan only: the files may change between calls
    for given, root in zip(paths, roots):
        if not root.is_dir():
            raise ValueError(f"not a folder: {given}")
        same = [r for r in roots if r.name == root.name and r != root]
        repo = f"{root.parent.name}/{root.name}" if same else root.name  # a/src and b/src stay apart
        files = {p.relative_to(root).as_posix(): p for p in _sources(root)}
        modules: dict[str, list[str]] = defaultdict(list)  # every dotted suffix of a .py file
        for rel in files:
            if rel.endswith(".py"):
                parts = rel[:-3].split("/")
                if parts[-1] == "__init__":
                    parts = parts[:-1] or [repo]
                for i in range(len(parts)):
                    modules[".".join(parts[i:])].append(rel)

        texts = {rel: p.read_text("utf-8-sig", errors="replace") for rel, p in files.items()}
        classes = {m[1]: rel for rel, t in texts.items() if rel.endswith(".gd") for m in [GD_CLASS.search(t)] if m}

        def add(rel):
            nid = f"{repo}/{rel}"
            top = rel.split("/")[0] if "/" in rel else "(kořen)"
            nodes[nid] = {"id": nid, "title": rel.rsplit("/", 1)[-1], "body": nid,
                          "group": f"{repo}/{top}" if len(paths) > 1 else top}
            return nid

        def package(name):
            nid = f"pkg:{name}"
            nodes[nid] = {"id": nid, "title": name, "group": PACKAGES, "tag": "balíček"}
            return nid

        def js_file(base):
            """The source file an import path without (or with a compiled) extension names, or None."""
            base = os.path.normpath(base).replace(os.sep, "/")
            stem, ext = os.path.splitext(base)
            # TypeScript names the compiled file: './b.js' is b.ts
            source = {".js": (".ts", ".tsx"), ".jsx": (".tsx",)}.get(ext, ())
            tries = [base] + [stem + e for e in source] + [base + e for e in JS_EXT] + [f"{base}/index{e}" for e in JS_EXT]
            return next((t for t in tries if t in files), None)

        def closest(found, rel):
            """Of several files with the same module name, the one sharing the longest folder prefix."""
            here = rel.split("/")[:-1]
            def shared(other):
                return len(os.path.commonprefix([here, other.split("/")[:-1]]))
            return max(sorted(found), key=shared)

        for rel, path in files.items():
            me = add(rel)
            text = texts[rel]
            targets = []
            if path.suffix == ".py":
                for names, level in _py_imports(text):
                    if level:
                        base = rel.split("/")[:-level]
                        hit = next((c for n in names for parts in [base + [x for x in n.split(".") if x]]
                                    for c in ("/".join(parts) + ".py", "/".join(parts + ["__init__.py"])) if c in files), None)
                        if hit:
                            targets.append(add(hit))
                        continue
                    top = names[0].split(".")[0]
                    hit = next((n for n in names if n in modules), None)
                    if hit:
                        found = modules[hit]
                        if top in sys.stdlib_module_names:  # types.py deep in a package is not what `import types` means
                            beside = "/".join(rel.split("/")[:-1])
                            found = [f for f in found if f.removesuffix("/__init__.py").removesuffix(".py")
                                     in {"/".join(filter(None, [d, *hit.split(".")])) for d in ("", beside)}]
                        if found:
                            targets.append(add(closest(found, rel)))
                    else:
                        if top and top not in sys.stdlib_module_names and top not in modules:
                            targets.append(package(top))
            elif path.suffix == ".gd":
                project = next((d for d in path.parents if (d / "project.godot").exists()), root)
                for a, b in GD_IMPORT.findall(text):
                    target = project / (a or b)
                    if target.is_relative_to(root) and target.relative_to(root).as_posix() in files:
                        targets.append(add(target.relative_to(root).as_posix()))
                code = re.sub(r'#[^\n]*|"[^"\n]*"', "", text)
                targets.extend(add(other) for name, other in classes.items() if re.search(rf"\b{name}\b", code))
            else:
                for found in JS_IMPORT.findall(text):
                    spec = "".join(found)
                    if spec.startswith("."):
                        hit = js_file(os.path.join(os.path.dirname(rel), spec))
                        if hit:
                            targets.append(add(hit))
                    elif not spec.startswith(("node:", "/", "http")):
                        hit = next(filter(None, (js_file(os.path.relpath(t, root))
                                                 for t in _alias_targets(spec, path.parent, root, config))), None)
                        parts = spec.split("/")
                        if hit:
                            targets.append(add(hit))
                        elif parts[0] not in ("@", "~"):  # an alias to nothing is not a package
                            targets.append(package("/".join(parts[:2]) if spec.startswith("@") else parts[0]))
            edges.extend([me, t] for t in dict.fromkeys(targets) if t != me)
    return list(nodes.values()), edges


def demo(n: int, seed: int = 1) -> tuple[list[dict], list[list[str]]]:
    """A made-up clustered graph of n nodes, for measuring what the headset can draw."""
    rnd = random.Random(seed)
    clusters = max(1, round(n ** 0.5 / 2))
    nodes = [{"id": f"n{i}", "title": f"Uzel {i}", "group": f"Shluk {i % clusters + 1}"} for i in range(n)]
    edges = []
    for i in range(clusters, n):
        edges.append([f"n{i}", f"n{rnd.randrange(i % clusters, i, clusters)}"])
        if rnd.random() < 0.1:
            edges.append([f"n{i}", f"n{rnd.randrange(i)}"])
    return nodes, edges


def from_file(path: str) -> tuple[list[dict], list]:
    """JSON {"nodes": [...], "edges" or "links": [[a, b]] or [{source, target}]}."""
    raw = json.loads(Path(path).read_text())
    edges = [[e["source"], e["target"]] if isinstance(e, dict) else e for e in raw.get("edges") or raw.get("links") or []]
    return raw.get("nodes") or [], edges
