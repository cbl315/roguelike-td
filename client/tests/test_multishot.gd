## test_multishot.gd — 多重射 / 受击硬直回归（headless）
## 背景（2026-12 排查）：三处"纸面功能"——
##   1) 弹数键曾有两个写法（projectile_delta / projectile_count_delta），数据与解析器各认一个；
##      2026-12-06 删除遗留的 affixes.yaml 及 projectile_count_delta 别名，两端只认 projectile_delta；
##   2) 开火从不读 projectile_count，符文吞噬的弹数奖励实战不多发弹；
##   3) take_damage_from() 零调用，击退/僵直从未触发。
## 2026-12-13：多重射改成纯 AoE——额外弹只打别的敌人，一只怪最多吃一根，周围没有别的怪就不多发
##   （单体伤害不随弹数增加）；测试 5 / 6c 覆盖。
## 运行：godot --headless --path client -s tests/test_multishot.gd
extends SceneTree

const ProjectileScript := preload("res://src/scenes/entities/projectile.gd")


## 额外弹选靶的替身目标（只带 is_challenge，普通 Node2D 没有这个属性）
class StubTarget extends Node2D:
	var is_challenge: bool = false


func _init():
	print("========================================")
	print("  客户端多重射 / 受击硬直测试")
	print("========================================")

	var rng := RandomNumberGenerator.new()
	rng.randomize()
	var pools := RoguePools.new(rng)
	var build := BuildState.new()
	build.setup(pools, rng)

	var passed := 0
	var failed := 0

	# ── 测试 1：EffectResolver 解析 projectile_delta → 弹数 +1 ──
	print("\n[测试1] EffectResolver: projectile_delta → 弹数")
	var st1 := CombatStats.new()
	EffectResolver.accumulate(st1, {"projectile_delta": 1})
	if st1.projectile_count == 2:
		print("  ✅ PASS: projectile_count = %d" % st1.projectile_count)
		passed += 1
	else:
		print("  ❌ FAIL: projectile_count = %d（期望 2）" % st1.projectile_count)
		failed += 1

	# ── 测试 2：弹数下限 1（负向 projectile_delta 不会把弹数压到 0）──
	print("\n[测试2] projectile_delta 负向：弹数下限 1")
	st1 = CombatStats.new()
	EffectResolver.accumulate(st1, {"projectile_delta": -5})
	if st1.projectile_count == 1:
		print("  ✅ PASS: projectile_count = %d" % st1.projectile_count)
		passed += 1
	else:
		print("  ❌ FAIL: projectile_count = %d（期望 1）" % st1.projectile_count)
		failed += 1

	# ── 测试 3：弹数词条经 BuildState 全链路（take_milestone_affix → assemble_stats）→ 弹数 +1 ──
	print("\n[测试3] 弹数词条 effect → assemble_stats().projectile_count")
	var volley: Dictionary = {"id": "volley", "name": "齐射",
		"effect": {"projectile_delta": 1}}
	build.take_milestone_affix(volley)
	var n3: int = build.assemble_stats().projectile_count
	if n3 == 2:
		print("  ✅ PASS: 齐射词条 → projectile_count = %d" % n3)
		passed += 1
	else:
		print("  ❌ FAIL: projectile_count = %d（期望 2）" % n3)
		failed += 1

	# ── 测试 4：符文三系的弹数奖励全部进属性（数据驱动：期望值 = 各级 reward 之和）──
	print("\n[测试4] 符文三系吞噬奖励 → 弹数（初级/中级/高级）")
	var all_ok := true
	for pid in ["generic_phys", "generic_magic", "generic_summon"]:
		var expected := 1
		for idx in range(3):
			expected += int(pools.realm_reward(pid, idx).get("projectile_delta", 0))
		var s4 := CombatStats.new()
		for idx in range(3):
			EffectResolver.accumulate(s4, pools.realm_reward(pid, idx))
		var ok: bool = s4.projectile_count == expected
		print("  %s %s: 弹数 %d（期望 %d）" % ["✅" if ok else "❌", pid, s4.projectile_count, expected])
		if not ok:
			all_ok = false
	if all_ok:
		passed += 1
	else:
		failed += 1

	# ── 测试 5：满场 DPS 模型 = 单发 × 攻速 × (1 + (n-1)×0.85)；单体 DPS 不含弹数──
	print("\n[测试5] expected_dps（满场）/ single_target_dps（单体）")
	var s5 := CombatStats.new()
	s5.apply_atk_bonus()
	s5.projectile_count = 3
	var single: float = s5.expected_hit_dmg(0.0) * s5.attack_speed
	var model: float = single * (1.0 + 2.0 * CombatStats.MULTISHOT_PER_PROJ_DMG_MULT)
	if is_equal_approx(s5.expected_dps(0.0), model) and is_equal_approx(s5.single_target_dps(0.0), single):
		print("  ✅ PASS: n=3 → 满场 DPS 倍率 ×%.2f，单体 DPS 不随弹数变化" % (s5.expected_dps(0.0) / single))
		passed += 1
	else:
		print("  ❌ FAIL: dps=%.1f vs model=%.1f，单体 %.1f vs 单发×攻速 %.1f" % [
			s5.expected_dps(0.0), model, s5.single_target_dps(0.0), single])
		failed += 1

	# ── 测试 6：额外弹选靶——主目标附近的其它敌人、近者优先、半径外/本体/失效排除 ──
	print("\n[测试6] pick_scatter_targets 额外弹选靶")
	var primary := Node2D.new()
	var near_b := Node2D.new()
	var far_a := Node2D.new()
	var outside := Node2D.new()
	var freed := Node2D.new()
	freed.free()
	primary.position = Vector2.ZERO
	near_b.position = Vector2(50, 10)
	far_a.position = Vector2(100, 0)
	outside.position = Vector2(500, 0)
	var picked: Array = ProjectileScript.pick_scatter_targets(primary, [far_a, outside, primary, near_b, freed], 2, 320.0)
	var ok6: bool = picked.size() == 2 and picked[0] == near_b and picked[1] == far_a
	var none: Array = ProjectileScript.pick_scatter_targets(primary, [near_b, far_a], 0, 320.0)
	var ok6b: bool = none.is_empty()
	if ok6 and ok6b:
		print("  ✅ PASS: 近者优先选出 %d 个（near_b, far_a）；k=0 → 空" % picked.size())
		passed += 1
	else:
		print("  ❌ FAIL: picked=%d 个（期望 2：near_b, far_a），k=0 → %d 个" % [picked.size(), none.size()])
		failed += 1
	primary.free()
	near_b.free()
	far_a.free()
	outside.free()

	# ── 测试 6b：额外弹选靶同样「普通怪优先」——挑战怪离主目标最近也不抢额外弹；没有普通怪候选才落到它身上 ──
	# 金币挑战怪是补刀目标（2026-12-12）：正常清波不受它影响，与模拟端 wave_sim 同口径。
	print("\n[测试6b] 额外弹选靶：金币挑战怪是补刀目标")
	var primary6b := Node2D.new()
	var ch_near := StubTarget.new()
	ch_near.is_challenge = true
	ch_near.position = Vector2(10, 0)
	var reg_far := StubTarget.new()
	reg_far.position = Vector2(200, 0)
	var ch_far := StubTarget.new()
	ch_far.is_challenge = true
	ch_far.position = Vector2(250, 0)
	var p6b: Array = ProjectileScript.pick_scatter_targets(primary6b, [ch_near, ch_far, reg_far], 3, 320.0)
	var only6b: Array = ProjectileScript.pick_scatter_targets(primary6b, [ch_near, ch_far], 3, 320.0)
	if p6b == [reg_far] and only6b == [ch_near, ch_far]:
		print("  ✅ PASS: 有普通怪候选 → 只选普通怪（%d 个）；只剩挑战怪 → 近者优先（%d 个）" % [p6b.size(), only6b.size()])
		passed += 1
	else:
		print("  ❌ FAIL: 期望 [普通怪] / [近挑战怪, 远挑战怪]，实际 %d 个 / %d 个" % [p6b.size(), only6b.size()])
		failed += 1
	primary6b.free()
	ch_near.free()
	reg_far.free()
	ch_far.free()

	# ── 测试 6c：齐射计划——多重射是纯 AoE：一只怪最多吃一根，没有别的敌人就不多发 ──
	# 回归（2026-12-13，定位「多重射 = AoE 清怪，对单体伤害没有影响」）：此前候选不足的部分叠回主目标，
	# 满配 19 根弹全打在一只怪身上，单体伤害 ×16，涨得太快。
	print("\n[测试6c] plan_volley：额外弹只打别的敌人，不叠主目标")
	var p6c := Node2D.new()
	var a6c := StubTarget.new()
	var b6c := StubTarget.new()
	a6c.position = Vector2(40, 0)
	b6c.position = Vector2(300, 0)
	var only_main: Array = ProjectileScript.plan_volley(p6c, [p6c], 19, 320.0)
	var one_shot: Array = ProjectileScript.plan_volley(p6c, [a6c, b6c], 1, 320.0)
	var two_shots: Array = ProjectileScript.plan_volley(p6c, [a6c, b6c], 2, 320.0)
	var full: Array = ProjectileScript.plan_volley(p6c, [a6c, b6c], 19, 320.0)
	if only_main == [p6c] and one_shot == [p6c] and two_shots == [p6c, a6c] and full == [p6c, a6c, b6c]:
		print("  ✅ PASS: 只有一个怪 → 1 根；弹数 1 → 1 根；弹数 2 → 主弹 + 1 根；弹数 19、场上 3 只 → 3 根（不叠主目标）")
		passed += 1
	else:
		print("  ❌ FAIL: 根数 %d / %d / %d / %d（期望 1 / 1 / 2 / 3）" % [
			only_main.size(), one_shot.size(), two_shots.size(), full.size()])
		failed += 1
	p6c.free()
	a6c.free()
	b6c.free()

	# ── 测试 7：受击硬直——击退方向/幅度、内置冷却、精英 ×0.7、Boss 免疫 ──
	print("\n[测试7] Enemy.take_damage_from 击退 + 僵直")
	var room := Rect2(0, 0, 1000, 1000)
	var e := Enemy.new()
	e.setup(100.0, false, false, null, room)
	e.global_position = Vector2(200, 500)
	e.take_damage_from(10.0, Vector2(500, 500), false)   # 攻击源在右侧 → 向左击退
	var hit1: bool = is_equal_approx(e.current_hp, 90.0) and e._knockback_vel.x < 0.0 \
		and is_equal_approx(e._knockback_vel.length(), 110.0) and is_equal_approx(e._stun_timer, 0.12)
	# 冷却期内再受击：照常扣血，但不叠加硬直
	e._knockback_vel = Vector2.ZERO
	e._stun_timer = 0.0
	e.take_damage_from(10.0, Vector2(500, 500), false)
	var hit2: bool = is_equal_approx(e.current_hp, 80.0) and e._knockback_vel == Vector2.ZERO and e._stun_timer == 0.0
	# 冷却结束后的暴击：更大击退 + 更长僵直
	e._stagger_cd = 0.0
	e.take_damage_from(10.0, Vector2(500, 500), true)
	var hit3: bool = is_equal_approx(e._knockback_vel.length(), 160.0) and is_equal_approx(e._stun_timer, 0.22)
	print("  普通受击 %s / 冷却内不叠加 %s / 暴击 %s" % ["✅" if hit1 else "❌", "✅" if hit2 else "❌", "✅" if hit3 else "❌"])
	e.free()

	var elite := Enemy.new()
	elite.setup(100.0, false, true, null, room)
	elite.take_damage_from(10.0, Vector2.ZERO, false)
	var ok_elite: bool = is_equal_approx(elite._knockback_vel.length(), 77.0)   # 110 × 0.7
	print("  精英 ×0.7 %s（初速 %.0f）" % ["✅" if ok_elite else "❌", elite._knockback_vel.length()])
	elite.free()

	var boss := Enemy.new()
	boss.setup(1000.0, true, false, null, room)
	boss.take_damage_from(10.0, Vector2.ZERO, true)
	var ok_boss: bool = is_equal_approx(boss.current_hp, 990.0) and boss._knockback_vel == Vector2.ZERO and boss._stun_timer == 0.0
	print("  Boss 免疫硬直 %s（扣血 %.0f）" % ["✅" if ok_boss else "❌", boss.current_hp])
	boss.free()

	if hit1 and hit2 and hit3 and ok_elite and ok_boss:
		passed += 1
	else:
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
