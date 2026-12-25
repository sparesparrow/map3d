extends SceneTree
## godot --headless --xr-mode off --path . -s res://tests/nfc_feed_test.gd

var fails := 0


func check(ok: bool, what: String) -> void:
	if not ok:
		fails += 1
		push_error("FAIL " + what)


func _parse(text: String) -> Dictionary:
	return NfcFeed.parse(text.to_utf8_buffer())


func _init() -> void:
	var good := _parse('{"v":1,"op":"read","tag":"MIFARE Classic 1K","id":"3F2A","bytes":752}')
	check(good == {"op": "read", "tag": "MIFARE Classic 1K", "id": "3F2A", "bytes": 752}, "good message")
	check(_parse('{"v":1,"op":"write","tag":"NTAG"}') == {"op": "write", "tag": "NTAG", "id": "", "bytes": 0}, "id and bytes optional")
	check(_parse('{"v":2,"op":"read","tag":"x"}').is_empty(), "other version")
	check(_parse('{"v":1,"op":"format","tag":"x"}').is_empty(), "unknown op")
	check(_parse('{"v":1,"op":7,"tag":"x"}').is_empty(), "op of a wrong type")
	check(_parse('{"v":1,"op":"read","tag":["x"]}').is_empty(), "tag of a wrong type")
	check(_parse('{"v":1,"op":"read","tag":"%s"}' % "x".repeat(41)).is_empty(), "tag too long")
	check(_parse('{"v":1,"op":"read","tag":"x","id":"04AABBCCDD"}').is_empty(), "a full tag number is refused")
	check(_parse('{"v":1,"op":"read","tag":"x","bytes":-5}').is_empty(), "negative size")
	check(_parse("[1,2]").is_empty() and _parse("not json").is_empty() and _parse("").is_empty(), "not an object")
	check(NfcFeed.parse(PackedByteArray([0xff, 0xfe, 0x00])).is_empty(), "binary noise")
	check(_parse('{"v":1,"op":"read","tag":"x"%s}' % " ".repeat(600)).is_empty(), "packet too big")

	var feed := NfcFeed.new()
	check(feed.listen(), "listens")
	var phone := PacketPeerUDP.new()
	phone.set_dest_address("127.0.0.1", NfcFeed.PORT)
	phone.put_packet("noise".to_utf8_buffer())
	phone.put_packet('{"v":1,"op":"read","tag":"NTAG"}'.to_utf8_buffer())
	OS.delay_msec(50)
	var got := feed.poll()
	check(got.size() == 1 and got[0].tag == "NTAG", "a real packet arrives, noise is dropped")
	for i in 100:
		phone.put_packet('{"v":1,"op":"read","tag":"NTAG"}'.to_utf8_buffer())
	OS.delay_msec(50)
	check(feed.poll().size() <= NfcFeed.MAX_PER_POLL, "a flood is limited per frame")
	print("nfc_feed_test fails=%d" % fails)
	quit(1 if fails else 0)
