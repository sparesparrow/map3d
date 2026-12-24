class_name NfcFeed
extends RefCounted
## NFC events from the phone app (nfc-phone/), one ASCII JSON object per UDP packet. The headset has no NFC.
## Anyone on the network can send here, so everything that does not fit exactly is dropped.

const PORT := 47800
const MAX_PACKET := 512
const MAX_PER_POLL := 4
const OPS := ["read", "write", "error"]

var _udp := PacketPeerUDP.new()


func listen() -> bool:
	return _udp.bind(PORT) == OK


func poll() -> Array[Dictionary]:
	var events: Array[Dictionary] = []
	var seen := 0
	while _udp.is_bound() and seen < MAX_PER_POLL and _udp.get_available_packet_count() > 0:
		seen += 1
		var event := parse(_udp.get_packet())
		if event:
			events.append(event)
	return events


## The headset's own address on the home network, to type into the phone. Empty without one.
static func address() -> String:
	for a in IP.get_local_addresses():
		if a.begins_with("192.168.") or a.begins_with("10.") or (a.begins_with("172.") and a.get_slice(".", 1).to_int() in range(16, 32)):
			return a
	return ""


static func parse(packet: PackedByteArray) -> Dictionary:
	if packet.is_empty() or packet.size() > MAX_PACKET:
		return {}
	for b in packet:
		if b < 0x20 or b > 0x7e:
			return {}
	var json := JSON.new()
	if json.parse(packet.get_string_from_ascii()) != OK or not json.data is Dictionary:
		return {}
	var d: Dictionary = json.data
	var op = d.get("op")
	var tag = d.get("tag")
	var id = d.get("id", "")
	var bytes = d.get("bytes", 0.0)
	if not (d.get("v") is float and d.v == 1.0 and op is String and op in OPS):
		return {}
	if not (tag is String and tag.length() in range(1, 41)):
		return {}
	if not (id is String and (id == "" or (id.length() == 4 and id.is_valid_hex_number()))):
		return {}
	if not ((bytes is float or bytes is int) and bytes >= 0 and bytes <= 100000):
		return {}
	return {"op": op, "tag": tag, "id": id, "bytes": int(bytes)}
