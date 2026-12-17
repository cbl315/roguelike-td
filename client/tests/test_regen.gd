## test_regen.gd — 回血取代吸血（headless）
## 2026-12-14 吸血机制删除（GDD §14.19）：弹道命中不再按伤害回血。英雄自带「波内每 5 秒回复最大生命 1%」
## （CombatStats.BASE_REGEN_PCT_PER_5S），原先给吸血的三条联动和符文究极吞噬奖励改成加回复；
## 词条「生机核心」+1%、诅咒「焚天」−1%（正好抵掉基线）、「圣泉」击杀回血、Boss Debuff「禁疗之印」×0.3 都不变。
## 这里锁五件事：基线回复与「吸血字段已删」；数据里没有吸血、四个来源给的是回复；生命节拍的账
## （基线 / 生机核心 / 焚天 / 禁疗之印 / 夹上限 / 只在波内）；弹道命中不回血；击杀回血不变。
## 运行：godot --headless --path client -s tests/test_regen.gd
extends SceneTree

const LIFESTEAL_SOURCES := ["xingchenbian_universe", "chongmei_half_demon", "doupo_yaolao_legacy"]
const RUNE_REWARD_ID := "generic_phys"     # 三条符文的究极奖励共用同一份（bonds.yaml 的锚点）

var _frames := 0
var _passed := 0
var _failed := 0
var _main: Node = null


func _process(_delta: float) -> bool:
	_frames += 1
	if _frames == 3:
		_run_units()
	elif _frames == 8:
		_run_scene()
	elif _frames == 13:
		_finish()
	return false


func _check(ok: bool, title: String, detail: String = "") -> void:
	if ok:
		_passed += 1
		print("  ✅ PASS: %s" % title)
	else:
		_failed += 1
		print("  ❌ FAIL: %s%s" % [title, "　→ " + detail if detail != "" else ""])


func _run_units() -> void:
	print("========================================")
	print("  回血取代吸血")
	print("========================================")

	print("\n[测试1] 英雄自带的基线回复；吸血字段已删")
	var st := CombatStats.new()
	_check(is_equal_approx(st.regen_per_5s, 0.01) and is_equal_approx(CombatStats.BASE_REGEN_PCT_PER_5S, 0.01),
		"裸构筑每 5 秒回复 1% 最大生命", "regen=%s" % str(st.regen_per_5s))
	_check(is_equal_approx(st.lifesteal_pct, 0.0) and is_equal_approx(st.dodge_chance, 0.0),
		"裸构筑没有吸血 / 闪避（字段存在，默认 0）", "ls=%s dodge=%s" % [str(st.lifesteal_pct), str(st.dodge_chance)])
	EffectResolver.accumulate(st, {"hp_regen_pct_per_5s": 0.01, "core_hp_loss_per_5s": 0.01})
	_check(is_equal_approx(st.regen_per_5s, 0.02) and is_equal_approx(st.core_hp_loss_per_5s, 0.01),
		"生机核心 +1% 叠在基线上 → 2%；焚天的流失是另一本账", "regen=%s loss=%s" % [str(st.regen_per_5s), str(st.core_hp_loss_per_5s)])
	var resolver_src: String = FileAccess.get_file_as_string("res://src/core/effect_resolver.gd")
	var gm_src: String = FileAccess.get_file_as_string("res://src/systems/game_manager.gd")
	var pools_src: String = FileAccess.get_file_as_string("res://src/core/rogue_pools.gd")
	_check(resolver_src.contains("lifesteal_pct") and gm_src.contains("_apply_lifesteal") and pools_src.contains("吸血 %s"),
		"吸血只由 +24 精炼「嗜血」提供（解析 / game_manager / 文案都接上了）")

	print("\n[测试2] 数据：没有吸血，四个来源给的是回复")
	var syn_raw: String = FileAccess.get_file_as_string("res://data/synergies.json")
	var bonds_raw: String = FileAccess.get_file_as_string("res://data/bonds.json")
	var debuff_raw: String = FileAccess.get_file_as_string("res://data/boss_debuffs.json")
	_check(not syn_raw.contains("lifesteal") and not bonds_raw.contains("lifesteal"),
		"synergies.json / bonds.json 里没有 lifesteal_pct")
	_check(not debuff_raw.contains("吸血"), "禁疗之印的说明不再提吸血", "boss_debuffs.json 仍有「吸血」")
	var syn: Dictionary = DataLoader._read_json("synergies.json")
	var got: Array = []
	for s in syn.get("synergies", []):
		if str(s.get("id", "")) in LIFESTEAL_SOURCES:
			var eff: Dictionary = s.get("effect", {})
			got.append([str(s.get("id", "")), eff.get("hp_regen_pct_per_5s", null)])
	var sources_ok := got.size() == LIFESTEAL_SOURCES.size()
	for g in got:
		sources_ok = sources_ok and g[1] != null and float(g[1]) > 0.0
	_check(sources_ok, "三条 EX 联动（宇宙诞生 / 半魔化 / 药老传承）各给一份节拍回复", str(got))
	var bonds: Dictionary = DataLoader._read_json("bonds.json")
	var rune_regen: Variant = null
	for p in bonds.get("paths", []):
		if str(p.get("id", "")) == RUNE_REWARD_ID:
			var realms: Array = p.get("realms", [])
			if not realms.is_empty():
				rune_regen = (realms[realms.size() - 1] as Dictionary).get("reward", {}).get("hp_regen_pct_per_5s", null)
	_check(rune_regen != null and float(rune_regen) > 0.0, "符文究极的吞噬奖励是节拍回复", "reward 的回复 = %s" % str(rune_regen))

	# main.tscn 起来；第一波下一帧开
	_main = load("res://src/scenes/main.tscn").instantiate()
	root.add_child(_main)


func _run_scene() -> void:
	var gm: Node = _main.get_node("GameManager")
	var hero: Node = gm._hero
	_check(gm.state == gm.State.WAVE_IN_PROGRESS and is_equal_approx(hero.max_hp, 1000.0),
		"整场景起来了，第一波进行中", "状态 %s / 最大生命 %s" % [str(gm.state), str(hero.max_hp)])

	print("\n[测试3] 生命节拍（每 5 秒一本账）")
	# 场上和身上的词条清干净，只留英雄自带的
	gm._spawner.stop_spawning()
	for e in gm._spawner.active_enemies().duplicate():
		if is_instance_valid(e):
			e.free()
	gm._spawner._active_enemies.clear()
	gm._build.accumulated_effects.clear()
	hero.refresh_stats()
	hero.current_hp = 500.0
	gm._apply_hp_tick()
	_check(is_equal_approx(hero.current_hp, 510.0), "基线：500/1000 → 510（+1%）", "当前 %s" % str(hero.current_hp))
	gm._build.accumulated_effects.append({"hp_regen_pct_per_5s": 0.01})
	hero.refresh_stats()
	gm._apply_hp_tick()
	_check(is_equal_approx(hero.current_hp, 530.0), "生机核心：再 +1% → 530（一拍 +20）", "当前 %s" % str(hero.current_hp))
	hero.current_hp = 995.0
	gm._apply_hp_tick()
	_check(is_equal_approx(hero.current_hp, 1000.0), "回复夹在最大生命：995 → 1000（不溢出）", "当前 %s" % str(hero.current_hp))
	gm._build.accumulated_effects.append({"core_hp_loss_per_5s": 0.01})
	hero.refresh_stats()
	hero.current_hp = 600.0
	gm._apply_hp_tick()
	_check(is_equal_approx(hero.current_hp, 610.0), "再加焚天：一拍 +20 回复、−10 流失 → 610（先回后扣）", "当前 %s" % str(hero.current_hp))
	# 只留基线 + 焚天：净值为 0——「拿焚天 = 没有基线回复」
	gm._build.accumulated_effects.clear()
	gm._build.accumulated_effects.append({"core_hp_loss_per_5s": 0.01})
	hero.refresh_stats()
	hero.current_hp = 600.0
	gm._apply_hp_tick()
	_check(is_equal_approx(hero.current_hp, 600.0), "焚天正好抵掉基线：600 → 600", "当前 %s" % str(hero.current_hp))

	print("\n[测试4] 禁疗之印：回复 ×0.3，流失照旧")
	var pool: Array = DataLoader._read_json("boss_debuffs.json").get("bosses", [])
	for entry in pool:
		if str(entry.get("id", "")) == "heal_seal":
			gm._boss_debuffs._picked[0] = entry
	gm._boss_debuffs.on_wave_started(10)
	hero.current_hp = 500.0
	gm._apply_hp_tick()
	_check(is_equal_approx(gm._boss_debuffs.healing_mult(), 0.3) and is_equal_approx(hero.current_hp, 493.0),
		"基线 1% × 0.3 = +3，焚天的 10 照扣 → 493", "倍率 %s / 当前 %s" % [str(gm._boss_debuffs.healing_mult()), str(hero.current_hp)])
	gm._build.accumulated_effects.clear()
	hero.refresh_stats()
	hero.current_hp = 500.0
	gm._apply_hp_tick()
	_check(is_equal_approx(hero.current_hp, 503.0), "只留基线：500 → 503", "当前 %s" % str(hero.current_hp))
	gm._boss_debuffs.on_wave_finished()
	_check(is_equal_approx(gm._boss_debuffs.healing_mult(), 1.0), "波结束：倍率回到 1")

	print("\n[测试5] 只在波内回复")
	gm._build.accumulated_effects.clear()
	hero.refresh_stats()
	hero.current_hp = 500.0
	var saved_state: int = gm.state
	var saved_break: float = gm._break_timer
	gm.state = gm.State.WAVE_CLEARED
	gm._break_timer = 99.0
	gm._hp_tick = 4.9
	gm._process(0.2)
	var idle: bool = is_equal_approx(hero.current_hp, 500.0) and is_equal_approx(gm._hp_tick, 4.9)
	gm.state = saved_state
	gm._break_timer = saved_break
	_check(idle, "波间不走节拍：血量和节拍计时都不动", "血量 %s / 计时 %s" % [str(hero.current_hp), str(gm._hp_tick)])
	gm._hp_tick = 4.9
	hero.current_hp = 500.0
	gm._process(0.2)
	_check(is_equal_approx(hero.current_hp, 510.0), "波内 5 秒到点：500 → 510", "当前 %s" % str(hero.current_hp))

	print("\n[测试6] 弹道命中不回血；击杀回血不变")
	hero.current_hp = 400.0
	gm._on_projectile_hit(null, 1.0e12, false)
	_check(is_equal_approx(hero.current_hp, 400.0), "一发 1e12 的弹道命中：血量不动（吸血时代这一下回满）", "当前 %s" % str(hero.current_hp))
	gm._build.accumulated_effects.append({"heal_on_kill_pct": 0.01})
	hero.refresh_stats()
	var victim := Enemy.new()
	root.add_child(victim)
	victim.setup(100.0, false, false, hero, GameConst.ROOM_RECT)
	hero.current_hp = 400.0
	gm._on_enemy_killed(victim)
	_check(is_equal_approx(hero.current_hp, 410.0), "圣泉：击杀回 1% 最大生命 → 410", "当前 %s" % str(hero.current_hp))
	victim.free()
	gm._build.accumulated_effects.clear()
	hero.refresh_stats()


func _finish() -> void:
	print("\n========================================")
	print("  结果：%d 通过，%d 失败" % [_passed, _failed])
	print("========================================")
	quit(0 if _failed == 0 else 1)
