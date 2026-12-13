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
## realm_override：按「假设各体系已完成这么多境」来判（大厅卡片预览「选此触发联动」用）；空 = 当前进度。
func active(build, pools, realm_override: Dictionary = {}) -> Array:
	var result: Array = []
	for syn in _synergies:
		if _check(syn, build, pools, realm_override):
			result.append(syn)
	return result


## 全部联动的触发进度（角色面板用）：每条 {id, name, rarity, effect, active, conditions: [{text, met}]}。
## active() 只回答「成了没」，这里回答「还差什么」——玩家才有的放矢地去凑条件。
func progress(build, pools) -> Array:
	var out: Array = []
	for syn in _synergies:
		var conds: Array = []
		var is_active := true
		for cond in syn.get("trigger", {}).get("all", []):
			var state: Dictionary = _condition_state(cond, build, pools)
			conds.append(state)
			is_active = is_active and bool(state["met"])
		out.append({
			"id": syn.get("id", ""), "name": syn.get("name", ""), "rarity": syn.get("rarity", ""),
			"effect": syn.get("effect", {}), "active": is_active, "conditions": conds,
		})
	return out


## 单个条件的 {met, 人类可读的进度文字}
func _condition_state(cond: Dictionary, build, pools) -> Dictionary:
	for key in cond.keys():
		var raw: Variant = cond[key]
		match key:
			"bond_devoured_set":
				var pid: String = String(raw)
				var need: int = pools.path_max_realm(pid) if pools != null else 0
				var cur: int = int(build.path_realm.get(pid, 0)) if build != null else 0
				var pname: String = pools.path_name(pid) if pools != null else pid
				return {"met": need > 0 and cur >= need,
					"text": "%s修满全部境界（%d/%d）" % [pname, cur, need]}
			"equipment_affix", "affix_owned":
				var aid: String = String(raw)
				var aname: String = pools._find_equip_affix_name(aid) if pools != null else aid
				var has: bool = _has_affix(aid, build)
				return {"met": has, "text": "装备词条「%s」%s" % [aname, "" if has else "（未选）"]}
			"path_realm":
				if (raw is Dictionary) and build != null and pools != null:
					var texts: Array = []
					var all_met := true
					for pid in raw.keys():
						var spec: String = str(raw[pid])
						var need: int = int(spec.trim_prefix(">=")) if spec.begins_with(">=") else int(spec)
						var cur: int = int(build.path_realm.get(str(pid), 0))
						all_met = all_met and cur >= need
						texts.append("%s已吞噬 %d/%d 境" % [pools.path_name(str(pid)), cur, need])
					return {"met": all_met, "text": "、".join(texts)}
				return {"met": false, "text": str(raw)}
	return {"met": false, "text": str(cond)}


## 返回 active 联动的 id + name 列表（供 UI 显示）。
func active_names(build, pools) -> Array:
	var result: Array = []
	for syn in _synergies:
		if _check(syn, build, pools):
			result.append({"id": syn.get("id", ""), "name": syn.get("name", ""), "rarity": syn.get("rarity", "")})
	return result


## 检查一条联动：trigger.all 里所有条件都满足。realm_override 见 active()。
func _check(syn: Dictionary, build, pools, realm_override: Dictionary = {}) -> bool:
	var conditions: Array = syn.get("trigger", {}).get("all", [])
	for cond in conditions:
		if not _check_one(cond, build, pools, realm_override):
			return false
	return true


## 已完成境界数：有假设值用假设值，否则用 build 的当前进度。
func _realm_of(build, pid: String, realm_override: Dictionary) -> int:
	if realm_override.has(pid):
		return int(realm_override[pid])
	return int(build.path_realm.get(pid, 0)) if build != null else 0


## 检查单个触发条件。cond 是 {key: value} 单键 dict。
func _check_one(cond: Dictionary, build, pools, realm_override: Dictionary = {}) -> bool:
	for key in cond.keys():
		var raw: Variant = cond[key]
		match key:
			"bond_devoured_set":
				# 该体系已修满所有境界（path_realm[id] >= len(realms)）
				var val: String = String(raw)
				var max_realm: int = pools.path_max_realm(val)
				if max_realm <= 0:
					return false
				return _realm_of(build, val, realm_override) >= max_realm
			"affix_owned", "equipment_affix":
				# 装备词条检查：按里程碑已选词条的 id 精确匹配（与 Python synergy_engine 同口径）
				return _has_affix(String(raw), build)
			"path_realm":
				# 体系进度条件：{path_id: ">=N"} —— 该体系已完成境界数 ≥ N（本体系联动用）
				return _check_path_realm(raw, build, realm_override)
	return false


## 体系进度条件：{path_id: ">=N"}，path_realm[path_id]（已完成境界数）≥ N；多项须全部满足。
func _check_path_realm(req: Variant, build, realm_override: Dictionary = {}) -> bool:
	if not (req is Dictionary) or build == null:
		return false
	var d: Dictionary = req
	for pid in d.keys():
		var spec: String = str(d[pid])
		var need: int = int(spec.trim_prefix(">=")) if spec.begins_with(">=") else int(spec)
		if _realm_of(build, str(pid), realm_override) < need:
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
