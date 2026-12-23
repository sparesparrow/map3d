"""Lazy table groups in the 3D page, served by map3d.serve, in a real browser. Skipped like test_graph_page.py:
without Playwright for Python, a Chromium or the network (three.js comes from cdnjs)."""
import os
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from map3d import core, serve, table

playwright = pytest.importorskip("playwright.sync_api")
THREE = "https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js"


@pytest.fixture(scope="module")
def browser():
    try:
        three = urllib.request.urlopen(THREE, timeout=20).read()
    except OSError as e:
        pytest.skip(f"no three.js: {e}")
    with playwright.sync_playwright() as p:
        try:
            b = p.chromium.launch(executable_path=os.environ.get("MAP3D_CHROMIUM"), args=["--enable-unsafe-swiftshader"])
        except playwright.Error as e:
            pytest.skip(f"no Chromium: {str(e)[:80]}")
        b.three = three
        yield b
        b.close()


@pytest.fixture
def site(tmp_path, monkeypatch, browser):
    """A stored table map of a small file, its server, and open(url) -> page."""
    monkeypatch.setattr(core, "STORE", tmp_path / "store")

    def no_tts(text):  # never the real voice
        raise RuntimeError("no voice in tests")

    monkeypatch.setattr(serve, "tts", no_tts)
    f = tmp_path / "o.csv"
    f.write_text("id,stav\n" + "".join(f"obj{i},ok\n" for i in range(3)) + "".join(f"r{i},moc\n" for i in range(150)))
    data = table.build_table(str(f), ["stav"], title="Objednávky")
    core.save("t", data)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), serve.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    context = browser.new_context()
    context.add_init_script("localStorage.setItem('map3d-voice', 'off')")

    def open_page(url):
        page = context.new_page()
        page.errors, page.rows, page.tts = [], [], []
        page.on("request", lambda r: r.url.endswith("/api/tts") and page.tts.append(r.post_data_json["text"]))
        page.on("pageerror", lambda e: page.errors.append(str(e)))
        page.on("request", lambda r: "/api/rows" in r.url and page.rows.append(r.url))
        page.route("https://fonts.googleapis.com/**", lambda r: r.abort())
        page.route(THREE, lambda r: r.fulfill(body=browser.three, content_type="text/javascript"))
        page.goto(url)
        page.wait_for_function("window.__map3d && window.__map3d.ids().length")
        return page

    class Site:
        file = f
        groups = {g["title"]: g["id"] for g in data["root"]["children"]}
        url = f"http://127.0.0.1:{srv.server_address[1]}/{serve.token()}/m/t?debug"
        open = staticmethod(open_page)
        static = tmp_path / "static.html"

    Site.static.write_text(core.render_html(data))
    yield Site
    context.close()
    srv.shutdown()
    srv.server_close()


def ids(page):
    return page.evaluate("__map3d.ids()")


def title_of(page, node_id):
    page.evaluate("(id) => __map3d.select(id)", node_id)
    return page.inner_text("#d-title")


def crumbs(page):
    return page.locator("#crumbs button").all_inner_texts()


def test_lazy_group_is_a_panel_and_opens_its_rows(site):
    page = site.open(site.url)
    ok = site.groups["ok"]
    assert sorted(ids(page)) == sorted(site.groups.values()) and page.rows == []
    page.evaluate("(id) => __map3d.select(id)", ok)
    assert page.inner_text("#d-open") == "Otevřít ▸ 3"
    help_text = page.inner_text("#note")
    page.click("#d-open")
    page.wait_for_function("__map3d.ids().length === 3 && __map3d.ids()[0].includes('#')")
    assert [title_of(page, i) for i in ids(page)] == ["obj0", "obj1", "obj2"]
    assert crumbs(page) == ["Objednávky", "ok"] and page.inner_text("#note") == help_text
    # back: still one panel, not a column of rows; opening it again reads nothing
    page.locator("#drawer #d-close").click()
    page.keyboard.press("Backspace")
    assert sorted(ids(page)) == sorted(site.groups.values())
    page.evaluate("(id) => __map3d.open(id)", ok)
    assert len(ids(page)) == 3 and len(page.rows) == 1
    assert page.errors == []


def test_open_twice_reads_once_and_shows_rows_once(site):
    page = site.open(site.url)
    seen = page.evaluate("""async (id) => { const a = __map3d.open(id), b = __map3d.open(id);
      const waiting = document.getElementById('note').textContent; await Promise.all([a, b]); return waiting; }""",
                         site.groups["ok"])
    assert seen == "Načítám řádky…"
    assert len(page.rows) == 1 and len(ids(page)) == 3
    assert crumbs(page) == ["Objednávky", "ok"]


def test_rows_arriving_after_another_navigation_do_not_move_the_view(site):
    page = site.open(site.url)
    help_text = page.inner_text("#note")
    page.evaluate("""async ([a, b]) => { const slow = __map3d.open(a); await __map3d.open(b); await slow; }""",
                  [site.groups["moc"], site.groups["ok"]])
    assert crumbs(page) == ["Objednávky", "ok"] and page.inner_text("#note") == help_text


def test_long_group_continues_in_a_further_lazy_panel(site):
    page = site.open(site.url)
    page.evaluate("(id) => __map3d.open(id)", site.groups["moc"])
    more = f"{site.groups['moc']}@140"
    assert len(ids(page)) == 141 and more in ids(page)
    assert title_of(page, more) == "+10 dalších"
    assert page.inner_text("#d-open") == "Otevřít ▸ 10"
    page.evaluate("(id) => __map3d.open(id)", more)
    assert len(ids(page)) == 10 and title_of(page, ids(page)[0]) == "r140"
    assert page.errors == []


def test_spoken_open_fetches_the_rows(site):
    page = site.open(site.url)
    page.fill("#cmd", "otevři ok")
    page.press("#cmd", "Enter")
    page.wait_for_function("__map3d.ids().length === 3 && __map3d.ids()[0].includes('#')")
    assert crumbs(page) == ["Objednávky", "ok"] and len(page.rows) == 1
    assert page.errors == []


def test_deleted_file_shows_the_server_message_and_stays(site):
    page = site.open(site.url)
    site.file.unlink()
    before = ids(page)
    page.evaluate("(id) => __map3d.open(id)", site.groups["ok"])
    assert page.inner_text("#note") == "soubor už neexistuje"
    assert ids(page) == before and crumbs(page) == []
    page.evaluate("(id) => __map3d.open(id)", site.groups["ok"])  # a failed load can be tried again
    assert len(page.rows) == 2
    assert page.errors == []


def test_page_without_a_server_says_so(site):
    page = site.open(site.static.as_uri() + "?debug")
    before = ids(page)
    page.evaluate("(id) => __map3d.open(id)", site.groups["ok"])
    assert page.inner_text("#note") == "Řádky jsou vidět jen ze serveru map3d."
    assert ids(page) == before and page.rows == []
    assert page.errors == []


def test_table_map_reads_aloud_only_when_asked(site):
    page = site.open(site.url)
    page.click("#voice")  # the fixture starts with the voice off
    assert page.get_attribute("#voice", "aria-pressed") == "true"
    page.evaluate("(id) => __map3d.select(id)", site.groups["ok"])
    page.evaluate("(id) => __map3d.open(id)", site.groups["ok"])
    page.evaluate("(id) => __map3d.select(id)", ids(page)[0])
    page.keyboard.press("Backspace")
    page.wait_for_timeout(300)
    assert page.tts == []
    page.evaluate("(id) => __map3d.open(id)", site.groups["ok"])
    page.evaluate("(id) => __map3d.select(id)", ids(page)[0])
    with page.expect_request("**/api/tts"):
        page.click("#d-play")
    assert "obj0" in page.tts[-1]
    page.fill("#cmd", "zpět")
    with page.expect_request("**/api/tts"):
        page.press("#cmd", "Enter")
    assert page.errors == []


def test_tree_map_still_reads_the_selection(site):
    core.save("strom", {"title": "Strom", "root": {"id": "root", "title": "Strom", "children": [
        {"id": "a", "title": "Větev", "_group": True, "children": [{"id": "b", "title": "List"}]}]}})
    page = site.open(site.url.replace("/m/t?", "/m/strom?"))
    page.click("#voice")
    with page.expect_request("**/api/tts"):
        page.evaluate("__map3d.select('b')")
    assert page.tts[-1].startswith("List")


@pytest.mark.parametrize("other", ["panel", "none"])
def test_selecting_something_else_while_loading_cancels_the_open(site, other):
    page = site.open(site.url)
    page.evaluate("""async ([slow, next]) => { __map3d.select(slow); const p = __map3d.open(slow);
      if (next) __map3d.select(next); else document.getElementById('d-close').click(); await p; }""",
                  [site.groups["moc"], site.groups["ok"] if other == "panel" else None])
    assert crumbs(page) == [] and sorted(ids(page)) == sorted(site.groups.values())
    page.evaluate("(id) => __map3d.open(id)", site.groups["moc"])  # the rows are there, nothing is read again
    assert len(ids(page)) == 141 and len(page.rows) == 1


def test_help_text_comes_back_after_every_load(site):
    page = site.open(site.url)
    help_text = page.inner_text("#note")
    page.fill("#cmd", "otevři ok")  # the note now holds the answer to the command
    page.press("#cmd", "Enter")
    page.wait_for_function("__map3d.ids().length === 3 && __map3d.ids()[0].includes('#')")
    assert page.inner_text("#note") == help_text
    page.keyboard.press("Backspace")
    page.evaluate("(id) => __map3d.open(id)", site.groups["moc"])
    assert page.inner_text("#note") == help_text
