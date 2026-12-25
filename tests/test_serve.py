import json, os, subprocess, sys, threading, urllib.parse, urllib.request, urllib.error
from http.server import ThreadingHTTPServer
import pytest
from map3d import core, graph, serve, table


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "STORE", tmp_path / "store")
    items = [{"id": "can", "title": "Pasivní poslech CAN", "group": "Auto > Sběrnice", "body": "ESP32 jen poslouchá.", "status": "ok"},
             {"id": "obd", "title": "OBD-II adaptér", "group": "Auto", "status": "ok"},
             {"id": "hlas", "title": "Hlasové povely", "group": "Hlas"}]
    core.save("m", core.build_items(items, title="Test", statuses={"ok": {"label": "Testy v CI", "color": "#f2b705"}}))


def fake_adb(monkeypatch, devices, am_out="", packages="package:com.pico.browser.overseas\n"):
    """devices: {serial: (manufacturer, `adb devices -l` tail)}. Returns the adb calls made."""
    calls = []
    def run(cmd, **kw):
        calls.append(cmd)
        out = ""
        if cmd[1] == "devices":
            out = "List of devices attached\n" + "".join(f"{s}\tdevice {tail}\n" for s, (_, tail) in devices.items())
        elif "getprop" in cmd:
            out = devices[cmd[2]][0] + "\n"
        elif "pm" in cmd:
            out = packages
        elif "am" in cmd:
            out = am_out
        return serve.subprocess.CompletedProcess(cmd, 0, out, "")
    monkeypatch.setattr(serve.subprocess, "run", run)
    monkeypatch.setattr(serve, "start", lambda: {"running": True})
    return calls


DEVICES = {"PICO1": ("Pico", "model:A9210"), "Q3": ("Oculus", "model:Quest_3"),
           "PIX": ("Google", "product:panther model:Pixel_7 device:panther")}


def test_send_opens_each_headset_in_its_own_browser(monkeypatch):
    calls = fake_adb(monkeypatch, DEVICES)
    r = serve.send("m")
    assert [(h["serial"], h["kind"], h["opened"]) for h in r["headsets"]] == [("PICO1", "pico", True), ("Q3", "quest", True)]
    started = {c[2]: c[-1] for c in calls if "am" in c}
    assert started == {"PICO1": "com.pico.browser.overseas", "Q3": "com.oculus.browser"}
    assert r["how"] == "Opened on the Pico and the Quest over adb."


def test_send_reports_an_intent_nothing_took(monkeypatch):
    fake_adb(monkeypatch, {"PICO1": DEVICES["PICO1"]}, am_out="Error: Activity not started, unable to resolve Intent")
    r = serve.send("m")
    assert r["headsets"][0]["opened"] is False and "unable to resolve" in r["headsets"][0]["detail"]
    assert r["how"].startswith("No headset opened over adb.")


def test_send_lets_a_pico_pick_when_its_browser_has_another_name(monkeypatch):
    calls = fake_adb(monkeypatch, {"PICO1": DEVICES["PICO1"]}, packages="")
    r = serve.send("m")
    assert [c[-1] for c in calls if "am" in c] == [r["adb_localhost"]] and r["headsets"][0]["opened"]


def test_quick_back_and_read():
    assert serve.command("zpátky", "m", [], None)["action"] == {"type": "back"}
    r = serve.command("přečti to", "m", [], "can")
    assert r["say"].startswith("Pasivní poslech CAN. Testy v CI. ESP32 jen poslouchá") and r["action"] is None


def test_quick_open_fuzzy_without_diacritics_and_find_anywhere():
    r = serve.command("otevři auto", "m", [], None)
    assert r["action"]["type"] == "goto" and r["action"]["open"] is True
    assert r["action"]["path"][-1].startswith("g-")
    r = serve.command("najdi poslech can", "m", [], None)
    assert r["action"]["path"][-1] == "can" and r["action"]["open"] is False
    assert len(r["action"]["path"]) == 3  # Auto > Sběrnice > can


def test_free_question_goes_to_claude(monkeypatch):
    seen = {}
    def fake(prompt, timeout=90):
        seen["p"] = prompt
        return 'Jasně. {"say": "Máš tu dvě skupiny.", "action": {"type": "select", "id": "obd"}}'
    monkeypatch.setattr(serve.CLAUDE_WORKER, "ask", fake)
    r = serve.command("co tu vlastně je?", "m", [], None)
    assert r["say"] == "Máš tu dvě skupiny." and r["action"]["path"][-1] == "obd"
    assert "<kontext_mapy>" in seen["p"] and "[obd] OBD-II adaptér" in seen["p"]


def test_http_requires_token_and_serves_pages():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), serve.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    t = serve.token()
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(base + "/wrong/")
    inbox = urllib.request.urlopen(f"{base}/{t}/").read().decode()
    assert 'href="m/m"' in inbox
    page = urllib.request.urlopen(f"{base}/{t}/m/m").read().decode()
    assert f'"base": "/{t}"' in page and '"map": "m"' in page
    page2d = urllib.request.urlopen(f"{base}/{t}/m2d/m").read().decode()
    assert "d3.min.js" in page2d and '"map": "m"' in page2d and 'href="m2d/m"' in inbox
    req = urllib.request.Request(f"{base}/{t}/api/command", data=json.dumps({"text": "zpět", "map": "m"}).encode(), method="POST")
    assert json.loads(urllib.request.urlopen(req).read())["action"]["type"] == "back"
    serve.set_latest("m")
    assert json.loads(urllib.request.urlopen(f"{base}/{t}/latest").read())["name"] == "m"
    srv.shutdown()


def test_tts_is_cached(monkeypatch):
    calls = []
    monkeypatch.setattr(serve, "_tts_uncached", lambda t: calls.append(t) or b"mp3")
    serve._TTS_CACHE.clear()
    assert serve.tts("Ahoj.") == b"mp3" and serve.tts(" Ahoj. ") == b"mp3" and calls == ["Ahoj."]


# ---------------------------------------------------------------- previews and images

PAGE = """<html><head><title>Ignored</title><meta property="og:title" content="Strana &amp; test">
<meta name="description" content="Popis stránky."><meta property="og:image" content="/img/og.png">
<script>var x = "<p>no</p>";</script><style>p{}</style></head><body><nav><a>Menu</a></nav>
<main><h1>Nadpis</h1><p>První   odstavec
textu.</p><ul><li>Bod jedna</li></ul><pre>kód  zachovat</pre></main><footer>pata</footer></body></html>"""


def test_extract_page_reads_main_text_and_meta():
    p = serve.extract_page(PAGE, "https://ex.org/a/b")
    assert p["title"] == "Strana & test" and p["description"] == "Popis stránky."
    assert p["image"] == "https://ex.org/img/og.png"
    assert p["blocks"][0] == {"h": 1, "t": "Nadpis"}
    texts = [b["t"] for b in p["blocks"]]
    assert "První odstavec textu." in texts and "• Bod jedna" in texts and "kód  zachovat" in texts
    assert not any("Menu" in t or "pata" in t or "no" == t for t in texts)


def test_markdown_blocks_for_readmes():
    b = serve.markdown_blocks("# Titul\n\nText *důležitý* a [odkaz](https://x).\n\n- jedna\n- dvě\n\n```\nkód\n```\n<img src=x>")
    assert b[0] == {"h": 1, "t": "Titul"} and {"h": 0, "t": "Text důležitý a odkaz."} in b
    assert {"h": 0, "t": "• jedna"} in b and {"h": 0, "t": "kód", "pre": True} in b
    t = serve.markdown_blocks("| Část | Kde |\n|---|:--:|\n| Kód | `apps/` |")
    assert t == [{"h": 0, "t": "• Část · Kde"}, {"h": 0, "t": "• Kód · apps/"}]


@pytest.mark.parametrize("url", ["http://127.0.0.1:8765/", "http://localhost/x", "http://[::1]/", "http://169.254.169.254/latest",
                                 "ftp://example.com/", "file:///etc/passwd"])
def test_public_url_guard(url):
    with pytest.raises(ValueError):
        serve.check_public_url(url)


def test_preview_and_image_only_for_urls_in_the_map(tmp_path, monkeypatch):
    pic = tmp_path / "p.png"
    pic.write_bytes(b"\x89PNG\r\n\x1a\nxx")
    core.save("rich", core.build_items([{"id": "a", "title": "A", "url": "https://ex.org/a", "image": "file:" + str(pic)}], title="R"))
    monkeypatch.setattr(serve, "fetch_preview", lambda u: {"url": u, "title": "T", "blocks": []})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), serve.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/{serve.token()}"
    q = lambda u: urllib.parse.quote(u, safe="")
    assert json.loads(urllib.request.urlopen(f"{base}/api/preview?m=rich&u={q('https://ex.org/a')}").read())["title"] == "T"
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(f"{base}/api/preview?m=rich&u={q('https://evil.org/')}")
    assert e.value.code == 403
    r = urllib.request.urlopen(f"{base}/api/img?m=rich&u={q('file:' + str(pic))}")
    assert r.headers["Content-Type"].startswith("image/") and r.read().startswith(b"\x89PNG")
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(f"{base}/api/img?m=rich&u={q('file:/etc/passwd')}")
    assert e.value.code == 403
    srv.shutdown()


def test_pick_by_voice_and_http_selection():
    r = serve.command("označ to", "m", [], "can")
    assert r["action"] == {"type": "selection", "ids": ["can"]} and "vybráno 1" in r["say"]
    assert serve.command("odeber z výběru", "m", [], "can")["action"]["ids"] == []
    assert serve.command("označ", "m", [], None)["action"] is None
    srv = ThreadingHTTPServer(("127.0.0.1", 0), serve.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/{serve.token()}"
    req = urllib.request.Request(f"{base}/api/selection", data=json.dumps({"map": "m", "id": "obd", "on": True}).encode(), method="POST")
    assert json.loads(urllib.request.urlopen(req).read())["ids"] == ["obd"]
    assert json.loads(urllib.request.urlopen(f"{base}/api/selection?m=m").read())["ids"] == ["obd"]
    srv.shutdown()


@pytest.fixture
def api():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), serve.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def get(query):
        url = f"http://127.0.0.1:{srv.server_address[1]}/{serve.token()}/api/rows?{query}"
        try:
            with urllib.request.urlopen(url) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    yield get
    srv.shutdown()
    srv.server_close()


def saved_table(tmp_path):
    f = tmp_path / "o.csv"
    f.write_text("stav,cena\nok,1\nne,2\nok,3\n")
    core.save("t", table.build_table(str(f), ["stav"]))
    return f, core.load("t")["root"]["children"][0]["id"]


def test_rows_of_a_lazy_node(tmp_path, api):
    _, nid = saved_table(tmp_path)
    code, body = api(f"m=t&id={urllib.parse.quote(nid)}")
    assert code == 200 and [c["title"] for c in body["children"]] == ["ok", "ok"]
    code, body = api(f"m=t&id={urllib.parse.quote(nid + '@1')}")
    assert code == 200 and [c["id"] for c in body["children"]] == [f"{nid}#3"]


def test_rows_query_cannot_name_a_path_or_a_filter(tmp_path, api):
    _, nid = saved_table(tmp_path)
    other = tmp_path / "secret.csv"
    other.write_text("stav,cena\nok,SECRET\n")
    q = f"m=t&id={urllib.parse.quote(nid)}"
    extra = urllib.parse.urlencode({"path": str(other), "file": str(other), "where": '[["stav","ne"]]', "limit": "1"})
    assert api(f"{q}&{extra}") == api(q)


def test_rows_not_found(tmp_path, api):
    f, nid = saved_table(tmp_path)
    for query in (f"m=nope&id={nid}", "m=../x&id=t:1", "m=t&id=t:99", "m=t"):
        code, body = api(query)
        assert code == 404 and body["error"] in ("mapa neexistuje", "uzel v mapě není"), query
    f.unlink()
    code, body = api(f"m=t&id={nid}")
    assert (code, body) == (404, {"error": "soubor už neexistuje"})


def test_rows_refused(tmp_path, api):
    f, nid = saved_table(tmp_path)
    core.save("g", graph.build_graph(edges=[["a", "b"]]))
    for query, error in (("m=m&id=can", "tahle mapa není tabulka"), ("m=g&id=a", "tahle mapa není tabulka"),
                         ("m=t&id=root", "tady nejsou žádné řádky")):
        assert api(query) == (422, {"error": error}), query
    changed = (422, {"error": "soubor se změnil, postav mapu znovu"})
    f.write_text("stav,cena\njiné,1\n")
    assert api(f"m=t&id={nid}") == changed
    f.write_text("tajne@example.com,cena\nok,1\n")  # the grouping column is gone; the new header is not echoed
    assert api(f"m=t&id={nid}") == changed
    f.write_bytes(b"\0\1\2")
    assert api(f"m=t&id={nid}") == changed


@pytest.mark.parametrize("error,answer", [
    (PermissionError("denied /x"), (404, {"error": "soubor nejde přečíst"})),
    (KeyError("tajne"), (500, {"error": "řádky se nepodařilo načíst"})),
])
def test_rows_unexpected_failures_are_answered(tmp_path, api, monkeypatch, error, answer):
    _, nid = saved_table(tmp_path)

    def fail(*a, **kw):
        raise error

    monkeypatch.setattr(serve.table, "rows", fail)
    assert api(f"m=t&id={nid}") == answer


def test_rows_dropped_connection_gets_no_second_response(tmp_path):
    _, nid = saved_table(tmp_path)
    handler = serve.Handler.__new__(serve.Handler)
    handler.path = f"/token/api/rows?m=t&id={nid}"
    sent = []

    def dropped(body, code=200):
        sent.append(code)
        raise BrokenPipeError

    handler._json = dropped
    with pytest.raises(BrokenPipeError):
        handler._rows()
    assert sent == [200]


def test_voice_open_of_a_lazy_group_asks_the_page_to_open_it(tmp_path):
    _, nid = saved_table(tmp_path)
    assert serve.command("otevři ok", "t", [], None)["action"] == {"type": "goto", "path": [nid], "open": True}


def test_default_http_port_leaves_8791_to_android_assistant():
    # android-assistant's mcp/remote.py listens on 127.0.0.1:8791 on the same phone
    env = {k: v for k, v in os.environ.items() if not k.startswith("MAP3D_")}
    out = subprocess.run([sys.executable, "-c", "from map3d import serve; print(serve.HTTP_PORT, serve.HTTPS_PORT)"],
                         env=env, cwd=core.ROOT, capture_output=True, text=True, check=True).stdout.split()
    assert out == ["8793", "8792"]


@pytest.mark.parametrize("bind,ips", [("0.0.0.0", ["10.0.0.5", "100.64.0.2"]), ("127.0.0.1", []), ("localhost", []), ("10.0.0.5", ["10.0.0.5"])])
def test_urls_only_name_addresses_the_server_listens_on(monkeypatch, tmp_path, bind, ips):
    monkeypatch.setattr(core, "STORE", tmp_path)
    monkeypatch.setattr(serve, "BIND", bind)
    monkeypatch.setattr(serve, "lan_ips", lambda: ["10.0.0.5", "100.64.0.2"])
    u = serve.urls("m")
    assert [x.split("/")[2].split(":")[0] for x in u["network"]] == ips and len(u["inbox"]) == len(ips)
