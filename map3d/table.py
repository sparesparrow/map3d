"""Maps of large CSV, JSON-lines and log files: rows grouped by columns or time.

The map holds only column names, group values, counts and numeric summaries. Its deepest groups are
`lazy` nodes without children; rows() re-reads the file to fill one of them.
"""
from __future__ import annotations

import csv
import json
import math
import re
from collections import Counter
from collections.abc import Iterator
from datetime import datetime
from itertools import islice
from pathlib import Path

from .core import _color_defs

MAX_BYTES = 500 * 1024 * 1024
MAX_LEVELS = 3
MAX_GROUPS = 60          # per level, plus "Ostatní"
MAX_GROUP_NODES = 3000
MAX_NUMERIC = 8
SAMPLE_OBJECTS = 200     # JSON lines: columns come from these
SAMPLE_ROWS = 2000       # default grouping looks at these
EMPTY = "(prázdné)"

LOG_COLUMNS = ["čas", "úroveň", "vzor", "zpráva"]
LOG_TIME_RE = re.compile(
    r"(?<!\d)(\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d)(?:[.,]\d+)?(?:Z(?![A-Za-z])|[+-]\d\d:?\d\d)?"
    r"|\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) [ 0-3]?\d \d\d:\d\d:\d\d)")
LEVEL_RE = re.compile(r"\b(FATAL|ERROR|WARN(?:ING)?|INFO|DEBUG|TRACE)\b", re.IGNORECASE)
UUID_RE = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
HEX_RE = re.compile(r"0x[0-9a-fA-F]+")
DIGITS_RE = re.compile(r"\d+")
LEVEL_STATUSES = {"FATAL": {"label": "FATAL", "color": "#f87171"}, "ERROR": {"label": "ERROR", "color": "#f87171"},
                  "WARN": {"label": "WARN", "color": "#f2b705"}}

# bucket -> length of "YYYY-MM-DD HH:MM" that it keeps
BUCKETS = {"minute": 16, "hour": 13, "day": 10, "month": 7}
ISO_RE = re.compile(r"(\d{4})-(\d\d)(?:-(\d\d)(?:[T ](\d\d)(?::(\d\d))?)?)?")


# ---------------------------------------------------------------- reading

def _check_file(path: str) -> Path:
    p = Path(path).expanduser().resolve()
    size = p.stat().st_size  # FileNotFoundError
    if not p.is_file():
        raise ValueError(f"not a regular file: {p}")
    if size > MAX_BYTES:
        raise ValueError(f"file is over 500 MB: {p}")
    with p.open("rb") as f:
        if b"\0" in f.read(4096):
            raise ValueError(f"binary file: {p}")
    return p


def _open(p: Path, newline: str | None = None):
    return p.open(encoding="utf-8-sig", errors="replace", newline=newline)


def _csv_rows(p: Path, delimiter: str) -> Iterator[list[str]]:
    with _open(p, newline="") as f:
        try:
            yield from (r for r in csv.reader(f, delimiter=delimiter) if r)
        except csv.Error as e:
            raise ValueError(f"cannot read {p} as CSV: {e}") from None


def _delimiter(p: Path) -> str:
    """The most frequent candidate in the header line, outside quotes."""
    with _open(p) as f:
        sample = re.sub(r'"[^"]*"', "", f.read(65536))
    header = next((line for line in sample.splitlines() if line.strip()), "")
    return max(",;\t|", key=header.count)  # a tie (also none at all) keeps the comma


def _columns(header: list[str]) -> list[str]:
    """Non-empty, unique column names."""
    out: list[str] = []
    for i, name in enumerate(header):
        base = name = name.strip() or f"sloupec {i + 1}"
        n = 2
        while name in out:
            name, n = f"{base} ({n})", n + 1
        out.append(name)
    return out


def _text(v) -> str:
    """A JSON value as a cell. Lone surrogates from \\ud800 escapes cannot be written out, so they are replaced."""
    if v is None:
        return ""
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    return s.encode("utf-8", "replace").decode("utf-8")


def _json_objects(p: Path) -> Iterator[dict]:
    with _open(p) as f:
        for line in f:
            try:
                obj = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if isinstance(obj, dict):
                yield obj


def _json_records(p: Path, columns: list[str]) -> Iterator[dict[str, str]]:
    for obj in _json_objects(p):
        obj = {_text(k): v for k, v in obj.items()}
        yield {c: _text(obj.get(c)) for c in columns}


def _log_record(line: str) -> dict[str, str]:
    message = line[:2000]
    rest = message
    time = LOG_TIME_RE.search(rest)
    if time:
        rest = rest[:time.start()] + rest[time.end():]
    level = LEVEL_RE.search(rest)
    if level:
        rest = rest[:level.start()] + rest[level.end():]
    rest = DIGITS_RE.sub("#", HEX_RE.sub("#", UUID_RE.sub("#", rest)))
    rest = " ".join(rest.replace("[]", " ").replace("()", " ").split()).lstrip("-:| ")
    name = level.group(1).upper() if level else ""
    return {"čas": (time.group(1) or time.group(2)) if time else "",
            "úroveň": "WARN" if name == "WARNING" else name,
            "vzor": rest[:120], "zpráva": message}


def _log_records(p: Path) -> Iterator[dict[str, str]]:
    with _open(p) as f:
        for line in f:
            line = line.rstrip("\r\n")
            if line.strip():
                yield _log_record(line)


def _is_log(path: str) -> bool:
    return Path(path).suffix.lower() not in (".csv", ".tsv", ".jsonl", ".ndjson")


def read_records(path: str) -> tuple[list[str], Iterator[dict[str, str]]]:
    """Column names and a stream of rows; the format follows the file suffix (anything unknown is a log)."""
    p = _check_file(path)
    suffix = p.suffix.lower()
    if _is_log(path):
        return list(LOG_COLUMNS), _log_records(p)
    if suffix in (".jsonl", ".ndjson"):
        columns = list(dict.fromkeys(_text(k) for obj in islice(_json_objects(p), SAMPLE_OBJECTS) for k in obj))
        if not columns:
            raise ValueError(f"no JSON objects in {p}")
        return columns, _json_records(p, columns)
    delimiter = "\t" if suffix == ".tsv" else _delimiter(p)
    header = next(_csv_rows(p, delimiter), None)
    if header is None:
        raise ValueError(f"no columns: {p} is empty")
    columns = _columns(header)
    records = islice(_csv_rows(p, delimiter), 1, None)
    return columns, ({c: r[i] if i < len(r) else "" for i, c in enumerate(columns)} for r in records)


# ---------------------------------------------------------------- grouping

def _parse_entry(entry: str, columns: list[str]) -> tuple[str, str | None]:
    """'column' or 'column:bucket'."""
    if entry in columns:
        return entry, None
    column, sep, bucket = entry.rpartition(":")
    if sep and column in columns:
        if bucket not in BUCKETS:
            raise ValueError(f"unknown time bucket {bucket!r}: use {', '.join(BUCKETS)}")
        return column, bucket
    raise ValueError(f"unknown column {entry!r}; the file has: {', '.join(columns)}")


def _value(row: dict, column: str, bucket: str | None) -> str:
    """The group a row belongs to; '' is the empty group."""
    v = row.get(column, "")
    if not bucket:
        return v
    m = ISO_RE.match(v.strip())
    if not m:
        return ""
    y, mo, d, h, mi = m.groups()
    text = f"{y}-{mo}-{d or '01'} {h or '00'}:{mi or '00'}"
    have = 16 if mi else 13 if h else 10 if d else 7
    if have < BUCKETS[bucket]:
        return ""
    try:
        datetime.fromisoformat(text)
    except ValueError:
        return ""
    return text[:BUCKETS[bucket]] + (":00" if bucket == "hour" else "")


def _default_group_by(path: str, columns: list[str]) -> list[str]:
    if _is_log(path):
        return ["úroveň", "vzor"]
    seen: dict[str, set[str] | None] = {c: set() for c in columns}
    for row in islice(read_records(path)[1], SAMPLE_ROWS):
        for c, values in seen.items():
            if values is not None:
                values.add(row[c])
                if len(values) > 24:
                    seen[c] = None
    fitting = [c for c in columns if seen[c] is not None and len(seen[c]) >= 2]
    return sorted(fitting, key=lambda c: len(seen[c]))[:2]


def _number(v: str) -> float | None:
    try:
        x = float(v)
    except ValueError:
        return None
    return x if math.isfinite(x) else None


def _fmt(x: float) -> str:
    return f"{round(x, 4):.15g}"


class _Group:
    def __init__(self, node: dict, tuples: list, level: int):
        self.node, self.tuples, self.level = node, tuples, level
        self.kids: dict[str, _Group] = {}
        self.other: _Group | None = None
        self.sums: dict[str, list[float]] = {}  # column -> [sum, count, min, max]

    def add(self, column: str, x: float) -> None:
        s = self.sums.setdefault(column, [0.0, 0, x, x])
        s[0] += x
        s[1] += 1
        s[2], s[3] = min(s[2], x), max(s[3], x)


def _split(group: _Group, column: str, bucket: str | None, entry: str, where: list) -> list[tuple[str | None, int, list]]:
    """(value, rows, tuples) of the next level, in map order; value None is "Ostatní"."""
    by_value: dict[str, list] = {}
    for key, n in group.tuples:
        by_value.setdefault(key[group.level], []).append((key, n))
    size = {v: sum(n for _, n in t) for v, t in by_value.items()}
    if bucket:
        order = sorted(by_value)
        kept, rest = order[-MAX_GROUPS:], order[:-MAX_GROUPS]
    else:
        order = sorted(by_value, key=lambda v: (-size[v], v))
        kept, rest = order[:MAX_GROUPS], order[MAX_GROUPS:]
    out = [(v, size[v], by_value[v]) for v in kept]
    if rest:
        out.append((None, sum(size[v] for v in rest), []))
    return out


def build_table(path: str, group_by: list[str] | None = None, title: str = "") -> dict:
    """Group the rows of a file into a map whose deepest groups are lazy. group_by: up to 3 entries,
    'column' or 'column:minute|hour|day|month'; None picks them, [] puts all rows into one group."""
    columns, _ = read_records(path)
    p = Path(path).expanduser().resolve()
    group_by = _default_group_by(str(p), columns) if group_by is None else list(group_by)
    if len(group_by) > MAX_LEVELS:
        raise ValueError(f"group_by takes at most {MAX_LEVELS} entries")
    levels = [_parse_entry(e, columns) for e in group_by]

    # first pass: rows per group value combination, and which columns are numeric
    counts: Counter = Counter()
    numeric = {c: False for c in columns}  # None once a value is not a number
    total = 0
    for row in read_records(str(p))[1]:
        total += 1
        counts[tuple(_value(row, c, b) for c, b in levels)] += 1
        for c, state in numeric.items():
            if state is not None and row[c] != "":
                numeric[c] = None if _number(row[c]) is None else True
    measured = [c for c in columns if numeric[c]][:MAX_NUMERIC]

    root = _Group({"id": "root", "title": title or p.name, "body": f"{total} řádků", "children": []},
                  list(counts.items()), 0)
    groups: list[_Group] = []
    statuses_used = False

    def add_group(parent: _Group, name: str, count: int, tuples: list, where: list, extra: dict) -> _Group:
        node = {"id": f"t:{len(groups) + 1}", "title": name, "body": f"{count} řádků", "_group": True,
                "lazy": True, "count": count, "where": where, **extra}
        parent.node.setdefault("children", []).append(node)
        group = _Group(node, tuples, parent.level + 1)
        groups.append(group)
        return group

    if not levels:
        root.other = add_group(root, "Všechny řádky", total, [], [], {})
    queue = [(root, [])] if levels else []
    for parent, where in queue:  # breadth first, so the node budget goes to the upper levels
        column, bucket = levels[parent.level]
        entry = group_by[parent.level]
        parts = _split(parent, column, bucket, entry, where)
        if not parts or len(groups) + len(parts) > MAX_GROUP_NODES:
            continue
        if parent is not root:
            for k in ("lazy", "count", "where"):
                del parent.node[k]
            parent.node["children"] = []
        kept = [v for v, _, _ in parts if v is not None]
        for value, count, tuples in parts:
            if value is None:
                parent.other = add_group(parent, "Ostatní", count, [], where, {"not": [[entry, kept]]})
                continue
            extra = {}
            if _is_log(str(p)) and column == "úroveň" and value in LEVEL_STATUSES:
                extra["status"] = value
                statuses_used = True
            path_to = where + [[entry, value]]
            child = parent.kids[value] = add_group(parent, value[:120] if value.strip() else EMPTY,
                                                   count, tuples, path_to, extra)
            if child.level < len(levels):
                queue.append((child, path_to))

    # second pass: numeric summaries per group (the same number of rows, so a growing log stays consistent)
    if measured:
        for row in islice(read_records(str(p))[1], total):
            numbers = [(c, x) for c in measured if (x := _number(row.get(c, ""))) is not None]
            group, level = root, 0
            while numbers:
                if not levels:
                    group = root.other
                elif level < len(levels) and (group.kids or group.other):
                    group = group.kids.get(_value(row, *levels[level])) or group.other
                    level += 1
                else:
                    break
                if group is None:
                    break
                for c, x in numbers:
                    group.add(c, x)
                if not levels:
                    break
        for group in groups:
            fields = [[c, f"Σ {_fmt(s[0])} · ⌀ {_fmt(s[0] / s[1])} · min {_fmt(s[2])} · max {_fmt(s[3])}"]
                      for c in measured if (s := group.sums.get(c))]
            if fields:
                group.node["fields"] = fields

    return {"title": title or p.name, "subtitle": f"{total} řádků" + (f" · podle {', '.join(group_by)}" if group_by else ""),
            "kind": "table", "table": {"path": str(p), "columns": columns, "group_by": group_by},
            "statuses": _color_defs(LEVEL_STATUSES, []) if statuses_used else {}, "tags": {},
            "root": root.node, "links": []}


# ---------------------------------------------------------------- rows of one lazy node

def _find(node: dict, node_id: str) -> dict | None:
    if node.get("id") == node_id:
        return node
    for c in node.get("children") or []:
        found = _find(c, node_id)
        if found:
            return found
    return None


def _row_node(row: dict, columns: list[str], node_id: str, log: bool) -> dict:
    title = (row.get("zpráva", "").strip() or row[columns[0]].strip())[:120].strip()
    node = {"id": node_id, "title": title or EMPTY}
    if log and row["čas"]:
        node["body"] = row["čas"]
    fields = [[c, row[c][:500]] for c in columns if row[c] != ""][:32]
    if fields:
        node["fields"] = fields
    return node


def rows(data: dict, node_id: str, limit: int = 140) -> list[dict]:
    """Child nodes of one lazy node, read from the file named in the map. 'id@offset' continues a long group;
    the last node then says how many rows are left."""
    base, offset = node_id, 0
    m = re.fullmatch(r"(.*)@(\d{1,12})", node_id)
    if m:
        base, offset = m.group(1), int(m.group(2))
    node = _find(data["root"], base)
    if not data.get("table") or not node or not node.get("lazy"):
        raise ValueError(f"no lazy node {node_id!r} in this map")
    path = data["table"]["path"]
    columns, records = read_records(path)
    where = [(*_parse_entry(e, columns), v) for e, v in node["where"]]
    without = [(*_parse_entry(e, columns), set(v)) for e, v in node.get("not") or []]
    limit = max(1, limit)
    out, matched = [], 0
    for number, row in enumerate(records, 1):
        if any(_value(row, c, b) != v for c, b, v in where) or any(_value(row, c, b) in v for c, b, v in without):
            continue
        if offset <= matched < offset + limit:
            out.append(_row_node(row, columns, f"{base}#{number}", _is_log(path)))
        matched += 1
    if not matched and node["count"]:
        raise ValueError(f"the file changed, no rows of this group are left: build the map again ({path})")
    remaining = matched - offset - len(out)
    if out and remaining > 0:
        out.append({"id": f"{base}@{offset + limit}", "title": f"+{remaining} dalších", "lazy": True, "count": remaining})
    return out
