## test_hero_hp.gd — 英雄最大血量变化时的当前血量（headless）
## 规则：差值直接加到当前血量（升上限补满差值、降上限同步扣掉），降上限时下限留 1 血（属性变化不致死）。
## 回归 1（2026-12 真实场景实测）：hero.refresh_stats 先把 max_hp 覆盖成新值再算 (new_max - max_hp)，
## 差值恒为 0 → 加生命的羁绊/词条从不补当前血量（上限涨了、血没涨）。
## 回归 2（2026-12 MCP 实测）：降上限会把残血英雄直接扣到 0（100/1500 丢弃 +50% 生命的羁绊 → 0/1000，
## 人还站着，挨一下就死）→ 下限 1 血。
## 运行：godot --headless --path client -s tests/test_hero_hp.gd
extends SceneTree

var _passed := [0]
var _failed := [0]


func _init():
	print("========================================")
	print("  客户端英雄血量变化测试")
	print("========================================")

	var hero := Hero.new()
	root.add_child(hero)          # 进树：refresh_stats 里要取光环贴图
	var build := BuildState.new()
	hero.build = build
	hero.refresh_stats()
	_check(hero.max_hp == 1000.0 and hero.current_hp == 1000.0,
		"裸构筑 1000/1000", "max=%s cur=%s" % [hero.max_hp, hero.current_hp])

	# ── 测试 1：满血 +30% 最大血量 → 仍是满血 1300/1300 ──
	build.accumulated_effects.append({"hp_pct_delta": 0.30})
	hero.refresh_stats()
	_check(is_equal_approx(hero.max_hp, 1300.0) and is_equal_approx(hero.current_hp, 1300.0),
		"满血 +30%：1000/1000 → 1300/1300",
		"max=%s cur=%s" % [hero.max_hp, hero.current_hp])

	# ── 测试 2：半血 +20% → 上限 1500，当前血补差值 650 → 850 ──
	hero.current_hp = 650.0
	build.accumulated_effects.append({"hp_pct_delta": 0.20})
	hero.refresh_stats()
	_check(is_equal_approx(hero.max_hp, 1500.0) and is_equal_approx(hero.current_hp, 850.0),
		"半血 +20%：650/1300 → 850/1500（补差值）",
		"max=%s cur=%s" % [hero.max_hp, hero.current_hp])

	# ── 测试 3：上限回落（移除全部加成）→ 当前血同步扣差值并夹到新上限 ──
	build.accumulated_effects.clear()
	hero.refresh_stats()
	_check(is_equal_approx(hero.max_hp, 1000.0) and is_equal_approx(hero.current_hp, 350.0),
		"加成移除：850/1500 → 350/1000",
		"max=%s cur=%s" % [hero.max_hp, hero.current_hp])

	# ── 测试 4（回归 2）：残血时降上限不会被扣死，下限 1 血 ──
	# 实测场景：波间 100/1500，池满替换丢弃一张 +50% 生命的羁绊
	build.accumulated_effects.append({"hp_pct_delta": 0.50})
	hero.refresh_stats()
	hero.current_hp = 100.0
	build.accumulated_effects.clear()
	hero.refresh_stats()
	_check(is_equal_approx(hero.max_hp, 1000.0) and is_equal_approx(hero.current_hp, 1.0),
		"残血降上限：100/1500 → 1/1000（活着）",
		"max=%s cur=%s" % [hero.max_hp, hero.current_hp])

	# ── 测试 5：反复换入 / 换出同一张生命羁绊刷不出血量 ──
	# 「换入补差值、换出只夹上限」时：200/1000 → +350 → 550/1350 → 550/1000 → +350 → 900 … 每轮 +350
	hero.current_hp = 200.0
	var peak: float = 0.0
	for _i in range(3):
		build.accumulated_effects.append({"hp_pct_delta": 0.35})
		hero.refresh_stats()
		peak = maxf(peak, hero.current_hp)
		build.accumulated_effects.clear()
		hero.refresh_stats()
	_check(is_equal_approx(hero.current_hp, 200.0) and is_equal_approx(peak, 550.0),
		"换入/换出 ×3：200/1000 → 峰值 550/1350 → 回到 200/1000",
		"cur=%s peak=%s" % [hero.current_hp, peak])

	hero.queue_free()
	print("\n========================================")
	print("  结果: %d passed, %d failed" % [_passed[0], _failed[0]])
	if _failed[0] == 0 and _passed[0] > 0:
		print("  🎉 全部通过！")
	else:
		print("  ⚠️ 有 %d 个失败" % _failed[0])
	print("========================================")
	quit(1 if _failed[0] > 0 or _passed[0] == 0 else 0)


func _check(cond: bool, title: String, detail: String) -> void:
	if cond:
		print("  ✅ PASS: %s" % title)
		_passed[0] += 1
	else:
		print("  ❌ FAIL: %s（%s）" % [title, detail])
		_failed[0] += 1
