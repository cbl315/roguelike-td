## test_wave_curves.gd — 敌人曲线两端一致性回归（headless）
## 背景（2026-12 词条池统一轮实测暴露）：enemy_count 的取整两端不同——
##   Python round() 半数取偶（30.5→30），GDScript roundi 半数进位（30.5→31）；
##   per_wave=1.5 时 w3/7/11/15/19/23/27 客户端各多刷 1 只，与模拟/GDD §3.3 对不上。
## 本测试锁：客户端读到的 waves.json 曲线 == balance/tests/test_curves.py 的锚点。
## 2026-12-04：加后段（enemy_hp.late）——w17 起每波系数逐波放大；2026-12-06：w21 起改逐波表 growth_table。
## 运行：godot --headless --path client -s tests/test_wave_curves.gd
extends SceneTree

## 与 balance/tests/test_curves.py 同一组锚点（growth 1.090 / count 1.50 / late 16-1.3-20 + 逐波表）；
## 2026-12-13 多重射改纯 AoE 后终局三波整体 ×0.7：只动 28 行，w28 最后一步 ×2.8e5；
## 2026-12-14 四条 EX 改固定搭配后重定档：w21–24 按慢构筑排、w25–27 追滚雪球，终局三波按「无词条满配刚能过」
## 2026-12-15：growth 1.110 → 1.090 重定档（联动/经济调整后），锚点与 balance/tests/test_curves.py 同步
const HP_ANCHORS := {1: 100.0, 5: 141.16, 10: 217.19, 15: 334.17, 16: 364.25, 20: 7088.22,
	26: 1.53628e11, 30: 1.77774e13}
const COUNT_ANCHORS := {1: 10, 3: 12, 5: 16, 7: 18, 10: 23, 11: 24, 15: 30, 19: 36, 23: 42, 27: 48, 30: 53}
const DPS_ANCHORS := {1: 38.46, 5: 75.28, 10: 142.72, 15: 250.63, 20: 5985.61, 26: 1.41578e11, 30: 1.71310e13}


func _init():
	print("========================================")
	print("  客户端敌人曲线测试（对齐 balance 端锚点）")
	print("========================================")

	var passed := 0
	var failed := 0

	# ── 测试 1：单怪血量 == Python 锚点（±1%）──
	print("\n[测试1] enemy_hp 锚点")
	var hp_bad: Array = []
	for w in HP_ANCHORS:
		var actual: float = WaveCurves.enemy_hp(w)
		if absf(actual - float(HP_ANCHORS[w])) > float(HP_ANCHORS[w]) * 0.01:
			hp_bad.append("w%d=%.1f(期望 %.1f)" % [w, actual, HP_ANCHORS[w]])
	if hp_bad.is_empty():
		print("  ✅ PASS: w1=%.0f w16=%.0f w20=%.0f w26=%.0f w30=%.0f" % [
			WaveCurves.enemy_hp(1), WaveCurves.enemy_hp(16), WaveCurves.enemy_hp(20),
			WaveCurves.enemy_hp(26), WaveCurves.enemy_hp(30)])
		passed += 1
	else:
		print("  ❌ FAIL: %s" % [", ".join(hp_bad)])
		failed += 1

	# ── 测试 2：怪物数量 == Python 锚点（含 7 个半数取偶波）──
	print("\n[测试2] enemy_count 锚点（半数取偶：w3=12, w15=30, w27=48）")
	var count_bad: Array = []
	for w in COUNT_ANCHORS:
		var actual: int = WaveCurves.enemy_count(w)
		if actual != int(COUNT_ANCHORS[w]):
			count_bad.append("w%d=%d(期望 %d)" % [w, actual, COUNT_ANCHORS[w]])
	if count_bad.is_empty():
		print("  ✅ PASS: %d 个锚点全部一致" % COUNT_ANCHORS.size())
		passed += 1
	else:
		print("  ❌ FAIL: %s" % [", ".join(count_bad)])
		failed += 1

	# ── 测试 3：所需 DPS == Python 锚点（±1%）──
	print("\n[测试3] required_dps 锚点")
	var dps_bad: Array = []
	for w in DPS_ANCHORS:
		var actual: float = WaveCurves.required_dps(w)
		if absf(actual - float(DPS_ANCHORS[w])) > float(DPS_ANCHORS[w]) * 0.01:
			dps_bad.append("w%d=%.1f(期望 %.1f)" % [w, actual, DPS_ANCHORS[w]])
	if dps_bad.is_empty():
		print("  ✅ PASS: w1=%.1f w15=%.1f w20=%.0f w26=%.0f w30=%.0f" % [
			WaveCurves.required_dps(1), WaveCurves.required_dps(15), WaveCurves.required_dps(20),
			WaveCurves.required_dps(26), WaveCurves.required_dps(30)])
		passed += 1
	else:
		print("  ❌ FAIL: %s" % [", ".join(dps_bad)])
		failed += 1

	# ── 测试 4：全 30 波逐波对照独立复算（读 waves.json 的 base/per_wave，整数算术复算半数取偶）──
	print("\n[测试4] 30 波逐波对照独立复算")
	var f := FileAccess.open("res://data/waves.json", FileAccess.READ)
	var params: Dictionary = JSON.parse_string(f.get_as_text())
	f.close()
	var cnt: Dictionary = params.get("enemy_count", {})
	var base: float = float(cnt.get("base", 8))
	var per_wave: float = float(cnt.get("per_wave", 1.5))
	var mismatch := 0
	for w in range(1, 31):
		var twice: int = roundi(2.0 * (base + per_wave * w))   # 2×公式值：per_wave 为 0.5 的倍数时是整数
		var k: int = int(floorf(twice / 2.0))                   # 整数部分（公式值 = k 或 k+0.5）
		if twice % 2 == 1 and k % 2 == 1:
			k += 1                                              # .5 落在奇数上 → 进位到偶数
		if WaveCurves.enemy_count(w) != k:
			mismatch += 1
	if mismatch == 0:
		print("  ✅ PASS: 30 波怪物数全部一致（base=%d, per_wave=%.2f）" % [int(base), per_wave])
		passed += 1
	else:
		print("  ❌ FAIL: %d 个波次不一致" % mismatch)
		failed += 1

	# ── 测试 5：后段倍率（enemy_hp.late）逐波对照公式 ──
	print("\n[测试5] 后段：前 16 波 ×1；w17–20 系数逐波放大；w21–30 逐波表（覆盖每一波；w25–27 追滚雪球，w28 ×2.8，w29–30 放缓）")
	var late: Dictionary = params.get("enemy_hp", {}).get("late", {})
	var growth: float = float(params.get("enemy_hp", {}).get("growth", 1.09))
	var frm: int = int(late.get("from_wave", 0))
	var accel: float = float(late.get("accel", 1.0))
	var peak: int = int(late.get("peak_wave", 0))
	var table: Dictionary = late.get("growth_table", {})
	var late_bad: Array = []
	for w in range(1, 31):
		var expect: float = 1.0
		if w > frm:
			var m: int = mini(w, peak) - frm
			expect = pow(accel, float(m * (m + 1)) / 2.0) if m > 0 else 1.0
			if w > peak:
				if not table.has(str(w)):
					late_bad.append("w%d 缺表项" % w)   # 逐波表必须覆盖 peak+1..30
				for k in range(peak + 1, w + 1):   # 累计：从 peak+1 逐波相乘
					expect *= float(table.get(str(k), growth)) / growth
		if absf(WaveCurves.late_hp_multiplier(w) - expect) > 1.0e-6 * expect:
			late_bad.append("w%d" % w)
	var f16: float = WaveCurves.enemy_hp(16) / WaveCurves.enemy_hp(15)
	var f20: float = WaveCurves.enemy_hp(20) / WaveCurves.enemy_hp(19)
	var f21: float = WaveCurves.enemy_hp(21) / WaveCurves.enemy_hp(20)
	var worst: float = 0.0
	for w in range(22, 25):   # w22–24 按慢构筑排，单波不超过 ×10
		worst = maxf(worst, WaveCurves.enemy_hp(w) / WaveCurves.enemy_hp(w - 1))
	var climb: float = 0.0
	for w in range(25, 28):   # w25–27 追滚雪球（最大一步在 w26，×285）
		climb = maxf(climb, WaveCurves.enemy_hp(w) / WaveCurves.enemy_hp(w - 1))
	var f28: float = WaveCurves.enemy_hp(28) / WaveCurves.enemy_hp(27)
	var tail_ok := true
	for w in range(29, 31):   # w29–30 放缓
		tail_ok = tail_ok and WaveCurves.enemy_hp(w) / WaveCurves.enemy_hp(w - 1) < 1.2
	if late_bad.is_empty() and is_equal_approx(f16, growth) and absf(f20 - growth * pow(accel, 4.0)) < 1e-6 * f20 \
			and absf(f21 - float(table["21"])) < 1e-6 * f21 and worst < 10.0 and 280.0 < climb and climb < 290.0 \
			and 2.79 < f28 and f28 < 2.80 and tail_ok:
		print("  ✅ PASS: w16→17 系数 %.3f，w20→21 系数 %.2f，w22–24 最大单波系数 %.3f，w25–27 最大 %.1f，w28 %.3f" % [
			WaveCurves.enemy_hp(17) / WaveCurves.enemy_hp(16), f21, worst, climb, f28])
		passed += 1
	else:
		print("  ❌ FAIL: 倍率不一致 %s；系数 w16=%.3f w20=%.3f w21=%.2f w22–24 最大 %.3f w25–27 最大 %.3f w28=%.3f" % [
			", ".join(late_bad), f16, f20, f21, worst, climb, f28])
		failed += 1

	# ── 测试 6：敌人伤害倍率（enemy_damage：前 20 波 early ×0.35；21–27 缓冲、28–30 终局压力）──
	print("\n[测试6] 敌人伤害：w1–20 ×0.35；21–27 缓冲，28–30 终局压力（相邻两波 ×1.2446）")
	var dmg_json: Dictionary = params.get("enemy_damage", {})
	var early: Dictionary = dmg_json.get("early", {})
	var early_mult: float = float(early.get("mult", 1.0))
	var early_until: int = int(early.get("until_wave", 0))
	var dmg_table: Dictionary = dmg_json.get("late", {}).get("mult_table", {})
	var dmg_bad: Array = []
	for w in range(1, 31):
		var expect_mult: float = early_mult if w <= early_until else float(dmg_table.get(str(w), 1.0))
		if absf(WaveCurves.enemy_damage_mult(w) - expect_mult) > 1.0e-9:
			dmg_bad.append("w%d" % w)
	if dmg_table.size() != 10:
		dmg_bad.append("表项 %d 个（应为 10）" % dmg_table.size())
	if not is_equal_approx(early_mult, 0.35) or early_until != 20:
		dmg_bad.append("early=%s" % str(early))
	for w in range(21, 27):
		if absf(WaveCurves.enemy_damage_mult(w + 1) / WaveCurves.enemy_damage_mult(w) - 1.2446) > 2e-3:
			dmg_bad.append("w%d→%d 非等比" % [w, w + 1])
	for w in range(28, 30):
		if absf(WaveCurves.enemy_damage_mult(w + 1) / WaveCurves.enemy_damage_mult(w) - 1.2446) > 2e-3:
			dmg_bad.append("w%d→%d 非等比" % [w, w + 1])
	if dmg_bad.is_empty() and is_equal_approx(WaveCurves.enemy_damage_mult(1), 0.35) \
			and is_equal_approx(WaveCurves.enemy_damage_mult(20), 0.35) \
			and is_equal_approx(WaveCurves.enemy_damage_mult(21), 0.225) \
			and is_equal_approx(WaveCurves.enemy_damage_mult(27), 0.836) \
			and is_equal_approx(WaveCurves.enemy_damage_mult(28), 7.773) \
			and is_equal_approx(WaveCurves.enemy_damage_mult(30), 12.04):
		print("  ✅ PASS: w20 ×%.2f，w21 ×%.2f，w25 ×%.2f，w30 ×%.2f" % [
			WaveCurves.enemy_damage_mult(20), WaveCurves.enemy_damage_mult(21),
			WaveCurves.enemy_damage_mult(25), WaveCurves.enemy_damage_mult(30)])
		passed += 1
	else:
		print("  ❌ FAIL: %s" % [", ".join(dmg_bad)])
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
