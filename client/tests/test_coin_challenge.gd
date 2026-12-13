## test_coin_challenge.gd — 金币挑战怪（headless）
## 2026-12-12「击杀即得 + 挑战」：清波奖励 / 时间奖励取消，那份钱摊进击杀金币（5.70 / 7.45 / 11.45）；
## 每波提供一个可选的金币挑战——玩家手动开启（E 键 / HUD 按钮）后挑战怪才登场，会朝英雄扔金币弹，
## 计时结束前全部击杀才有挑战奖励，超时没杀完的逃跑。
## 这里锁五件事：两端数值同值（economy.json）、开启 / 预告 / 登场 / 进度 / 达成 / 超时逃跑的状态机、
## 挑战怪的移动与攻击（含「瞬移」回归）、索敌「普通怪优先」，以及 HUD 按钮 + game_manager 的接线
## （含冷却显示：开过了 / 剩余时间不够 / 波间 → 按钮置灰写「冷却 Ns」）；外加波数上限（2026-12-13：只到第 20 波）。
## 运行：godot --headless --path client -s tests/test_coin_challenge.gd
extends SceneTree

var _frames := 0
var _passed := 0
var _failed := 0
var _main: Node = null


func _process(_delta: float) -> bool:
	_frames += 1
	if _frames == 3:
		_run()
	elif _frames == 8:
		_run_wiring()
	elif _frames == 13:
		_run_cooldown()
	return false


func _check(ok: bool, title: String, detail: String = "") -> void:
	if ok:
		_passed += 1
		print("  ✅ PASS: %s" % title)
	else:
		_failed += 1
		print("  ❌ FAIL: %s%s" % [title, "　→ " + detail if detail != "" else ""])


## 带射程的英雄替身（挑战怪停在英雄射程的 70% 处）
class StubHero extends Node2D:
	var attack_range: float = 600.0


func _make_spawner(hero: Node2D = null) -> Node:
	var sp: Node = load("res://src/systems/wave_spawner.gd").new()
	var timer := Timer.new()
	timer.name = "SpawnTimer"
	timer.one_shot = true
	sp.add_child(timer)
	root.add_child(sp)
	sp.setup(hero if hero != null else Node2D.new(), GameConst.ROOM_RECT)
	return sp


func _free_spawner(sp: Node) -> void:
	for e in sp.active_enemies().duplicate():
		if is_instance_valid(e):
			e.free()
	sp._active_enemies.clear()
	sp.queue_free()


## 把 spawner 的挑战怪按「开波 → 开启 → 预告结束」放出来
func _start_and_spawn(sp: Node, wave: int) -> Array:
	sp.start_wave(wave)
	sp._spawn_timer.stop()
	sp.start_challenge()
	sp._challenge_timer.stop()
	sp._on_challenge_timer_timeout()
	var out: Array = []
	for e in sp.active_enemies():
		if (e as Enemy).is_challenge:
			out.append(e)
	return out


func _enemy_projectiles() -> Array:
	var out: Array = []
	for c in root.get_children():
		if c.get_script() != null and str(c.get_script().resource_path).ends_with("projectile.gd"):
			out.append(c)
	return out


func _run() -> void:
	print("========================================")
	print("  金币挑战怪")
	print("========================================")
	var econ: Dictionary = DataLoader._read_json("economy.json")
	var income: Dictionary = econ.get("income", {})
	var ch: Dictionary = econ.get("challenge", {})

	# ── 1) 击杀即得：客户端数值 = economy.json；没有清波奖励 / 时间奖励 ──
	print("\n[测试1] 击杀金币与挑战参数：客户端 = economy.json")
	var hero := StubHero.new()
	hero.global_position = GameConst.ROOM_RECT.get_center()   # 英雄在房间中央
	root.add_child(hero)
	var normal := Enemy.new()
	normal.setup(100.0, false, false, hero, GameConst.ROOM_RECT)
	var elite := Enemy.new()
	elite.setup(100.0, false, true, hero, GameConst.ROOM_RECT)
	var boss := Enemy.new()
	boss.setup(1000.0, true, false, hero, GameConst.ROOM_RECT)
	var rewards_ok: bool = is_equal_approx(normal.kill_reward, float(income.get("per_kill", 0.0))) \
		and is_equal_approx(elite.kill_reward, float(income.get("per_kill_elite", 0.0))) \
		and is_equal_approx(boss.kill_reward, float(income.get("per_kill_boss", 0.0)))
	normal.free()
	elite.free()
	boss.free()
	var sp: Node = _make_spawner(hero)
	var consts_ok: bool = is_equal_approx(sp.CHALLENGE_HP_SHARE_BASE, float(ch.get("hp_share_base", -1.0))) \
		and is_equal_approx(sp.CHALLENGE_HP_SHARE_PER_LEVEL, float(ch.get("hp_share_per_level", -1.0))) \
		and is_equal_approx(sp.CHALLENGE_REWARD_BASE, float(ch.get("reward_base", -1.0))) \
		and is_equal_approx(sp.CHALLENGE_REWARD_PER_LEVEL, float(ch.get("reward_per_level", -1.0)))
	var tiers: Array = ch.get("count_tiers", [])
	for t in tiers:
		var hit: bool = false
		for ct in sp.CHALLENGE_COUNT_TIERS:
			if int(ct[0]) == int(t["from"]) and int(ct[1]) == int(t["count"]):
				hit = true
		consts_ok = consts_ok and hit
	consts_ok = consts_ok and tiers.size() == sp.CHALLENGE_COUNT_TIERS.size() \
		and sp.CHALLENGE_MAX_WAVE == int(ch.get("max_wave", -1))
	_check(rewards_ok and consts_ok, "击杀金币 %.2f / %.2f / %.2f，挑战只数 / 血量占比 / 奖励 / 只到第几波与 economy.json 同值" % [
		float(income.get("per_kill", 0.0)), float(income.get("per_kill_elite", 0.0)), float(income.get("per_kill_boss", 0.0))],
		"击杀金币 %s / 挑战参数 %s" % [rewards_ok, consts_ok])
	var gm_src: String = FileAccess.get_file_as_string("res://src/systems/game_manager.gd")
	_check(not income.has("per_wave_clear") and not gm_src.contains("(30.0 + 5.0 * current_wave)")
		and not gm_src.contains("time_bonus"), "清波奖励 / 时间奖励已取消（数据与 game_manager 都没有）")

	# ── 2) 数值曲线：只数分档 / 奖励与血量随等级上涨；过了上限的波没有挑战 ──
	print("\n[测试2] 只数分档 / 奖励 / 单只血量；只到第 %d 波" % sp.CHALLENGE_MAX_WAVE)
	var last: int = sp.CHALLENGE_MAX_WAVE   # 最后一个有挑战的波（下面另有一个 cap 是位移上限，别混）
	var counts: Array = []
	for w in [1, 5, 6, 12, 13, 20, 21, 30]:
		counts.append(sp.challenge_count(w))
	var counts_ok: bool = counts == [1, 1, 2, 2, 3, 3, 0, 0] and last == 20
	_check(counts_ok, "只数：w1–5 一只、w6–12 两只、w13–20 三只；w21 起（过了上限）没有挑战", str(counts))
	var bounties_ok: bool = is_equal_approx(sp.challenge_bounty(1), sp.CHALLENGE_REWARD_BASE + sp.CHALLENGE_REWARD_PER_LEVEL) \
		and sp.challenge_bounty(last) > sp.challenge_bounty(10) and sp.challenge_bounty(10) > sp.challenge_bounty(1)
	_check(bounties_ok, "奖励随等级上涨：w1 %.0f → w10 %.0f → w%d %.0f 金" % [
		sp.challenge_bounty(1), sp.challenge_bounty(10), last, sp.challenge_bounty(last)])
	var hp13: float = sp.challenge_unit_hp(13)
	var share13: float = sp.CHALLENGE_HP_SHARE_BASE + sp.CHALLENGE_HP_SHARE_PER_LEVEL * 13.0
	_check(is_equal_approx(hp13 * 3.0, WaveCurves.wave_total_hp(13) * share13)
		and sp.challenge_unit_hp(last) > 0.0 and sp.challenge_unit_hp(last + 1) == 0.0,
		"单只血量 = 本波曲线总血量 ×（%.2f + %.3f × 等级）÷ 只数（w13：%.0f）；上限之后单只血量 0" % [
			sp.CHALLENGE_HP_SHARE_BASE, sp.CHALLENGE_HP_SHARE_PER_LEVEL, hp13],
		"w13 单只 %.1f，期望 %.1f" % [hp13, WaveCurves.wave_total_hp(13) * share13 / 3.0])

	# ── 2b) 波数上限：过了上限的波开不了，「到头了」的判定 ──
	print("\n[测试2b] 波数上限：上限那一波照常有；过了就开不了")
	sp.start_wave(last + 1)
	sp._spawn_timer.stop()
	var no_challenge: bool = sp._challenge_total == 0 and not sp.challenge_available() and sp.start_challenge() == false \
		and sp._challenge_timer.is_stopped() and not sp._challenge_active
	var ended_ok: bool = sp.challenge_ended(last + 1, false) and sp.challenge_ended(last + 1, true) \
		and sp.challenge_ended(last, true) and not sp.challenge_ended(last, false) and not sp.challenge_ended(last - 1, true)
	_check(no_challenge and ended_ok,
		"第 %d 波：没有挑战、按了不开；challenge_ended = 过了上限那一波，或正卡在它的波间" % (last + 1),
		"开不了 %s / 判定 %s" % [no_challenge, ended_ok])
	sp.start_wave(last)
	sp._spawn_timer.stop()
	_check(sp._challenge_total == 3 and sp.challenge_available(), "上限那一波（第 %d 波）照常：三只、可以开" % last,
		"只数 %d / 可开 %s" % [sp._challenge_total, sp.challenge_available()])
	sp._challenge_offered = false   # 收尾：不留一个「可开」的挑战给后面的用例
	_free_spawner(sp)

	# ── 3) 手动开启 → 预告 → 登场 → 进度 → 达成 ──
	sp = _make_spawner(hero)
	print("\n[测试3] 手动开启：开波只给「可开」→ 按下 → 预告 %.1fs → 登场 → 杀一只跳一次进度 → 全部击杀发挑战奖励" % sp.CHALLENGE_TELEGRAPH)
	var progress: Array = []
	var completed: Array = []
	var failed: Array = []
	var started: Array = []
	sp.challenge_progress.connect(func(k: int, t: int, b: float) -> void: progress.append([k, t, b]))
	sp.challenge_completed.connect(func(w: int, b: float) -> void: completed.append([w, b]))
	sp.challenge_failed.connect(func(w: int) -> void: failed.append(w))
	sp.challenge_started.connect(func(t: int, b: float) -> void: started.append([t, b]))
	sp.start_wave(13)
	sp._spawn_timer.stop()
	_check(sp.challenge_available() and sp._challenge_timer.is_stopped() and sp.active_enemies().is_empty(),
		"开波后挑战只是「可开」：怪不在场上，也不自动登场（要玩家按）",
		"可开 %s / 预告计时停着 %s / 场上 %d" % [sp.challenge_available(), str(sp._challenge_timer.is_stopped()), sp.active_enemies().size()])
	var opened: bool = sp.start_challenge()
	var once: bool = not sp.challenge_available() and not sp.start_challenge()
	_check(opened and once and not sp._challenge_timer.is_stopped() \
		and is_equal_approx(sp._challenge_timer.wait_time, sp.CHALLENGE_TELEGRAPH) and started.is_empty(),
		"开启成功：进入预告（怪还没出场）；再按无效——每波一次")
	sp._challenge_timer.stop()
	sp._on_challenge_timer_timeout()
	var ch_list: Array = []
	for e in sp.active_enemies():
		if (e as Enemy).is_challenge:
			ch_list.append(e)
	var spawn_ok: bool = ch_list.size() == 3
	var inside_room: bool = true
	var far_enough: bool = true
	var at_mark: bool = true
	for i in ch_list.size():
		var en: Enemy = ch_list[i]
		spawn_ok = spawn_ok and en.kill_reward == 0.0 and not en.is_boss and not en.is_elite \
			and is_equal_approx(en.max_hp, hp13) and is_equal_approx(en._challenge_hold_dist, 600.0 * 0.7) \
			and is_equal_approx(en.leak_damage, 40.0 + 5.0 * 13.0)   # 金币弹单发的基数：精英同式
		inside_room = inside_room and GameConst.ROOM_RECT.has_point(en.global_position)
		far_enough = far_enough and en.global_position.distance_to(hero.global_position) >= 400.0   # 出生 500–800
		at_mark = at_mark and i < sp._challenge_positions.size() and en.global_position == sp._challenge_positions[i]
	_check(spawn_ok and inside_room and far_enough and at_mark,
		"3 只登场：不掉金币、血量 %.0f、停在英雄射程 70%% 处、落在预告点上、房间内且不贴脸" % hp13,
		"登场 %s / 房间内 %s / 不贴脸 %s / 预告点 %s" % [spawn_ok, inside_room, far_enough, at_mark])
	_check(started.size() == 1 and started[0][0] == 3 and is_equal_approx(started[0][1], sp.challenge_bounty(13)),
		"登场时发一次 challenge_started（3 只，奖励 %.0f）" % sp.challenge_bounty(13), str(started))
	_check(progress.size() == 1 and progress[0][0] == 0 and progress[0][1] == 3 and is_equal_approx(progress[0][2], sp.challenge_bounty(13)),
		"登场时发进度 0/3（奖励 %.0f）" % sp.challenge_bounty(13), str(progress))
	var bus: Node = root.get_node("EventBus")
	var kills_evt := [0]
	var on_killed := func(_e: Node) -> void: kills_evt[0] += 1
	bus.enemy_killed.connect(on_killed)
	(ch_list[0] as Enemy).take_damage(1.0e18)
	_check(progress.size() == 2 and progress[1][0] == 1 and completed.is_empty() and kills_evt[0] == 1,
		"杀一只 → 进度 1/3，不发奖励；击杀信号照常发", "进度 %s / 奖励 %s" % [str(progress), str(completed)])
	var finished := [false]
	sp.wave_finished.connect(func() -> void: finished[0] = true)
	sp._spawning = false   # 普通怪已全部出完
	_check(not finished[0], "场上只剩挑战怪 → 波次不结束（等挑战出结果）")
	(ch_list[1] as Enemy).take_damage(1.0e18)
	(ch_list[2] as Enemy).take_damage(1.0e18)
	bus.enemy_killed.disconnect(on_killed)
	_check(completed.size() == 1 and completed[0][0] == 13 and is_equal_approx(completed[0][1], sp.challenge_bounty(13))
		and progress.size() == 4 and progress[3][0] == 3 and failed.is_empty() and finished[0],
		"全部击杀 → 发一次挑战奖励（w13，%.0f 金）+ 进度 3/3；场上清空 → 清场信号" % sp.challenge_bounty(13),
		"奖励 %s / 进度 %s / 清场 %s" % [str(completed), str(progress), finished[0]])
	_check(kills_evt[0] == 3, "3 只挑战怪的击杀都走了 enemy_killed（特效 / 大招充能照常；金币由 game_manager 跳过）")
	_check(not sp.challenge_active() and not sp.challenge_available(),
		"达成 = 挑战结束：既不是「开着」也不是「可开」，到下一波开波之前是冷却")
	# 达成之后波末计时归零：不算失败（挑战已经出了结果）
	sp._spawning = true
	var failed_late := [0]
	sp.challenge_failed.connect(func(_w: int) -> void: failed_late[0] += 1)
	sp.stop_spawning()
	_check(failed_late[0] == 0, "达成后到波末：不再算失败")
	_free_spawner(sp)

	# ── 4) 超时 / 放弃 / 压哨开启 ──
	print("\n[测试4] 计时结束：开着没杀完 → 逃跑 + 失败；没开过 → 放弃（什么都不发）；预告没走完 → 也不算失败")
	sp = _make_spawner(hero)
	completed = []
	failed = []
	sp.challenge_completed.connect(func(w: int, b: float) -> void: completed.append([w, b]))
	sp.challenge_failed.connect(func(w: int) -> void: failed.append(w))
	ch_list = _start_and_spawn(sp, 6)
	(ch_list[0] as Enemy).take_damage(1.0e18)
	sp.stop_spawning()
	var escaper: Enemy = ch_list[1]
	var hp_before: float = escaper.current_hp
	escaper.take_damage(1.0e18)
	_check(ch_list.size() == 2 and failed == [6] and completed.is_empty() and not sp.active_enemies().has(escaper)
		and is_instance_valid(escaper) and escaper._fleeing and is_equal_approx(escaper.current_hp, hp_before)
		and not sp.is_active() and not sp.challenge_available(),
		"2 只杀 1 只后超时：失败信号一次、不发奖励；剩下那只已移出活跃表并在逃跑，再打不掉血",
		"失败 %s / 奖励 %s / 逃跑 %s" % [str(failed), str(completed), escaper._fleeing if is_instance_valid(escaper) else "已释放"])
	if is_instance_valid(escaper):
		escaper.free()
	_free_spawner(sp)

	sp = _make_spawner(hero)
	failed = []
	sp.challenge_failed.connect(func(w: int) -> void: failed.append(w))
	sp.start_wave(3)
	sp._spawn_timer.stop()
	sp.stop_spawning()   # 整波没开
	_check(failed.is_empty() and sp.active_enemies().is_empty() and not sp.challenge_available(),
		"整波没开就结束：放弃，不发失败信号，这一波不再可开")
	_free_spawner(sp)

	sp = _make_spawner(hero)
	failed = []
	sp.challenge_failed.connect(func(w: int) -> void: failed.append(w))
	sp.start_wave(3)
	sp._spawn_timer.stop()
	sp.start_challenge()
	sp.stop_spawning()           # 卡在预告里波就结束了（怪还没登场）
	_check(failed.is_empty() and sp.active_enemies().is_empty() and not sp._challenge_pending() and not sp.is_active(),
		"压着清场瞬间开启、预告没走完就清场：不刷怪、不算失败，也不会把怪带进下一波")
	_free_spawner(sp)

	# ── 5) 会攻击：只扔金币弹，没有接触伤害 ──
	print("\n[测试5] 会攻击：贴着英雄也不造成接触伤害；在停驻距离上按间隔朝英雄扔金币弹")
	var target := Enemy.new()
	root.add_child(target)
	target.setup(1000.0, false, false, hero, GameConst.ROOM_RECT)
	target.is_challenge = true
	target.leak_damage = 65.0
	target.global_position = hero.global_position + Vector2(10.0, 0.0)
	target._challenge_fire_cd = 999.0
	var hits := [0]
	target.reached_core.connect(func(_e, _d: float) -> void: hits[0] += 1)
	for _i in 20:
		target._process(0.1)
	_check(hits[0] == 0 and target.global_position.distance_to(hero.global_position) < 600.0,
		"贴脸 2 秒：0 次接触伤害", "接触 %d 次" % hits[0])
	var hurt: float = target.current_hp
	target.take_damage_from(1.0, Vector2.ZERO, true)
	_check(target.current_hp < hurt and target._stun_timer <= 0.0 and target._knockback_vel.length() < 1.0,
		"挨打照常扣血，但不被击退 / 僵直（飘在射程边缘，被推出射程就得再走回来）")
	target.global_position = hero.global_position + Vector2(280.0, 0.0)   # 停驻距离（420）以内
	target._challenge_fire_cd = 0.0
	target._process(0.016)
	var coins: Array = _enemy_projectiles()
	_check(coins.size() == 1 and coins[0]._enemy_linear and is_equal_approx(coins[0]._damage, 65.0 * target.CHALLENGE_PROJ_DMG_MULT)
		and is_equal_approx(coins[0].speed, target.CHALLENGE_PROJ_SPEED) and coins[0].modulate.r > coins[0].modulate.b + 0.3,
		"开火 → 一发敌方直线弹道：伤害 = 接触伤害 × %.1f = %.0f，可躲，金色" % [target.CHALLENGE_PROJ_DMG_MULT, 65.0 * target.CHALLENGE_PROJ_DMG_MULT],
		"金币弹 %d 发" % coins.size())
	_check(is_equal_approx(target._challenge_fire_cd, target.CHALLENGE_FIRE_CD), "开火后进入 %.1f 秒间隔" % target.CHALLENGE_FIRE_CD)
	for c in coins:
		c.free()
	target.global_position = hero.global_position + Vector2(1400.0, 0.0)   # 超出开火距离
	target._challenge_fire_cd = 0.0
	target._process(0.016)
	_check(_enemy_projectiles().is_empty(), "离得太远不开火（先走近）")
	target.free()

	# ── 6) 回归：逐帧位移是移速量级 ──
	print("\n[测试6] 回归：挑战怪逐帧位移是移速量级（2026-12-12 实机「瞬移」：绕圈分支拿了没归一化的方向，每帧 145px）")
	var mover := Enemy.new()
	root.add_child(mover)
	mover.setup(1000.0, false, false, hero, GameConst.ROOM_RECT)
	mover.is_challenge = true
	mover._challenge_fire_cd = 1.0e9
	var center: Vector2 = GameConst.ROOM_RECT.get_center()
	var worst: float = 0.0
	for off in [150.0, 236.0, 280.0, 314.0, 320.0, 420.0, 900.0]:
		hero.global_position = center - Vector2(off, 0.0)
		mover.global_position = center
		for i in 90:
			hero.global_position = mover.global_position + Vector2(off, 0.0).rotated(float(i) * 0.35)   # 英雄绕着它转
			var before: Vector2 = mover.global_position
			mover._process(1.0 / 60.0)
			worst = maxf(worst, mover.global_position.distance_to(before))
	var cap: float = mover.move_speed / 60.0 + 0.5
	_check(worst <= cap, "7 档距离 × 90 帧：最大单帧位移 %.1fpx（上限 = 移速 × 一帧 ≈ %.1f）" % [worst, mover.move_speed / 60.0],
		"最大 %.1fpx，上限 %.1fpx" % [worst, cap])
	mover.free()

	# ── 7) 索敌：普通怪优先 ──
	print("\n[测试7] 索敌：射程里有普通怪就先打普通怪，只剩挑战怪才打挑战怪")
	var reg_a := Enemy.new()
	var reg_b := Enemy.new()
	var bonus := Enemy.new()
	for e in [reg_a, reg_b, bonus]:
		root.add_child(e)
		e.setup(100.0, false, false, hero, GameConst.ROOM_RECT)
	bonus.is_challenge = true
	reg_a.global_position = Vector2(300.0, 0.0)
	reg_b.global_position = Vector2(350.0, 0.0)
	bonus.global_position = Vector2(50.0, 0.0)   # 挑战怪最近
	var picked: Node2D = TargetPriority.pick([bonus, reg_a, reg_b], TargetPriority.Mode.NEAREST, Vector2.ZERO)
	_check(picked == reg_a, "最近优先：挑战怪更近，仍然打普通怪", "选到 %s" % ("挑战怪" if picked == bonus else str(picked)))
	reg_b.current_hp = 40.0
	var weakest: Node2D = TargetPriority.pick([bonus, reg_a, reg_b], TargetPriority.Mode.WEAKEST, Vector2.ZERO)
	_check(weakest == reg_b, "最脆优先：同样只在普通怪里挑")
	var only: Node2D = TargetPriority.pick([bonus], TargetPriority.Mode.NEAREST, Vector2.ZERO)
	_check(only == bonus, "只剩挑战怪 → 打挑战怪")
	_check(TargetPriority.regulars_first([bonus, bonus]).size() == 2, "全是挑战怪时原样返回")
	for e in [reg_a, reg_b, bonus]:
		e.free()

	# ── 8) 奶妈不奶挑战怪 ──
	print("\n[测试8] 奶妈的光环跳过挑战怪（否则它成了打不动的目标）")
	var healer := Enemy.new()
	var wounded := Enemy.new()
	var wounded_bonus := Enemy.new()
	for e in [healer, wounded, wounded_bonus]:
		root.add_child(e)
		e.setup(1000.0, false, false, hero, GameConst.ROOM_RECT)
	healer.kind = Enemy.Kind.HEALER
	wounded_bonus.is_challenge = true
	wounded.current_hp = 500.0
	wounded_bonus.current_hp = 500.0
	healer._heal_cd = 0.0
	healer._move_healer(0.0, Vector2.RIGHT, 100.0)
	_check(wounded.current_hp > 500.0 and is_equal_approx(wounded_bonus.current_hp, 500.0),
		"普通怪 %.0f → %.0f，挑战怪 %.0f 不变" % [500.0, wounded.current_hp, wounded_bonus.current_hp])
	for e in [healer, wounded, wounded_bonus]:
		e.free()
	hero.free()

	# main.tscn 起来；_start_next_wave 是 call_deferred：下一帧才开波
	_main = load("res://src/scenes/main.tscn").instantiate()
	root.add_child(_main)


## HUD 按钮 + game_manager 接线（整场景；波已开）
func _run_wiring() -> void:
	print("\n[测试9] HUD + game_manager：开波亮按钮 → 开启后换进度行（带倒计时）")
	var gm: Node = _main.get_node("GameManager")
	var hud: Control = _main.get_node("UILayer/HUD")
	var sp: Node = gm._spawner
	var in_wave: bool = gm.state == gm.State.WAVE_IN_PROGRESS and sp.challenge_available()
	var btn: Button = hud._challenge_btn
	_check(in_wave and btn != null and btn.visible and not btn.disabled and btn.text.contains("×1") and btn.text.contains("+11") \
		and btn.text.contains("[E]") and (hud._challenge_label == null or not hud._challenge_label.visible),
		"开波：左上亮「¥ 金币挑战 ×1  +11 金  [E]」，进度行不亮", "波内 %s / 按钮「%s」" % [in_wave, str(btn.text if btn != null else "无")])
	# 抽卡额度提示（2026-12-13）：「羁绊」按钮下的小字写明本轮原价额度；超出后变橙色并写明这一张加了多少
	var quota: Label = hud._bond_quota_label
	var quota_ok: bool = quota != null and quota.get_parent().get_parent() == hud._bond_btn.get_parent() \
		and quota.get_parent().get_index() == hud._bond_btn.get_index() + 1 and quota.text == "本轮原价 0/6 · 超出每张 +100"
	var drawn0: int = gm._build.bonds_drawn
	gm._build.bonds_drawn = 3              # 整局已抽 3 张 → 原价封顶 60
	gm._build.wave_bonds_drawn = 6         # 本轮已抽满 6 张：下一张第 7 张
	gm._refresh_bond_button()
	quota_ok = quota_ok and hud._bond_btn.text == "羁绊 (160金)" \
		and quota.text == "原价额度已用完 · 这张 +100 金"
	gm._build.bonds_drawn = drawn0
	gm._build.wave_bonds_drawn = 0
	gm._refresh_bond_button()
	_check(quota_ok, "HUD：按钮下「本轮原价 0/6 · 超出每张 +100」；抽满后「羁绊 (160金)」+「原价额度已用完 · 这张 +100 金」",
		"按钮「%s」/ 小字「%s」" % [str(hud._bond_btn.text), (quota.text if quota != null else "无")])
	var n_before: int = sp.active_enemies().size()
	gm._on_challenge_requested()   # E 键 / 按钮走同一个入口
	_check(not sp.challenge_available() and not btn.visible and not sp._challenge_timer.is_stopped()
		and sp.active_enemies().size() == n_before,
		"开启：进入预告（怪还没出场），按钮收掉，再按无效")
	gm._on_challenge_requested()
	sp._challenge_timer.stop()
	sp._on_challenge_timer_timeout()
	var label: Label = hud._challenge_label
	_check(sp.active_enemies().size() == n_before + 1 and label != null and label.visible \
		and label.text.contains("0/1") and label.text.contains("+11"), "登场：换成进度行「¥ 金币挑战 0/1 · 全部击杀 +11」",
		str(label.text if label != null else "无进度行"))

	print("\n[测试10] 剩余时间不够开：按钮转「冷却 Ns」、E 键不开；没开就结束的波 = 放弃（不发失败）；波间接着数")
	for e in sp.active_enemies().duplicate():
		if is_instance_valid(e):
			e.free()   # 上面那个挑战的怪：直接清掉（不走结算）
	sp._active_enemies.clear()
	sp._challenge_active = false   # 重新摆成「本波可开、还没开」
	sp._challenge_offered = true
	gm._wave_timer = 1.0
	gm._update_challenge_hint(1.0 + gm.wave_break)
	var cooling: bool = btn.visible and btn.disabled and btn.text == "¥ 金币挑战 · 冷却 3s" and not label.visible
	gm._on_challenge_requested()
	var blocked: bool = not sp._challenge_active and sp._challenge_timer.is_stopped()
	_check(cooling and blocked, "剩余 1 秒：按钮置灰写「冷却 3s」（剩余 + 波间 %.1f 秒），按 E 不开（下限 %.0f 秒，光预告就要 %.1f 秒）"
		% [gm.wave_break, gm.CHALLENGE_MIN_TIME_LEFT, sp.CHALLENGE_TELEGRAPH], "按钮「%s」" % str(btn.text))
	var fails := [0]
	sp.challenge_failed.connect(func(_w: int) -> void: fails[0] += 1)
	sp.stop_spawning()
	gm._on_wave_finished(false)
	gm._break_timer = 1.2
	gm._update_challenge_hint(1.2)
	var brk_a: String = btn.text
	gm._break_timer = 0.9
	gm._update_challenge_hint(0.9)
	_check(fails[0] == 0 and not label.visible and btn.visible and btn.disabled \
		and brk_a == "¥ 金币挑战 · 冷却 2s" and btn.text == "¥ 金币挑战 · 冷却 1s",
		"整波没开就结束：不发失败；波间冷却 2s → 1s", "波间按钮「%s」→「%s」" % [brk_a, btn.text])
	# HUD 的两个样子可以来回切；进度行的倒计时不碰按钮
	hud.show_challenge_offer(2, 26)
	hud.update_challenge_clock(9.0)
	var offer_back: bool = btn.visible and not btn.disabled and btn.text == "¥ 金币挑战 ×2  +26 金  [E]"
	hud.show_challenge_cooldown(5)
	var cool_direct: bool = btn.visible and btn.disabled and btn.text == "¥ 金币挑战 · 冷却 5s"
	hud.show_challenge_cooldown(0)
	_check(offer_back and cool_direct and btn.text == "¥ 金币挑战 · 冷却 1s", "HUD：亮 / 冷却可来回切；进度行的倒计时不碰按钮；不足 1 秒显示 1s")
	gm._break_timer = 0.0   # 下一帧就开下一波 → 测试11


## 冷却显示（整场景）：开波后按钮重新亮；这一波开过了 → 置灰写「冷却 Ns」，数到下一波
func _run_cooldown() -> void:
	print("\n[测试11] 开波后按钮重新亮；这一波开过了 → 置灰写「冷却 Ns」，数到下一波")
	var gm: Node = _main.get_node("GameManager")
	var hud: Control = _main.get_node("UILayer/HUD")
	var sp: Node = gm._spawner
	var btn: Button = hud._challenge_btn
	var label: Label = hud._challenge_label
	var reopened: bool = gm.state == gm.State.WAVE_IN_PROGRESS and sp.challenge_available() and btn.visible \
		and not btn.disabled and btn.text.contains("[E]") and not btn.text.contains("冷却")
	_check(reopened, "下一波开波：按钮重新亮起", "按钮「%s」" % str(btn.text))
	# 真实走一遍：开 → 登场 → 全部击杀 → 达成入账 → 挑战结束 → 冷却
	var gold_before: float = gm._build.gold
	gm._on_challenge_requested()
	sp._challenge_timer.stop()
	sp._on_challenge_timer_timeout()
	var n_ch: int = 0
	for e in sp.active_enemies().duplicate():
		if is_instance_valid(e) and (e as Enemy).is_challenge:
			n_ch += 1
			(e as Enemy).take_damage(1.0e18)
	var done: bool = n_ch > 0 and gm._stats_challenge_wins == 1 and gm._build.gold > gold_before \
		and not sp.challenge_active() and not sp.challenge_available()
	gm._update_challenge_hint(gm._wave_timer + gm.wave_break)
	var cooling: bool = done and btn.visible and btn.disabled \
		and btn.text == "¥ 金币挑战 · 冷却 %ds" % ceili(gm._wave_timer + gm.wave_break) \
		and (label == null or not label.visible)
	gm._on_challenge_requested()   # 冷却中按 E：不开
	var blocked: bool = not sp.challenge_active() and not sp.challenge_available()
	_check(cooling and blocked, "开 → 登场 → 全部击杀：达成入账、挑战结束，按钮置灰写「冷却 Ns」（剩余 + 波间），按 E 不开",
		"按钮「%s」/ 达成 %d 只 / 入账 %s" % [btn.text, n_ch, str(gm._build.gold > gold_before)])
	gm._wave_timer = 12.3
	gm._update_challenge_hint(12.3 + gm.wave_break)
	var ticked: bool = btn.text == "¥ 金币挑战 · 冷却 14s"
	gm._wave_timer = 10.0
	gm._update_challenge_hint(10.0 + gm.wave_break)
	ticked = ticked and btn.text == "¥ 金币挑战 · 冷却 12s"
	gm._wave_timer = 9.99
	gm._update_challenge_hint(9.99 + gm.wave_break)
	_check(ticked and btn.text == "¥ 金币挑战 · 冷却 12s", "冷却数跟着剩余时间走：12.3s → 14、10.0s / 9.99s → 12", "按钮「%s」" % str(btn.text))
	# 挑战开着时走的进度行：带剩余秒数；冷却态下按钮不受它影响
	hud.update_challenge(1, 2, 26)
	hud.update_challenge_clock(7.4)
	var line_ok: bool = label.text.contains("1/2") and label.text.contains("剩 8s") and label.text.contains("+26")
	label.visible = false
	_check(line_ok and btn.disabled and btn.text.contains("冷却"), "进度行「1/2 · 剩 8s · 全部击杀 +26」；按钮仍是冷却",
		"进度行「%s」" % str(label.text))

	# ── 波数上限（整场景接线）：上限那一波照常；打完它按钮不再留；之后没有挑战、E 不开、提示一次 ──
	var cap: int = sp.CHALLENGE_MAX_WAVE
	print("\n[测试12] 金币挑战只到第 %d 波：上限那一波照常 → 它打完按钮不留 → 之后的波没有挑战、提示一次" % cap)
	hud.show_challenge_offer(2, 26)   # 先摆成「亮着」，看得到它被收掉
	gm.current_wave = cap
	gm.state = gm.State.WAVE_IN_PROGRESS
	sp.start_wave(cap)
	sp._spawn_timer.stop()
	gm._update_challenge_hint(30.0 + gm.wave_break)
	var last_ok: bool = sp.challenge_available() and sp._challenge_total == 3 and btn.visible and not btn.disabled \
		and btn.text.contains("×3") and btn.text.contains("+%d" % int(sp.challenge_bounty(cap)))
	gm.state = gm.State.WAVE_CLEARED   # 上限那一波打完、在波间：下一波没有挑战了，不再数「冷却 Ns」
	gm._update_challenge_hint(1.0)
	var gone_ok: bool = not btn.visible
	gm.current_wave = cap + 1
	gm.state = gm.State.WAVE_IN_PROGRESS
	sp.start_wave(cap + 1)
	sp._spawn_timer.stop()
	gm._update_challenge_hint(30.0 + gm.wave_break)
	hud._toast_label.visible = false
	gm._announce_challenge_end()
	gm._on_challenge_requested()      # 按钮已经收掉；E 键也不开
	var over_ok: bool = not sp.challenge_available() and not sp._challenge_active and sp._challenge_timer.is_stopped() \
		and not btn.visible and hud._toast_label.visible \
		and hud._toast_label.text == "¥ 金币挑战到此结束：本局只到第 %d 波" % cap
	_check(last_ok and gone_ok, "第 %d 波（上限）照常亮「×3」；它打完后按钮不再留（不数冷却）" % cap,
		"上限那一波 %s / 打完后收掉 %s" % [last_ok, gone_ok])
	_check(over_ok, "第 %d 波：没有挑战，按钮不出现，按 E 不开，提示「¥ 金币挑战到此结束：本局只到第 %d 波」" % [cap + 1, cap],
		"没挑战 %s / 进行中 %s / 预告计时 %s / 按钮 %s / 提示「%s」" % [not sp.challenge_available(), sp._challenge_active,
		sp._challenge_timer.is_stopped(), btn.visible, hud._toast_label.text])

	print("\n========================================")
	print("  结果: %d passed, %d failed" % [_passed, _failed])
	if _failed == 0:
		print("  🎉 全部通过！")
	else:
		print("  ⚠️ 有 %d 个失败" % _failed)
	print("========================================")
	quit(1 if _failed > 0 else 0)
