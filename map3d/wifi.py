"""map3d wifi: live Wi-Fi signal and through-wall motion as a map3d data source.

Readings come from a radio, one of:
  adb:SERIAL      an Android device's own Wi-Fi (`cmd wifi`), e.g. the PICO 4 Ultra itself: the headset is the antenna
  iwlist:IFACE    a Linux Wi-Fi interface, parsed by sparetools WiFiScanner
Motion is the RSSI variance per access point, scored by sparetools MotionDetector; the connected link is sampled
every second, so it is the most sensitive "something moved between me and the router" signal. The sparetools
package has no CSI collector yet (its csi_processor module is missing), so every score here is RSSI-based.

The sparetools-wifi-sensing package (MAP3D_WIFI_SENSING) is imported, never copied. Without it (or numpy)
a plain variance with the same threshold rule is used and `motion_source` says so.

  snapshot = sampler().snapshot()     # live: started once per process, used by map3d.serve (/wifi, /api/wifi)
  data = build_wifi(snapshot)         # the same readings as an ordinary map3d tree (band > access point)
"""
from __future__ import annotations

import importlib.util
import os
import re
import statistics
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path

from . import core

SENSING = Path(os.environ.get("MAP3D_WIFI_SENSING",
                              Path.home() / "projects/sparetools/packages/wifi/sparetools-wifi-sensing"))
LINK_PERIOD = float(os.environ.get("MAP3D_WIFI_LINK_PERIOD", 1.0))
SCAN_PERIOD = float(os.environ.get("MAP3D_WIFI_SCAN_PERIOD", 6.0))
VARIANCE_THRESHOLD = float(os.environ.get("MAP3D_WIFI_THRESHOLD", 6.0))  # dBm²; still air is ~0.5–2
ENGINE = core.ROOT / "engine" / "wifi3d.html"
HISTORY = 30
MIN_SAMPLES = 5
PICO_MODELS = ("A9210", "A8150", "A8110")  # PICO 4 Ultra, PICO 4, Neo 3


# ---------------------------------------------------------------- sparetools-wifi-sensing (imported, not copied)

def _load(module: str, rel: str):
    """Import one file of the sparetools package by path: its package __init__ imports modules that do not exist."""
    if module in sys.modules:
        return sys.modules[module]
    path = SENSING / rel
    if not path.exists():
        return None
    try:
        spec = importlib.util.spec_from_file_location(module, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except Exception:  # noqa: BLE001 - missing numpy or a broken checkout: fall back
        return None
    sys.modules[module] = mod
    return mod


def motion_detector():
    """sparetools MotionDetector tuned for per-second RSSI, or None."""
    mod = _load("sparetools_wifi_motion_detector", "src/core/motion_detector.py")
    if mod is None:
        return None
    return mod.MotionDetector(history_size=HISTORY, variance_threshold=VARIANCE_THRESHOLD, min_samples=MIN_SAMPLES)


# ---------------------------------------------------------------- radios

def band(freq_mhz: float) -> str:
    return "6 GHz" if freq_mhz >= 5925 else "5 GHz" if freq_mhz >= 4900 else "2.4 GHz"


SCAN_ROW = re.compile(r"^\s*([0-9a-f]{2}(?::[0-9a-f]{2}){5})\s+(\d+)\s+(-?\d+)(?:\(([^)]*)\))?\s+([\d,.]+)\s+(.*?)\s*(\[.*)?$", re.I)


def parse_scan_results(text: str) -> list[dict]:
    """`cmd wifi list-scan-results`: BSSID, frequency, RSSI (per chain), age in s (decimal comma), SSID, flags."""
    out = []
    for line in text.splitlines():
        m = SCAN_ROW.match(line)
        if not m:
            continue
        bssid, freq, rssi, chains, age, ssid, flags = m.groups()
        out.append({"bssid": bssid.lower(), "freq": int(freq), "rssi": int(rssi), "ssid": ssid.strip(),
                    "chains": [int(c) for c in re.findall(r":(-?\d+)", chains or "")],
                    "age": float(age.replace(",", ".")), "secure": bool(flags and ("WPA" in flags or "SAE" in flags))})
    return out


def parse_link(text: str) -> dict | None:
    """`cmd wifi status`: the connected AP. SSID and BSSID are partly masked by Android, the RSSI is not."""
    if "Wifi is connected" not in text:
        return None
    m = re.search(r"RSSI: (-?\d+)", text)
    if not m:
        return None
    ssid = re.search(r'Wifi is connected to "([^"]*)"', text)
    freq = re.search(r"Frequency: (\d+)MHz", text)
    speed = re.search(r"Link speed: (\d+)Mbps", text)
    return {"ssid": ssid.group(1) if ssid else "", "rssi": int(m.group(1)), "freq": int(freq.group(1)) if freq else 0,
            "speed": int(speed.group(1)) if speed else None}


class AdbRadio:
    """An Android device's Wi-Fi over adb. Scans are requested, not waited for: the next read picks them up."""

    def __init__(self, serial: str):
        self.serial, self.name = serial, f"adb:{serial}"

    def _sh(self, cmd: str, timeout: float = 10) -> str:
        r = subprocess.run(["adb", "-s", self.serial, "shell", cmd], capture_output=True, text=True, timeout=timeout)
        return r.stdout

    def link(self) -> dict | None:
        return parse_link(self._sh("cmd wifi status"))

    def scan(self) -> list[dict]:
        out = self._sh("cmd wifi list-scan-results")
        self._sh("cmd wifi start-scan")
        return parse_scan_results(out)


class IwlistRadio:
    """A local interface through sparetools WiFiScanner (`iwlist IFACE scan`; fresh scans need root)."""

    def __init__(self, interface: str):
        self.name = f"iwlist:{interface}"
        mod = _load("sparetools_wifi_scanner", "src/tools/wifi_scanner.py")
        if mod is None:
            raise RuntimeError(f"sparetools WiFiScanner not found under {SENSING}")
        self.scanner = mod.WiFiScanner(interface=interface, motion_detection=False)

    def link(self) -> dict | None:
        return None

    def scan(self) -> list[dict]:
        out = []
        for mac, n in self.scanner.scan_networks().items():
            if "signal_level" in n:
                out.append({"bssid": mac.lower(), "freq": int(n.get("frequency", 0) * 1000), "rssi": n["signal_level"],
                            "ssid": n.get("essid", ""), "chains": [], "age": 0.0, "secure": n.get("encrypted", False)})
        return out


def wireless_interfaces() -> list[str]:
    return sorted(p.parent.name for p in Path("/sys/class/net").glob("*/wireless"))


def adb_devices() -> list[tuple[str, str]]:
    try:
        out = subprocess.run(["adb", "devices", "-l"], capture_output=True, text=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    found = []
    for line in out.splitlines()[1:]:
        m = re.match(r"^(\S+)\s+device\b.*?model:(\S+)", line)
        if m:
            found.append((m.group(1), m.group(2)))
    return found


def pick_radio(source: str = "auto"):
    """'auto': a local Wi-Fi interface, else a PICO on adb, else any adb device."""
    if source.startswith("adb:"):
        return AdbRadio(source[4:])
    if source.startswith("iwlist:"):
        return IwlistRadio(source[7:])
    if source != "auto":
        raise ValueError(f"wifi source must be auto, adb:SERIAL or iwlist:IFACE, not {source!r}")
    ifaces = wireless_interfaces()
    if ifaces:
        return IwlistRadio(ifaces[0])
    devs = adb_devices()
    devs.sort(key=lambda d: d[1] not in PICO_MODELS)
    if devs:
        return AdbRadio(devs[0][0])
    raise RuntimeError("no Wi-Fi radio: this PC has no wireless interface and no Android device is on adb")


# ---------------------------------------------------------------- motion

class Motion:
    """RSSI history per key and a 0..1 score; MotionDetector decides, the score is variance / threshold."""

    def __init__(self):
        self.detector = motion_detector()
        self.source = ("rssi-variance · sparetools MotionDetector" if self.detector
                       else "rssi-variance · map3d fallback (sparetools-wifi-sensing or numpy missing)")
        self.history: dict[str, deque] = {}

    def add(self, key: str, rssi: float) -> None:
        self.history.setdefault(key, deque(maxlen=HISTORY)).append(rssi)
        if self.detector:
            self.detector.update_signal(key, rssi)

    def result(self, key: str) -> dict:
        h = list(self.history.get(key) or [])
        if len(h) < MIN_SAMPLES:
            return {"samples": len(h), "variance": None, "score": 0.0, "motion": False}
        if self.detector:
            r = self.detector.analyze_signal_fluctuations(key).get(key) or {}
            var, moving = float(r.get("variance", 0.0)), bool(r.get("motion_detected", False))
        else:
            var = statistics.pvariance(h)
            moving = var > VARIANCE_THRESHOLD
        return {"samples": len(h), "variance": round(var, 2), "score": round(min(1.0, var / VARIANCE_THRESHOLD), 3),
                "motion": moving}


# ---------------------------------------------------------------- sampler

class WifiSampler(threading.Thread):
    """Reads the link every LINK_PERIOD s and the scan list every SCAN_PERIOD s; snapshot() is thread-safe."""

    def __init__(self, source: str = "auto"):
        super().__init__(daemon=True, name="map3d-wifi")
        self.source, self.radio, self.error = source, None, None
        self.motion = Motion()
        self.lock = threading.Lock()
        self.aps: dict[str, dict] = {}
        self.seen_at: dict[str, float] = {}  # bssid → when the radio last measured it (dedupes stale scan rows)
        self.link: dict | None = None
        self.link_series: deque = deque(maxlen=60)
        self.updated = 0.0

    def run(self):
        next_scan = 0.0
        while True:
            try:
                if self.radio is None:
                    self.radio = pick_radio(self.source)
                now = time.time()
                link = self.radio.link()
                if now >= next_scan:
                    self._take_scan(self.radio.scan(), now)
                    next_scan = now + SCAN_PERIOD
                with self.lock:
                    if link:
                        self.motion.add("link", link["rssi"])
                        self.link_series.append(link["rssi"])
                    self.link, self.updated, self.error = link, time.time(), None
            except Exception as e:  # noqa: BLE001 - adb drops, iwlist without root: report and retry
                with self.lock:
                    self.error = f"{type(e).__name__}: {str(e)[:200]}"
                self.radio = None  # picked again on the next round (the device may have reconnected)
                time.sleep(3)
            time.sleep(LINK_PERIOD)

    def _take_scan(self, rows: list[dict], now: float) -> None:
        with self.lock:
            for r in rows:
                measured = now - r["age"]
                if r["age"] > 4 * SCAN_PERIOD or measured <= self.seen_at.get(r["bssid"], 0) + 0.5:
                    continue
                self.seen_at[r["bssid"]] = measured
                self.aps[r["bssid"]] = r
                self.motion.add(r["bssid"], r["rssi"])
            for b in [b for b, r in self.aps.items() if now - self.seen_at.get(b, 0) > 120]:
                self.aps.pop(b)

    def snapshot(self) -> dict:
        with self.lock:
            link = None
            if self.link:
                link = {**self.link, "band": band(self.link["freq"]), "series": list(self.link_series), **self.motion.result("link")}
            linked = _link_bssid(link, self.aps.values())
            aps = [{**r, "band": band(r["freq"]), "link": r["bssid"] == linked, **self.motion.result(r["bssid"])}
                   for r in sorted(self.aps.values(), key=lambda r: -r["rssi"])]
            return {"title": "Wi-Fi signál a pohyb", "source": self.radio.name if self.radio else self.source,
                    "motion_source": self.motion.source, "threshold": VARIANCE_THRESHOLD, "updated": self.updated,
                    "error": self.error, "link": link, "aps": aps}


def _link_bssid(link: dict | None, aps) -> str | None:
    """Android masks the connected BSSID; match the scan row by SSID and frequency instead."""
    if not link:
        return None
    best = [r for r in aps if r["ssid"] == link["ssid"] and r["freq"] == link["freq"]]
    return max(best, key=lambda r: r["rssi"])["bssid"] if best else None


_SAMPLER: WifiSampler | None = None
_SAMPLER_LOCK = threading.Lock()


def sampler(source: str | None = None) -> WifiSampler:
    """The process-wide sampler, started on first use (MAP3D_WIFI_SOURCE or 'auto')."""
    global _SAMPLER
    with _SAMPLER_LOCK:
        if _SAMPLER is None:
            _SAMPLER = WifiSampler(source or os.environ.get("MAP3D_WIFI_SOURCE", "auto"))
            _SAMPLER.start()
        return _SAMPLER


# ---------------------------------------------------------------- as an ordinary map

def build_wifi(snapshot: dict) -> dict:
    """Band > access point tree: status motion/still/warming, the connected AP tagged 'link'."""
    items = []
    for ap in snapshot.get("aps") or []:
        status = "motion" if ap["motion"] else "still" if ap.get("variance") is not None else "warming"
        items.append({"id": "ap-" + ap["bssid"].replace(":", ""), "title": ap["ssid"] or "<skrytá síť>", "group": ap["band"],
                      "status": status, "tag": "link" if ap.get("link") else None,
                      "body": f"{ap['rssi']} dBm · {ap['freq']} MHz",
                      "fields": {"BSSID": ap["bssid"], "RSSI": f"{ap['rssi']} dBm", "Antény": " / ".join(f"{c} dBm" for c in ap["chains"]),
                                 "Rozptyl": ap.get("variance"), "Vzorků": ap["samples"], "Zabezpečeno": "ano" if ap["secure"] else "ne"}})
    link = snapshot.get("link")
    sub = f"{snapshot.get('source')} · {snapshot.get('motion_source')}"
    if link:
        sub += f" · připojeno {link['ssid']} {link['rssi']} dBm" + (" · POHYB" if link["motion"] else "")
    return core.build_items(items, title=snapshot.get("title") or "Wi-Fi", subtitle=sub,
                            statuses={"motion": {"label": "Pohyb (rozptyl RSSI)", "color": "#f2b705"},
                                      "still": {"label": "Klid", "color": "#4ade80"},
                                      "warming": {"label": "Málo vzorků", "color": "#a39b86", "dashed": True}},
                            tags={"link": {"label": "Připojeno", "color": "#60a5fa"}})


def collect(source: str = "auto", seconds: float = 20.0) -> dict:
    """Sample for a while and return the snapshot (for the CLI's one-shot `wifi` map)."""
    s = sampler(source)
    time.sleep(seconds)
    return s.snapshot()
