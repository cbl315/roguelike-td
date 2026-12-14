## test_ui_layout.gd — UI 版式与文案回归（headless）
## 2026-12-14：HUD / 大厅从写死 1920×1080 坐标改成锚点 / 容器；替换模式窄卡让开左栏；文案 / 符号清理。
## 盯：
##   · 右上信息区锚右（1920 宽时右缘 = 屏宽 − 30）、Boss 条锚顶部正中、左下按钮锚底、底部羁绊池条锚底通栏；
##   · 大厅顶栏 / 卡片区 / 动作区随宽度伸缩，左栏 320 宽；
##   · 大厅左栏不显示内部 id generic_fusion；BuildState.summary() 不算 generic_fusion、不重复写金；
##   · 替换 / 丢弃模式窄卡从 x=380 起排、避开左栏；卡片 120 宽；
##   · Boss 波开场不再弹 debuff Toast（只留 Boss 出场一条横幅 + 常驻血条说明）；
##   · 效果文案「技能倍率 +0.15」不是「×0.15」；界面文案不再依赖字体外的 emoji 符号。
## 运行：godot --headless --path client -s tests/test_ui_layout.gd
extends SceneTree

var _frames := 0
var _passed := 0
var _failed := 0
var _main: Node = null
var _gm: Node = null
var _hud: Control = null
var _lobby: Control = null


func _process(_delta: float) -> bool:
	_frames += 1
	if _frames == 3:
		_build()
	elif _frames == 8:
		_run()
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
	print("  UI 版式（锚点 / 容器 / 文案）")
	print("========================================")
	_main = load("res://src/scenes/main.tscn").instantiate()
	root.add_child(_main)
	_gm = _main.get_node("GameManager")
	_hud = _gm._hud
	_lobby = _gm._lobby


func _run() -> void:
	var vp: Vector2 = root.get_visible_rect().size

	print("\n[测试1] HUD 锚点：右上贴右、Boss 条居中、左下按钮 / 底部池条贴底")
	var tr: Rect2 = _hud._top_right.get_global_rect()
	_check(is_equal_approx(_hud._top_right.anchor_left, 1.0) and is_equal_approx(_hud._top_right.anchor_right, 1.0),
		"右上信息区锚点 = 右（水平）")
	_check(is_equal_approx(tr.end.x, vp.x - 30.0), "右上信息区右缘 = 视口宽 − 30", "rect %s / vp %s" % [str(tr), str(vp)])
	var side: Rect2 = _hud._side_buttons.get_global_rect()
	_check(is_equal_approx(_hud._side_buttons.anchor_top, 1.0) and is_equal_approx(_hud._side_buttons.anchor_bottom, 1.0),
		"左下按钮列锚点 = 底")
	_check(is_equal_approx(side.end.y, vp.y - 40.0), "左下按钮列底边 = 视口高 − 40", "rect %s / vp %s" % [str(side), str(vp)])
	var pool = _gm._bond_pool_bar._root
	var pr: Rect2 = pool.get_global_rect()
	_check(is_equal_approx(pool.anchor_right, 1.0) and is_equal_approx(pr.position.x, 16.0) and is_equal_approx(pr.end.x, vp.x - 16.0)
		and is_equal_approx(pr.end.y, vp.y - 8.0),
		"底部羁绊池条锚底通栏（左右各 16、底 8）", "rect %s / vp %s" % [str(pr), str(vp)])
	_check(_hud._boss_bar != null and is_equal_approx(_hud._boss_bar.anchor_left, 0.5) and is_equal_approx(_hud._boss_bar.anchor_right, 0.5),
		"Boss 大血条锚顶部正中（0.5 锚点）")
	_check(absf(_hud._hp_bar.get_global_rect().end.x - (vp.x - 30.0)) < 1.0,
		"核心血条跟着右上信息区贴右", str(_hud._hp_bar.get_global_rect()))

	print("\n[测试2] 大厅容器：顶栏通栏、卡片区伸缩、动作区居中、左栏 320 宽")
	var topbar: Control = _lobby.get_node("TopBar")
	var cards: Control = _lobby._cards_container
	var actions: Control = _lobby._actions
	var side_panel: Control = _lobby.get_node("SidePanel")
	_check(is_equal_approx(topbar.anchor_right, 1.0) and is_equal_approx(topbar.get_global_rect().end.x, vp.x - 40.0),
		"大厅顶栏通栏（右缘 = 视口宽 − 40）", str(topbar.get_global_rect()))
	_check(is_equal_approx(cards.anchor_right, 1.0) and is_equal_approx(actions.anchor_left, 0.5) and is_equal_approx(actions.anchor_right, 0.5),
		"卡片区左右伸缩、动作区锚屏幕中线")
	_check(absf(actions.get_global_rect().get_center().x - vp.x * 0.5) < 1.0, "动作区水平居中", str(actions.get_global_rect()))
	_check(is_equal_approx(side_panel.size.x, 320.0) and side_panel.get_global_rect().position.x == 40.0,
		"左栏 320 宽、贴左", str(side_panel.get_global_rect()))

	print("\n[测试3] 左栏 / 概要文案：不露内部 id，不重复显示金币")
	_gm._build.path_realm = {"generic_fusion": 0}
	_lobby._render()
	_check(_lobby._realm_label.text == "未修炼任何体系" and not _lobby._realm_label.text.contains("generic_fusion"),
		"只有 generic_fusion 时左栏写「未修炼任何体系」", _lobby._realm_label.text)
	var summ: String = _gm._build.summary()
	_check(not summ.contains("金") and summ.contains("境界0"), "概要字符串不算 generic_fusion 的境界、不重复写金", summ)
	_gm._build.path_realm = {"generic_fusion": 0, "doupo": 1}
	_lobby._render()
	_check(_lobby._realm_label.text.contains("斗破") and not _lobby._realm_label.text.contains("generic_fusion"),
		"有修炼体系时只列真实体系", _lobby._realm_label.text)

	print("\n[测试4] 替换模式：窄卡从 x=380 起排、卡宽 120，不压左栏")
	_gm._build.gold = 1e6
	_gm._build.bond_pool.clear()
	for bd in _gm._pools._bonds:
		if _gm._build.bond_pool.size() >= 10:
			break
		var bid: String = str(bd.get("id", ""))
		if bid != "" and not bd.get("is_seed", false) and not _gm._build.bond_pool.has(bid):
			_gm._build.bond_pool.append(bid)
	_lobby.open_bond()
	_lobby._replace_mode = true
	_lobby._pending_offer = _lobby._bond_offers[0]
	_lobby._render()
	# 上一轮渲染的卡片是 queue_free（帧末才释放）：先滤掉，只看还活着的
	var live: Array = []
	for c in cards.get_children():
		if not c.is_queued_for_deletion():
			live.append(c)
	_check(is_equal_approx(cards.offset_left, 380.0) and live.size() == 11,
		"替换模式：卡片容器左缘 380、11 张（池 10 + 待获得）", "offset_left %.0f / 活卡片 %d" % [cards.offset_left, live.size()])
	var first_card: Control = live[0] if not live.is_empty() else null
	_check(first_card != null and first_card.custom_minimum_size.x >= 120.0 and cards.offset_left >= side_panel.get_global_rect().end.x,
		"窄卡宽 ≥ 120，容器起排点不让左栏文字", "卡宽 %.0f / 左栏右缘 %.0f" % [
			first_card.custom_minimum_size.x if first_card != null else 0.0, side_panel.get_global_rect().end.x])
	_lobby._replace_mode = false
	_lobby._pending_offer = {}
	_lobby.close()

	print("\n[测试5] Boss 开场：debuff 不再另弹 Toast（只留 Boss 出场横幅 + 血条说明）")
	_hud._toast_label.visible = false
	_hud.show_toast("占位", Color.WHITE, 0.1)
	_hud._toast_label.visible = false
	_hud.show_boss_debuff_banner("物理抗性", 10, "物理伤害 -50%")
	_check(not _hud._toast_label.visible and _hud._active_debuff_desc == "物理伤害 -50%" and _hud._active_debuff_name == "物理抗性",
		"show_boss_debuff_banner 只记 debuff 名与说明、不弹 Toast",
		"toast=%s desc=%s name=%s" % [_hud._toast_label.visible, _hud._active_debuff_desc, _hud._active_debuff_name])
	_hud._on_boss_spawned("回春妖后", 1000.0)
	_check(_hud._boss_name_label.text == "BOSS · 回春妖后" and not _hud._boss_name_label.text.contains("⚔"),
		"Boss 名用本体身份、不再用字体外的 ⚔ 符号", _hud._boss_name_label.text)
	_check(_hud._boss_effect_label.text == "物理抗性 · 物理伤害 -50%",
		"血条下常驻 debuff 名 + 说明（和 Boss 本体名分开）", _hud._boss_effect_label.text)
	var bd: Object = _gm._boss_debuffs
	_check(bd.boss_name_for_wave(30) == "盲眼魔君" and bd.boss_name_for_wave(10) == "回春妖后" and bd.boss_name_for_wave(20) == "不灭魔尊",
		"Boss 身份按立绘顺序（wave%3）：10 回春妖后 / 20 不灭魔尊 / 30 盲眼魔君",
		"%s / %s / %s" % [bd.boss_name_for_wave(10), bd.boss_name_for_wave(20), bd.boss_name_for_wave(30)])
	_hud._hide_boss_ui()

	print("\n[测试6] 文案：技能倍率是加算 +0.15；界面字符串不再有字体外字符")
	_check(_gm._pools._effect_to_text({"atk_ratio_delta": 0.15}) == "技能倍率 +0.15",
		"_effect_to_text(atk_ratio_delta 0.15) = 技能倍率 +0.15", _gm._pools._effect_to_text({"atk_ratio_delta": 0.15}))

	print("\n========================================")
	print("  结果: %d passed, %d failed" % [_passed, _failed])
	if _failed == 0:
		print("  🎉 全部通过！")
	else:
		print("  ⚠️ 有 %d 个失败" % _failed)
	print("========================================")
	quit(1 if _failed > 0 else 0)
