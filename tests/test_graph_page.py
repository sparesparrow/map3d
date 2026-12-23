"""The graph page in a real browser. Skipped without Playwright for Python, a Chromium or the network
(three.js comes from cdnjs). MAP3D_CHROMIUM names the browser when Playwright has none of its own."""
import os
import urllib.request

import pytest

from map3d import core, graph

playwright = pytest.importorskip("playwright.sync_api")
THREE = "https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js"

NODES = [{"id": "view", "title": "View.jsx", "body": "src/core/View.jsx", "group": "A"},
         {"id": "core", "title": "core.py", "group": "B", "status": "open", "tag": "py", "detail": 5},
         {"id": "kun", "title": "Žluťoučký kůň", "group": "B"}, {"id": "alone", "title": "Alone", "group": "A"}]
EDGES = [["view", "core"], ["core", "view"], ["core", "kun"]]


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    try:
        three = urllib.request.urlopen(THREE, timeout=20).read()
    except OSError as e:
        pytest.skip(f"no three.js: {e}")
    html = tmp_path_factory.mktemp("page") / "g.html"
    html.write_text(core.render_html(graph.build_graph(NODES, EDGES)))
    with playwright.sync_playwright() as p:
        try:
            browser = p.chromium.launch(executable_path=os.environ.get("MAP3D_CHROMIUM"),
                                        args=["--enable-unsafe-swiftshader"])
        except playwright.Error as e:
            pytest.skip(f"no Chromium: {str(e)[:80]}")
        page = browser.new_page()
        page.errors = []
        page.on("pageerror", lambda e: page.errors.append(str(e)))
        page.route(THREE, lambda r: r.fulfill(body=three, content_type="text/javascript"))
        page.goto(html.as_uri() + "?debug")
        page.wait_for_function("window.__graph")
        yield page
        browser.close()


def selected(page):
    return page.evaluate("(() => { const g = __graph, s = g.selected(); return s == null ? null : g.nodes[s].data.id; })()")


def test_enter_selects_the_best_name_and_lists_each_neighbour_once(page):
    page.fill("#q", "core")  # also in the path of View.jsx, which comes first in the data
    page.press("#q", "Enter")
    assert selected(page) == "core"
    assert sorted(page.locator("#info li").all_inner_texts()) == ["View.jsx", "Žluťoučký kůň"]
    assert "B · open · py · 2 sousedů" in page.inner_text("#info")
    page.locator("#info li", has_text="View").click()
    assert selected(page) == "view"
    page.keyboard.press("Escape")
    assert selected(page) is None and page.locator("#info").is_hidden()
    assert page.errors == []


def test_search_ignores_accents_and_case(page):
    assert page.evaluate("__graph.search('KUN').map((i) => __graph.nodes[i].data.id)") == ["kun"]
    page.evaluate("__graph.search('')")


def test_a_click_selects_the_node_under_it(page):
    spots = page.evaluate("""() => { const c = new THREE.PerspectiveCamera(70, innerWidth / innerHeight, 0.02, 60);
      c.position.set(0, 1.45, 0.4); c.updateMatrixWorld();
      return __graph.nodes.map((n) => { const v = n.pos.clone().add(new THREE.Vector3(0, 1.35, -2.6)).project(c);
        return [n.data.id, (v.x + 1) / 2 * innerWidth, (1 - v.y) / 2 * innerHeight]; }); }""")
    for node, x, y in spots:
        page.evaluate("__graph.select(null)")
        page.mouse.click(x, y)
        assert selected(page) == node
    assert page.errors == []
