import json, math
import pytest
from map3d import cli, core, graph


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "STORE", tmp_path / "store")


def two_cliques():
    a, b = ["a1", "a2", "a3", "a4"], ["b1", "b2", "b3", "b4"]
    edges = [[x, y] for g in (a, b) for x in g for y in g if x < y] + [["a1", "b1"]]
    return a, b, edges


def test_nodes_named_only_by_edges_are_clustered_and_placed_apart():
    a, b, edges = two_cliques()
    data = graph.build_graph(edges=edges, title="T")
    core.validate(data)
    groups = [{n["id"] for n in g["children"]} for g in data["root"]["children"]]
    assert sorted(groups, key=min) == [set(a), set(b)]
    pos = {n["id"]: n["pos"] for g in data["root"]["children"] for n in g["children"]}
    assert all(math.hypot(*p) <= 1.0001 for p in pos.values())
    within = max(math.dist(pos[x], pos[y]) for x in a for y in a)
    mid = lambda g: [sum(pos[i][k] for i in g) / len(g) for k in range(3)]
    assert math.dist(mid(a), mid(b)) > within
    assert graph.build_graph(edges=edges, title="T") == data  # same graph, same picture


def test_given_groups_are_kept_and_small_ones_pooled():
    nodes = [{"id": f"n{i}", "group": f"g{i:03}"} for i in range(graph.MAX_GROUPS + 10)]
    data = graph.build_graph(nodes, [])
    titles = [g["title"] for g in data["root"]["children"]]
    assert len(titles) == graph.MAX_GROUPS and titles[-1] == graph.OTHER
    assert sum(len(g["children"]) for g in data["root"]["children"]) == len(nodes)


def test_rejects_what_cannot_be_drawn():
    with pytest.raises(ValueError, match="no nodes"):
        graph.build_graph([], [])
    with pytest.raises(ValueError, match="edge must be"):
        graph.build_graph(edges=["ab"])
    with pytest.raises(ValueError, match="too big"):
        graph.build_graph([{"id": str(i)} for i in range(graph.MAX_NODES + 1)])


def write(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def test_scan_imports_links_files_and_packages(tmp_path):
    r = tmp_path / "proj"
    write(r, "app/__init__.py", "")
    write(r, "app/core.py", "import os\nimport requests\n")
    write(r, "app/main.py", "from . import core\nfrom app.core import x\nfrom util import y\n")
    write(r, "util.py", "")
    write(r, "web/a.js", "import b from './b'\nconst t = require('three')\nimport x from '@scope/pkg/sub'\n")
    write(r, "web/b.ts", "export const b = 1\n")
    write(r, "game/project.godot", "")
    write(r, "game/s/main.gd", 'const B = preload("res://s/beat.gd")\n')
    write(r, "game/s/beat.gd", "extends Node\n")
    write(r, "game/s/note.gd", "class_name Note\nextends Node\n")
    write(r, "game/s/lane.gd", 'var a: Note  # Note\nprint("Note")\n')
    write(r, "node_modules/z/index.js", "")
    nodes, edges = graph.scan_imports([str(r)])
    got = {(a.removeprefix("proj/"), b.removeprefix("proj/")) for a, b in edges}
    assert got == {("app/core.py", "pkg:requests"), ("app/main.py", "app/core.py"), ("app/main.py", "util.py"),
                   ("web/a.js", "web/b.ts"), ("web/a.js", "pkg:three"), ("web/a.js", "pkg:@scope/pkg"),
                   ("game/s/main.gd", "game/s/beat.gd"), ("game/s/lane.gd", "game/s/note.gd")}
    assert not any("node_modules" in n["id"] for n in nodes)


def test_cli_saves_a_graph_page_and_a_2d_page(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("MAP3D_2D", "1")
    cli.main(["graph", "d", "--demo", "300"])
    res = json.loads(capsys.readouterr().out)
    page = open(res["html"]).read()
    assert "InstancedMesh" in page and '"kind": "graph"' in page and "__MAP3D" not in page
    assert "d3.min.js" in open(res["html_2d"]).read()
