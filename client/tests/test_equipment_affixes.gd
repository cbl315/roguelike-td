## test_equipment_affixes.gd — 装备词条池逐条生效回归（headless）
## 背景（2026-12 词条池统一轮）：27 条装备词条里有 13 个 effect key 在客户端从未生效
## （只有显示文案），诅咒甚至"代价与收益都没实现"。本测试对池内每条词条给出可观测断言；
## 池里新增词条而未在此登记 → 测试失败（防止再出现纸面词条）。
## 2026-12 重做：「刷新折扣」「羁绊吞噬增益」两条无效词条移除，换成「三思后行」「吞噬共鸣」。
## 运行：godot --headless --path client -s tests/test_equipment_affixes.gd
extends SceneTree


func _init():
	print("========================================")
	print("  装备词条池逐条生效测试")
	print("========================================")

	var rng := RandomNumberGenerator.new()
	rng.seed = 20261204   # 固定种子：可复现
	var pools := RoguePools.new(rng)
	var merged: Dictionary = {}   # id → 词条（诅咒的 cost/benefit 已合并，与大厅抽取同口径）
	for a in pools._equip_affixes:
		var aff: Dictionary = a.duplicate()
		if str(aff.get("polarity", "positive")) == "curse" and not aff.has("effect"):
			var eff: Dictionary = {}
			for part in ["cost", "benefit"]:
				for k in aff.get(part, {}):
					eff[k] = aff[part][k]
			aff["effect"] = eff
		merged[str(aff.get("id", ""))] = aff

	var passed := 0
	var failed := 0

	# ── 测试 1：池内每条词条 → 可观测断言（无豁免：纸面词条一律失败）──
	print("\n[测试1] 逐条词条生效（池内 %d 条）" % merged.size())
	var n_ok := 0
	for id in merged:
		var build := BuildState.new()
		build.setup(pools, RandomNumberGenerator.new())
		build.gold = 0.0   # 金币类词条从 0 起算（开局金币现在是 180，这里只量词条带来的进账）
		build.take_milestone_affix(merged[id])
		if _check(id, build):
			n_ok += 1
		else:
			failed += 1
			print("  ❌ FAIL: %s（%s）effect=%s" % [id, merged[id].get("name", "?"), str(merged[id].get("effect", {}))])
	if failed == 0 and n_ok == merged.size():
		print("  ✅ PASS: 池内 %d 条全部生效" % n_ok)
		passed += 1
	else:
		print("  ❌ FAIL: 生效 %d / 池内 %d" % [n_ok, merged.size()])

	# ── 测试 2：文案覆盖——所有 effect key 都有中文标签 ──
	print("\n[测试2] 词条文案覆盖")
	var unlabeled: Array = []
	for id in merged:
		for k in merged[id].get("effect", {}):
			if not pools._EFFECT_LABELS.has(k):
				unlabeled.append("%s.%s" % [id, k])
	if unlabeled.is_empty():
		print("  ✅ PASS: 全部 effect key 有文案")
		passed += 1
	else:
		print("  ❌ FAIL: 缺文案 %s" % [unlabeled])
		failed += 1

	# ── 测试 3：收入结算——金币乘区作用于所有收入；双倍必中翻倍；退款按实付原额 ──
	print("\n[测试3] earn() 收入结算 / 退款原额")
	var be := BuildState.new()
	be.setup(pools, RandomNumberGenerator.new())
	be.gold = 0.0   # 从 0 金起算（开局金币现在是 180，这里只验证收入结算）
	be.accumulated_effects.append({"gold_mult": 0.15})
	be.earn(100.0)
	var ok_e1: bool = is_equal_approx(be.gold, 115.0 * 1.03)
	be.accumulated_effects.append({"double_gold_chance": 1.0})
	be.gold = 0.0
	be.earn(100.0)
	var ok_e2: bool = is_equal_approx(be.gold, 230.0 * 1.03)
	# 退款回归：此前走 add_gold（×1.03）→ 每次付 30 退 30.9，配合计数回退可无限刷金币
	be.gold = 100.0
	be.bonds_drawn = 1
	be.last_bond_draw_paid = 30.0
	be.refund_bond_draw()
	var ok_e3: bool = be.bonds_drawn == 0 and is_equal_approx(be.gold, 130.0)
	if ok_e1 and ok_e2 and ok_e3:
		print("  ✅ PASS: ×乘区 / ×双倍 / 退款原额 30（不再 ×1.03）")
		passed += 1
	else:
		print("  ❌ FAIL: 乘区=%s 双倍=%s 退款=%s（gold=%.4f）" % [ok_e1, ok_e2, ok_e3, be.gold])
		failed += 1

	# ── 测试 4：抽卡加权采样 + 「传说卡出现率」确实改变权重 ──
	# RoguePools 构造时会 randomize() 覆盖传入的种子，采样前要重设种子才可复现；
	# 「传说卡出现率」对纯函数 _base_weight 做确定性断言（此前靠 180 次采样比大小，约 1/20 概率误报）。
	print("\n[测试4] 抽取权重")
	var wrng := RandomNumberGenerator.new()
	var wp := RoguePools.new(wrng)
	wp._rng.seed = 7
	var hits := 0
	for _i in range(1000):
		if wp._weighted_pick(["a", "b"], [1.0, 9.0], 10.0) == "b":
			hits += 1
	var ok_w: bool = hits >= 850 and hits <= 950
	var leg_id := ""
	var plain_id := ""
	for b in wp._bonds:
		var bid: String = str(b.get("id", ""))
		var is_leg: bool = str(b.get("rarity", "N")) in RoguePools.LEGENDARY_RARITIES
		if is_leg and leg_id == "":
			leg_id = bid
		elif not is_leg and plain_id == "" and str(wp._bond_to_set.get(bid, "")) != "":
			plain_id = bid
	var ok_l: bool = leg_id != "" and plain_id != ""
	if ok_l:
		var leg_set: String = str(wp._bond_to_set.get(leg_id, ""))
		var plain_set: String = str(wp._bond_to_set.get(plain_id, ""))
		var leg_base: float = 1.0 if leg_set == "generic" else (2.0 if leg_set == "seed" else 4.0)
		var plain_base: float = 1.0 if plain_set == "generic" else (2.0 if plain_set == "seed" else 4.0)
		ok_l = is_equal_approx(wp._base_weight(leg_id, 0.0), leg_base) \
			and is_equal_approx(wp._base_weight(leg_id, 0.5), leg_base * 1.5) \
			and is_equal_approx(wp._base_weight(plain_id, 0.5), plain_base)
	# 采样兜底：权重 ×10 亿后，遮天后期境界的候选应全是 UR/EX
	var realm_idx: int = wp.path_max_realm("zhutian") - 2
	wp._rng.seed = 11
	var base_hi := 0
	var boost_n := 0
	var boost_hi := 0
	for _i in range(60):
		for o in wp.draw_bond_offers(3, [], [], {"zhutian": realm_idx}, 0.0):
			if str(o.get("rarity", "")) in RoguePools.LEGENDARY_RARITIES:
				base_hi += 1
		for o in wp.draw_bond_offers(3, [], [], {"zhutian": realm_idx}, 1.0e9):
			boost_n += 1
			if str(o.get("rarity", "")) in RoguePools.LEGENDARY_RARITIES:
				boost_hi += 1
	var ok_s: bool = boost_n > 0 and base_hi > 0 and boost_hi == boost_n
	if ok_w and ok_l and ok_s:
		print("  ✅ PASS: 权重采样 b=%d/1000；UR/EX 权重 ×(1+m)（%s），×10 亿后 %d/%d 张是 UR/EX" % [
			hits, leg_id, boost_hi, boost_n])
		passed += 1
	else:
		print("  ❌ FAIL: 权重采样 b=%d/1000 ok_w=%s；权重断言 ok_l=%s（leg=%s plain=%s）；采样兜底 ok_s=%s %d/%d" % [
			hits, ok_w, ok_l, leg_id, plain_id, ok_s, boost_hi, boost_n])
		failed += 1

	# ── 测试 5：「吞噬共鸣」随已吞噬境界数线性（含此前已吞噬的；宠物区不吃）──
	print("\n[测试5] 吞噬共鸣：每个已吞噬境界 +4% 最终伤害")
	var br := BuildState.new()
	br.setup(pools, RandomNumberGenerator.new())
	br.take_milestone_affix(merged["devour_resonance"])
	var s0: CombatStats = br.assemble_stats()
	br.path_realm["zhutian"] = 3
	br.path_realm["generic_magic"] = 2
	var s5: CombatStats = br.assemble_stats()
	var ok_r0: bool = s0.final_dmg_mults.is_empty()
	var ok_r5: bool = _has_approx(s5.final_dmg_mults, 0.01 * 5.0) and s5.final_dmg_mults.size() == 1
	if ok_r0 and ok_r5:
		print("  ✅ PASS: 0 境 → 无加成；5 境 → final +%.0f%%" % (0.01 * 5.0 * 100.0))
		passed += 1
	else:
		print("  ❌ FAIL: 0 境=%s 5 境=%s（%s）" % [ok_r0, ok_r5, str(s5.final_dmg_mults)])
		failed += 1

	# ── 测试 6：「三思后行」→ 免费刷新次数 +1（封印之手 -1 仍可抵扣）──
	print("\n[测试6] 三思后行：免费刷新次数 1 → 2")
	var b_plain := BuildState.new()
	b_plain.setup(pools, RandomNumberGenerator.new())
	var cap_plain: int = b_plain.reroll_cap()
	var b_rr := BuildState.new()
	b_rr.setup(pools, RandomNumberGenerator.new())
	b_rr.take_milestone_affix(merged["extra_reroll"])
	var cap_affix: int = b_rr.reroll_cap()
	var cap_sealed: int = b_rr.reroll_cap(-1)
	var cap_sealed_plain: int = b_plain.reroll_cap(-1)
	if cap_plain == 1 and cap_affix == 2 and cap_sealed == 1 and cap_sealed_plain == 0:
		print("  ✅ PASS: 基础 %d / 带词条 %d / 封印之手下 %d（无词条 %d）" % [cap_plain, cap_affix, cap_sealed, cap_sealed_plain])
		passed += 1
	else:
		print("  ❌ FAIL: 基础 %d / 带词条 %d / 封印之手下 %d（无词条 %d）" % [cap_plain, cap_affix, cap_sealed, cap_sealed_plain])
		failed += 1

	# ── 测试 7：里程碑保底正面只认数据里的等级（+20）──
	# 回归：此前从 upgrade_curve 读不到 milestone_guarantee_positive_at 而落到默认 9，
	# 实际运行时 +10/+15/+20 全部保底正面，诅咒只剩 +5 一个入口。
	print("\n[测试7] 保底正面等级：仅 +20")
	var gp_ok: bool = not pools.is_guaranteed_positive(5) and not pools.is_guaranteed_positive(10) \
		and not pools.is_guaranteed_positive(15) and pools.is_guaranteed_positive(20)
	var curse_seen := false
	var all_pos := true
	for _i in range(200):
		for o in pools.draw_milestone_affix_options(false, 3):
			if str(o.get("polarity", "")) == "curse":
				curse_seen = true
		for o in pools.draw_milestone_affix_options(pools.is_guaranteed_positive(20), 3):
			if str(o.get("polarity", "")) == "curse":
				all_pos = false
	if gp_ok and curse_seen and all_pos:
		print("  ✅ PASS: +5/+10/+15 可出诅咒；+20 保底全正面")
		passed += 1
	else:
		print("  ❌ FAIL: 等级判定=%s 非保底见诅咒=%s 保底全正面=%s" % [gp_ok, curse_seen, all_pos])
		failed += 1

	# ── 总结 ──
	print("\n========================================")
	print("  结果: %d passed, %d failed" % [passed, failed])
	if failed == 0:
		print("  🎉 全部通过！")
	else:
		print("  ⚠️ 有 %d 个失败" % failed)
	print("========================================")
	quit(1 if failed > 0 else 0)


## 每条词条的可观测断言：给一个全新 BuildState 选上该词条后，应当能看到的效果。
## 新词条必须在此登记，否则落到 `_` 分支判失败。
func _check(id: String, b: BuildState) -> bool:
	var s: CombatStats = b.assemble_stats()
	match id:
		"gold_per_sec_plus":
			return is_equal_approx(b.gold_per_sec(), 3.0)
		"gold_per_sec_plus_2":
			return is_equal_approx(b.gold_per_sec(), 5.0)
		"kill_gold_plus":
			return is_equal_approx(b.per_kill_bonus(), 1.0)
		"kill_gold_plus_2":
			return is_equal_approx(b.per_kill_bonus(), 2.0)
		"gold_lump":
			return b.gold >= 80.0 * 1.03 - 0.01 and b.gold <= 160.0 * 1.03 + 0.01   # 一次性金币吃收入结算（可能双倍）
		"gold_lump_2":
			return b.gold >= 200.0 * 1.03 - 0.01 and b.gold <= 400.0 * 1.03 + 0.01
		"gold_multiplier":
			return is_equal_approx(b.gold_multiplier(), 1.15)
		"gold_multiplier_2":
			return is_equal_approx(b.gold_multiplier(), 1.25)
		"double_gold_chance":
			return is_equal_approx(b.double_gold_chance(), 0.15)
		"double_gold_chance_2":
			return is_equal_approx(b.double_gold_chance(), 0.25)
		"bond_draw_discount":
			return is_equal_approx(b.bond_draw_cost(), 25.0)   # 30 - 5
		"equip_upgrade_discount":
			b.add_gold(1000.0)
			var r: Dictionary = b.equip_upgrade()
			return b.equip_level == 1 and is_equal_approx(float(r.get("cost", -1.0)), 17.0)   # 20 - 3
		"atk_from_gold":
			return is_equal_approx(s.atk_pct_bonus, 0.05) and is_equal_approx(b.gold_multiplier(), 1.10)
		"crit_from_gold":
			return is_equal_approx(s.crit_rate, CombatStats.BASE_CRIT_RATE + 0.05) and is_equal_approx(b.gold_multiplier(), 1.10)
		"synergy_amp":
			return _check_synergy_amp(b)
		"holy_spring":
			return is_equal_approx(s.heal_on_kill_pct, 0.01)
		"vitality_core":
			# 生机核心的 1% 叠在英雄自带的基线回复上（2026-12-14 取代吸血）
			return is_equal_approx(s.hp_pct_bonus, 0.10) and is_equal_approx(s.regen_per_5s, CombatStats.BASE_REGEN_PCT_PER_5S + 0.01)
		"blood_pact":   # 血祭：受伤 +25% / 金币 +60%
			return is_equal_approx(s.dmg_taken_mult, 0.25) and is_equal_approx(b.gold_multiplier(), 1.60)
		"burn_heaven":   # 焚天：每 5s 流失 1% 生命 / 最终伤害 +20%
			return is_equal_approx(s.core_hp_loss_per_5s, 0.01) and _has_approx(s.final_dmg_mults, 0.20)
		"minimalism":   # 断舍离：金币收入 -20% / 每羁绊 +4%（全乘区同时放大，实际约 +37% 输出）；不再动羁绊池
			b.take_bond_offer({"id": "zt_lunhai_daojing"})   # 道经：攻击 +10% → 应为 10.4%
			return b.bond_pool_capacity == b.BOND_POOL_CAPACITY_BASE and is_equal_approx(b.gold_multiplier(), 0.80) \
				and is_equal_approx(b.assemble_stats().atk_pct_bonus, 0.104)
		"doom_pact":   # 厄运契约：抽取成本 +20% / 传说卡出现率 +50%
			return is_equal_approx(b.bond_draw_cost(), 36.0) and is_equal_approx(b.effect_sum("legendary_draw_chance_mult"), 0.5)
		"time_blade":   # 时之刃：攻速 -15% / 单次伤害 +40%
			return is_equal_approx(s.attack_speed, 0.85) and is_equal_approx(s.atk_ratio, 1.40)
		"glass_cannon":   # 玻璃大炮：受伤 +50% / 生命 -20% / 最终伤害 +35%
			return is_equal_approx(s.dmg_taken_mult, 0.50) and is_equal_approx(s.hp_pct_bonus, -0.20) and _has_approx(s.final_dmg_mults, 0.35)
		"misers_curse":   # 守财奴：攻击 -15% / 金币 +50% / 每秒金币 +5
			return is_equal_approx(s.atk_pct_bonus, -0.15) and is_equal_approx(b.gold_multiplier(), 1.50) and is_equal_approx(b.gold_per_sec(), 5.0)
		"fragility":   # 易碎：减伤 -20%（受伤更多）/ 暴击伤害 +50%
			return is_equal_approx(s.damage_reduction, -0.20) and is_equal_approx(s.crit_dmg, CombatStats.BASE_CRIT_DMG + 0.50)
		"extra_reroll":
			return is_equal_approx(b.effect_sum("reroll_cap_delta"), 1.0)   # 次数本身在测试 6 经大厅验证
		"devour_resonance":
			b.path_realm["zhutian"] = 2
			return _has_approx(b.assemble_stats().final_dmg_mults, 0.01 * 2.0)
		_:
			return false   # 未登记的新词条


## 联动增幅端到端：只把每条联动的效果 ×1.1，不再点亮任何联动
## （2026-12-13：天帝雷罚改成「遮天修满 + 符文·战魂 ≥2 境」的固定搭配，不再要这条词条；
##   2026-12-14：+20% → +10%，和其余输出词条同档）
func _check_synergy_amp(b: BuildState) -> bool:
	if not is_equal_approx(b.effect_sum("synergy_effect_mult"), 0.10):
		return false
	var baseline := BuildState.new()
	baseline.setup(b.pools, RandomNumberGenerator.new())
	baseline.path_realm["zhutian"] = b.pools.path_max_realm("zhutian")
	baseline.path_realm["generic_phys"] = 2
	b.path_realm = baseline.path_realm.duplicate()
	var s0: CombatStats = baseline.assemble_stats()
	var s1: CombatStats = b.assemble_stats()
	var thunder: bool = false
	for syn in b.active_synergies:
		if str(syn.get("id", "")) == "emperor_thunder_judgment":
			thunder = true
	# 战魂 2 境 → 天帝雷罚亮；有没有词条点亮的条数一样；原有每条联动效果都 ×1.1
	if not thunder or baseline.active_synergies.size() != b.active_synergies.size():
		return false
	for v in s0.final_dmg_mults:
		if not _has_approx(s1.final_dmg_mults, float(v) * 1.1):
			return false
	return true


func _has_approx(arr: Array, v: float) -> bool:
	for x in arr:
		if is_equal_approx(float(x), v):
			return true
	return false
