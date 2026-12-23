extends SceneTree
## godot --headless --xr-mode off --path . -s res://tests/coverage_test.gd

var fails := 0


func check(ok: bool, what: String) -> void:
	if not ok:
		fails += 1
		push_error("FAIL " + what)


func _init() -> void:
	var c := Coverage.new()
	var a := c.add(Vector3(0.05, 1.2, 0.05), -50)
	check(a.is_new, "first sample makes a cell")
	var b := c.add(Vector3(0.1, 1.2, 0.1), -60)
	check(not b.is_new and b.key == a.key, "near sample joins the same cell")
	check(b.dbm < -50.0 and b.dbm > -60.0, "cell averages")
	check(c.add(Vector3(1.0, 1.2, 0.0), -80).is_new, "far sample makes another cell")
	check(c.add(Vector3(0.05, 0.3, 0.05), -80).is_new, "another height is another cell")
	check(c.size() == 3, "three cells")
	check(c.weakest() < -79.0 and c.strongest() > -60.0, "range")
	check(Coverage.color_for(-40).g > Coverage.color_for(-40).r, "strong is green")
	check(Coverage.color_for(-85).r > Coverage.color_for(-85).g, "weak is red")
	c.clear()
	check(c.size() == 0, "clear")
	print("coverage_test fails=%d" % fails)
	quit(1 if fails else 0)
