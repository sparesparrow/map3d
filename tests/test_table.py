import importlib.util
import json
import random
import tracemalloc
from pathlib import Path

import pytest

from map3d import cli, core, table


def write(tmp_path, name, text, encoding="utf-8"):
    p = tmp_path / name
    p.write_bytes(text.encode(encoding))
    return str(p)


def nodes(data):
    out = []

    def walk(n):
        for c in n.get("children") or []:
            out.append(c)
            walk(c)

    walk(data["root"])
    return out


def top(data):
    return data["root"]["children"]


def all_rows(data, node_id, limit=140):
    got, nid = [], node_id
    while nid:
        page = table.rows(data, nid, limit)
        nid = page[-1]["id"] if page and page[-1].get("lazy") else None
        got += page[:-1] if nid else page
    return got


ORDERS = "id,stav,kraj,cena\n" + "".join(
    f"obj{i},{'nová' if i % 3 else 'hotová'},{['A', 'B', 'C'][i % 3]},{i}\n" for i in range(30))


def test_csv_default_grouping_and_numeric_summary(tmp_path):
    path = write(tmp_path, "o.csv", ORDERS)
    data = table.build_table(path)
    core.validate(data)
    assert data["kind"] == "table"
    assert data["table"] == {"path": path, "columns": ["id", "stav", "kraj", "cena"], "group_by": ["stav", "kraj"]}
    assert [(g["title"], g["body"]) for g in top(data)] == [("nová", "20 řádků"), ("hotová", "10 řádků")]
    done = top(data)[1]
    assert done["_group"] and done["id"].startswith("t:")
    assert done["fields"] == [["cena", "Σ 135 · ⌀ 13.5 · min 0 · max 27"]]
    leaf = done["children"][0]
    assert leaf["lazy"] is True and leaf["count"] == 10 and "children" not in leaf
    assert leaf["where"] == [["stav", "hotová"], ["kraj", "A"]]


def test_relative_path_is_stored_absolute(tmp_path, monkeypatch):
    path = write(tmp_path, "o.csv", ORDERS)
    monkeypatch.chdir(tmp_path)
    assert table.build_table("o.csv")["table"]["path"] == path


def test_semicolon_bom_quoted_newline_and_short_row(tmp_path):
    path = write(tmp_path, "s.csv", '﻿stav;pozn\nok;"a\nb, c, d"\nok\nbad;x\n')
    cols, records = table.read_records(path)
    assert cols == ["stav", "pozn"]
    assert list(records) == [{"stav": "ok", "pozn": "a\nb, c, d"}, {"stav": "ok", "pozn": ""},
                             {"stav": "bad", "pozn": "x"}]


def test_tsv(tmp_path):
    cols, records = table.read_records(write(tmp_path, "t.tsv", "a\tb\n1,5\t2\n"))
    assert cols == ["a", "b"] and list(records) == [{"a": "1,5", "b": "2"}]


def test_jsonl(tmp_path):
    path = write(tmp_path, "e.jsonl", '{"a": 1, "b": {"x": [1, "č"]}}\nnot json\n[1,2]\n{"c": true, "a": null, "d": "\\ud800"}\n')
    cols, records = table.read_records(path)
    assert cols == ["a", "b", "c", "d"]
    assert list(records) == [{"a": "1", "b": '{"x":[1,"č"]}', "c": "", "d": ""},
                             {"a": "", "b": "", "c": "true", "d": "?"}]


LOG = """2026-12-23T10:11:12.345Z ERROR request 17 failed id=0xdeadBEEF
2026-12-23 10:12:00 warning disk 91% full
Dec 23 10:13:00 host app[42]: info user 123e4567-e89b-12d3-a456-426614174000 in
plain line without anything
2026-12-24T08:00:00 ERROR request 99 failed id=0x1
"""


def test_log_parsing_and_default_grouping(tmp_path):
    path = write(tmp_path, "app.log", LOG)
    cols, records = table.read_records(path)
    recs = list(records)
    assert cols == ["čas", "úroveň", "vzor", "zpráva"]
    assert [r["čas"] for r in recs] == ["2026-12-23T10:11:12", "2026-12-23 10:12:00", "Dec 23 10:13:00", "",
                                        "2026-12-24T08:00:00"]
    assert [r["úroveň"] for r in recs] == ["ERROR", "WARN", "INFO", "", "ERROR"]
    assert recs[0]["vzor"] == recs[4]["vzor"] == "request # failed id=#"
    assert recs[2]["vzor"] == "host app[#]: user # in"
    assert recs[0]["zpráva"] == LOG.splitlines()[0]

    data = table.build_table(path)
    core.validate(data)
    assert data["table"]["group_by"] == ["úroveň", "vzor"]
    by_title = {g["title"]: g for g in top(data)}
    assert by_title["ERROR"]["status"] == "ERROR" and by_title["ERROR"]["body"] == "2 řádků"
    assert by_title["WARN"]["status"] == "WARN"
    assert "status" not in by_title["INFO"] and "status" not in by_title["(prázdné)"]
    assert data["statuses"]["ERROR"]["color"] == data["statuses"]["FATAL"]["color"] == "#f87171"
    assert data["statuses"]["WARN"]["color"] == "#f2b705"

    row = table.rows(data, by_title["ERROR"]["children"][0]["id"])[0]
    assert row["title"] == LOG.splitlines()[0]
    assert row["body"] == "2026-12-23T10:11:12"
    assert row["id"] == by_title["ERROR"]["children"][0]["id"] + "#1"


def test_day_bucket_is_chronological(tmp_path):
    path = write(tmp_path, "d.csv", "kdy,v\n2026-12-24T01:00:00,a\n2026-12-23 23:00:00,b\n2026-12-24T02:00,c\nnikdy,d\n")
    data = table.build_table(path, ["kdy:day"])
    assert [(g["title"], g["count"]) for g in top(data)] == [("(prázdné)", 1), ("2026-12-23", 1), ("2026-12-24", 2)]
    assert [r["title"] for r in table.rows(data, top(data)[2]["id"])] == ["2026-12-24T01:00:00", "2026-12-24T02:00"]
    assert [r["title"] for r in table.rows(data, top(data)[0]["id"])] == ["nikdy"]


@pytest.mark.parametrize("bucket,first", [("month", "2026-12"), ("hour", "2026-12-23 10:00"),
                                          ("minute", "2026-12-23 10:11")])
def test_other_buckets(tmp_path, bucket, first):
    data = table.build_table(write(tmp_path, "d.csv", "kdy\n2026-12-23T10:11:12\n"), [f"kdy:{bucket}"])
    assert top(data)[0]["title"] == first


def test_time_buckets_keep_newest_60(tmp_path):
    path = write(tmp_path, "d.csv", "kdy\n" + "".join(f"2026-01-01T10:{i % 60:02d}\n2026-01-02T10:{i % 60:02d}\n" for i in range(40)))
    data = table.build_table(path, ["kdy:minute"])
    titles = [g["title"] for g in top(data)]
    assert titles[-1] == "Ostatní" and len(titles) == 61
    assert titles[:-1] == sorted(titles[:-1]) and titles[-2] == "2026-01-02 10:39"
    assert len(all_rows(data, top(data)[-1]["id"])) == 20


def test_bad_group_by(tmp_path):
    path = write(tmp_path, "o.csv", ORDERS)
    with pytest.raises(ValueError, match="stav"):
        table.build_table(path, ["nic"])
    with pytest.raises(ValueError, match="month"):
        table.build_table(path, ["stav:week"])
    with pytest.raises(ValueError, match="3"):
        table.build_table(path, ["id", "stav", "kraj", "cena"])


def test_column_with_colon_in_name(tmp_path):
    data = table.build_table(write(tmp_path, "c.csv", "a:b\nx\n"), ["a:b"])
    assert top(data)[0]["title"] == "x"


def test_high_cardinality_is_capped_with_exact_remainder(tmp_path):
    values = [f"v{i:03d}" for i in range(200)] + ["v000"] * 3
    path = write(tmp_path, "h.csv", "k,n\n" + "".join(f"{v},x\n" for v in values))
    data = table.build_table(path, ["k"])
    groups = top(data)
    assert len(groups) == 61 and groups[0]["title"] == "v000" and groups[0]["count"] == 4
    other = groups[-1]
    assert other["title"] == "Ostatní" and other["lazy"] and other["count"] == 140
    kept = {g["title"] for g in groups[:-1]}
    assert other["not"] == [["k", [g["title"] for g in groups[:-1]]]]
    assert sorted(r["title"] for r in all_rows(data, other["id"], 50)) == sorted(v for v in values if v not in kept)


def test_group_node_budget(tmp_path):
    path = write(tmp_path, "b.csv", "a,b,c\n" + "".join(f"{i % 60},{i // 60},{i}\n" for i in range(3600)))
    data = table.build_table(path, ["a", "b", "c"])
    got = nodes(data)
    assert len(got) <= 3000
    assert sum(n["count"] for n in got if n.get("lazy")) == 3600


def test_no_groupable_column_gives_one_lazy_node(tmp_path):
    data = table.build_table(write(tmp_path, "u.csv", "a\n" + "".join(f"{i}\n" for i in range(100))))
    assert data["table"]["group_by"] == []
    assert [(g["title"], g["lazy"], g["count"]) for g in top(data)] == [("Všechny řádky", True, 100)]


def test_rows_paging_with_offset(tmp_path):
    path = write(tmp_path, "p.csv", "a,b\n" + "".join(f"r{i},{'y' * 900}\n" for i in range(5)))
    data = table.build_table(path, [])
    nid = top(data)[0]["id"]
    first = table.rows(data, nid, 2)
    assert [r["title"] for r in first] == ["r0", "r1", "+3 dalších"]
    assert first[-1] == {"id": f"{nid}@2", "title": "+3 dalších", "lazy": True, "count": 3}
    assert first[0]["id"] == f"{nid}#1" and first[0]["fields"] == [["a", "r0"], ["b", "y" * 500]]
    assert "body" not in first[0] and "url" not in first[0] and "image" not in first[0]
    last = table.rows(data, f"{nid}@4", 2)
    assert [(r["id"], r["title"]) for r in last] == [(f"{nid}#5", "r4")]


def test_rows_rejects_unknown_and_non_lazy_ids(tmp_path):
    data = table.build_table(write(tmp_path, "o.csv", ORDERS))
    for nid in ["nope", "root", top(data)[0]["id"], top(data)[0]["children"][0]["id"] + "@x"]:
        with pytest.raises(ValueError):
            table.rows(data, nid)


def test_missing_and_changed_file(tmp_path):
    path = write(tmp_path, "o.csv", ORDERS)
    data = table.build_table(path, ["stav"])
    nid = top(data)[0]["id"]
    write(tmp_path, "o.csv", "jiný\n1\n")
    with pytest.raises(ValueError, match="stav"):
        table.rows(data, nid)
    write(tmp_path, "o.csv", "stav\njiné\n")
    with pytest.raises(ValueError, match="changed"):
        table.rows(data, nid)
    (tmp_path / "o.csv").unlink()
    with pytest.raises(FileNotFoundError):
        table.rows(data, nid)
    with pytest.raises(FileNotFoundError):
        table.build_table(path)


def test_binary_oversized_and_empty_files(tmp_path, monkeypatch):
    p = tmp_path / "x.log"
    p.write_bytes(b"abc\0def")
    with pytest.raises(ValueError, match="binary"):
        table.build_table(str(p))
    with pytest.raises(ValueError):
        table.build_table(write(tmp_path, "empty.csv", ""))
    with pytest.raises(ValueError):
        table.build_table(str(tmp_path))
    monkeypatch.setattr(table, "MAX_BYTES", 3)
    with pytest.raises(ValueError, match="500 MB"):
        table.build_table(write(tmp_path, "big.log", "hello\n"))


def test_broken_csv_and_non_utf8(tmp_path):
    with pytest.raises(ValueError):
        table.build_table(write(tmp_path, "b.csv", 'a\n"' + "x" * 200_000))
    data = table.build_table(write(tmp_path, "l.csv", "a\nčau\nčau\n", "cp1250"), ["a"])
    assert top(data)[0]["title"] == "�au"


def test_no_row_text_in_map(tmp_path):
    path = write(tmp_path, "o.csv", "stav,tajne\nok,SECRET-1\nno,SECRET-2\nok,SECRET-3\n")
    assert "SECRET" not in json.dumps(table.build_table(path, ["stav"]))
    log = write(tmp_path, "a.log", "ERROR boom 918273645\n")
    assert "918273645" not in json.dumps(table.build_table(log))


def test_summaries_on_nested_and_remainder_groups(tmp_path):
    path = write(tmp_path, "n.csv", "k,n\n" + "".join(f"v{i:02d},{i}\n" for i in range(62)) + "v00,\n")
    data = table.build_table(path, ["k", "n"])
    empty, zero = top(data)[0]["children"]  # v00: one row without n, one with 0
    assert "fields" not in empty and zero["fields"] == [["n", "Σ 0 · ⌀ 0 · min 0 · max 0"]]
    assert top(data)[-1]["count"] == 2  # v60 and v61 sort last
    assert top(data)[-1]["fields"] == [["n", "Σ 121 · ⌀ 60.5 · min 60 · max 61"]]


def test_saved_table_map_renders(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "STORE", tmp_path / "store")
    saved = core.save("t", table.build_table(write(tmp_path, "o.csv", ORDERS)))
    assert core.load("t")["kind"] == "table" and saved["top_level"] == 2


def word(i):
    return "".join("abcdefghij"[int(d)] for d in f"{i:06d}")


@pytest.mark.parametrize("name,group_by", [("u.log", None), ("u.csv", ["k"]), ("u.csv", ["j", "k"])])
def test_build_memory_does_not_grow_with_distinct_values(tmp_path, name, group_by):
    lines = (f"ERROR job {word(i)} failed" for i in range(60_000)) if name.endswith(".log") else \
        (f"{word(i)},{i % 3}" for i in range(60_000))
    path = write(tmp_path, name, ("" if name.endswith(".log") else "k,j\n") + "\n".join(lines) + "\n")
    tracemalloc.start()
    try:
        data = table.build_table(path, group_by)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 12_000_000  # one entry per distinct value would take over 30 MB
    nested = len(data["table"]["group_by"]) == 2
    groups = top(data)[0]["children"] if nested else top(data)
    assert len(groups) == 61 and groups[-1]["title"] == "Ostatní"
    rows_above = int(top(data)[0]["body"].split()[0]) if nested else 60_000
    assert sum(g["count"] for g in groups) == rows_above


def test_counts_stay_exact_when_values_are_dropped_from_the_tally(tmp_path, monkeypatch):
    monkeypatch.setattr(table, "TALLY_TOTAL", 1)  # 120 candidates per group
    heavy = {f"těžká {i}": 500 - i for i in range(5)}
    values = [f"u{word(i)}" for i in range(2000)]
    for v, n in heavy.items():  # spread out, and one that only starts late
        values += [v] * n
    random.Random(1).shuffle(values)
    values += ["pozdní"] * 400
    path = write(tmp_path, "h.csv", "k\n" + "\n".join(values) + "\n")
    data = table.build_table(path, ["k"])
    groups = top(data)
    expected = sorted({**heavy, "pozdní": 400}.items(), key=lambda kv: -kv[1])
    assert [(g["title"], g["count"]) for g in groups[:6]] == expected
    assert len(groups) == 61
    for g in groups:
        assert len(all_rows(data, g["id"], 1000)) == g["count"]
    assert sum(g["count"] for g in groups) == len(values)


def test_long_values_are_counted_by_digest_and_named_in_full(tmp_path):
    a, b = "x" * 5000 + "a", "x" * 5000 + "b"
    data = table.build_table(write(tmp_path, "l.csv", f"k\n{a}\n{b}\n{b}\n"), ["k"])
    assert [(g["where"], g["count"]) for g in top(data)] == [([["k", b]], 2), ([["k", a]], 1)]
    assert len(table.rows(data, top(data)[0]["id"])) == 2


@pytest.mark.parametrize("link,target,text,columns", [
    ("s.csv", "blob", "stav\nok\n", ["čas", "úroveň", "vzor", "zpráva"]),
    ("app.log", "s2.csv", "stav\nok\nok\n", ["stav"]),
])
def test_symlink_is_read_by_its_target(tmp_path, link, target, text, columns):
    write(tmp_path, target, text)
    (tmp_path / link).symlink_to(tmp_path / target)
    path = str(tmp_path / link)
    assert table.read_records(path)[0] == columns
    data = table.build_table(path)
    assert data["table"]["path"] == str(tmp_path / target) and data["table"]["columns"] == columns
    assert data["title"] == link
    leaf = next(n for n in nodes(data) if n.get("lazy"))
    assert table.rows(data, leaf["id"])
    data["table"]["path"] = path  # a path that became a link after the map was built
    assert table.rows(data, leaf["id"])


def mcp_server():
    spec = importlib.util.spec_from_file_location("map3d_mcp", Path(__file__).resolve().parent.parent / "mcp" / "server.py")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except ImportError:
        pytest.skip("the mcp package is not installed")
    return module


@pytest.mark.parametrize("by,group_by", [([], ["stav", "kraj"]), (["--by", "kraj"], ["kraj"]),
                                         (["--by", "stav", "kraj"], ["stav", "kraj"]), (["--by"], [])])
def test_cli_saves_a_table_page(capsys, monkeypatch, tmp_path, by, group_by):
    monkeypatch.setattr(core, "STORE", tmp_path / "store")
    cli.main(["table", "t", write(tmp_path, "o.csv", ORDERS), "--title", "Obj", *by])
    res = json.loads(capsys.readouterr().out)
    assert '"kind": "table"' in Path(res["html"]).read_text()
    data = core.load("t")
    assert data["title"] == "Obj" and data["table"]["group_by"] == group_by


def test_a_table_does_not_take_appended_items(tmp_path):
    data = table.build_table(write(tmp_path, "o.csv", ORDERS))
    with pytest.raises(ValueError, match="map_table"):
        core.build_items([{"title": "x", "group": "g"}], title="T", base=data)


def test_mcp_tool_builds_a_table_and_refuses_append(monkeypatch, tmp_path):
    monkeypatch.setattr(core, "STORE", tmp_path / "store")
    server = mcp_server()
    res = json.loads(server.map_table("orders", write(tmp_path, "o.csv", ORDERS), ["stav"]))
    assert res["name"] == "orders" and "map_send" in res["next"]
    before = core.load("orders")
    assert before["kind"] == "table" and before["title"] == "o.csv"
    with pytest.raises(ValueError, match="map_table"):
        server.map_items("orders", [{"title": "x"}], append=True)
    assert core.load("orders") == before


@pytest.mark.parametrize("artifact", ["none", "2d", "3d", "both"])
def test_mcp_tool_does_not_tell_to_publish_a_table(monkeypatch, tmp_path, artifact):
    monkeypatch.setattr(core, "STORE", tmp_path / "store")
    core.set_config("artifact", artifact)
    server = mcp_server()
    nxt = json.loads(server.map_table("t", write(tmp_path, "o.csv", ORDERS)))["next"]
    assert "ask the user" in nxt and "with the Artifact tool" not in nxt and "map_send" in nxt
    assert "no rows" not in server.map_table.__doc__ and "e-mail" in server.map_table.__doc__


@pytest.mark.parametrize("case", ["binary", "column", "missing", "header"])
def test_cli_reports_bad_input_in_one_line(capsys, monkeypatch, tmp_path, case):
    monkeypatch.setattr(core, "STORE", tmp_path / "store")
    path = write(tmp_path, "o.csv", {"binary": "a\0b", "header": '"a\nb",c\n1,2\n'}.get(case, ORDERS))
    if case == "missing":
        path += ".nope"
    by = ["--by", "nope"] if case in ("column", "header") else []
    assert cli.main(["table", "t", path, *by]) == 1
    out = capsys.readouterr()
    assert out.out == "" and out.err.startswith("map3d table: ") and out.err.count("\n") == 1
    assert not (tmp_path / "store" / "maps" / "t.json").exists()


def test_group_ids_follow_the_content_across_a_rebuild(tmp_path):
    def built(body):
        return table.build_table(write(tmp_path, "o.csv", "stav,kraj\n" + body), ["stav", "kraj"])

    def by_path(data):
        return {(g["title"], k["title"]): k["id"] for g in top(data) for k in g["children"]}

    old = built("ok,A\n" * 3 + "ok,B\n" + "chyba,A\n" * 2)
    new = built("nová,A\n" * 9 + "ok,A\n" * 3 + "ok,B\n" * 5 + "chyba,A\n" * 2)  # positions and order change
    assert by_path(old).items() <= by_path(new).items()
    assert {g["title"]: g["id"] for g in top(old)}.items() <= {g["title"]: g["id"] for g in top(new)}.items()
    ids = [n["id"] for n in nodes(new)]
    assert len(set(ids)) == len(ids)
    # a stored id still reads the same group after the rebuild
    assert [r["title"] for r in table.rows(new, by_path(old)["chyba", "A"])] == ["chyba", "chyba"]
    # another column with the same values is another group
    other = table.build_table(write(tmp_path, "x.csv", "druh\nok\nchyba\n"), ["druh"])
    assert not {g["id"] for g in top(other)} & {g["id"] for g in top(old)}


def test_all_rows_and_the_rest_group_keep_their_ids(tmp_path):
    def built(counts):
        text = "k\n" + "".join(f"v{i:03}\n" * n for i, n in enumerate(counts))
        return table.build_table(write(tmp_path, "r.csv", text), ["k"])

    first = built([3] * 60 + [1] * 5)
    reordered = built([3] * 59 + [4] + [1] * 5)  # the same 60 kept values in another order
    assert top(first)[-1]["title"] == top(reordered)[-1]["title"] == "Ostatní"
    assert top(first)[-1]["id"] == top(reordered)[-1]["id"]
    everything = table.build_table(write(tmp_path, "a.csv", "a\n1\n"), [])
    assert top(everything)[0]["id"] != top(first)[-1]["id"]


def test_further_page_of_a_shrunk_file_says_it_changed(tmp_path):
    path = write(tmp_path, "o.csv", "stav\n" + "ok\n" * 5)
    data = table.build_table(path, ["stav"])
    nid = top(data)[0]["id"]
    write(tmp_path, "o.csv", "stav\nok\nok\n")
    with pytest.raises(ValueError, match="file changed"):
        table.rows(data, f"{nid}@2")
