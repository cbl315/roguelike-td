## test_equipment.gd — 客户端装备系统测试（Godot headless 或编辑器运行）
## 验证：升级曲线、里程碑词条抽取、经济效果汇总。
## 数值对齐 equipment.json：cost 22+8×n、milestones [6,12,18,24]、max_level 24。
extends SceneTree


func _init():
	print("========================================")
	print("  客户端装备系统测试")
	print("========================================")

	var rng := RandomNumberGenerator.new()
	rng.randomize()
	var pools := RoguePools.new(rng)
	var build := BuildState.new()
	build.setup(pools, rng)

	var passed := 0
	var failed := 0

	# ── 测试 1：初始等级 0，升级成本与 equipment.json 曲线一致（22+8×n）──
	print("\n[测试1] 初始状态")
	if build.equip_level == 0 and pools.equip_upgrade_cost(0) == 22.0 and pools.equip_upgrade_cost(2) == 38.0:
		print("  ✅ PASS: equip_level=0, cost=22（+8/级）")
		passed += 1
	else:
		print("  ❌ FAIL: level=%d cost0=%.0f cost2=%.0f" % [build.equip_level, pools.equip_upgrade_cost(0), pools.equip_upgrade_cost(2)])
		failed += 1

	# ── 测试 2：升级到 +1，获得 gold_per_sec ──
	print("\n[测试2] 升级到 +1 → gold_per_sec")
	build.add_gold(1000)
	var r1: Dictionary = build.equip_upgrade()
	if build.equip_level == 1 and build.gold_per_sec() >= 1.0:
		print("  ✅ PASS: level=%d, gold_per_sec=%.1f" % [build.equip_level, build.gold_per_sec()])
		passed += 1
	else:
		print("  ❌ FAIL: level=%d gps=%.1f" % [build.equip_level, build.gold_per_sec()])
		failed += 1

	# ── 测试 3：升级到 +2，获得 per_kill_gold ──
	print("\n[测试3] 升级到 +2 → per_kill_bonus")
	var r2: Dictionary = build.equip_upgrade()
	if build.equip_level == 2 and build.per_kill_bonus() >= 0.5:
		print("  ✅ PASS: level=%d, per_kill=%.1f" % [build.equip_level, build.per_kill_bonus()])
		passed += 1
	else:
		print("  ❌ FAIL: level=%d pkb=%.1f" % [build.equip_level, build.per_kill_bonus()])
		failed += 1

	# ── 测试 4：升级到 +6（里程碑）→ 出 3 选 1 词条候选（milestones=6/12/18/24）──
	print("\n[测试4] 里程碑守卫：+6 先被拦截 → 通过后词条三选一")
	# 先升到 +5（非里程碑，畅通）
	while build.equip_level < 5:
		build.add_gold(1000)
		build.equip_upgrade()
	# 下一级 +6 是里程碑且守关者未击杀 → 拦截：不扣费、不升级
	var gold_before: float = build.gold
	var blocked: Dictionary = build.equip_upgrade()
	var guard_ok: bool = blocked.get("blocked", false) and int(blocked.get("milestone", 0)) == 6 \
		and is_equal_approx(build.gold, gold_before) and build.equip_level == 5
	# 击杀守关者 → 解锁；再升级直接通过并出 3 选 1 词条候选
	var ms6_opts: Array = []
	if guard_ok:
		build.clear_equip_guard(6)
		build.add_gold(1000)
		var r: Dictionary = build.equip_upgrade()
		ms6_opts = r.get("milestone_options", [])
	if guard_ok and build.equip_level == 6 and ms6_opts.size() == 3:
		var pick0: Dictionary = ms6_opts[0]
		build.take_milestone_affix(pick0)
		print("  ✅ PASS: +6 被拦截（不扣费），守关者通过后 3 候选，已选 %s (%s)" % [pick0.get("name", "?"), pick0.get("polarity", "?")])
		passed += 1
	else:
		print("  ❌ FAIL: guard_ok=%s level=%d opts=%d" % [guard_ok, build.equip_level, ms6_opts.size()])
		failed += 1

	# ── 测试 5：升满 +24（max_level=24），每个里程碑选一个词条 ──
	print("\n[测试5] 升满到 +24")
	while build.equip_level < pools.equip_max_level():
		build.add_gold(1000)
		var r := build.equip_upgrade()
		if r.get("blocked", false):
			# 里程碑守卫拦截（+10/+15/+20）：模拟击杀守关者后重试
			# （旧写法无视拦截直接重试 → equip_level 不变 → 死循环）
			build.clear_equip_guard(int(r["milestone"]))
			continue
		if r.is_empty():
			print("  ❌ FAIL: upgrade failed at level %d" % build.equip_level)
			failed += 1
			break
		var opts: Array = r.get("milestone_options", [])
		if not opts.is_empty():
			build.take_milestone_affix(opts[0])
	if build.equip_level == pools.equip_max_level():
		# 尝试再升级应失败
		var r_next: Dictionary = build.equip_upgrade()
		if r_next.is_empty():
			print("  ✅ PASS: max level %d, upgrade blocked" % pools.equip_max_level())
			passed += 1
		else:
			print("  ❌ FAIL: exceeded max level")
			failed += 1
	else:
		failed += 1

	# ── 测试 6：里程碑词条数 ≥ 3（+6/+12/+18/+24 各选一个）──
	print("\n[测试6] 里程碑词条数")
	if build.equip_affixes.size() >= 3:
		print("  ✅ PASS: %d affixes from milestones" % build.equip_affixes.size())
		passed += 1
	else:
		print("  ❌ FAIL: only %d affixes (expected >=3)" % build.equip_affixes.size())
		failed += 1

	# ── 测试 7：经济属性汇总正确 ──
	# 三个数都从持续效果池（逐级收入 + 已选词条）汇总。拿到的词条里可能有诅咒「断舍离」（金币 −20%，2026-12-13 起），
	# 金币乘区会小于 1——按实际拿到的词条算，不写死 ≥ 1
	print("\n[测试7] 经济属性汇总")
	var gps: float = build.gold_per_sec()
	var pkb: float = build.per_kill_bonus()
	var gm: float = build.gold_multiplier()
	var expect: Dictionary = {"gold_per_sec_delta": 0.0, "per_kill_gold_delta": 0.0, "gold_mult": 0.0, "gold_gain_mult": 0.0}
	for eff in build.accumulated_effects:
		for key in expect:
			expect[key] += float(eff.get(key, 0.0))
	var ok7: bool = is_equal_approx(gps, float(expect["gold_per_sec_delta"])) \
		and is_equal_approx(pkb, float(expect["per_kill_gold_delta"])) \
		and is_equal_approx(gm, 1.0 + float(expect["gold_mult"]) + float(expect["gold_gain_mult"])) and gps > 0.0
	if ok7:
		print("  ✅ PASS: gps=%.1f pkb=%.1f gold_mult=%.2f（按已选词条逐项汇总）" % [gps, pkb, gm])
		passed += 1
	else:
		print("  ❌ FAIL: gps=%.1f pkb=%.1f gold_mult=%.2f，期望 %s" % [gps, pkb, gm, str(expect)])
		failed += 1

	# ── 测试 8：Bug回归 — gold_per_sec 显示绝对值不是百分比 ──
	print("\n[测试8] Bug回归: 经济效果值是绝对值")
	# gold_per_sec_delta=1.0 应该是"每秒+1金币"，不是"+100%"
	var test_eff: Dictionary = {"gold_per_sec_delta": 1.0}
	var desc: String = pools._effect_to_text(test_eff)
	if desc.find("+1") >= 0 and desc.find("100") < 0:
		print("  ✅ PASS: '%s' 显示绝对值" % desc)
		passed += 1
	else:
		print("  ❌ FAIL: '%s' 应显示 +1 不是百分比" % desc)
		failed += 1

	# ── 测试 9：Bug回归 — 升级奖励不含非effect字段 ──
	print("\n[测试9] Bug回归: 升级奖励过滤非effect字段")
	var raw_reward: Dictionary = pools.equip_level_reward(3)
	# per_level_income 条目含 level/milestone 等非effect字段
	# _clean_reward 应该过滤掉它们
	# 直接检查 build 的 accumulated_effects 没有混入 level/milestone 字段
	var has_junk := false
	for eff in build.accumulated_effects:
		if eff.has("level") or eff.has("milestone") or eff.has("milestone_guaranteed_positive"):
			has_junk = true
			break
	if not has_junk:
		print("  ✅ PASS: accumulated_effects 无非effect字段")
		passed += 1
	else:
		print("  ❌ FAIL: accumulated_effects 含 level/milestone 等垃圾字段")
		failed += 1

	# ── 总结 ──
	print("\n========================================")
	print("  结果: %d passed, %d failed" % [passed, failed])
	if failed == 0:
		print("  🎉 全部通过！")
	else:
		print("  ⚠️ 有 %d 个失败" % failed)
	print("========================================")
	quit()
