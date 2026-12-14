## test_spec_vectors.gd — 两端公式对拍（headless）
##
## 读 balance/reports/gen_vectors.py 生成的 fixtures/spec_vectors.json（Python SSOT 的期望值），
## 用客户端自己的实现重算并逐项比对：
##   1. 30 波曲线（WaveCurves：血量 / 怪数 / 时长 / 总血量 / 所需 DPS / Boss·精英 / 后段伤害倍率）
##   2. 伤害主公式（CombatStats：物 / 法 / 真伤 / 暴击上限 / 多重射 / 穿甲 / 双抗）
##   3. 经济公式（BuildState 抽卡价含每波节流 / RoguePools 升级价 / WaveSpawner 金币挑战 / 开局金币）
##
## 效果键守卫只证明「键都有人处理」，常量对照只证明「字面同值」；这份测试证明「同输入同输出」。
## 重新生成：cd balance && uv run python reports/gen_vectors.py
## 运行：godot --headless --path client -s tests/test_spec_vectors.gd
extends SceneTree

const FIXTURE_PATH := "res://tests/fixtures/spec_vectors.json"
const EPS := 1e-9

var _passed := 0
var _failed := 0
var _failures: Array = []
var _frames := 0


func _process(_delta: float) -> bool:
	_frames += 1
	if _frames == 3:   # 等工程脚本的 class_name 全部注册完（WaveSpawner 依赖 SpriteAtlas 等）
		_run()
	return false


func _check(ok: bool, msg: String) -> void:
	if ok:
		_passed += 1
	else:
		_failed += 1
		_failures.append(msg)


func _approx(a: float, b: float) -> bool:
	var diff: float = absf(a - b)
	return diff <= EPS * maxf(1.0, maxf(absf(a), absf(b)))


func _check_float(got: float, want: float, label: String) -> void:
	if _approx(got, want):
		_passed += 1
	else:
		_failed += 1
		_failures.append("%s：客户端 %s ≠ Python %s" % [label, str(got), str(want)])


func _run() -> void:
	print("========================================")
	print("  两端公式对拍（Python 期望值 → 客户端实现）")
	print("========================================")

	if not FileAccess.file_exists(FIXTURE_PATH):
		print("❌ 找不到 %s（先运行 balance/reports/gen_vectors.py）" % FIXTURE_PATH)
		quit(1)
		return
	var f := FileAccess.open(FIXTURE_PATH, FileAccess.READ)
	var parsed: Variant = JSON.parse_string(f.get_as_text())
	f.close()
	if not (parsed is Dictionary):
		print("❌ %s 解析失败" % FIXTURE_PATH)
		quit(1)
		return
	var data: Dictionary = parsed

	_test_waves(data.get("waves", []))
	_test_combat(data.get("combat", []))
	_test_economy(data.get("economy", {}))

	print("\n========================================")
	print("  结果: %d passed, %d failed" % [_passed, _failed])
	if _failed > 0:
		for line in _failures.slice(0, 30):
			print("  ❌ FAIL: %s" % line)
		print("  ❌ 有对拍不一致")
	else:
		print("  🎉 两端公式一致！")
	print("========================================")
	quit(0 if _failed == 0 else 1)


func _test_waves(rows: Array) -> void:
	print("\n[1] 波次曲线（%d 波）" % rows.size())
	_check(rows.size() == 30, "期望 30 波向量，实际 %d" % rows.size())
	for row in rows:
		var w: int = int(row["wave"])
		_check_float(WaveCurves.enemy_hp(w), float(row["enemy_hp"]), "w%d enemy_hp" % w)
		_check(WaveCurves.enemy_count(w) == int(row["enemy_count"]),
			"w%d enemy_count：%d ≠ %d" % [w, WaveCurves.enemy_count(w), int(row["enemy_count"])])
		_check_float(WaveCurves.wave_duration(w), float(row["wave_duration"]), "w%d wave_duration" % w)
		_check_float(WaveCurves.wave_total_hp(w), float(row["wave_total_hp"]), "w%d wave_total_hp" % w)
		_check_float(WaveCurves.required_dps(w), float(row["required_dps"]), "w%d required_dps" % w)
		_check(WaveCurves.is_boss_wave(w) == bool(row["is_boss_wave"]), "w%d is_boss_wave" % w)
		_check(WaveCurves.is_elite_wave(w) == bool(row["is_elite_wave"]), "w%d is_elite_wave" % w)
		_check_float(WaveCurves.enemy_damage_mult(w), float(row["enemy_damage_mult"]), "w%d enemy_damage_mult" % w)


func _test_combat(cases: Array) -> void:
	print("\n[2] 伤害主公式（%d 组）" % cases.size())
	for c in cases:
		var name: String = str(c["name"])
		var st: Dictionary = c["stats"]
		var exp: Dictionary = c["expected"]
		var s := CombatStats.new()
		s.atk = float(st["atk"])
		s.atk_ratio = float(st["atk_ratio"])
		s.physical_dmg_pct = float(st["physical_dmg_pct"])
		s.magic_dmg_pct = float(st["magic_dmg_pct"])
		s.skill_mult_pct = float(st["skill_mult_pct"])
		s.elemental_pct = float(st["elemental_pct"])
		s.final_dmg_mults = (st["final_dmg_mults"] as Array).duplicate()
		s.crit_rate = float(st["crit_rate"])
		s.crit_dmg = float(st["crit_dmg"])
		s.attack_speed = float(st["attack_speed"])
		s.projectile_count = int(st["projectile_count"])
		s.armor_pen = float(st["armor_pen"])
		s.true_dmg_pct = float(st["true_dmg_pct"])
		s.damage_type = str(st["damage_type"])
		s.type_resist_mult = float(st["type_resist_mult"])
		var armor: float = float(st["armor"])
		_check_float(CombatStats.mitigation(armor), float(exp["mitigation"]), "%s mitigation" % name)
		_check_float(CombatStats.defense_mult(armor, s.armor_pen), float(exp["defense_mult"]), "%s defense_mult" % name)
		_check_float(CombatStats.crit_factor(s.crit_rate, s.crit_dmg), float(exp["crit_factor"]), "%s crit_factor" % name)
		_check_float(CombatStats.final_mult(s.final_dmg_mults), float(exp["final_mult"]), "%s final_mult" % name)
		_check_float(s.expected_hit_dmg(armor), float(exp["hit"]), "%s hit" % name)
		_check_float(s.expected_dps(armor), float(exp["dps"]), "%s dps" % name)
		_check_float(s.single_target_dps(armor), float(exp["single_dps"]), "%s single_dps" % name)


func _test_economy(econ: Dictionary) -> void:
	print("\n[3] 经济公式")
	_check_float(BuildState.STARTING_GOLD, float(econ["starting_gold"]), "starting_gold")

	var bs := BuildState.new()
	for c in econ["draw_costs"]:
		bs.bonds_drawn = int(c["bonds_drawn"])
		bs.wave_bonds_drawn = int(c["wave_draws"])
		bs.draw_cycle_wave = int(c["wave"])
		_check_float(bs.bond_draw_cost(), float(c["cost"]),
			"draw_cost（已抽 %d / 波 %d / 本波第 %d 张）" % [bs.bonds_drawn, bs.draw_cycle_wave, bs.wave_bonds_drawn + 1])

	var pools := RoguePools.new()
	for c in econ["equip_costs"]:
		_check_float(pools.equip_upgrade_cost(int(c["level"])), float(c["cost"]),
			"equip_cost（当前 +%d）" % int(c["level"]))

	var sp: Node = load("res://src/systems/wave_spawner.gd").new()
	for c in econ["challenges"]:
		var w: int = int(c["wave"])
		_check(sp.challenge_count(w) == int(c["count"]),
			"challenge_count w%d：%d ≠ %d" % [w, sp.challenge_count(w), int(c["count"])])
		_check_float(sp.challenge_unit_hp(w), float(c["unit_hp"]), "challenge_unit_hp w%d" % w)
		_check_float(sp.challenge_bounty(w), float(c["reward"]), "challenge_reward w%d" % w)
	sp.free()
