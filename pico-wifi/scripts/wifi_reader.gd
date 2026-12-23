class_name WifiReader
extends RefCounted
## The headset's own connection, from Android's WifiManager (AndroidRuntime). Off Android: not connected.

var _manager: Object


func read() -> Dictionary:
	if not Engine.has_singleton("AndroidRuntime"):
		return normalize(-127, "", 0)
	if _manager == null:
		var context = Engine.get_singleton("AndroidRuntime").getApplicationContext()
		_manager = context.getSystemService("wifi")
	var info = _manager.getConnectionInfo() if _manager else null
	if info == null:
		return normalize(-127, "", 0)
	return normalize(info.getRssi(), str(info.getSSID()), info.getFrequency())


## -127 is Android's "no connection"; the name is quoted, or "<unknown ssid>" without the location permission.
static func normalize(rssi: int, ssid: String, freq: int) -> Dictionary:
	var name := "" if ssid == "<unknown ssid>" else ssid.trim_prefix("\"").trim_suffix("\"")
	var band := "6 GHz" if freq >= 5925 else "5 GHz" if freq >= 4900 else "2,4 GHz"
	return {"ok": rssi > -127 and rssi < 0, "rssi": rssi, "ssid": name, "band": band}
