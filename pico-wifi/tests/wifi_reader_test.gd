extends SceneTree
## godot --headless --xr-mode off --path . -s res://tests/wifi_reader_test.gd

var fails := 0


func check(ok: bool, what: String) -> void:
	if not ok:
		fails += 1
		push_error("FAIL " + what)


func _init() -> void:
	var r := WifiReader.normalize(-55, "\"Doma\"", 5180)
	check(r.ok and r.rssi == -55 and r.ssid == "Doma" and r.band == "5 GHz", "connected")
	check(WifiReader.normalize(-55, "<unknown ssid>", 2412).ssid == "", "hidden name is empty")
	check(WifiReader.normalize(-55, "<unknown ssid>", 2412).band == "2,4 GHz", "2.4")
	check(WifiReader.normalize(-55, "x", 5975).band == "6 GHz", "6")
	check(not WifiReader.normalize(-127, "<unknown ssid>", -1).ok, "not connected")
	check(not WifiReader.normalize(0, "x", 2412).ok, "nonsense level")
	var none := WifiReader.new().read()
	check(not none.ok, "off Android there is no radio")
	print("wifi_reader_test fails=%d" % fails)
	quit(1 if fails else 0)
