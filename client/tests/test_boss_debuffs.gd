## test_boss_debuffs.gd — BossDebuffs 运行时单测（--script 模式可独立跑，不依赖 autoload）
extends SceneTree


func _init() -> void:
	var fails: int = 0
	var BDP := load("res://src/systems/boss_debuffs.gd")

	# 测试1：setup 加载池 + 抽 3
	var bd = BDP.new()
	var rng := RandomNumberGenerator.new()
	rng.randomize()
	bd.setup(rng)
	var picked: Array = bd.get("_picked")
	var pool: Array = bd.get("_pool")
	if picked.size() != 3:
		print("  FAIL: 抽取数量 %d != 3" % picked.size())
		fails += 1
	else:
		print("  PASS: 抽取 3 个 debuff（池 %d 个可用）" % pool.size())

	# 测试2：17 条全部进池（与模拟端同池）。大招禁制随大招系统进池；
	# 不动如山 2026-12-06 进池——客户端早有受击僵直 / 击退 / 减速，"无控制技能"的过滤理由早已过期。
	var ids: Array = []
	for b in pool:
		ids.append(str(b.get("id", "")))
	if ids.has("ult_seal") and ids.has("mirror_armor") and ids.has("immovable") and pool.size() == 17:
		print("  PASS: 池 %d 条全部可抽（含大招禁制 / 镜面之甲 / 不动如山）" % pool.size())
	else:
		print("  FAIL: 池 %d 条（期望 17），ult_seal=%s mirror_armor=%s immovable=%s" % [
			pool.size(), ids.has("ult_seal"), ids.has("mirror_armor"), ids.has("immovable")])
		fails += 1

	# 测试3：Boss 波激活 / 非 Boss 波返回空
	var deb: Dictionary = bd.on_wave_started(10)
	if deb.is_empty() or deb.get("name", "") == "":
		print("  FAIL: 第10波应激活 debuff")
		fails += 1
	else:
		print("  PASS: 第10波激活『%s』" % deb.get("name"))
	if not bd.on_wave_started(11).is_empty():
		print("  FAIL: 第11波不应激活")
		fails += 1
	else:
		print("  PASS: 第11波无 debuff")

	# 测试4：属性修改 + 恢复（以暴伤为例，抽到的可能是任意 key——统一验证 modify_stats 不炸且波结束恢复）
	var CS := load("res://src/core/combat_stats.gd")
	var stats = CS.new()
	stats.apply_atk_bonus()
	var crit_before: float = stats.crit_dmg
	bd.modify_stats(stats)   # 波内
	bd.on_wave_finished()
	var stats2 = CS.new()
	stats2.apply_atk_bonus()
	bd.modify_stats(stats2)  # 波后 → 空操作
	print("  PASS: modify_stats 运行无错（暴伤 %.2f → 波后基线 %.2f）" % [stats.crit_dmg, stats2.crit_dmg])

	# 测试5：预告 next_boss
	var nb: Dictionary = bd.next_boss(1)
	print("  %s: next_boss(1) = %s" % ["PASS" if int(nb.get("wave", 0)) in [10, 20, 30] else "FAIL", nb])

	# 测试6：应对道具——换（reroll 槽位后 name 属于池、结构合法）
	var idx: int = int(nb.get("idx", 0))
	var before: String = nb.get("name", "")
	var rerolled: Dictionary = bd.reroll_slot(idx, rng)
	if rerolled.has("debuff") and rerolled.has("name"):
		print("  PASS: reroll_slot →『%s』（换前『%s』）" % [rerolled.get("name"), before])
	else:
		print("  FAIL: reroll 返回结构非法 %s" % rerolled)
		fails += 1

	# 测试7：应对道具——删（remove 后 next_boss 标记 removed，波不激活）
	bd.remove_slot(idx)
	var nb2: Dictionary = bd.next_boss(1)
	if nb2.get("removed", false):
		var wave_after_remove: Dictionary = bd.on_wave_started(int(nb2.get("wave", 0)))
		if wave_after_remove.is_empty() or not bd.is_active():
			print("  PASS: remove → 预告标记 removed 且 Boss 波无 debuff 生效")
		else:
			print("  FAIL: 删除后 Boss 波仍有 debuff 激活")
			fails += 1
	else:
		print("  FAIL: remove 未标记 removed")
		fails += 1

	# 测试8：镜面之甲（2026-12-06 重做）——与伤害量脱钩：按命中次数扣最大生命 %，任意 1 秒内合计封顶
	# 回归：旧实现"命中伤害 × 20%"且无视无敌帧，中后期构筑在 Boss 波开打几秒内被自己打死（越强死得越快）。
	var per := 5.0      # 0.5% × 1000 血
	var cap := 20.0     # 2% × 1000 血
	var win: Array = []          # [[时刻, 已扣], …]，由调用方记账
	var drained := 0.0
	for i in range(10):          # 一秒内 10 发（多重射）：前 4 发各扣 5，后 6 发被每秒上限吃掉
		var d: float = BDP.mirror_drain(win, 0.1 * i, per, cap)
		drained += d
		if d > 0.0:
			win.append([0.1 * i, d])
	fails += _check(is_equal_approx(drained, 20.0) and win.size() == 4,
		"一秒 10 发：只扣 %.0f（= 每秒上限），实际入账 %d 发" % [drained, win.size()],
		"一秒 10 发应只扣 20（上限），实扣 %.1f、入账 %d 发" % [drained, win.size()])
	# 窗口滚动：t=1.05 时 t=0 那笔滚出窗口 → 这一秒已扣 15 → 这一发又能扣 5
	var d2: float = BDP.mirror_drain(win, 1.05, per, cap)
	fails += _check(is_equal_approx(d2, 5.0) and win.size() == 3,
		"窗口滚动：最早一笔滚出后额度恢复（t=1.05 这一发扣 %.0f）" % d2,
		"t=1.05 应扣 5（窗口剩 3 笔 = 15），实扣 %.1f、窗口 %d 笔" % [d2, win.size()])
	var win2: Array = []
	var low := 0.0
	for i in range(5):           # 低频：每秒 1 发，不受上限影响
		var d3: float = BDP.mirror_drain(win2, 1.0 * i, per, cap)
		low += d3
		if d3 > 0.0:
			win2.append([1.0 * i, d3])
	fails += _check(is_equal_approx(low, 25.0), "低频每秒 1 发 ×5：每发都扣（共 %.0f）" % low,
		"每秒 1 发不受上限影响，应扣 25，实扣 %.1f" % low)
	fails += _check(is_equal_approx(BDP.mirror_drain([], 0.0, per, 0.0), 5.0), "不设上限（cap = 0）：每发都扣",
		"cap=0 应不封顶（期望 5）")

	# 测试9：未生效为零；生效后按数据给值（镜面之甲 / 大招禁制）
	var mirror_entry: Dictionary = {}
	var seal_entry: Dictionary = {}
	for b in pool:
		if str(b.get("id", "")) == "mirror_armor":
			mirror_entry = b
		elif str(b.get("id", "")) == "ult_seal":
			seal_entry = b
	bd.on_wave_finished()
	var ok0: bool = bd.reflect_per_hit(1000.0) == 0.0 and bd.reflect_cap_per_sec(1000.0) == 0.0 \
			and bd.ult_energy_mult() == 1.0
	var mdeb: Dictionary = mirror_entry.get("debuff", {})
	bd._picked[0] = mirror_entry
	bd.on_wave_started(10)
	var ok_m: bool = is_equal_approx(bd.reflect_per_hit(1000.0), 1000.0 * float(mdeb.get("reflect_hp_pct_per_hit", 0.0))) \
			and is_equal_approx(bd.reflect_cap_per_sec(1000.0), 1000.0 * float(mdeb.get("reflect_hp_pct_per_sec", 0.0)))
	bd.on_wave_finished()
	var seal_mult: float = float((seal_entry.get("debuff", {}) as Dictionary).get("ult_energy_mult", 1.0))
	bd._picked[0] = seal_entry
	bd.on_wave_started(10)
	var ok_s: bool = is_equal_approx(bd.ult_energy_mult(), seal_mult) and seal_mult < 1.0
	bd.on_wave_finished()
	fails += _check(ok0 and ok_m, "镜面之甲：未生效为 0；生效后每次命中 %.1f、每秒上限 %.1f（1000 血）" % [
		1000.0 * float(mdeb.get("reflect_hp_pct_per_hit", 0.0)), 1000.0 * float(mdeb.get("reflect_hp_pct_per_sec", 0.0))],
		"镜面之甲读数不对（未生效 %s / 生效 %s）" % [ok0, ok_m])
	fails += _check(ok_s, "大招禁制：未生效 ×1，生效时能量获取倍率 ×%.1f" % seal_mult,
		"大招禁制倍率不对（生效 %s）" % ok_s)

	# 测试10：效果说明（2026-12-06：此前预告只有名字和图标，玩家不知道 debuff 到底削什么）
	# 池里每条都要有 desc；next_boss 带出 desc 供 HUD 预告条 / Boss 波常驻显示；删掉的槽位 desc 为空。
	var no_desc: Array = []
	for b in pool:
		if str(b.get("desc", "")).strip_edges() == "":
			no_desc.append(str(b.get("id", "")))
	fails += _check(no_desc.is_empty(), "进池的 %d 条 debuff 都带效果说明" % pool.size(),
		"这些 debuff 缺 desc: %s" % [no_desc])
	bd._picked[0] = pool[0]
	var nb3: Dictionary = bd.next_boss(1)
	var desc_ok: bool = str(nb3.get("desc", "\u0000")) == str(pool[0].get("desc", ""))
	bd.remove_slot(0)
	var removed_desc: String = str(bd.next_boss(1).get("desc", "\u0000"))
	fails += _check(desc_ok and removed_desc == "",
		"next_boss 带出效果说明『%s』；删除后为空" % nb3.get("desc", ""),
		"next_boss 的 desc 不对（与槽位一致 %s，删除后 '%s'）" % [desc_ok, removed_desc])

	# 测试11：「换」不会换回同一个（GDD §13：换"一个新的"）。
	# 回归（2026-12-06）：原先是全池随机，1/16 的概率花 40 金原地不动。
	var same_count: int = 0
	var rng2 := RandomNumberGenerator.new()
	rng2.seed = 20261206
	bd.setup(rng2)
	for slot in range(3):
		for i in range(200):
			var old_id: String = str(bd._picked[slot].get("id", ""))
			if str(bd.reroll_slot(slot, rng2).get("id", "")) == old_id:
				same_count += 1
	fails += _check(same_count == 0 and pool.size() == 17, "换 600 次：没有一次换回原 debuff；重复 setup 后池仍是 %d 条" % pool.size(),
		"换 %d 次换回了原来的；重复 setup 后池 %d 条（期望 17）" % [same_count, pool.size()])

	# 测试12：不动如山——Boss 波内全部敌人免疫控制：伤害照扣，不击退、不僵直、减速无效；波结束恢复
	var immovable: Dictionary = {}
	for b in pool:
		if str(b.get("id", "")) == "immovable":
			immovable = b
	var room := Rect2(0, 0, 1000, 1000)
	bd._picked[0] = immovable
	bd.on_wave_started(10)
	var e = Enemy.new()
	e.setup(100.0, false, false, null, room)
	bd.modify_enemy(e, false)
	var was_immune: bool = e.cc_immune
	e.take_damage_from(10.0, Vector2.ZERO, true)
	e.apply_slow(0.3, 1.0)
	var cc_ok: bool = was_immune and is_equal_approx(e.current_hp, 90.0) and e._knockback_vel == Vector2.ZERO \
			and e._stun_timer == 0.0 and e._slow_pct == 0.0
	e.free()
	bd.on_wave_finished()
	var e2 = Enemy.new()
	e2.setup(100.0, false, false, null, room)
	bd.modify_enemy(e2, false)
	e2.take_damage_from(10.0, Vector2.ZERO, true)
	var restored: bool = not e2.cc_immune and e2._stun_timer > 0.0 and e2._knockback_vel != Vector2.ZERO
	e2.free()
	fails += _check(cc_ok and restored, "不动如山：波内免疫控制（扣血 90、无击退 / 僵直 / 减速），波后恢复",
		"不动如山不对（波内 %s，波后 %s）" % [cc_ok, restored])

	# 测试13：禁疗之印 / 贪婪之噬 / 羁绊压制的读数（调用点在 game_manager：所有 Hero.heal 都乘 healing_mult）
	for entry in pool:
		var eid: String = str(entry.get("id", ""))
		if eid == "heal_seal" or eid == "greed_devour" or eid == "bond_suppress":
			bd._picked[0] = entry
			bd.on_wave_started(10)
			if eid == "heal_seal":
				var hm: float = bd.healing_mult()
				fails += _check(is_equal_approx(hm, 0.3), "禁疗之印：回血倍率 ×%.1f（弹道吸血 / 节拍回复 / 击杀回血）" % hm,
					"禁疗之印倍率不对（%.2f）" % hm)
			elif eid == "greed_devour":
				# 2026-12-12 击杀即得后击杀金币是整波收入：-50% → -20%（与 boss_debuffs.yaml 同值）
				fails += _check(is_equal_approx(bd.modify_gold(10.0), 8.0), "贪婪之噬：击杀金币 10 → 8",
					"贪婪之噬不对（10 → %.1f）" % bd.modify_gold(10.0))
			else:
				# 羁绊压制：造成的伤害 -30% = 最终伤害 ×0.7。final_dmg_mults 每条是「+x」增量（Π(1+x)），塞的是 -0.3 本身。
				# 回归（2026-12-13）：原先塞 1.0 + x = 0.7，算出来是 ×1.7——Boss 波里反而 +70% 增伤。
				var cs = CS.new()
				bd.modify_stats(cs)
				var fm: float = CS.final_mult(cs.final_dmg_mults)
				fails += _check(cs.final_dmg_mults.size() == 1 and is_equal_approx(cs.final_dmg_mults[0], -0.3)
					and is_equal_approx(fm, 0.7),
					"羁绊压制：造成的伤害 ×%.2f（塞一条 +(-0.3) 的最终伤害乘区）" % fm,
					"羁绊压制不对（乘区 %s → ×%.2f，应为 ×0.7）" % [str(cs.final_dmg_mults), fm])
			bd.on_wave_finished()
	bd._picked[0] = {}
	fails += _check(bd.healing_mult() == 1.0 and is_equal_approx(bd.modify_gold(10.0), 10.0),
		"未生效时：回血 ×1、金币不变", "未生效时读数不为默认值")

	# 测试14：单发之咒（2026-12-13 加强）——弹数减半，向下取整，至少保留 1 发；多重射是纯 AoE，单体伤害不变
	var curse: Dictionary = {}
	for entry in pool:
		if str(entry.get("id", "")) == "single_shot_curse":
			curse = entry
	var half_ok: bool = curse.has("debuff") and is_equal_approx(float(curse["debuff"].get("projectile_mult", 0.0)), 0.5) \
		and not curse["debuff"].has("projectile_delta")
	bd._picked[0] = curse
	bd.on_wave_started(10)
	var got: Array = []
	var single_ok: bool = true
	for n in [1, 2, 3, 4, 7, 9, 19]:
		var st = CS.new()
		st.projectile_count = n
		var hit_before: float = st.expected_hit_dmg(20.0)
		bd.modify_stats(st)
		got.append(st.projectile_count)
		single_ok = single_ok and is_equal_approx(st.expected_hit_dmg(20.0), hit_before)
	fails += _check(half_ok and got == [1, 1, 1, 2, 3, 4, 9],
		"单发之咒：弹数减半（向下取整、至少 1 发）——1/2/3/4/7/9/19 根 → %s" % str(got),
		"单发之咒不对（数据 %s，结果 %s）" % [str(curse.get("debuff", {})), str(got)])
	fails += _check(single_ok, "单发之咒：单体伤害不变（多重射是纯 AoE，只削清场）", "单发之咒改了单发伤害")
	bd.on_wave_finished()
	var after = CS.new()
	after.projectile_count = 19
	bd.modify_stats(after)
	fails += _check(after.projectile_count == 19, "波结束：弹数恢复 19", "波结束后弹数 %d" % after.projectile_count)
	bd._picked[0] = {}

	print("\n========================================")
	if fails == 0:
		print("  BossDebuffs 测试: 全部通过")
	else:
		print("  BossDebuffs 测试: %d 失败" % fails)
	quit(1 if fails > 0 else 0)


func _check(cond: bool, ok_msg: String, fail_msg: String) -> int:
	if cond:
		print("  PASS: %s" % ok_msg)
		return 0
	print("  FAIL: %s" % fail_msg)
	return 1
