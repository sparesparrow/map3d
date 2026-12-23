class_name Coverage
extends RefCounted
## Signal readings binned into cubes of CELL metres; each cell keeps a moving average.

const CELL := 0.3
const NEW_WEIGHT := 0.3    # how much a new reading moves a cell's average
const WEAK := -80.0        # dBm drawn pure red
const STRONG := -50.0      # dBm drawn pure green

var cells := {}            # Vector3i -> float dBm


func add(pos: Vector3, dbm: float) -> Dictionary:
	var key := Vector3i((pos / CELL).floor())
	var is_new := not cells.has(key)
	cells[key] = dbm if is_new else lerpf(cells[key], dbm, NEW_WEIGHT)
	return {"key": key, "is_new": is_new, "dbm": cells[key], "pos": (Vector3(key) + Vector3.ONE * 0.5) * CELL}


func size() -> int:
	return cells.size()


func weakest() -> float:
	return cells.values().min() if cells else 0.0


func strongest() -> float:
	return cells.values().max() if cells else 0.0


func clear() -> void:
	cells.clear()


static func color_for(dbm: float) -> Color:
	var t := clampf((dbm - WEAK) / (STRONG - WEAK), 0.0, 1.0)
	return Color.from_hsv(t / 3.0, 0.9, 1.0)
