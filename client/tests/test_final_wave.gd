## test_final_wave.gd — 主线最后一波怎么算通关（headless）
## 2026-12-14 参考土豆兄弟的规则（GDD §14.18）：第 30 波的 Boss 一倒，剩下的怪散场、这一波立刻结束，走正常的清场流程进结算；
## 没杀掉、活到计时结束也算通关，场上剩的怪一样散场（原先不散：怪留在结算画面后面接着打英雄，赢了还能被翻成失败）。
## 散场的怪不结算击杀——不给金币、不算击杀；在途的敌方弹道一并清掉。
## 只认本波刷出来的那只 Boss：突破守关者也是 Boss 待遇，但不算。
## 这里锁五件事：wave_spawner.wave_boss() 只记本波的 Boss（开下一波清掉）；计时结束这一条也散场、不结算、HUD 敌人数清零；
## 杀掉 Boss 立刻进波间、散场的怪不结算；波间走完通关；非终局的 Boss 波（第 10 波）杀掉 Boss 照常继续。
## 运行：godot --headless --path client -s tests/test_final_wave.gd
extends SceneTree

var _frames := 0
var _passed := 0
var _failed := 0
var _main: Node = null
var _won := [0]


func _process(_delta: float) -> bool:
	_frames += 1
	if _frames == 3:
		_run_spawner()
	elif _frames == 8:
		_run_scene()
	elif _frames == 13:
		_run_won()
	return false


func _check(ok: bool, title: String, detail: String = "") -> void:
	if ok:
		_passed += 1
		print("  ✅ PASS: %s" % title)
	else:
		_failed += 1
		print("  ❌ FAIL: %s%s" % [title, "　→ " + detail if detail != "" else ""])


## 开一波、首只刷出来（Boss 波的首只是 Boss）；之后刷怪计时器停着，要怪再手动放
func _spawn_first(sp: Node, wave: int) -> void:
	sp.start_wave(wave)
	sp._spawn_timer.stop()
	sp._on_spawn_timer_timeout()
	sp._spawn_timer.stop()


func _run_spawner() -> void:
	print("========================================")
	print("  最后一波：杀掉 Boss 当场通关")
	print("========================================")
	print("\n[测试1] wave_spawner.wave_boss()：只记本波刷出来的那只，开下一波清掉")
	var hero := Node2D.new()
	root.add_child(hero)
	var sp: Node = load("res://src/systems/wave_spawner.gd").new()
	var timer := Timer.new()
	timer.name = "SpawnTimer"
	timer.one_shot = true
	sp.add_child(timer)
	root.add_child(sp)
	sp.setup(hero, GameConst.ROOM_RECT)
	var none_yet: bool = sp.wave_boss() == null
	_spawn_first(sp, 10)
	var boss: Enemy = sp.wave_boss()
	sp._on_spawn_timer_timeout()
	sp._spawn_timer.stop()
	var regulars: Array = sp.active_enemies().filter(func(e: Node) -> bool: return e != boss)
	var keep: bool = boss != null and boss.is_boss and sp.active_enemies()[0] == boss and regulars.size() == 1 \
		and not (regulars[0] as Enemy).is_boss and sp.wave_boss() == boss
	_check(none_yet and keep, "开波前是空的；第 10 波首只是 Boss，之后刷普通怪不改动它")
	sp.start_wave(11)
	_check(sp.wave_boss() == null, "开下一波：清掉（已释放的实例也返回 null）")
	for e in sp.active_enemies().duplicate():
		if is_instance_valid(e):
			e.free()
	sp._active_enemies.clear()
	sp.queue_free()
	hero.queue_free()

	# main.tscn 起来；第一波下一帧开（-s 模式下 autoload 不能当标识符用，从树上取）
	var bus: Node = root.get_node("EventBus")
	bus.run_won.connect(func() -> void: _won[0] += 1)
	_main = load("res://src/scenes/main.tscn").instantiate()
	root.add_child(_main)


## 整场景：先在第 10 波做对照，再跳到第 30 波
func _run_scene() -> void:
	var gm: Node = _main.get_node("GameManager")
	var hud: Control = _main.get_node("UILayer/HUD")
	var sp: Node = gm._spawner
	var final_wave: int = WaveCurves.main_quest_waves()
	_check(gm.state == gm.State.WAVE_IN_PROGRESS and final_wave == 30, "整场景起来了，第一波进行中；主线一共 %d 波" % final_wave)

	print("\n[测试2] 对照：第 10 波（Boss 波、不是最后一波）杀掉 Boss，这一波照常继续")
	_clear_field(sp)
	gm.current_wave = 9
	gm._start_next_wave()
	_spawn_first(sp, 10)
	var b10: Enemy = sp.wave_boss()
	sp._on_spawn_timer_timeout()
	sp._on_spawn_timer_timeout()
	sp._spawn_timer.stop()
	var in_wave: bool = gm.current_wave == 10 and gm.state == gm.State.WAVE_IN_PROGRESS and b10 != null and b10.is_boss \
		and sp.active_enemies().size() == 3
	sp._remove_enemy(b10)   # 真实的死亡顺序：先移出活跃表，再发击杀信号
	gm._on_enemy_killed(b10)
	_check(in_wave and gm.state == gm.State.WAVE_IN_PROGRESS and sp.active_enemies().size() == 2,
		"第 10 波杀掉 Boss：还在波内，场上 2 只普通怪照打", "波内 %s / 场上 %d 只" % [str(gm.state), sp.active_enemies().size()])

	print("\n[测试3] 第 30 波活到计时结束（Boss 没死）：也算通关，场上剩的怪一样散场、不结算")
	_clear_field(sp)
	gm.current_wave = final_wave - 1
	gm._start_next_wave()
	_spawn_first(sp, final_wave)
	var boss_t: Enemy = sp.wave_boss()
	for i in 3:
		sp._on_spawn_timer_timeout()
	sp._spawn_timer.stop()
	var timeout_ready: bool = boss_t != null and sp.active_enemies().size() == 4
	var gold_t: float = gm._build.gold
	var kills_t: int = gm._stats_kills
	hud.update_enemy_count(sp.active_enemies().size())
	sp.stop_spawning()            # 计时器归零走的就是这两步（game_manager._process）
	gm._on_wave_finished(false)
	_check(timeout_ready and gm.state == gm.State.WAVE_CLEARED and sp.active_enemies().is_empty()
		and not sp._spawning and is_instance_valid(boss_t) and not boss_t._dead,
		"计时结束：进波间；Boss 活着、4 只全部散场，不再刷怪",
		"状态 %s / 场上 %d 只" % [str(gm.state), sp.active_enemies().size()])
	_check(is_equal_approx(gm._build.gold, gold_t) and gm._stats_kills == kills_t,
		"散场的不结算：金币、击杀数都没动", "金币 %.2f → %.2f / 击杀 %d → %d" % [gold_t, gm._build.gold, kills_t, gm._stats_kills])
	_check(hud._enemy_label.text == "敌人: 0", "HUD 敌人数清零", "HUD「%s」" % hud._enemy_label.text)

	print("\n[测试4] 第 30 波：杀掉 Boss → 这一波立刻结束，剩下的怪散场、不结算")
	_clear_field(sp)
	gm.current_wave = final_wave - 1
	gm._start_next_wave()
	_spawn_first(sp, final_wave)
	var boss: Enemy = sp.wave_boss()
	for i in 3:
		sp._on_spawn_timer_timeout()
	sp._spawn_timer.stop()
	# 突破守关者：外部注册的 Boss 待遇实体，不是本波的 Boss
	var guard := Enemy.new()
	sp.add_child(guard)
	guard.setup(1000.0, true, false, gm._hero, GameConst.ROOM_RECT)
	sp.register_enemy(guard)
	var setup_ok: bool = gm.current_wave == final_wave and gm.state == gm.State.WAVE_IN_PROGRESS \
		and boss != null and boss.is_boss and sp.active_enemies().size() == 5 and sp.wave_boss() != guard
	var gold0: float = gm._build.gold
	sp.on_external_died(guard)
	_check(setup_ok and gm.state == gm.State.WAVE_IN_PROGRESS and sp.active_enemies().size() == 4,
		"守关者先死：它是 Boss 待遇，但不算——这一波不结束", "波内 %s / 场上 %d 只" % [str(gm.state), sp.active_enemies().size()])

	var gold1: float = gm._build.gold
	var earned1: float = gm._stats_gold_earned
	var kills1: int = gm._stats_kills
	var boss_kills1: int = gm._stats_boss_kills
	hud.update_enemy_count(sp.active_enemies().size())
	# 收入公式照 game_manager._on_enemy_killed + BuildState.add_gold 抄一遍：
	# 击杀金币 + 经济词条 → Boss Debuff → 金币乘区（新局没有双倍金币）→ 所有收入 ×1.03
	var income_mult := 1.03
	var expected: float = gm._boss_debuffs.modify_gold(boss.kill_reward + gm._build.per_kill_bonus()) * gm._build.gold_multiplier()
	sp._remove_enemy(boss)
	gm._on_enemy_killed(boss)
	var ended: bool = gm.state == gm.State.WAVE_CLEARED and sp.active_enemies().is_empty() \
		and not sp._spawning and sp._enemies_to_spawn == 0
	_check(ended, "Boss 一倒：立刻进波间，剩下的 3 只散场，不再刷怪",
		"状态 %s / 场上 %d 只 / 还要刷 %d 只" % [str(gm.state), sp.active_enemies().size(), sp._enemies_to_spawn])
	var paid: float = gm._build.gold - gold1
	_check(is_equal_approx(paid, expected * income_mult) and is_equal_approx(gm._stats_gold_earned - earned1, expected),
		"只结算 Boss 自己的 %s 金；散场的 3 只不给金币" % ("%.2f" % expected), "实际 %s 金" % ("%.2f" % paid))
	_check(gm._stats_kills == kills1 + 1 and gm._stats_boss_kills == boss_kills1 + 1,
		"击杀数只 +1（Boss 自己；散场的 3 只不算）", "击杀 %d → %d / Boss %d → %d" % [kills1, gm._stats_kills, boss_kills1, gm._stats_boss_kills])
	_check(hud._enemy_label != null and hud._enemy_label.text == "敌人: 0",
		"HUD 敌人数清零（波间没人每帧刷它，不清会停在散场前的数）", "HUD「%s」" % str(hud._enemy_label.text if hud._enemy_label != null else "无"))
	_check(gm._build.gold > gold0, "这一串结算走完了（金币 %d → %d）" % [int(gold0), int(gm._build.gold)])
	gm._break_timer = 0.0   # 下一帧就进下一波 → 通关


func _run_won() -> void:
	var gm: Node = _main.get_node("GameManager")
	print("\n[测试5] 波间走完 → 通关")
	_check(gm.state == gm.State.RUN_WON and gm.current_wave == 31 and _won[0] == 1,
		"状态 RUN_WON、run_won 发了一次", "状态 %s / 第 %d 波 / 信号 %d 次" % [str(gm.state), gm.current_wave, _won[0]])

	print("\n========================================")
	print("  结果：%d 通过，%d 失败" % [_passed, _failed])
	print("========================================")
	quit(0 if _failed == 0 else 1)


## 场上的怪直接清掉（不走结算），刷怪停掉
func _clear_field(sp: Node) -> void:
	sp.stop_spawning()
	for e in sp.active_enemies().duplicate():
		if is_instance_valid(e):
			e.free()
	sp._active_enemies.clear()
