extends SceneTree
## The whole app without a headset, with a fake radio and a walking camera.
##   godot --headless --xr-mode off --path . -s res://tests/app_test.gd

class FakeRadio:
	extends WifiReader
	var connected := true
	var level := -50

	func read() -> Dictionary:
		return normalize(level if connected else -127, "\"Doma\"", 5180)


var fails := 0
var main
var radio := FakeRadio.new()


func check(ok: bool, what: String) -> void:
	if not ok:
		fails += 1
		push_error("FAIL " + what)


func _init() -> void:
	main = load("res://main.tscn").instantiate()
	main.radio = radio
	root.add_child(main)
	_run.call_deferred()


func _walk(x: float) -> void:
	main.camera.position = Vector3(x, 1.6, 0)
	main.sample()


func _run() -> void:
	main.set_process(false)
	_walk(0.0)
	radio.level = -80
	_walk(2.0)
	check(main.points.multimesh.visible_instance_count == 2, "two places, two points")
	check("Doma" in main.hud.text and "-80 dBm" in main.hud.text, "hud shows network and level")
	_walk(2.01)
	check(main.points.multimesh.visible_instance_count == 2, "same place reuses its point")
	radio.connected = false
	_walk(4.0)
	check(main.points.multimesh.visible_instance_count == 2, "no point without a connection")
	check("není připojené" in main.hud.text, "hud says disconnected")
	main.on_button("ax_button")
	check(not main.points.visible, "A hides")
	main.on_button("ax_button")
	check(main.points.visible, "A shows")
	main.on_button("by_button")
	main.hold_clear(0.5)
	main.on_button_released("by_button")
	main.hold_clear(1.0)
	check(main.points.multimesh.visible_instance_count == 2, "short B press keeps the map")
	main.on_button("by_button")
	main.hold_clear(1.2)
	await process_frame
	check(main.points.multimesh.visible_instance_count == 0 and main.coverage.size() == 0, "held B clears")
	# In the headset nothing is marked until the head is really tracked, or a false point lands at the start.
	main.xr_active = true
	main.sample()
	check(main.coverage.size() == 0, "no point before the headset has a pose")
	var head := XRPositionalTracker.new()
	head.type = XRServer.TRACKER_HEAD
	head.name = &"head"
	XRServer.add_tracker(head)
	head.set_pose(&"default", Transform3D(), Vector3.ZERO, Vector3.ZERO, XRPose.XR_TRACKING_CONFIDENCE_NONE)
	main.sample()
	check(main.coverage.size() == 0, "no point while tracking is lost")
	head.set_pose(&"default", Transform3D(), Vector3.ZERO, Vector3.ZERO, XRPose.XR_TRACKING_CONFIDENCE_HIGH)
	main.sample()
	check(main.coverage.size() == 0, "no point while disconnected, even when tracked")
	radio.connected = true
	main.sample()
	check(main.coverage.size() == 1, "tracked and connected marks a point")
	XRServer.remove_tracker(head)
	print("app_test fails=%d" % fails)
	quit(1 if fails else 0)
