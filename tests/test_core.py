import importlib.util, json, os, re, subprocess, time
from pathlib import Path
import pytest
from map3d import core


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "STORE", tmp_path / "store")


def titles(n):
    return [c["title"] for c in n.get("children") or []]


def test_items_grouped_by_path_and_biggest_group_first():
    d = core.build_items([
        {"title": "a", "group": "Práce"}, {"title": "b", "group": "Domov"}, {"title": "c", "group": "Práce > MIA"},
        {"title": "d", "group": ["Práce", "MIA"]}, {"title": "e"}], title="Myšlenky")
    assert titles(d["root"]) == ["Práce", "Domov", "Nezařazené"]
    prace = d["root"]["children"][0]
    assert titles(prace) == ["MIA", "a"] and titles(prace["children"][0]) == ["c", "d"]
    assert prace["body"] == "3 položek"


def test_append_reuses_groups_and_replaces_same_id():
    d = core.build_items([{"id": "x", "title": "old", "group": "A"}], title="S")
    core.save("s", d)
    d2 = core.build_items([{"id": "x", "title": "new", "group": "A"}, {"title": "y", "group": "A"}], title="", base=core.load("s"))
    a = d2["root"]["children"]
    assert len(a) == 1 and titles(a[0]) == ["new", "y"]


def test_links_to_unknown_ids_are_dropped_and_duplicates_removed():
    d = core.build_items([{"id": "a", "title": "A", "group": "G", "links": ["b", "zzz"]}, {"id": "b", "title": "B", "group": "G"}],
                         title="T", links=[["a", "b"]])
    assert d["links"] == [["a", "b"]]


def test_undefined_status_gets_label_and_colour():
    d = core.build_items([{"title": "A", "group": "G", "status": "hot"}], title="T", statuses={"cold": {"label": "Studené", "color": "#00f"}})
    assert d["statuses"]["hot"]["label"] == "hot" and re.match(r"#[0-9a-f]{6}", d["statuses"]["hot"]["color"])


def test_render_escapes_script_breakout_and_title():
    d = core.build_items([{"title": "</script><script>alert(1)</script>", "group": "G"}], title="<b>x</b>")
    h = core.render_html(d)
    assert "</script><script>alert" not in h and "<title>&lt;b&gt;x&lt;/b&gt;</title>" in h
    blob = h.split('type="application/json">')[1].split("</script>")[0]
    assert json.loads(blob)["root"]["children"][0]["children"][0]["title"].startswith("</script>")


def test_validate_rejects_non_http_url_and_duplicate_ids():
    with pytest.raises(ValueError):
        core.validate({"root": {"title": "r", "children": [{"title": "a", "url": "javascript:alert(1)"}]}})
    with pytest.raises(ValueError):
        core.validate({"root": {"title": "r", "children": [{"id": 1, "title": "a"}, {"id": 1, "title": "b"}]}})


def test_bad_map_name_rejected():
    with pytest.raises(ValueError):
        core.map_paths("../etc/passwd")


def test_directory_counts_ignores_and_depth(tmp_path):
    root = tmp_path / "proj"
    (root / "src" / "deep" / "deeper").mkdir(parents=True)
    (root / "src" / "main.py").write_text("x" * 100)
    (root / "src" / "deep" / "deeper" / "f.md").write_text("y" * 10)
    (root / "node_modules" / "big").mkdir(parents=True); (root / "node_modules" / "big" / "a.js").write_text("z" * 9999)
    (root / ".git").mkdir(); (root / "README.md").write_text("r")
    d = core.build_directory(str(root), depth=2)
    assert titles(d["root"]) == ["src", "README.md"]
    src = d["root"]["children"][0]
    assert src["body"].startswith("2 souborů, 2 složek") and src["tag"] == "code"
    deep = src["children"][0]
    assert deep["title"] == "deep" and "children" not in deep  # depth 2 stops here
    assert "1 souborů" in deep["body"]
    core.validate(d)


def test_directory_overflow_panel(tmp_path):
    for i in range(12):
        (tmp_path / f"f{i:02}.txt").write_text("a" * (i + 1))
    d = core.build_directory(str(tmp_path), depth=1, max_children=5)
    t = titles(d["root"])
    assert len(t) == 5 and t[-1] == "+8 dalších" and t[0] == "f11.txt"


GH = [
    {"name": "mia", "nameWithOwner": "me/mia", "description": "car", "primaryLanguage": {"name": "Python"}, "pushedAt": "2099-01-01T00:00:00Z",
     "isArchived": False, "isFork": False, "isPrivate": False, "stargazerCount": 3, "url": "https://github.com/me/mia", "repositoryTopics": [{"name": "iot"}]},
    {"name": "old", "nameWithOwner": "me/old", "description": "", "primaryLanguage": None, "pushedAt": "2015-01-01T00:00:00Z",
     "isArchived": True, "isFork": False, "isPrivate": True, "stargazerCount": 0, "url": "https://github.com/me/old", "repositoryTopics": [{"name": "iot"}]},
    {"name": "fork", "nameWithOwner": "me/fork", "description": "", "primaryLanguage": {"name": "Go"}, "pushedAt": "2015-01-01T00:00:00Z",
     "isArchived": False, "isFork": True, "isPrivate": False, "stargazerCount": 0, "url": "https://github.com/me/fork", "repositoryTopics": []},
]


def test_github_grouping_status_and_topic_links():
    d = core.build_github(GH, "me", "language")
    assert sorted(titles(d["root"])) == ["Bez jazyka", "Python"]
    mia = d["root"]["children"][titles(d["root"]).index("Python")]["children"][0]
    assert mia["status"] == "active" and mia["tag"] == "public" and mia["url"].startswith("https://")
    assert ["me/mia", "me/old"] in d["links"]
    d2 = core.build_github(GH, "me", "activity", include_forks=True, include_archived=False)
    assert "fork" in json.dumps(d2) and "me/old" not in json.dumps(d2)


def test_save_list_roundtrip():
    r = core.save("t1", core.build_items([{"title": "a", "group": "G"}], title="T"))
    assert Path(r["html"]).exists() and r["leaves"] == 1
    assert [m["name"] for m in core.list_maps()] == ["t1"]


def test_engine_script_parses():
    h = core.render_html(core.build_items([{"title": "a", "group": "G"}], title="T"))
    js = h.split('three.min.js"></script>\n<script>')[1].split("</script>")[0]
    p = subprocess.run(["node", "-e", "new Function(require('fs').readFileSync(0,'utf8'))"], input=js, text=True, capture_output=True)
    assert p.returncode == 0, p.stderr


def test_github_caller_categories_override_language():
    d = core.build_github(GH, "me", "language", include_forks=True, categories={"mia": "Auta > MIA", "me/fork": "Hry"})
    assert sorted(titles(d["root"])) == ["Auta", "Bez jazyka", "Hry"] and "obsahu" in d["subtitle"]
    assert titles(d["root"]["children"][titles(d["root"]).index("Auta")]) == ["MIA"]


def test_categories_lists_group_paths():
    core.save("c", core.build_items([{"title": "a", "group": "A > B"}, {"title": "b", "group": "A"}], title="T"))
    g = {x["group"]: x["items"] for x in core.categories("c")["groups"]}
    assert g == {"A": 1, "A > B": 1}


def test_ensure_ids_and_server_config_in_page():
    d = core.build_items([{"title": "a", "group": "G"}], title="T")
    d["root"]["children"].append({"title": "no id", "children": [{"title": "leaf"}]})
    core.ensure_ids(d)
    ids = list(core._all_ids(d["root"]))
    assert len(ids) == len(set(ids)) and all(ids) and d["root"]["id"] == "root"
    h = core.render_html(d, server={"base": "/tok", "map": "x</script>", "seq": 1})
    srv = h.split('id="map3d-server" type="application/json">')[1].split("</script>")[0]
    assert json.loads(srv)["map"] == "x</script>"
    assert '"map3d-server" type="application/json">null<' in core.render_html(d)


# ---------------------------------------------------------------- rich panels: image, detail, fields

def test_items_keep_image_detail_and_fields():
    d = core.build_items([{"title": "a", "group": "G", "image": "https://example.com/a.png", "detail": "Dlouhý text.\n\nDruhý odstavec.",
                           "fields": {"Jazyk": "Python", "Hvězdy": 3}}], title="T")
    n = d["root"]["children"][0]["children"][0]
    assert n["image"] == "https://example.com/a.png" and n["detail"].startswith("Dlouhý")
    assert n["fields"] == [["Jazyk", "Python"], ["Hvězdy", "3"]]
    core.validate(d)


@pytest.mark.parametrize("bad", [
    {"title": "x", "image": "javascript:alert(1)"},
    {"title": "x", "image": "file:relative/path.png"},
    {"title": "x", "image": "data:text/html;base64,AAAA"},
    {"title": "x", "fields": "not a table"},
    {"title": "x", "detail": "y" * 60001},
])
def test_validate_rejects_bad_rich_fields(bad):
    with pytest.raises(ValueError):
        core.validate({"root": {"title": "r", "children": [bad]}})


def test_validate_accepts_data_and_file_images():
    core.validate({"root": {"title": "r", "children": [
        {"title": "a", "image": "data:image/png;base64,iVBORw0KGgo="}, {"title": "b", "image": "file:/tmp/x.jpg"}]}})


def test_github_repos_get_preview_image_and_fields():
    repos = [{"name": "mia", "nameWithOwner": "o/mia", "description": "Car", "primaryLanguage": {"name": "Python"},
              "pushedAt": "2026-11-01T00:00:00Z", "isArchived": False, "isFork": False, "isPrivate": False,
              "stargazerCount": 5, "url": "https://github.com/o/mia", "repositoryTopics": [{"name": "iot"}], "diskUsage": 2048}]
    d = core.build_github(repos, "o")
    n = d["root"]["children"][0]["children"][0]
    assert n["image"] == "https://opengraph.githubassets.com/1/o/mia"
    f = dict(n["fields"])
    assert f["Jazyk"] == "Python" and f["Hvězdy"] == "5" and f["Témata"] == "iot"


def test_directory_images_point_at_local_files(tmp_path):
    (tmp_path / "pics").mkdir()
    (tmp_path / "pics" / "a.png").write_bytes(b"\x89PNG....")
    (tmp_path / "pics" / "b.txt").write_text("x")
    d = core.build_directory(str(tmp_path), depth=3)
    pics = next(c for c in d["root"]["children"] if c["title"] == "pics")
    a = next(c for c in pics["children"] if c["title"] == "a.png")
    b = next(c for c in pics["children"] if c["title"] == "b.txt")
    assert a["image"] == "file:" + str((tmp_path / "pics" / "a.png").resolve()) and "image" not in b
    assert dict(a["fields"])["Velikost"].endswith("B")


def test_media_refs_lists_urls_and_images():
    d = core.build_items([{"title": "a", "url": "https://x.org/p", "image": "https://x.org/i.png"}, {"title": "b"}], title="T")
    refs = core.media_refs(d)
    assert refs == {"urls": {"https://x.org/p"}, "images": {"https://x.org/i.png"}}


# ---------------------------------------------------------------- mcp-prompts library

def _lib(tmp_path):
    lib = tmp_path / "prompts"
    def put(rel, **p):
        f = lib / rel; f.parent.mkdir(parents=True, exist_ok=True); f.write_text(json.dumps(p, ensure_ascii=False))
    put("phone/handoff.json", id="phone-agent-handoff", name="Phone handoff", description="Hand a task to the phone agent.",
        content="Use {{task}}. See gemini-advisor-brief first.", isTemplate=True, variables=["task"], tags=["phone", "handoff"], version="1.0.0")
    put("phone/gemini.json", id="gemini-advisor-brief", name="Gemini brief", description="Ask Gemini.", content="Plain text.",
        isTemplate=False, tags=["gemini"], metadata={"language": "cs"})
    put("cognitive/meta/m.json", id="meta-x", name="Meta", description="d", content="c", isTemplate=False, tags=["cognitive"])
    put("cognitive/broken.json", name="no id")
    (lib / "profiles.json").write_text(json.dumps({"profiles": {
        "phone": {"description": "Phone work", "prompts": ["tag:gemini"], "templates": ["phone"]},
        "learn": {"description": "Learning", "prompts": ["cognitive"], "templates": "none"}}}))
    (lib / "index.json").write_text("{}")
    return lib


def test_prompts_map_groups_by_directory_with_profiles_and_links(tmp_path):
    d = core.build_prompts(str(_lib(tmp_path)))
    assert titles(d["root"]) == ["phone", "cognitive"]
    phone = d["root"]["children"][0]
    h = next(c for c in phone["children"] if c["id"] == "phone-agent-handoff")
    f = dict(h["fields"])
    assert f["Profily"] == "phone" and f["Proměnné"] == "task" and h["tag"] == "template" and h["status"] == "in-profile"
    assert "Use {{task}}" in h["detail"]
    meta = d["root"]["children"][1]["children"][0]["children"][0]
    assert meta["id"] == "meta-x" and dict(meta["fields"])["Profily"] == "learn"
    assert ["phone-agent-handoff", "gemini-advisor-brief"] in d["links"]
    assert d["profiles"]["phone"]["description"] == "Phone work"
    core.validate(d)


def test_prompts_map_by_profile_lists_each_prompt_in_every_profile_and_orphans(tmp_path):
    lib = _lib(tmp_path)
    (lib / "x.json").write_text(json.dumps({"id": "lonely", "name": "Lonely", "description": "", "content": "c", "isTemplate": False, "tags": []}))
    d = core.build_prompts(str(lib), group_by="profile")
    assert set(titles(d["root"])) == {"phone", "learn", "Bez profilu"}
    orphan = next(c for c in d["root"]["children"] if c["title"] == "Bez profilu")
    assert [c["id"] for c in orphan["children"]] == ["Bez profilu::lonely"]


def test_prompts_map_by_subject_uses_given_categories(tmp_path):
    d = core.build_prompts(str(_lib(tmp_path)), categories={"phone-agent-handoff": "Telefon > Předání", "meta-x": "Učení"})
    assert set(titles(d["root"])) >= {"Telefon", "Učení"}


def test_selection_round_trip_and_profile_snippet(tmp_path):
    core.save("p", core.build_prompts(str(_lib(tmp_path)), group_by="profile"))
    core.set_selected("p", "phone::phone-agent-handoff", True)
    core.set_selected("p", "gemini-advisor-brief", True)
    core.set_selected("p", "gemini-advisor-brief", False)
    core.set_selected("p", "phone::gemini-advisor-brief", True)
    sel = core.selection("p")
    assert sel["ids"] == ["phone::phone-agent-handoff", "phone::gemini-advisor-brief"]
    assert sel["profile"] == {"prompts": ["gemini-advisor-brief"], "templates": ["phone-agent-handoff"]}
    assert [i["title"] for i in sel["items"]] == ["Phone handoff", "Gemini brief"]


def test_picking_a_column_selects_all_its_prompts(tmp_path):
    d = core.build_prompts(str(_lib(tmp_path)), group_by="profile")
    core.save("p", d)
    col = next(c for c in d["root"]["children"] if c["title"] == "phone")
    core.set_selected("p", col["id"], True)
    assert core.selection("p")["profile"] == {"prompts": ["gemini-advisor-brief"], "templates": ["phone-agent-handoff"]}


def test_two_d_page_only_when_configured():
    d = core.build_items([{"title": "a", "group": "G"}], title="T")
    assert "html_2d" not in core.save("x", d)
    cfg = core.set_config("artifact", "2d")
    assert cfg == {"two_d": True, "artifact": "2d"}
    r = core.save("x", d)
    page = Path(r["html_2d"]).read_text()
    assert r["artifact"] == "2d" and "d3.min.js" in page and "__MAP3D_DATA__" not in page and '"title": "T"' in page
    art = Path(r["artifact_2d"]).read_text()
    assert art.startswith('<meta name="claude:viewport-fit-sides"') and "<!doctype" not in art.lower() and "<body" not in art and "<title>" in art
    with pytest.raises(ValueError):
        core.set_config("artifact", "everything")


def test_prompt_eval_fixture_matches_the_builder(tmp_path):
    case = core.ROOT / "skill" / "map3d" / "evals" / "prompt-map-and-picks"
    spec = importlib.util.spec_from_file_location("prompt_eval_fixture", case / "fixture.py")
    fx = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fx)
    want = {"prompts": ["phone-call-notes", "review-diff-checklist"], "templates": ["tasker-profile-draft", "release-notes-draft"]}
    fx.write_library(tmp_path / "prompts")
    fx.write_store(core.STORE)
    assert core.selection(fx.MAP)["profile"] == want
    # the picks survive when the run rebuilds the profile map from the library
    core.save(fx.MAP, core.build_prompts(str(tmp_path / "prompts"), group_by="profile"))
    assert core.selection(fx.MAP)["profile"] == want
