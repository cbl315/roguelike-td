## test_focus_target.gd — 手动集火目标 + 挑战怪可被集火（headless）
## 2026-12-15：默认自动索敌按设计把金币挑战怪当补刀目标（有普通怪就不打挑战怪，和 wave_sim 同口径）。
## 但玩家需要能点名：点敌人设集火（再点 / 点空白取消），英雄与召唤物优先打它，挑战怪也能直接集火；
## 集火目标死亡 / 逃跑自动回落自动索敌；点英雄切换自动优先级并清掉集火；敌人身上画准星环。
## 运行：godot --headless --path client -s tests/test_focus_target.gd
extends SceneTree

var _frames := 0
var _passed := 0
var _failed := 0
var _main: Node = null
var _gm: Node = null
var _hero: Node2D = null


func _process(_delta: float) -> bool:
	_frames += 1
	if _frames == 3:
		_build()
	elif _frames == 8:
		_run_priority()
		_run_click()
		_finish()
	return false


func _check(ok: bool, title: String, detail: String = "") -> void:
	if ok:
		_passed += 1
		print("  ✅ PASS: %s" % title)
	else:
		_failed += 1
		print("  ❌ FAIL: %s%s" % [title, "　→ " + detail if detail != "" else ""])


func _build() -> void:
	print("========================================")
	print("  集火目标（含金币挑战怪）")
	print("========================================")
	_main = load("res://src/scenes/main.tscn").instantiate()
	root.add_child(_main)
	_gm = _main.get_node("GameManager")
	_hero = _gm._hero


func _mk_enemy(pos: Vector2, challenge: bool = false, boss: bool = false, elite: bool = false) -> Enemy:
	var e := Enemy.new()
	e.max_hp = 100.0
	e.current_hp = 100.0
	e.is_challenge = challenge
	e.is_boss = boss
	e.is_elite = elite
	e.global_position = pos
	return e


func _run_priority() -> void:
	print("\n[测试1] TargetPriority：默认仍普通怪优先；有集火目标时打集火（含挑战怪）")
	var reg := _mk_enemy(Vector2(100, 0))
	var bonus := _mk_enemy(Vector2(10, 0), true)   # 挑战怪更近
	var picked: Node2D = TargetPriority.pick([bonus, reg], TargetPriority.Mode.NEAREST, Vector2.ZERO)
	_check(picked == reg, "默认自动索敌：普通怪优先，挑战怪被忽略（与模拟器同口径）",
		"选中了 %s" % ("挑战怪" if picked == bonus else "普通怪"))
	var focused: Node2D = TargetPriority.pick([bonus, reg], TargetPriority.Mode.NEAREST, Vector2.ZERO, bonus)
	_check(focused == bonus, "手动集火挑战怪：override 自动规则，直接打挑战怪")
	var focused_reg: Node2D = TargetPriority.pick([bonus, reg], TargetPriority.Mode.WEAKEST, Vector2.ZERO, reg)
	_check(focused_reg == reg, "手动集火普通怪：任何优先级下都先打集火目标")
	bonus.current_hp = 0.0
	_check(TargetPriority.pick([bonus, reg], TargetPriority.Mode.NEAREST, Vector2.ZERO, bonus) == reg,
		"集火目标已死：回落到自动索敌")
	bonus.current_hp = 100.0
	bonus._fleeing = true
	_check(TargetPriority.pick([bonus, reg], TargetPriority.Mode.NEAREST, Vector2.ZERO, bonus) == reg,
		"集火目标逃跑中：回落到自动索敌")
	_check(TargetPriority.enemy_label(reg) == "普通怪" and TargetPriority.enemy_label(bonus) == "挑战怪"
		and TargetPriority.enemy_label(_mk_enemy(Vector2.ZERO, false, true)) == "Boss"
		and TargetPriority.enemy_label(_mk_enemy(Vector2.ZERO, false, false, true)) == "精英",
		"集火标签：普通怪 / 挑战怪 / Boss / 精英")
	reg.free()
	bonus.free()


func _run_click() -> void:
	print("\n[测试2] 点敌人集火 / 取消 / 点英雄切优先级 / 目标死亡自动取消")
	var sp = _gm._spawner
	sp.stop_spawning()
	sp._active_enemies.clear()
	_gm.state = 1   # WAVE_IN_PROGRESS
	_hero.global_position = Vector2(1500, 1000)
	var reg := _mk_enemy(Vector2(1650, 1000))
	var bonus := _mk_enemy(Vector2(1500, 1250), true)
	sp.add_child(reg)
	sp.add_child(bonus)
	sp._active_enemies.append(reg)
	sp._active_enemies.append(bonus)

	_check(_hero._priority_label.text == "目标:最近", "初始头顶标签「目标:最近」", _hero._priority_label.text)
	# 通过真实输入入口（屏幕坐标经 canvas_transform 反算成世界坐标）点挑战怪
	var canvas_xf: Transform2D = _gm.get_viewport().get_canvas_transform()
	var screen_pos: Vector2 = canvas_xf * bonus.global_position
	var ev := InputEventMouseButton.new()
	ev.button_index = MOUSE_BUTTON_LEFT
	ev.pressed = true
	ev.position = screen_pos
	_gm._unhandled_input(ev)
	_check(_hero.focus_target == bonus and _hero._priority_label.text == "集火:挑战怪" and bonus.focused and not reg.focused,
		"点挑战怪：设为集火目标，标签「集火:挑战怪」，敌人画准星",
		"focus=%s 标签「%s」 focused=%s/%s" % [str(_hero.focus_target == bonus), _hero._priority_label.text, bonus.focused, reg.focused])
	# 英雄在射程内会先打集火目标（即便有更近的普通怪）
	var in_range: Array = [reg, bonus]
	_check(_hero.global_position.distance_to(bonus.global_position) <= _hero.attack_range
		and TargetPriority.pick(in_range, _hero.target_priority, _hero.global_position, _hero.focus_target) == bonus,
		"英雄自动开火选中集火目标（优先级高于更近的普通怪）")
	# 再点同一个：取消
	_gm._unhandled_input(ev)
	_check(_hero.focus_target == null and _hero._priority_label.text == "目标:最近" and not bonus.focused,
		"再点同一个敌人：取消集火，标签回「目标:最近」", "标签「%s」" % _hero._priority_label.text)
	# 点普通怪设集火；点空白取消
	_gm.handle_world_click_world(reg.global_position)
	_check(_hero.focus_target == reg and reg.focused and _hero._priority_label.text == "集火:普通怪",
		"点普通怪：集火普通怪", "标签「%s」" % _hero._priority_label.text)
	_gm.handle_world_click_world(Vector2(200, 200))
	_check(_hero.focus_target == null and not reg.focused, "点空白：取消集火")
	# 设集火后点英雄：切换自动优先级并清掉集火
	_gm.handle_world_click_world(bonus.global_position)
	var before_mode: int = _hero.target_priority
	_gm.handle_world_click_world(_hero.global_position)
	_check(_hero.focus_target == null and _hero.target_priority != before_mode
		and _hero._priority_label.text == "目标:" + TargetPriority.label(_hero.target_priority),
		"点英雄：切换自动优先级并取消集火", "标签「%s」" % _hero._priority_label.text)
	# 集火目标死亡 → 自动取消（Hero._process 兜底 + GameManager._process 也会清）
	_gm.handle_world_click_world(bonus.global_position)
	bonus._dead = true
	_hero._process(0.01)
	_check(_hero.focus_target == null and _hero._priority_label.text.begins_with("目标:"),
		"集火目标死亡：自动取消集火、回到自动优先级", "标签「%s」" % _hero._priority_label.text)
	# 召唤物也吃集火目标：focus_target = 挑战怪 → 开火目标就是挑战怪
	var su := SummonUnit.new()
	su.follow_target = _hero
	su.follow_offset = Vector2.ZERO
	su.global_position = _hero.global_position
	su.attack_range = 600.0
	su.stats = CombatStats.new()
	su.stats.apply_atk_bonus()
	su.stats.attack_speed = 100.0
	su._fire_rng.seed = 1
	var fired: Array = []
	su.fired_projectile.connect(func(t, _d, _c): fired.append(t))
	root.add_child(su)
	bonus._dead = false
	bonus.current_hp = 100.0
	su.all_enemies = [reg, bonus]
	su.focus_target = bonus
	su._fire_timer = 99.0
	su._process(0.0)
	_check(not fired.is_empty() and fired[0] == bonus,
		"召唤物也优先打集火目标（挑战怪）", "开火目标 %s" % ("挑战怪" if not fired.is_empty() and fired[0] == bonus else str(fired)))
	su.queue_free()
	reg.queue_free()
	bonus.queue_free()


func _finish() -> void:
	print("\n========================================")
	print("  结果: %d passed, %d failed" % [_passed, _failed])
	if _failed == 0:
		print("  🎉 全部通过！")
	else:
		print("  ⚠️ 有 %d 个失败" % _failed)
	print("========================================")
	quit(1 if _failed > 0 else 0)
