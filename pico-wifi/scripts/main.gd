extends Node3D
## Walk the room: every half second the signal is read and a point is left below the headset.
## A/X hides or shows the points, holding B/Y for a second clears them.

const PERIOD := 0.5       # s between readings
const BELOW := 0.4        # m under the eyes, so points do not block the view
const HOLD := 1.0         # s of B/Y before the map is cleared
const MAX_POINTS := 4000
const MAX_NFC := 12       # older NFC marks go first
const NFC_WORDS := {"read": "čtení", "write": "zápis", "error": "chyba"}
const NFC_COLORS := {"read": Color(0.2, 0.8, 1.0), "write": Color(1.0, 0.6, 0.1), "error": Color(1.0, 0.2, 0.2)}

var radio := WifiReader.new()
var coverage := Coverage.new()
var camera: XRCamera3D
var points := MultiMeshInstance3D.new()    # one draw call however long the walk
var hud := Label3D.new()
var xr_active := false
var feed := NfcFeed.new()
var nfc := Node3D.new()

var _index := {}          # cell key -> instance in points.multimesh
var _since := 0.0
var _held := -1.0         # seconds B/Y has been down, -1 = up
var _changes: Array[int] = []    # ms when the level changed: how often the headset really refreshes it
var _last_rssi := 0
var _nfc_ready := false


func _ready() -> void:
	var origin := XROrigin3D.new()
	add_child(origin)
	camera = XRCamera3D.new()
	camera.position = Vector3(0, 1.6, 0)
	origin.add_child(camera)
	for i in 2:
		var hand := XRController3D.new()
		hand.tracker = "left_hand" if i == 0 else "right_hand"
		hand.button_pressed.connect(on_button)
		hand.button_released.connect(on_button_released)
		origin.add_child(hand)
	_init_points()
	origin.add_child(points)
	origin.add_child(nfc)
	hud.position = Vector3(0, -0.28, -1.0)    # low in front of the eyes
	hud.pixel_size = 0.001
	hud.font_size = 36
	hud.outline_size = 10
	hud.no_depth_test = true
	camera.add_child(hud)
	_init_xr()
	OS.request_permissions()    # location, only so Android tells the network's name
	_nfc_ready = feed.listen()
	sample()


func _init_points() -> void:
	var material := StandardMaterial3D.new()
	material.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	material.vertex_color_use_as_albedo = true
	material.vertex_color_is_srgb = true
	var mesh := SphereMesh.new()
	mesh.radius = 0.04
	mesh.height = 0.08
	mesh.radial_segments = 16    # the default 64 x 32 is thousands of triangles per point
	mesh.rings = 8
	mesh.material = material
	var multimesh := MultiMesh.new()
	multimesh.transform_format = MultiMesh.TRANSFORM_3D
	multimesh.use_colors = true
	multimesh.mesh = mesh
	multimesh.instance_count = MAX_POINTS
	multimesh.visible_instance_count = 0
	points.multimesh = multimesh


func _init_xr() -> void:
	var xr := XRServer.find_interface("OpenXR") as OpenXRInterface
	if not (xr and xr.is_initialized()):
		push_warning("OpenXR not initialised; running without a headset")
		return
	xr_active = true
	get_viewport().use_xr = true
	get_viewport().transparent_bg = true
	DisplayServer.window_set_vsync_mode(DisplayServer.VSYNC_DISABLED)
	# Passthrough: the room shows wherever nothing is drawn.
	if XRInterface.XR_ENV_BLEND_MODE_ALPHA_BLEND in xr.get_supported_environment_blend_modes():
		xr.environment_blend_mode = XRInterface.XR_ENV_BLEND_MODE_ALPHA_BLEND
	# Recentring moves the origin, so old points would sit in the wrong places.
	xr.pose_recentered.connect(clear_map)


func _process(delta: float) -> void:
	hold_clear(delta)
	for event in feed.poll():
		show_nfc(event)
	_since += delta
	if _since >= PERIOD:
		_since = 0.0
		sample()


func sample() -> void:
	var r := radio.read()
	if not r.ok:
		hud.text = "Pico není připojené k Wi-Fi"
		return
	var now := Time.get_ticks_msec()
	if r.rssi != _last_rssi:
		_last_rssi = r.rssi
		_changes.append(now)
	while _changes and now - _changes[0] > 60000:
		_changes.pop_front()
	if head_tracked():
		_add_point(camera.position - Vector3(0, BELOW, 0), r.rssi)
	hud.text = "%s · %s\n%d dBm\nbodů %d · změn za minutu %d\nrozsah %d až %d dBm" % [
		r.ssid if r.ssid else "(název skrytý)", r.band, r.rssi, coverage.size(), _changes.size(),
		roundi(coverage.weakest()), roundi(coverage.strongest())]
	var address := NfcFeed.address() if _nfc_ready else ""
	hud.text += "\nNFC z telefonu: " + (address if address else "nedostupné")
	hud.modulate = Coverage.color_for(r.rssi)


## Before the first pose, and while tracking is lost, the camera is not where the headset is.
func head_tracked() -> bool:
	if not xr_active:
		return true
	var head := XRServer.get_tracker(&"head") as XRPositionalTracker
	var pose := head.get_pose(&"default") if head else null
	return pose != null and pose.tracking_confidence != XRPose.XR_TRACKING_CONFIDENCE_NONE


func _add_point(pos: Vector3, rssi: int) -> void:
	if coverage.size() >= MAX_POINTS and not coverage.cells.has(Vector3i((pos / Coverage.CELL).floor())):
		return
	var cell := coverage.add(pos, rssi)
	if cell.is_new:
		_index[cell.key] = _index.size()
		points.multimesh.set_instance_transform(_index[cell.key], Transform3D(Basis(), cell.pos))
		points.multimesh.visible_instance_count = _index.size()
	points.multimesh.set_instance_color(_index[cell.key], Coverage.color_for(cell.dbm))


func on_button(button: String) -> void:
	if button == "ax_button":
		points.visible = not points.visible
		nfc.visible = points.visible
	elif button == "by_button":
		_held = 0.0


func on_button_released(button: String) -> void:
	if button == "by_button":
		_held = -1.0


func hold_clear(delta: float) -> void:
	if _held < 0.0:
		return
	_held += delta
	if _held >= HOLD:
		_held = -1.0
		clear_map()


func clear_map() -> void:
	coverage.clear()
	_index.clear()
	points.multimesh.visible_instance_count = 0
	for mark in nfc.get_children():
		nfc.remove_child(mark)
		mark.queue_free()


## The phone's place in the room is unknown, so the mark appears where the user is looking.
func show_nfc(event: Dictionary) -> void:
	while nfc.get_child_count() >= MAX_NFC:
		var oldest := nfc.get_child(0)
		nfc.remove_child(oldest)
		oldest.queue_free()
	var mark := Node3D.new()
	mark.position = camera.position - camera.basis.z * 0.7
	mark.basis = camera.basis
	nfc.add_child(mark)
	var color: Color = NFC_COLORS[event.op]
	var label := Label3D.new()
	label.name = "Label"
	label.text = "NFC %s · %s" % [NFC_WORDS[event.op], event.tag]
	if event.bytes:
		label.text += "\n%d B" % event.bytes
	if event.id:
		label.text += "\n…%s" % event.id
	label.pixel_size = 0.0007
	label.font_size = 36
	label.outline_size = 10
	label.modulate = color
	label.billboard = BaseMaterial3D.BILLBOARD_ENABLED
	mark.add_child(label)
	for i in 3:
		_add_wave(mark, color, i * 0.35)


func _add_wave(mark: Node3D, color: Color, delay: float) -> void:
	var material := StandardMaterial3D.new()
	material.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	material.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	material.albedo_color = Color(color, 0.0)
	var torus := TorusMesh.new()
	torus.inner_radius = 0.095
	torus.outer_radius = 0.1
	torus.rings = 32
	torus.ring_segments = 6
	torus.material = material
	var wave := MeshInstance3D.new()
	wave.mesh = torus
	wave.rotation.x = PI / 2    # the ring faces the user
	wave.scale = Vector3.ONE * 0.2
	mark.add_child(wave)
	var tween := wave.create_tween()
	tween.tween_interval(delay)
	tween.tween_property(material, "albedo_color:a", 0.9, 0.05)
	tween.tween_property(wave, "scale", Vector3.ONE * 2.5, 1.6)
	tween.parallel().tween_property(material, "albedo_color:a", 0.0, 1.6)
	tween.tween_callback(wave.queue_free)
