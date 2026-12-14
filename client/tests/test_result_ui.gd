## test_result_ui.gd — 结算界面（headless）
## 2026-12-14：结算只有一段「按 R 重新开始」文字，触屏没法重开；长诊断文案还把 Label 撑到 1335 宽、整体偏右；
## 结算时侧按钮 / 右上预告还能点（点角色面板能隔着结算打开面板）。现在：
##   居中面板 + 正文自动换行 + 触屏「再来一局」按钮（R 键等价）+ 金币挑战统计行；
##   结算时战斗 HUD 整组收起、GameManager 的面板入口加状态守卫。
## 运行：godot --headless --path client -s tests/test_result_ui.gd
extends SceneTree

var _frames := 0
var _passed := 0
var _failed := 0
var _main: Node = null
var _gm: Node = null
var _hud: Control = null
var _restarts := [0]


func _process(_delta: float) -> bool:
	_frames += 1
	if _frames == 3:
		_build()
	elif _frames == 8:
		_show()
	elif _frames == 12:
		_check_layout()
	elif _frames == 14:
		_click_restart()
	elif _frames == 16:
		_after_click()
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
	print("  结算界面：居中、换行、触屏按钮、锁 HUD")
	print("========================================")
	_main = load("res://src/scenes/main.tscn").instantiate()
	root.add_child(_main)
	_gm = _main.get_node("GameManager")
	_hud = _gm._hud
	# 断开 GameManager 真正的重开处理（它会 reload_current_scene，headless 单测没有 current_scene），只数信号
	if _hud.restart_requested.is_connected(_gm._on_restart_requested):
		_hud.restart_requested.disconnect(_gm._on_restart_requested)
	_hud.restart_requested.connect(func(): _restarts[0] += 1)


func _stats() -> Dictionary:
	return {
		"damage": 1250000000.0, "kills": 482, "boss_kills": 3, "breakthroughs": 9,
		"bonds": 31, "gold": 9640.0, "challenges": 7,
		"diagnosis": {
			"hero_dps": 83.0, "req_dps": 38.0, "gap_pct": -118.0,
			"advice": [
				"多重射只有 1——符文吞噬奖励（初级 +1 / 中级 +2 / 高级 +3）让每次开火多打几个目标，清场更快",
				"攻速仅 ×1.18——迅捷/攻速类符文或体系攻速卡",
			],
		},
	}


func _show() -> void:
	_gm.state = 4   # RUN_LOST
	_gm._build.gold = 1e6
	_hud.show_result(false, 14, _stats())


func _check_layout() -> void:
	var vp: Vector2 = root.get_visible_rect().size
	var panel: Rect2 = _hud._result_panel.get_global_rect()
	var pc: Vector2 = panel.get_center()
	_check(_hud._result_label != null and _hud._result_label.autowrap_mode != TextServer.AUTOWRAP_OFF,
		"正文自动换行（长诊断文案不再把 Label 撑出面板）",
		"wrap=%d" % (_hud._result_label.autowrap_mode if _hud._result_label != null else -1))
	_check(_hud._result_label.get_global_rect().end.x <= panel.end.x and _hud._result_label.size.x <= 844.5,
		"正文宽度锁在面板内", "label %s / panel %s" % [str(_hud._result_label.get_global_rect()), str(panel)])
	_check(absf(pc.x - vp.x * 0.5) < 1.0 and absf(pc.y - vp.y * 0.5) < 1.0,
		"结算面板在视口正中", "panel center %s / viewport %s" % [str(pc), str(vp)])
	_check(panel.position.x >= 0.0 and panel.position.y >= 0.0 and panel.end.x <= vp.x and panel.end.y <= vp.y,
		"结算面板在视口内（不贴边、不出屏）", str(panel))
	_check(_hud._result_label.text.contains("金币挑战 达成 7 / 20"),
		"统计里有「金币挑战 达成 N / 20」一行", _hud._result_label.text)
	_check(_hud._result_label.text.contains("差距诊断") and _hud._result_label.text.contains("· 多重射只有 1"),
		"差距诊断与建议仍在（建议行用「·」前缀，不依赖 emoji）")
	_check(_hud._result_button != null and _hud._result_button.visible and _hud._result_button.text.contains("再来一局"),
		"有「再来一局」按钮（触屏入口）",
		"按钮 %s「%s」" % [str(_hud._result_button != null), (_hud._result_button.text if _hud._result_button != null else "无")])
	_check(not _hud._side_buttons.visible and not _hud._top_right.visible,
		"结算时左下按钮列、右上血条/预告整组收起",
		"侧按钮 %s / 右上 %s" % [_hud._side_buttons.visible, _hud._top_right.visible])
	var wave_label: Control = _hud.get_node("WaveLabel")
	_check(not wave_label.visible, "结算时左上战况标签收起")
	# 状态守卫：结算中再调面板入口（真实入口，不是 HUD 的私有方法），大厅 / 角色面板都不开
	_gm.open_bond_picker()
	_gm.open_equipment_picker()
	_gm.toggle_char_panel()
	_check(not _gm._lobby.visible and not _hud.is_char_panel_open(),
		"结算中调面板入口：大厅 / 角色面板都不开",
		"大厅 %s / 面板 %s" % [_gm._lobby.visible, _hud.is_char_panel_open()])


func _click_restart() -> void:
	# 走真实输入管线点「再来一局」按钮（和触屏点击同一条 GUI 命中路径）
	var pos: Vector2 = _hud._result_button.get_global_rect().get_center()
	for down in [true, false]:
		var ev := InputEventMouseButton.new()
		ev.button_index = MOUSE_BUTTON_LEFT
		ev.pressed = down
		ev.position = pos
		ev.global_position = pos
		root.push_input(ev, true)


func _after_click() -> void:
	_check(_restarts[0] == 1, "点「再来一局」→ 发出 restart_requested（重开一局）", "次数 %d" % _restarts[0])
	print("\n========================================")
	print("  结果: %d passed, %d failed" % [_passed, _failed])
	if _failed == 0:
		print("  🎉 全部通过！")
	else:
		print("  ⚠️ 有 %d 个失败" % _failed)
	print("========================================")
	quit(1 if _failed > 0 else 0)
