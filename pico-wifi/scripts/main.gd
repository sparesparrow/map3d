extends Node3D
## Walk the room: every half second the signal is read and a point is left below the headset.
## A/X hides or shows the points, holding B/Y for a second clears them.

const PERIOD := 0.5       # s between readings
const BELOW := 0.4        # m under the eyes, so points do not block the view
const HOLD := 1.0         # s of B/Y before the map is cleared
const MAX_POINTS := 4000

var radio := WifiReader.new()
var coverage := Coverage.new()
var camera: XRCamera3D
var points := Node3D.new()
var hud := Label3D.new()

var _nodes := {}          # cell key -> MeshInstance3D
var _mesh := SphereMesh.new()
var _since := 0.0
var _held := -1.0         # seconds B/Y has been down, -1 = up
var _changes: Array[int] = []    # ms when the level changed: how often the headset really refreshes it
var _last_rssi := 0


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
	_mesh.radius = 0.04
	_mesh.height = 0.08
	origin.add_child(points)
	hud.position = Vector3(0, -0.28, -1.0)    # low in front of the eyes
	hud.pixel_size = 0.001
	hud.font_size = 36
	hud.outline_size = 10
	hud.no_depth_test = true
	camera.add_child(hud)
	_init_xr()
	OS.request_permissions()    # location, only so Android tells the network's name
	sample()


func _init_xr() -> void:
	var xr := XRServer.find_interface("OpenXR") as OpenXRInterface
	if not (xr and xr.is_initialized()):
		push_warning("OpenXR not initialised; running without a headset")
		return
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
	_add_point(camera.position - Vector3(0, BELOW, 0), r.rssi)
	hud.text = "%s · %s\n%d dBm\nbodů %d · změn za minutu %d\nrozsah %d až %d dBm" % [
		r.ssid if r.ssid else "(název skrytý)", r.band, r.rssi, coverage.size(), _changes.size(),
		roundi(coverage.weakest()), roundi(coverage.strongest())]
	hud.modulate = Coverage.color_for(r.rssi)


func _add_point(pos: Vector3, rssi: int) -> void:
	if coverage.size() >= MAX_POINTS and not coverage.cells.has(Vector3i((pos / Coverage.CELL).floor())):
		return
	var cell := coverage.add(pos, rssi)
	if cell.is_new:
		var node := MeshInstance3D.new()
		node.mesh = _mesh
		node.position = cell.pos
		var material := StandardMaterial3D.new()
		material.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
		node.material_override = material
		points.add_child(node)
		_nodes[cell.key] = node
	(_nodes[cell.key].material_override as StandardMaterial3D).albedo_color = Coverage.color_for(cell.dbm)


func on_button(button: String) -> void:
	if button == "ax_button":
		points.visible = not points.visible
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
	_nodes.clear()
	for node in points.get_children():
		points.remove_child(node)
		node.queue_free()
