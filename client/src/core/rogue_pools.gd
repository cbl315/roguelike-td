## rogue_pools.gd — 抽取引擎（移植自 balance/td_balance/rogue_pools.py）
## 羁绊抽取 + 境界吞噬 + 装备系统。
## （技能抽取已移除：技能改为每体系 1 个起点技能；九秘改为羁绊 zt_jm_*。）
## 数据来自 data/*.json（balance/data 是 SSOT）。
extends RefCounted
class_name RoguePools

var _bonds: Array = []           # Array[Dictionary]（bonds.json 的 bonds 列表）

# 种子卡流派 tag（UI 显示用；伤害类型映射与 hero.gd 三伤害类型轮一致）
const SEED_PLAYSTYLE := {
	"zhutian": "⚔ 偏物理",
	"xingchenbian": "✨ 偏法术",
	"chongmei": "🐾 召唤流",
	"doupo": "🔥 偏法术",
}
var _paths: Array = []           # Array[Dictionary]（bonds.json 的 paths，境界树）
var _bond_to_set: Dictionary = {}  # bond_id → set_id
var _path_bond_ids: Dictionary = {}  # path_id → Array[bond_id]
var _all_bond_ids: Array = []
var _rng: RandomNumberGenerator

# 装备数据（M3）
var _equip_affixes: Array = []   # Array[Dictionary]（equipment.json 的 affixes）
var _equip_upgrade: Dictionary = {}  # equipment.json 的 upgrade_curve
var _equip_milestones: Array = []    # equipment.json 的 milestones（[5,10,15,20]）
var _equip_guarantee_at: int = 20    # 保底正面的最低等级（equipment.json 顶层 milestone_guarantee_positive_at）


func _init(rng: RandomNumberGenerator = null) -> void:
	_rng = rng if rng != null else RandomNumberGenerator.new()
	_rng.randomize()
	_load_data()


func _load_data() -> void:
	var bonds_d := _read_json("bonds.json")
	_bonds = bonds_d.get("bonds", [])
	_paths = bonds_d.get("paths", [])
	# M3: 加载装备数据
	var equip_d := _read_json("equipment.json")
	_equip_affixes = equip_d.get("affixes", [])
	_equip_upgrade = equip_d.get("upgrade_curve", {})
	_equip_milestones = equip_d.get("milestones", [5, 10, 15, 20])
	# 保底正面等级在 equipment.yaml 顶层（不在 upgrade_curve 内）。此前从 upgrade_curve 取不到而落到
	# 默认值 9 → 实际运行时 +10/+15/+20 全部保底正面，诅咒只剩 +5 一个入口，与数据设计（仅 +20）不符。
	_equip_guarantee_at = int(equip_d.get("milestone_guarantee_positive_at", 20))
	for b in _bonds:
		var bid: String = b.get("id", "")
		_bond_to_set[bid] = b.get("set", "")
		_all_bond_ids.append(bid)
	for p in _paths:
		var pid: String = p.get("id", "")
		var ids: Array = []
		for r in p.get("realms", []):
			for b in r.get("bonds", []):
				ids.append(b)
		_path_bond_ids[pid] = ids


func _read_json(filename: String) -> Dictionary:
	var path := "res://data/%s" % filename
	if not FileAccess.file_exists(path):
		return {}
	var f := FileAccess.open(path, FileAccess.READ)
	if f == null:
		return {}
	var parsed: Variant = JSON.parse_string(f.get_as_text())
	f.close()
	if parsed is Dictionary:
		return parsed
	return {}


# ── 羁绊抽取 ──
## 返回 n 个羁绊 offer。
## owned_ids: 玩家已拥有的羁绊（不重复抽取）。
## prefer_ids: 当前境界需要的羁绊（有 50% 概率从中抽，保证修炼推进；其余从全池抽，保证多样性）。
## 生成 n 个羁绊选项（严格阶梯抽取，对齐 balance/td_balance/rogue_pools.py）。
## path_realm: {path_id: 已完成境界数}；初始为空 = 所有 path 从境0开始。
## 只能抽 generic 通用符文 + 各 path 当前境界的羁绊；已拥有不重复；突破后解锁下一境界。
## prefer_ids: 兼容旧接口——作为加权偏好叠加在合法池上（不绕过阶梯限制）。
## 符文卡 → 等级序号（三系各自 0-3；非符文返回 0 恒可抽）
func _rune_realm_index(bid: String) -> int:
	for p in _paths:
		if str(p.get("id", "")).begins_with("generic_"):
			var realms: Array = p.get("realms", [])
			for ri in range(realms.size()):
				if realms[ri].get("bonds", []).has(bid):
					return ri
	return 0


## 符文卡所属系的当前境界（path_realm 查询；未修返回 0）
func _rune_series_realm(bid: String, path_realm: Dictionary) -> int:
	for p in _paths:
		var pid: String = str(p.get("id", ""))
		if pid.begins_with("generic_"):
			var realms: Array = p.get("realms", [])
			for ri in range(realms.size()):
				if realms[ri].get("bonds", []).has(bid):
					return int(path_realm.get(pid, 0))
	return 0


## 「传说」档：词条 legendary_draw_chance_mult（诅咒「厄运契约」的收益半边）加权对象
const LEGENDARY_RARITIES := ["UR", "EX"]


## 抽羁绊三选一。legendary_mult：UR/EX 卡的抽取权重 ×(1+m)，其余参数见函数体注释。
func draw_bond_offers(n: int = 3, prefer_ids: Array = [], owned_ids: Array = [], path_realm: Dictionary = {}, legendary_mult: float = 0.0) -> Array:
	var offers: Array = []
	var owned: Dictionary = {}
	for bid in owned_ids:
		owned[bid] = true

	# 合法池 = generic 三系（战魂/奥术/灵契）各自阶梯：初级恒开，
	# 吞噬完初级才解锁该系中级+（严格解锁）+ 种子卡 + 已选体系已解锁境界里还没拿到的
	# （开局无体系：只有 4 张种子 + 各系初级符文，抽到种子才解锁体系）
	var legal: Array = []
	for b in _bonds:
		if b.get("set") == "generic":
			var series_realm: int = _rune_series_realm(str(b.get("id")), path_realm)
			var card_lvl: int = _rune_realm_index(str(b.get("id")))
			if card_lvl == 0 or card_lvl <= series_realm:
				legal.append(b.get("id"))
		# 种子卡：始终可见（除非已选了该体系）
		if b.get("is_seed", false):
			var sp: String = b.get("seed_path", "")
			if not path_realm.has(sp):
				legal.append(b.get("id"))
	for p in _paths:
		var pid: String = p.get("id", "")
		# 只允许玩家已选的体系（path_realm 里有记录）的羁绊进池
		if not path_realm.has(pid):
			continue
		var idx: int = int(path_realm[pid])
		var realms: Array = p.get("realms", [])
		# 当前境界 + 已解锁的之前境界里还没拿到的：升境只要 REALM_REQUIRED 张，多出来的是可选加成
		for ri in range(mini(idx + 1, realms.size())):
			for bid in realms[ri].get("bonds", []):
				if not legal.has(bid):
					legal.append(bid)

	# 去除已拥有
	var pool: Array = []
	for bid in legal:
		if not owned.has(bid):
			pool.append(bid)

	# 无可抽（当前境界全凑齐未突破）→ fallback 到 generic
	if pool.is_empty():
		for b in _bonds:
			if b.get("set") == "generic" and not owned.has(b.get("id")):
				pool.append(b.get("id"))
	if pool.is_empty():
		return []   # 极端：全满，玩家该去突破

	# 加权池：体系羁绊权重高，generic 权重低（避免 generic 淹没体系羁绊）
	var w_ids: Array = []
	var w_vals: Array = []
	var w_total: float = 0.0
	for bid in pool:
		w_ids.append(bid)
		w_vals.append(_base_weight(bid, legendary_mult))
		w_total += float(w_vals[w_vals.size() - 1])
	# prefer_ids 额外加权（当前境界需要的羁绊再 ×3 → 合计 ×4）
	if not prefer_ids.is_empty():
		var prefer_legal: Array = []
		for bid in prefer_ids:
			if pool.has(bid) and not prefer_legal.has(bid):
				prefer_legal.append(bid)
		for bid in prefer_legal:
			var wi: int = w_ids.find(bid)
			w_total += float(w_vals[wi]) * 3.0
			w_vals[wi] = float(w_vals[wi]) * 4.0

	var picked: Dictionary = {}
	# 实际可选项数 = min(请求数 n, 可选池去重后的大小)
	var max_offers: int = min(n, pool.size())
	for i in max_offers:
		var bid: String = ""
		var tries: int = 0
		while tries < 8:
			bid = _weighted_pick(w_ids, w_vals, w_total)
			if not picked.has(bid):
				break
			tries += 1
		picked[bid] = true
		var b: Dictionary = _find_bond(bid)
		if b.is_empty():
			b = _bonds[_rng.randi() % _bonds.size()]
		var eff: Dictionary = b.get("effect", {})
		var offer_data: Dictionary = {
			"kind": "bond", "id": b.get("id"), "name": b.get("name"),
			"rarity": b.get("rarity", "N"), "effect": eff,
			"desc": _effect_to_text(eff)
		}
		# 种子卡：带上种子字段，让 take_bond_offer 能识别
		if b.get("is_seed", false):
			offer_data["is_seed"] = true
			offer_data["seed_path"] = b.get("seed_path", "")
			offer_data["seed_gold"] = b.get("seed_gold", 0)
			# 流派 tag（GDD 三伤害类型：玩家选种子前看清定位）
			offer_data["playstyle"] = SEED_PLAYSTYLE.get(str(b.get("seed_path", "")), "")
		offers.append(offer_data)
	return offers


## 按权重抽一个 id（ids / weights 平行数组，total = Σweights）
## 候选羁绊的基础权重：体系羁绊 4 份 / 种子 2 份 / generic 1 份；
## 词条「厄运契约」：UR/EX 卡权重再 ×(1 + legendary_mult)。
func _base_weight(bid: String, legendary_mult: float) -> float:
	var bond_set: String = _bond_to_set.get(bid, "")
	var w: float = 1.0  # generic 默认 1 份
	if bond_set != "generic" and bond_set != "seed" and bond_set != "":
		w = 4.0  # 体系羁绊 4 份
	elif bond_set == "seed":
		w = 2.0  # 种子 2 份
	if legendary_mult > 0.0:
		var bd: Dictionary = _find_bond(bid)
		if not bd.is_empty() and str(bd.get("rarity", "N")) in LEGENDARY_RARITIES:
			w *= 1.0 + legendary_mult
	return w


func _weighted_pick(ids: Array, weights: Array, total: float) -> String:
	var r: float = _rng.randf() * total
	var acc: float = 0.0
	for i in range(ids.size()):
		acc += float(weights[i])
		if r <= acc:
			return ids[i]
	return ids[ids.size() - 1]


# ── 装备系统（M3）──

## 装备升级成本 = cost_base + cost_per_level × current_level
func equip_upgrade_cost(current_level: int) -> float:
	var base: float = float(_equip_upgrade.get("cost_base", 15))
	var per: float = float(_equip_upgrade.get("cost_per_level", 4))
	return base + per * float(current_level)

## 装备最大等级
func equip_max_level() -> int:
	return int(_equip_upgrade.get("max_level", 20))

## 该级的固定经济奖励 effect（奇数级 gold_per_sec，偶数级 per_kill_gold）
func equip_level_reward(level: int) -> Dictionary:
	var incomes: Array = _equip_upgrade.get("per_level_income", [])
	if level < 1 or level > incomes.size():
		return {}
	return incomes[level - 1]

## 判断该级是否是里程碑（从 equipment.json 的 milestones 读，不再硬编码）
func is_milestone_level(level: int) -> bool:
	var milestones: Array = _equip_milestones if not _equip_milestones.is_empty() else [5, 10, 15, 20]
	for ms in milestones:
		if int(ms) == level:
			return true
	return false

## 里程碑等级 ≥ milestone_guarantee_positive_at（数据：20，即只有 +20）时，三选一保底正面
func is_guaranteed_positive(level: int) -> bool:
	return level >= _equip_guarantee_at

## 里程碑抽词条选项：返回 3 张候选（正面 70% / 诅咒 30%，+20 保底正面）
## 返回 Array[Dictionary]，每个含 {id, name, polarity, effect, desc}
func draw_milestone_affix_options(guaranteed_positive: bool, n: int = 3) -> Array:
	var positives: Array = []
	var curses: Array = []
	for a in _equip_affixes:
		match a.get("polarity", "positive"):
			"curse":
				curses.append(a)
			_:
				positives.append(a)
	var options: Array = []
	var picked: Dictionary = {}   # 去重
	for i in n:
		var use_positive: bool = guaranteed_positive or _rng.randf() < 0.7
		var pool: Array = positives if use_positive else curses
		if pool.is_empty():
			pool = _equip_affixes
		# 随机抽一张（去重）
		var tries: int = 0
		var chosen: Dictionary = {}
		while tries < 10:
			chosen = pool[_rng.randi() % pool.size()]
			var aid: String = chosen.get("id", str(i))
			if not picked.has(aid):
				picked[aid] = true
				break
			tries += 1
		if chosen.is_empty():
			chosen = pool[_rng.randi() % pool.size()]
		# 诅咒词条：合并 cost + benefit 成 effect（正面词条已有 effect）
		var polarity: String = chosen.get("polarity", "positive")
		if polarity == "curse" and not chosen.has("effect"):
			var merged_eff: Dictionary = {}
			var cost_d: Dictionary = chosen.get("cost", {})
			var benefit_d: Dictionary = chosen.get("benefit", {})
			for k in cost_d:
				merged_eff[k] = cost_d[k]
			for k in benefit_d:
				merged_eff[k] = benefit_d[k]
			chosen["effect"] = merged_eff
		options.append(chosen.duplicate())
	return options


## 里程碑抽词条（旧接口，直接抽一张——保留兼容）
func draw_milestone_affix(guaranteed_positive: bool) -> Dictionary:
	var options := draw_milestone_affix_options(guaranteed_positive, 1)
	return options[0] if not options.is_empty() else {}

## 查装备词条名称
func _find_equip_affix_name(aid: String) -> String:
	for a in _equip_affixes:
		if a.get("id") == aid:
			return a.get("name", aid)
	return aid


# ── 境界吞噬 ──
## 检查是否有可晋升的修炼路径（当前境界羁绊全在池中）。
## path_realm: {path_id: 已完成境界数}。返回 {path_id, realm_idx, needed: Array} 或 null。
## 升境门槛：当前境界集齐这么多张即可吞噬升境（境界不足这么多张则全要）。
## 2026-12-06：四体系每境界的羁绊张数不同（遮天 5–6、斗破 / 宠魅 3–4、星辰变 3），
## 「集齐全部」让同样的金币升境速度差一倍。统一成 3 张后升境所需抽数一致；
## 多出来的卡是可选加成，升境后仍可抽到（Python rogue_pools.REALM_REQUIRED 同值）。
const REALM_REQUIRED := 3


func realm_requirement(realm_size: int) -> int:
	return mini(REALM_REQUIRED, realm_size)


## 当前境界已持有的羁绊达到 realm_requirement 张 → 可吞噬。返回的 needed 是已持有的那几张（吞噬只消耗它们）。
func find_devourable(bond_pool: Array, path_realm: Dictionary) -> Variant:
	var pool_set: Dictionary = {}
	for bid in bond_pool:
		pool_set[bid] = true
	for p in _paths:
		var pid: String = p.get("id", "")
		var realms: Array = p.get("realms", [])
		var idx: int = int(path_realm.get(pid, 0))
		if idx >= realms.size():
			continue
		var realm_bonds: Array = realms[idx].get("bonds", [])
		if realm_bonds.is_empty():
			continue
		var owned_here: Array = []
		for b in realm_bonds:
			if pool_set.has(b):
				owned_here.append(b)
		if owned_here.size() >= realm_requirement(realm_bonds.size()):
			return {"path_id": pid, "realm_idx": idx, "needed": owned_here}
	return null


## 获取某路径某境界的 reward dict。
func realm_reward(path_id: String, realm_idx: int) -> Dictionary:
	for p in _paths:
		if p.get("id") == path_id:
			var realms: Array = p.get("realms", [])
			if realm_idx < realms.size():
				return realms[realm_idx].get("reward", {})
	return {}


func path_name(path_id: String) -> String:
	for p in _paths:
		if p.get("id") == path_id:
			return p.get("name", path_id)
	return path_id


func realm_name(path_id: String, realm_idx: int) -> String:
	for p in _paths:
		if p.get("id") == path_id:
			var realms: Array = p.get("realms", [])
			if realm_idx < realms.size():
				return realms[realm_idx].get("name", "?")
	return "?"


func path_max_realm(path_id: String) -> int:
	for p in _paths:
		if p.get("id") == path_id:
			return p.get("realms", []).size()
	return 0


func current_realm_bonds(path_id: String, realm_idx: int) -> Array:
	for p in _paths:
		if p.get("id") == path_id:
			var realms: Array = p.get("realms", [])
			if realm_idx < realms.size():
				return realms[realm_idx].get("bonds", [])
	return []


func all_paths() -> Array:
	return _paths


## 判断某羁绊是否属于指定路径的当前境界（用于卡片高亮）。
func bond_in_current_realm(bond_id: String, path_id: String, realm_idx: int) -> bool:
	var needed: Array = current_realm_bonds(path_id, realm_idx)
	return needed.has(bond_id)


## 判断某羁绊是否属于指定路径的任意境界（用于同体系高亮）。
func bond_in_path(bond_id: String, path_id: String) -> bool:
	for p in _paths:
		if p.get("id") == path_id:
			for r in p.get("realms", []):
				if r.get("bonds", []).has(bond_id):
					return true
	return false


## 获取某路径所有境界的全部羁绊 id（用于判断是否已修满排除）
func all_bonds_in_path(path_id: String) -> Array:
	var result: Array = []
	for p in _paths:
		if p.get("id") == path_id:
			for r in p.get("realms", []):
				for b in r.get("bonds", []):
					result.append(b)
	return result


## 卡所在体系的境界：{path_id, realm_idx}；不在任何体系的境界里（种子 / 符文 / 第三魂宠专属卡）返回 {}。
func bond_realm(bond_id: String) -> Dictionary:
	for p in _paths:
		var pid: String = p.get("id", "")
		if pid.begins_with("generic_"):
			continue
		var realms: Array = p.get("realms", [])
		for ri in range(realms.size()):
			if realms[ri].get("bonds", []).has(bond_id):
				return {"path_id": pid, "realm_idx": ri}
	return {}


## 「补票卡」：卡所在体系已经升过它所在的境界（升境只要 REALM_REQUIRED 张，当时没拿到）。
## 这种卡拿到后直接进已吞噬池——永久生效、不占羁绊池位（否则后期池位紧张，多出来的卡等于废卡）。
## Python rogue_pools.cleared_realm_of 同式。
func is_cleared_realm_bond(bond_id: String, path_realm: Dictionary) -> bool:
	var where: Dictionary = bond_realm(bond_id)
	if where.is_empty() or not path_realm.has(where.path_id):
		return false
	return int(path_realm[where.path_id]) > int(where.realm_idx)


## 获取羁绊的 set 字段。
func bond_set(bond_id: String) -> String:
	return String(_bond_to_set.get(bond_id, ""))


## 从已拥有羁绊中找出匹配最多的路径 id（用于未开始修炼时的进度显示）。
func _detect_path_from_bonds(bond_pool: Array) -> String:
	var best_pid: String = ""
	var best_count: int = 0
	for p in _paths:
		var pid: String = p.get("id", "")
		var count: int = 0
		for r in p.get("realms", []):
			for b in r.get("bonds", []):
				if bond_pool.has(b):
					count += 1
		if count > best_count:
			best_count = count
			best_pid = pid
	return best_pid


## 指定体系的修炼进度（用于角色面板多体系逐行显示）。
func cultivation_progress_for(bond_pool: Array, pid: String, idx: int) -> Dictionary:
	var needed: Array = current_realm_bonds(pid, idx)
	var owned_count: int = 0
	var missing: Array = []
	var missing_names: Array = []
	for b in needed:
		if bond_pool.has(b):
			owned_count += 1
		else:
			missing.append(b)
			missing_names.append(_find_bond_name(String(b)))
	return {
		"path_id": pid,
		"path_name": path_name(pid),
		"realm_idx": idx,
		"realm_name": realm_name(pid, idx),
		"max_realm": path_max_realm(pid),
		"needed": needed,
		"owned_count": owned_count,
		"total_count": realm_requirement(needed.size()),   # 升境门槛（不是境界的全部张数）
		"realm_size": needed.size(),
		"has_extra": needed.size() > realm_requirement(needed.size()),   # 任选：多出来的卡可选
		"missing": missing,
		"missing_names": missing_names,
	}


## 获取修炼进度摘要（用于卡片/面板显示）。
## 如果有正在修炼的路径（path_realm 非空），显示该路径当前境界进度。
## 如果没有（path_realm 空），扫描已拥有羁绊找出最有潜力的路径。
func cultivation_progress(bond_pool: Array, path_realm: Dictionary) -> Dictionary:
	var pid: String = ""
	var idx: int = 0
	if not path_realm.is_empty():
		# 优先取非 generic_fusion 的体系（generic_fusion 不是修炼体系，不该显示进度）
		for key in path_realm.keys():
			if key != "generic_fusion":
				pid = key
				idx = path_realm[key]
				break
		# 如果只有 generic_fusion，不显示修炼进度
		if pid == "":
			return {}
	else:
		# 未开始修炼：找已拥有羁绊所属的路径
		pid = _detect_path_from_bonds(bond_pool)
		if pid == "":
			return {}   # 没有任何体系羁绊
		idx = 0
	var needed: Array = current_realm_bonds(pid, idx)
	var owned_count: int = 0
	var missing: Array = []
	var missing_names: Array = []
	for b in needed:
		if bond_pool.has(b):
			owned_count += 1
		else:
			missing.append(b)
			missing_names.append(_find_bond_name(String(b)))
	return {
		"path_id": pid,
		"path_name": path_name(pid),
		"realm_idx": idx,
		"realm_name": realm_name(pid, idx),
		"max_realm": path_max_realm(pid),
		"needed": needed,
		"owned_count": owned_count,
		"total_count": realm_requirement(needed.size()),
		"realm_size": needed.size(),
		"has_extra": needed.size() > realm_requirement(needed.size()),
		"missing": missing,
		"missing_names": missing_names,
	}


# ── 内部 ──
# effect key → 中文显示模板（% 为数值占位）。数值 >0 显示 +x%，<0 显示 x%。
const _EFFECT_LABELS := {
	"atk_pct_delta": "攻击力 %s",
	"atk_ratio_delta": "技能倍率 ×%s",
	"crit_rate_delta": "暴击率 %s",
	"crit_dmg_delta": "暴击伤害 %s",
	"attack_speed_delta": "攻速 %s",
	"skill_mult_pct_delta": "技能增伤 %s",
	"magic_dmg_pct_delta": "法术伤害 %s",
	"physical_dmg_pct_delta": "物理伤害 %s",
	"elemental_dmg_mult": "元素伤害 %s",
	"elemental_pct": "元素伤害 %s",
	"final_dmg_mult": "最终伤害 %s",
	"true_dmg_pct_delta": "真伤占比 %s",
	"armor_pen_delta": "护甲穿透 %s",
	"projectile_delta": "弹数 %s",
	"chain_extra_bounces": "连锁弹射 %s",
	"all_stats_pct_delta": "全属性 %s",
	"pet_atk_pct_delta": "宠物攻击 %s",
	"hp_pct_delta": "生命 %s",
	"lifesteal_pct": "吸血 %s",
	"damage_reduction_delta": "减伤 %s",
	"gold_mult": "金币掉落 %s",
	"gold_per_sec_delta": "每秒金币 %s",
	"per_kill_gold_delta": "击杀金币 %s",
	"double_gold_chance": "双倍金币概率 %s",
	"gold_lump": "一次性金币 %s",
	"bond_draw_cost_delta": "抽羁绊成本 %s",
	"reroll_cap_delta": "免费刷新次数 %s",
	"equip_upgrade_cost_delta": "升级成本 %s",
	"dmg_taken_mult": "受伤 %s",
	"per_hit_dmg_mult": "单次伤害 %s",
	"draw_cost_mult": "抽取成本 %s",
	"synergy_effect_mult": "联动效果 %s",
	"final_dmg_per_devour": "每个已吞噬境界最终伤害 %s",
	"gold_gain_mult": "金币获得 %s",
	"per_bond_effect_mult": "羁绊效果 %s",
	"hp_regen_pct_per_5s": "每5秒回血 %s",
	"heal_on_kill_pct": "击杀回血 %s",
	"core_hp_loss_per_5s": "每5秒流失生命 %s",
	"bond_pool_capacity_delta": "羁绊池容量 %s",
	"legendary_draw_chance_mult": "传说卡出现率 %s",
}

## 绝对值 effect key（不是百分比，直接显示数值）
const _ABSOLUTE_KEYS := {
	"gold_per_sec_delta": true,
	"per_kill_gold_delta": true,
	"gold_lump": true,
	"bond_draw_cost_delta": true,
	"reroll_cap_delta": true,
	"equip_upgrade_cost_delta": true,
	"bond_pool_capacity_delta": true,
}


## 把 effect 字典翻译成中文加成描述（供卡片显示）。
func _effect_to_text(eff: Dictionary) -> String:
	if eff.is_empty():
		return ""
	var parts: Array = []
	for key in eff.keys():
		if _EFFECT_LABELS.has(key):
			var v: float = float(eff[key])
			var sign: String = ""
			if _ABSOLUTE_KEYS.has(key):
				# 绝对值：直接显示数值（+1, +0.5 等）
				if v == int(v):
					sign = "%+d" % int(v)
				else:
					sign = "%+.1f" % v
			elif key == "atk_ratio_delta":
				sign = "%.2f" % v
			elif key == "projectile_delta" or key == "chain_extra_bounces":
				sign = "%+d" % int(v)
			elif key == "double_gold_chance" or key == "dmg_taken_mult" or key == "draw_cost_mult" or key == "synergy_effect_mult":
				sign = "%+.0f%%" % (v * 100.0)
			else:
				# 百分比类：×100 后显示
				sign = ("%+.0f%%" % (v * 100.0)) if abs(v) < 10.0 else ("%+.0f" % v)
			parts.append(_EFFECT_LABELS[key] % sign)
	if parts.is_empty():
		# 没有中文模板的 key：列出原始 key（tests/test_effect_keys.gd 保证数据里不出现这种 key）
		for key in eff.keys():
			parts.append(key)
	return "  • ".join(parts)


func _find_bond(bid: String) -> Dictionary:
	for b in _bonds:
		if b.get("id") == bid:
			return b
	return {}


## 查羁绊名称（供 UI 显示）
## 公开查询（UI 用）：bond id → 显示名（跨对象私有访问修复）
func find_bond_name(bid: String) -> String:
	return _find_bond_name(bid)


func _find_bond_name(bid: String) -> String:
	var b: Dictionary = _find_bond(bid)
	if b.is_empty():
		return bid
	return b.get("name", bid)
