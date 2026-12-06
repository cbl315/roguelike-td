## test_effect_keys.gd — 效果键守卫（headless）：数据里的每个 effect key，客户端都必须真的处理。
##
## 背景（2026-12-06）：UR 羁绊「兵字秘·御万兵」把 armor_pen_delta 写成 armor_pen，
## EffectResolver 对未知键静默跳过，这张卡两个多月没有任何效果，没有任何测试发现。
## 与 balance/tests/test_effect_key_parity.py 成对（那边还做两端对照）。
##
## 四项校验（键集合全部从数据 / 源码现读，没有手维护的清单）：
##   1. 数据里的战斗类 key，喂进 EffectResolver 后 CombatStats 必须有变化；
##   2. 经济 / 结构类 key（BuildState._sum_effect 读的那批）不得半截进 CombatStats；
##   3. EffectResolver 的 match 分支必须有数据在用（不留死分支）；
##   4. 每个数据 key 都有中文显示模板（卡片上不出现原始 key）。
## 运行：godot --headless --path client -s tests/test_effect_keys.gd
extends SceneTree

const META_KEYS := ["level", "milestone", "milestone_guaranteed_positive"]
const ALLOWED_UNUSED := ["skill_mult_pct_delta"]   # damage 公式读它，两端同名字段；数据暂时没用
const _EXCEPTION_NOTE := "skill_mult_pct_delta"


func _init() -> void:
	var fails: int = 0
	var keys: Dictionary = {}      # key → 来源描述
	for name in ["bonds", "equipment", "synergies"]:
		var data: Variant = _read_json("res://data/%s.json" % name)
		fails += _check(data is Dictionary, "读到 data/%s.json" % name, "data/%s.json 读不出来" % name)
		if data is Dictionary:
			_collect(data, name, keys)

	var economy: Dictionary = {}
	for k in _economy_keys():
		economy[k] = true

	# 1 + 2：喂进去看属性变不变
	var no_effect: Array = []
	var half_handled: Array = []
	for key in keys:
		var st := CombatStats.new()
		var before: String = str(_snapshot(st))
		EffectResolver.accumulate(st, {key: _probe(key)})
		var changed: bool = str(_snapshot(st)) != before
		if economy.has(key):
			if changed:
				half_handled.append(key)
		elif not changed:
			no_effect.append(key)
	fails += _check(no_effect.is_empty(), "%d 个数据 key 里的战斗类键都真的进了 CombatStats" % keys.size(),
		"喂进 EffectResolver 后属性没有变化的 key：%s" % str(no_effect))
	fails += _check(half_handled.is_empty(), "经济 / 结构类 key（%d 个）只由 BuildState 读，不进 CombatStats" % economy.size(),
		"经济类 key 被 EffectResolver 半截处理了：%s" % str(half_handled))

	# 3：解析器不留死分支
	var src: String = _read_text("res://src/core/effect_resolver.gd")
	var re := RegEx.new()
	re.compile("^\\t\\t((?:\"[a-z_0-9]+\"(?:, )?)+):\\s*$")
	var arms: Dictionary = {}
	for line in src.split("\n"):
		var m: RegExMatch = re.search(line)
		if m != null:
			for k in m.get_string(1).split(", "):
				arms[k.strip_edges().trim_prefix("\"").trim_suffix("\"")] = true
	var dead: Array = []
	for k in arms:
		if not keys.has(k) and not ALLOWED_UNUSED.has(k):
			dead.append(k)
	fails += _check(arms.size() >= 20 and dead.is_empty(),
		"EffectResolver 的 %d 个战斗类分支都有数据在用" % arms.size(), "解析器里的死分支：%s" % str(dead))

	# 4：中文显示模板
	var labels: Dictionary = RoguePools._EFFECT_LABELS
	var unlabeled: Array = []
	for k in keys:
		if META_KEYS.has(k):
			continue
		if not labels.has(k):
			unlabeled.append(k)
	fails += _check(unlabeled.is_empty(), "%d 个数据 key 都有中文显示模板" % keys.size(),
		"卡片上会显示原始 key（RoguePools._EFFECT_LABELS 缺）：%s" % str(unlabeled))

	# 兵字秘当年的错键：必须不被静默接受
	var st2 := CombatStats.new()
	EffectResolver.accumulate(st2, {"armor_pen": 0.15})
	fails += _check(is_zero_approx(st2.armor_pen) and not keys.has("armor_pen"),
		"错键 armor_pen 不在数据里（兵字秘已改为 armor_pen_delta）", "数据里又出现了 armor_pen 这个错键")
	var pools := RoguePools.new(RandomNumberGenerator.new())
	var bing: Dictionary = pools._find_bond("zt_jm_bing")
	var st3 := CombatStats.new()
	EffectResolver.accumulate(st3, bing.get("effect", {}))
	fails += _check(is_equal_approx(st3.armor_pen, 0.15),
		"兵字秘·御万兵：穿甲 %.2f" % st3.armor_pen, "兵字秘没加上穿甲（%.2f）" % st3.armor_pen)

	print("\n========================================")
	if fails == 0:
		print("  效果键守卫: 全部通过（数据 key %d 个，经济类 %d 个）" % [keys.size(), economy.size()])
	else:
		print("  效果键守卫: %d 失败" % fails)
	print("========================================")
	quit(1 if fails > 0 else 0)


## 递归收集数据里的 effect key（羁绊 / 境界奖励 / 装备词条 cost+benefit+effect / 逐级收入 / 联动）
func _collect(node: Variant, src: String, keys: Dictionary) -> void:
	if node is Dictionary:
		var has_effect_key: bool = false
		for k in ["effect", "reward", "cost", "benefit"]:
			if node.has(k) and node[k] is Dictionary:
				has_effect_key = true
				for ek in node[k]:
					if not META_KEYS.has(ek) and not keys.has(ek):
						keys[ek] = src
		# 装备逐级收入行：本身就是 effect（带 level 元字段）
		if node.has("level") and not has_effect_key:
			for ek in node:
				if not META_KEYS.has(ek) and not keys.has(ek):
					keys[ek] = src + "(per_level_income)"
		for k in node:
			_collect(node[k], src, keys)
	elif node is Array:
		for x in node:
			_collect(x, src, keys)


## 经济 / 结构类 key：BuildState / 大厅用 _sum_effect("…") / effect_sum("…") 读的 + 一次性金币
func _economy_keys() -> Array:
	var out: Dictionary = {"gold_lump": true}
	var re := RegEx.new()
	re.compile("(?:_sum_effect|effect_sum)\\(\"([a-z_0-9]+)\"")
	for f in _gd_files("res://src"):
		var text: String = _read_text(f)
		var pos: int = 0
		while true:
			var m: RegExMatch = re.search(text, pos)
			if m == null:
				break
			out[m.get_string(1)] = true
			pos = m.get_end()
	return out.keys()


func _gd_files(dir: String) -> Array:
	var out: Array = []
	for f in DirAccess.get_files_at(dir):
		if f.ends_with(".gd"):
			out.append(dir + "/" + f)
	for d in DirAccess.get_directories_at(dir):
		out.append_array(_gd_files(dir + "/" + d))
	return out


func _read_text(path: String) -> String:
	var f := FileAccess.open(path, FileAccess.READ)
	return f.get_as_text() if f != null else ""


func _read_json(path: String) -> Variant:
	var f := FileAccess.open(path, FileAccess.READ)
	if f == null:
		return null
	var parsed: Variant = JSON.parse_string(f.get_as_text())
	f.close()
	return parsed


## CombatStats 的全部脚本变量快照（Array 转成字符串按值比较）
func _snapshot(st: CombatStats) -> Dictionary:
	var out: Dictionary = {}
	for p in st.get_property_list():
		if int(p.get("usage", 0)) & PROPERTY_USAGE_SCRIPT_VARIABLE:
			var v: Variant = st.get(p.name)
			out[p.name] = str(v) if v is Array else v
	return out


## 探测值：计数型 key（弹数 / 弹射）用 2——喂 0.1 取整后是 0，看不出变化
func _probe(key: String) -> float:
	return 2.0 if key == "projectile_delta" or key == "chain_extra_bounces" else 0.1


func _check(cond: bool, ok_msg: String, fail_msg: String) -> int:
	if cond:
		print("  PASS: %s" % ok_msg)
		return 0
	print("  FAIL: %s" % fail_msg)
	return 1
