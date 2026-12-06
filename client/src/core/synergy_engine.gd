## synergy_engine.gd — 联动规则引擎（移植自 Python synergy_engine.py）
## 根据玩家状态（羁绊吞噬/装备）重算 active 联动规则。
## 所有联动统一走 bond_devoured_set（修满体系）+ 跨系统条件。
## 纯逻辑，不依赖节点。
extends RefCounted
class_name SynergyEngine

var _synergies: Array = []           # Array[Dictionary]（synergies.json）


func _init() -> void:
	_load_data()


func _load_data() -> void:
	var path := "res://data/synergies.json"
	if not FileAccess.file_exists(path):
		push_error("synergy_engine: 无法读取 %s" % path)
		return
	var f := FileAccess.open(path, FileAccess.READ)
	if f == null:
		return
	var parsed: Variant = JSON.parse_string(f.get_as_text())
	f.close()
	if parsed is Dictionary:
		_synergies = parsed.get("synergies", [])


## 返回当前所有满足触发条件的联动（Array[Dictionary]）。
## build: BuildState；pools: RoguePools（查 path realms）
func active(build, pools) -> Array:
	var result: Array = []
	for syn in _synergies:
		if _check(syn, build, pools):
			result.append(syn)
	return result


## 返回 active 联动的 id + name 列表（供 UI 显示）。
func active_names(build, pools) -> Array:
	var result: Array = []
	for syn in _synergies:
		if _check(syn, build, pools):
			result.append({"id": syn.get("id", ""), "name": syn.get("name", ""), "rarity": syn.get("rarity", "")})
	return result


## 检查一条联动：trigger.all 里所有条件都满足。
func _check(syn: Dictionary, build, pools) -> bool:
	var conditions: Array = syn.get("trigger", {}).get("all", [])
	for cond in conditions:
		if not _check_one(cond, build, pools):
			return false
	return true


## 检查单个触发条件。cond 是 {key: value} 单键 dict。
func _check_one(cond: Dictionary, build, pools) -> bool:
	for key in cond.keys():
		var raw: Variant = cond[key]
		match key:
			"bond_devoured_set":
				# 该体系已修满所有境界（path_realm[id] >= len(realms)）
				var val: String = String(raw)
				var max_realm: int = pools.path_max_realm(val)
				if max_realm <= 0:
					return false
				return int(build.path_realm.get(val, 0)) >= max_realm
			"affix_owned", "equipment_affix":
				# 装备词条检查：按里程碑已选词条的 id 精确匹配（与 Python synergy_engine 同口径）
				return _has_affix(String(raw), build)
			"path_realm":
				# 体系进度：{path_id: ">=N"} —— 该体系已完成境界数 ≥ N（本体系联动用）
				return _check_path_realm(raw, build)
	return false


## 体系进度条件：{path_id: ">=N"}，path_realm[path_id]（已完成境界数）≥ N；多项须全部满足。
func _check_path_realm(req: Variant, build) -> bool:
	if not (req is Dictionary) or build == null:
		return false
	var d: Dictionary = req
	for pid in d.keys():
		var spec: String = str(d[pid])
		var need: int = int(spec.trim_prefix(">=")) if spec.begins_with(">=") else int(spec)
		if int(build.path_realm.get(str(pid), 0)) < need:
			return false
	return true


## 玩家是否已选该装备词条（build.equip_affixes: [{id, name, polarity, effect}]）。
## 此前恒返回 true → 「天帝雷罚」等组合联动无需「联动增幅」即可触发，与数据设计不符。
func _has_affix(affix_id: String, build) -> bool:
	if build == null:
		return false
	for a in build.equip_affixes:
		if str(a.get("id", "")) == affix_id:
			return true
	return false
