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


def ids(data):
    return {n["id"] for g in data["root"]["children"] for n in g["children"]}


def test_number_and_padded_ids_match_their_edges():
    assert ids(graph.build_graph([{"id": 0, "title": "Zero"}, {"id": 1}], [[0, 1]])) == {"0", "1"}
    assert ids(graph.build_graph([{"id": " a "}, {"id": "b"}], [[" a ", "b"]])) == {"a", "b"}
    with pytest.raises(ValueError, match="edge must be"):
        graph.build_graph(edges=[["a", None]])


def test_a_node_may_be_called_root_or_like_a_group():
    data = graph.build_graph(edges=[["root", "group:0"]])
    core.save("r", data)
    core.save("r", core.load("r"))  # still valid when read back
    assert ids(data) == {"root", "group:0"}


def test_an_edge_in_both_directions_is_one_edge():
    assert graph.build_graph(edges=[["a", "b"], ["b", "a"]])["links"] == [["a", "b"]]


def test_a_graph_does_not_take_appended_items():
    with pytest.raises(ValueError, match="map_graph"):
        core.build_items([{"title": "x", "group": "g"}], title="T", base=graph.build_graph(edges=[["a", "b"]]))


def imports(r):
    nodes, edges = graph.scan_imports([str(r)])
    return {(a.removeprefix("proj/"), b.removeprefix("proj/")) for a, b in edges}


def test_python_imports_find_every_name_and_the_package_itself(tmp_path):
    r = tmp_path / "proj"
    write(r, "app/__init__.py", "V = 1\n")
    write(r, "app/a.py", "")
    write(r, "app/b.py", "")
    write(r, "app/c.py", "from . import a, b\n")
    write(r, "app/d.py", "\ufefffrom app import a, b\n")
    write(r, "app/e.py", "from . import V\n")
    write(r, "app/types.py", "")
    write(r, "other/z.py", "import types\n")
    assert imports(r) == {("app/c.py", "app/a.py"), ("app/c.py", "app/b.py"), ("app/d.py", "app/a.py"),
                          ("app/d.py", "app/b.py"), ("app/e.py", "app/__init__.py")}


def test_js_imports_over_several_lines_and_no_strings_taken_for_packages(tmp_path):
    r = tmp_path / "proj"
    write(r, "a.ts", "import {\n  x,\n  y\n} from './b'\nexport const s = 'hello'\nconst l = import('./c')\n"
                     "import './d'\nimport q from './e.js'\nexport * from './f'\n")
    for n in "bcdef":
        write(r, f"{n}.ts", "")
    assert imports(r) == {("a.ts", f"{n}.ts") for n in "bcdef"}


def test_projects_with_the_same_folder_name_stay_apart(tmp_path):
    write(tmp_path, "one/src/m.py", "")
    write(tmp_path, "two/src/m.py", "")
    nodes, _ = graph.scan_imports([str(tmp_path / "one/src"), str(tmp_path / "two/src")])
    assert {n["id"] for n in nodes} == {"one/src/m.py", "two/src/m.py"}


def test_js_aliases_from_tsconfig_paths_and_base_url(tmp_path):
    r = tmp_path / "proj"
    write(r, "web/tsconfig.json", """\ufeff{
  // the aliases, with "/*" inside strings
  "compilerOptions": {
    "baseUrl": "./source", /* targets start here */
    "paths": {"@/*": ["gone/*", "app/*"], "@ui/*": ["widgets/*"], "cfg": ["settings.ts"],},
  },
}
""")
    write(r, "web/source/app/lib/b.ts", "")
    write(r, "web/source/widgets/button.tsx", "")
    write(r, "web/source/settings.ts", "")
    write(r, "web/source/util/c.ts", "")
    write(r, "web/source/a.ts", "import b from '@/lib/b'\nimport u from '@ui/button'\nimport s from 'cfg'\n"
                                "import c from 'util/c'\nimport r from 'react'\nimport p from '@scope/pkg/sub'\n"
                                "import n from '@/nothing'\n")
    write(r, "js/jsconfig.json", '{"compilerOptions": {"paths": {"#/*": ["./deep/*"]}}}')
    write(r, "js/deep/d.js", "")
    write(r, "js/e.js", "import d from '#/d'\n")
    a = "web/source/a.ts"
    assert imports(r) == {(a, "web/source/app/lib/b.ts"), (a, "web/source/widgets/button.tsx"),
                          (a, "web/source/settings.ts"), (a, "web/source/util/c.ts"), (a, "pkg:react"),
                          (a, "pkg:@scope/pkg"), ("js/e.js", "js/deep/d.js")}


def test_js_default_aliases_without_a_usable_config(tmp_path):
    r = tmp_path / "proj"
    write(r, "tsconfig.json", "{ not json")
    write(r, "src/lib/b.ts", "")
    write(r, "a.ts", "import b from '@/lib/b'\nimport n from '~/nothing'\nimport m from '@/nothing'\n")
    write(r, "one/package.json", "{}")
    write(r, "one/jsconfig.json", "[1]")
    write(r, "one/util/c.js", "")
    write(r, "one/pages/d.js", "import c from '~/util/c'\nimport b from '@/lib/b'\n")
    nodes, _ = graph.scan_imports([str(r)])
    assert not any(n["id"].startswith("pkg:") for n in nodes)
    assert imports(r) == {("a.ts", "src/lib/b.ts"), ("one/pages/d.js", "one/util/c.js")}
