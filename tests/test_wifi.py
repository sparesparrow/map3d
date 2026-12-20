import json, threading, urllib.request
from http.server import ThreadingHTTPServer
import pytest
from map3d import core, serve, wifi

SCAN = """    BSSID              Frequency      RSSI           Age(sec)     SSID                                 Flags
  aa:63:7d:9a:d3:d2       5180    -28(0:-28/1:-44)     1,953    Prospects                         [WPA2-PSK-CCMP][RSN-PSK-CCMP][ESS]
  9e:53:22:7e:30:53       5240    -84(0:-86/1:-89)   479,750                                      [WPA-PSK-CCMP][ESS]
  5a:64:30:3f:93:3b       2442    -27(0:-30/1:-30)     0,440    MIA                               [ESS]
"""
STATUS = """Wifi is enabled
==== Primary ClientModeManager instance ====
Wifi is connected to "MIA"
WifiInfo: SSID: **IA", BSSID: 5a:64:30:**:**:3b, RSSI: -43, Link speed: 286Mbps, Tx Link speed: 286Mbps, Frequency: 2442MHz, Net ID: 0
"""


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "STORE", tmp_path / "store")


def test_parse_android_scan_and_link():
    rows = wifi.parse_scan_results(SCAN)
    assert [r["bssid"] for r in rows] == ["aa:63:7d:9a:d3:d2", "9e:53:22:7e:30:53", "5a:64:30:3f:93:3b"]
    assert rows[0] == {"bssid": "aa:63:7d:9a:d3:d2", "freq": 5180, "rssi": -28, "ssid": "Prospects", "chains": [-28, -44],
                       "age": 1.953, "secure": True}
    assert rows[1]["ssid"] == "" and rows[1]["age"] == 479.75 and rows[2]["secure"] is False
    assert wifi.parse_link(STATUS) == {"ssid": "MIA", "rssi": -43, "freq": 2442, "speed": 286}
    assert wifi.parse_link("Wifi is enabled\nWifi is disconnected") is None
    assert [wifi.band(f) for f in (2442, 5180, 5955)] == ["2.4 GHz", "5 GHz", "6 GHz"]


@pytest.mark.parametrize("with_detector", [True, False])
def test_motion_scores_variance_against_threshold(monkeypatch, with_detector):
    if not with_detector:
        monkeypatch.setattr(wifi, "motion_detector", lambda: None)
    elif wifi.motion_detector() is None:
        pytest.skip("sparetools-wifi-sensing (or numpy) not on this machine")
    m = wifi.Motion()
    assert ("MotionDetector" in m.source) is with_detector
    for v in (-50, -50, -51, -50):
        m.add("still", v)
    assert m.result("still")["variance"] is None  # under MIN_SAMPLES
    m.add("still", -50)
    still = m.result("still")
    assert still["motion"] is False and still["score"] < 0.2
    for v in (-40, -55, -38, -60, -42, -58):
        m.add("busy", v)
    busy = m.result("busy")
    assert busy["motion"] is True and busy["score"] == 1.0


class FakeRadio:
    name = "fake:radio"

    def link(self):
        return wifi.parse_link(STATUS)

    def scan(self):
        return wifi.parse_scan_results(SCAN)


def fake_sampler(n=6):
    s = wifi.WifiSampler("fake")
    s.radio = FakeRadio()
    for i in range(n):
        s._take_scan(s.radio.scan(), 1000.0 + i * 10)
        s.motion.add("link", -43 - (i % 2) * 8)
        s.link_series.append(-43)
    s.link = s.radio.link()
    return s


def test_sampler_snapshot_drops_stale_rows_and_finds_the_link():
    snap = fake_sampler().snapshot()
    assert [a["ssid"] for a in snap["aps"]] == ["MIA", "Prospects"]  # the 479 s old row never counts
    mia = snap["aps"][0]
    assert mia["link"] is True and mia["samples"] == 6 and mia["band"] == "2.4 GHz"
    assert snap["link"]["motion"] is True and snap["link"]["series"] == [-43] * 6
    json.dumps(snap)  # numpy floats from MotionDetector must not leak into the API


def test_build_wifi_is_an_ordinary_map():
    data = wifi.build_wifi(fake_sampler().snapshot())
    res = core.save("wifi", data)
    assert res["leaves"] == 2 and {g["title"] for g in data["root"]["children"]} == {"2.4 GHz", "5 GHz"}
    mia = next(c for g in data["root"]["children"] for c in g["children"] if c["title"] == "MIA")
    assert mia["tag"] == "link" and mia["status"] == "still" and ["RSSI", "-27 dBm"] in mia["fields"]
    assert "POHYB" in data["subtitle"]


def test_http_serves_live_wifi_page_and_api(monkeypatch):
    s = fake_sampler()
    monkeypatch.setattr(wifi, "sampler", lambda source=None: s)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), serve.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/{serve.token()}"
    page = urllib.request.urlopen(base + "/wifi").read().decode()
    assert "api/wifi" in page and '"source": "fake:radio"' in page and "__MAP3D" not in page
    api = json.loads(urllib.request.urlopen(base + "/api/wifi").read())
    assert api["source"] == "fake:radio" and api["aps"][0]["ssid"] == "MIA"
    assert 'href="wifi"' in urllib.request.urlopen(base + "/").read().decode()
    srv.shutdown()
