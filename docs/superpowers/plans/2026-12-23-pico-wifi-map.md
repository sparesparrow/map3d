# Pico Wi-Fi coverage map: plan

Goal: a standalone Godot 4.6.3 app for PICO 4 Ultra. Walk the room; a coloured point marks the
connected network's signal where you were. Passthrough on. No phone or computer at run time.

Spec: the design doc "Návrh: 3D mapa Wi-Fi v Picu", variant C (chosen 2026-12-23).

Tasks (each test-first, headless):
1. `scripts/coverage.gd`: grid cells, averaging, colour scale. `tests/coverage_test.gd`.
2. `scripts/wifi_reader.gd`: `WifiInfo` via AndroidRuntime; `normalize(rssi, ssid, freq)`. `tests/wifi_reader_test.gd`.
3. `scripts/main.gd`: XR + passthrough, sampling, points, HUD, A hide/show, hold B clear,
   clear on recentre. `tests/app_test.gd` with a fake reader.
4. Export preset, CI workflow that builds the debug APK.

Not in v1: other networks (Android limits app scans to 4 per 2 minutes), saving or anchoring the map.
