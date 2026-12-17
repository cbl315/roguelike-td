## test_refinement.gd — +24 精炼系统（headless）
## 2026-12-17：装备满级后开放 5 项一次性精炼：嗜血（吸血有每秒上限）/ 幻步（闪避）/ 铁壁（受伤 ×0.70）/
## 破界（最终伤害 +150%）/ 长生（生命 +80%、每 5 秒回血 +2%）。锁：未满级锁定、扣费/一次性、属性生效、
## 吸血每秒上限、闪避免伤、装备面板出现精炼按钮。
## 运行：godot --headless --path client -s tests/test_refinement.gd
extends SceneTree

const DODGE_TEST_DAMAGE := 100.0

var _frames := 0
var _passed := 0
var _failed := 0
var _main: Node = null
var _gm: Node = null
var _hero: Node = null
var _build: BuildState = null
var _pools: RoguePools = null
var _lobby: Control = null


func _process(_delta: float) -> bool:
	_frames += 1
	if _frames == 3:
		_build_scene()
	elif _frames == 8:
		_run_units()
	elif _frames == 12:
		_run_scene_mechanics()
	elif _frames == 16:
		_check_panel()
		_finish()
	return false


func _check(ok: bool, title: String, detail: String = "") -> void:
	if ok:
		_passed += 1
		print("  ✅ PASS: %s" % title)
	else:
		_failed += 1
		print("  ❌ FAIL: %s%s" % [title, "　→ " + detail if detail != "" else ""])


func _build_scene() -> void:
	print("========================================")
	print("  +24 精炼系统")
	print("========================================")
	_main = load("res://src/scenes/main.tscn").instantiate()
	root.add_child(_main)
	_gm = _main.get_node("GameManager")
	_hero = _gm._hero
	_build = _gm._build
	_pools = _gm._pools
	_lobby = _gm._lobby
	_gm._spawner.stop_spawning()
	for e in _gm._spawner.active_enemies().duplicate():
		if is_instance_valid(e):
			e.free()
	_gm._spawner._active_enemies.clear()


func _run_units() -> void:
	print("\n[测试1] 精炼目录：5 项，贵但是超值（机制 + 数值）")
	var refs: Array = _pools.equip_refinements()
	var ids: Array = []
	for r in refs:
		ids.append(str(r.get("id", "")))
	_check(refs.size() == 5 and ids.has("refine_lifesteal") and ids.has("refine_dodge")
		and ids.has("refine_fortify") and ids.has("refine_might") and ids.has("refine_vitality"),
		"5 项精炼齐全", str(ids))
	var costs_ok := true
	for r in refs:
		var c: float = float(r.get("cost", 0))
		costs_ok = costs_ok and c >= 9000.0 and c <= 14000.0
	_check(costs_ok, "每项 9000–14000 金（后期金币出口）", str(refs.map(func(x): return x.get("cost", 0))))

	print("\n[测试2] 未满级锁定 / 满级解锁 / 一次性 / 扣费")
	_build.equip_level = 23
	_build.gold = 999999.0
	_build.equip_refinements.clear()
	_build.accumulated_effects.clear()
	var locked: Dictionary = _build.buy_refinement("refine_might")
	_check(locked.get("error", "") == "locked" and _build.gold == 999999.0,
		"+23 时不能精炼、不扣费", str(locked))
	_build.equip_level = 24
	var r1: Dictionary = _build.buy_refinement("refine_might")
	_check(r1.get("id", "") == "refine_might" and is_equal_approx(_build.gold, 999999.0 - 14000.0)
		and _build.equip_refinements.has("refine_might"),
		"+24 买破界：扣 14000 金、记入已精炼", str(r1))
	var r2: Dictionary = _build.buy_refinement("refine_might")
	_check(r2.get("error", "") == "owned" and _build.equip_refinements.size() == 1,
		"同一项不能买第二次", str(r2))
	for rid in ["refine_lifesteal", "refine_dodge", "refine_fortify", "refine_vitality"]:
		var r: Dictionary = _build.buy_refinement(rid)
		_check(r.has("id"), "买 %s 成功" % rid, str(r))
	_hero.refresh_stats()
	var st: CombatStats = _hero.get_stats()
	_check(_has_final(st.final_dmg_mults, 1.5) and is_equal_approx(st.lifesteal_pct, 0.02)
		and is_equal_approx(st.lifesteal_cap_pct_per_sec, 0.08) and is_equal_approx(st.dodge_chance, 0.20)
		and is_equal_approx(st.dmg_taken_mult, -0.30) and is_equal_approx(st.hp_pct_bonus, 0.80)
		and is_equal_approx(st.regen_per_5s, 0.03),
		"五项精炼全部进入战斗/生存属性",
		"final=%s ls=%.2f/%.2f dodge=%.2f taken=%.2f hp=%.2f regen=%.2f" % [
			str(st.final_dmg_mults), st.lifesteal_pct, st.lifesteal_cap_pct_per_sec, st.dodge_chance,
			st.dmg_taken_mult, st.hp_pct_bonus, st.regen_per_5s])


func _has_final(arr: Array, v: float) -> bool:
	for x in arr:
		if is_equal_approx(float(x), v):
			return true
	return false


func _run_scene_mechanics() -> void:
	print("\n[测试3] 闪避：按概率完全免伤")
	_hero._stats = CombatStats.new()
	_hero._stats.dodge_chance = 1.0
	_hero.current_hp = 1000.0
	_hero._dmg_cooldown = 0.0
	_hero.take_damage(DODGE_TEST_DAMAGE)
	_check(is_equal_approx(_hero.current_hp, 1000.0), "闪避 100%：受击不掉血", "hp=%s" % str(_hero.current_hp))
	_hero._stats.dodge_chance = 0.0
	_hero._dmg_cooldown = 0.0
	_hero.take_damage(DODGE_TEST_DAMAGE)
	_check(is_equal_approx(_hero.current_hp, 900.0), "无闪避：正常掉 100 血", "hp=%s" % str(_hero.current_hp))

	print("\n[测试4] 吸血：按伤害回血，每秒上限封顶")
	# 只留嗜血，构造干净的血量账
	_build.accumulated_effects.clear()
	_build.accumulated_effects.append({"lifesteal_pct": 0.02, "lifesteal_cap_pct_per_sec": 0.08})
	_hero.refresh_stats()
	_hero.current_hp = 500.0
	_gm._wave_elapsed = 1.0
	_gm._lifesteal_window.clear()
	var max_hp: float = _hero.max_hp
	_gm._apply_lifesteal(1000.0)                     # 20 血
	_check(is_equal_approx(_hero.current_hp, 520.0), "1000 伤害 ×2% → 回 20（500→520）", "hp=%s" % str(_hero.current_hp))
	_gm._apply_lifesteal(1.0e9)                      # 本秒剩余额度 80-20=60
	_check(is_equal_approx(_hero.current_hp, 520.0 + minf(60.0, max_hp - 520.0)),
		"同一秒超大伤害：最多回到上限额度（+60）", "hp=%s max=%s" % [str(_hero.current_hp), str(max_hp)])
	var hp_mid: float = _hero.current_hp
	_gm._apply_lifesteal(1.0e9)                      # 额度用尽
	_check(is_equal_approx(_hero.current_hp, hp_mid), "同秒第三次：额度用完不再回血", "hp=%s" % str(_hero.current_hp))
	_gm._wave_elapsed = 2.1
	_gm._apply_lifesteal(1000.0)                     # 滑动窗口过期
	_check(_hero.current_hp > hp_mid, "1 秒后窗口滑出：重新有吸血额度", "hp=%s" % str(_hero.current_hp))


func _check_panel() -> void:
	print("\n[测试5] 装备面板：+24 显示 5 个精炼按钮且不出框")
	_gm._build.equip_level = 24
	_gm._build.gold = 99999.0
	_lobby.open_equipment()
	paused = true
	var panel: Control = null
	for c in _lobby._cards_container.get_children():
		if c is Control and not c.is_queued_for_deletion():
			panel = c as Control
	var btn_count := 0
	var in_bounds := true
	var pr: Rect2 = panel.get_global_rect() if panel != null else Rect2()
	var vbox: Control = panel.get_child(0) if panel != null and panel.get_child_count() > 0 else null
	if vbox != null:
		for c in vbox.get_children():
			if c is Button:
				if (c as Button).text.contains("精炼"):
					btn_count += 1
				if not pr.grow(1.0).encloses((c as Control).get_global_rect()):
					in_bounds = false
	_check(btn_count == 5, "满级显示 5 个精炼按钮", "找到 %d 个" % btn_count)
	_check(in_bounds, "精炼按钮都在面板边框内")


func _finish() -> void:
	_lobby.close()
	print("\n========================================")
	print("  结果: %d passed, %d failed" % [_passed, _failed])
	if _failed == 0:
		print("  🎉 全部通过！")
	else:
		print("  ⚠️ 有 %d 个失败" % _failed)
	print("========================================")
	quit(1 if _failed > 0 else 0)
