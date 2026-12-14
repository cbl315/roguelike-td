## test_ui_pause_polish.gd — 暂停菜单 + 左上底板 + 迷你卡 + 升境文案（headless）
## 2026-12-15 UI 第二轮：触屏原来没法暂停/静音；左上战况是裸文字；底部迷你卡截 4 字且只有 hover tooltip；
## 升境大字第二行「（1 境）」看不懂。这里盯：
##   · 左上「暂停」按钮 → 暂停面板（继续 / 音效开关），ESC 等价；面板开合时 HUD 整组收起、恢复；
##   · 暂停和角色面板 / 大厅互斥；音效开关改 _sm.muted 并回写按钮文字（测试结束还原原设置）；
##   · 左上信息有半透明底板，跟随信息栏显隐；
##   · 迷你卡 78 宽、标签能显示 >4 个字，点击/调用详情会弹 HUD Toast；
##   · 升境大字写「已突破 N 境」。
## 运行：godot --headless --path client -s tests/test_ui_pause_polish.gd
extends SceneTree

var _frames := 0
var _passed := 0
var _failed := 0
var _main: Node = null
var _gm: Node = null
var _hud: Control = null
var _orig_muted := false
var _sm: Node = null


func _process(_delta: float) -> bool:
	_frames += 1
	if _frames == 3:
		_build()
	elif _frames == 8:
		_phase_open()
	elif _frames == 10:
		_phase_controls()
	elif _frames == 12:
		_phase_guards()
	elif _frames == 14:
		_phase_cards()
	elif _frames == 16:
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
	print("  暂停菜单 / 左上底板 / 迷你卡 / 升境文案")
	print("========================================")
	_main = load("res://src/scenes/main.tscn").instantiate()
	root.add_child(_main)
	_gm = _main.get_node("GameManager")
	_hud = _gm._hud
	_sm = root.get_node("SoundManager")
	_orig_muted = _sm.muted


func _click(ctrl: Control) -> void:
	var pos: Vector2 = ctrl.get_global_rect().get_center()
	for down in [true, false]:
		var ev := InputEventMouseButton.new()
		ev.button_index = MOUSE_BUTTON_LEFT
		ev.pressed = down
		ev.position = pos
		ev.global_position = pos
		root.push_input(ev, true)


func _key(code: Key) -> void:
	var ev := InputEventKey.new()
	ev.keycode = code
	ev.pressed = true
	_hud._unhandled_input(ev)


func _phase_open() -> void:
	print("\n[测试1] 左上「暂停」按钮 → 暂停面板；继续按钮恢复")
	var wave_label: Control = _hud.get_node("WaveLabel")
	var btn: Button = _hud._pause_btn
	_check(btn != null and btn.visible and btn.text == "暂停", "左上「暂停」按钮存在且可见",
		"按钮 %s" % (btn.text if btn != null else "无"))
	_check(_hud._info_backdrop != null and _hud._info_backdrop.visible and _hud._info_backdrop.z_index < 0,
		"左上信息有半透明底板（在最底层）",
		"底板 %s z=%d" % [_hud._info_backdrop != null, _hud._info_backdrop.z_index if _hud._info_backdrop != null else 0])
	_click(btn)
	_check(paused and _hud.is_pause_menu_open() and _hud._pause_root.visible,
		"点「暂停」：树暂停、暂停面板显示",
		"paused %s / menu %s" % [paused, _hud.is_pause_menu_open()])
	_check(not _hud._side_buttons.visible and not wave_label.visible and not btn.visible and not _hud._info_backdrop.visible
		and not _gm._bond_pool_bar.visible,
		"暂停时 HUD 整组收起（侧按钮 / 标签 / 暂停按钮 / 底板 / 右上信息 / 底部池条）",
		"侧 %s / 标签 %s / 暂停钮 %s / 底板 %s / 池条 %s" % [_hud._side_buttons.visible, wave_label.visible, btn.visible, _hud._info_backdrop.visible, _gm._bond_pool_bar.visible])


func _phase_controls() -> void:
	# 等一帧布局落地再点面板里的按钮（新建控件同一帧 rect 还是 0×0）
	var wave_label: Control = _hud.get_node("WaveLabel")
	var btn: Button = _hud._pause_btn
	var mute: Button = _hud._pause_mute_btn
	_check(mute != null and (mute.text.begins_with("音效：") and (mute.text.ends_with("开") or mute.text.ends_with("关"))),
		"音效开关按钮有文字（音效：开 / 关）", mute.text if mute != null else "无")
	var expected_after: bool = not _orig_muted
	_click(mute)
	_check(_sm.muted == expected_after and mute.text.ends_with("关" if expected_after else "开"),
		"点音效开关：muted 取反、按钮文字跟着变", "muted %s / 文字「%s」" % [_sm.muted, mute.text])
	_click(mute)
	_check(_sm.muted == _orig_muted, "再点一次：音效状态还原", "muted %s" % _sm.muted)
	_click(_hud._pause_resume_btn)
	_check(not paused and not _hud.is_pause_menu_open() and not _hud._pause_root.visible
		and wave_label.visible and btn.visible and _hud._info_backdrop.visible and _hud._side_buttons.visible and _gm._bond_pool_bar.visible,
		"点「继续游戏」：恢复运行，HUD / 池条整组回来",
		"paused %s / 标签 %s / 暂停钮 %s / 底板 %s / 侧 %s / 池条 %s" % [paused, wave_label.visible, btn.visible, _hud._info_backdrop.visible, _hud._side_buttons.visible, _gm._bond_pool_bar.visible])


func _phase_guards() -> void:
	print("\n[测试2] ESC 开 / 关暂停；角色面板 / 大厅开着时不误开")
	_key(KEY_ESCAPE)
	_check(paused and _hud.is_pause_menu_open(), "ESC：打开暂停")
	_key(KEY_ESCAPE)
	_check(not paused and not _hud.is_pause_menu_open(), "再按 ESC：关闭暂停")
	_gm.toggle_char_panel()   # 角色面板打开（暂停）
	var char_open: bool = _hud.is_char_panel_open()
	_hud._open_pause_menu()
	_check(char_open and not _hud.is_pause_menu_open(), "角色面板开着：不叠开暂停菜单",
		"面板 %s / 暂停 %s" % [_hud.is_char_panel_open(), _hud.is_pause_menu_open()])
	_gm.toggle_char_panel()
	_gm._build.gold = 1e6
	_gm.open_equipment_picker()   # 大厅打开（暂停，_lobby_open=true）
	_hud._open_pause_menu()
	_check(_gm._lobby.visible and not _hud.is_pause_menu_open(), "大厅开着：不叠开暂停菜单",
		"大厅 %s / 暂停 %s" % [_gm._lobby.visible, _hud.is_pause_menu_open()])
	_gm._lobby.close()
	paused = false


func _phase_cards() -> void:
	print("\n[测试3] 底部迷你卡：78 宽、显示超过 4 个字、点击 / 详情弹 Toast")
	var bonds: Array = []
	var long_id: String = ""
	for bd in _gm._pools._bonds:
		if bonds.size() >= 2 and long_id != "":
			break
		var id: String = str(bd.get("id", ""))
		if id == "" or bd.get("is_seed", false):
			continue
		if bonds.size() < 2:
			bonds.append(id)
		if long_id == "" and str(bd.get("name", "")).length() >= 6:
			long_id = id
	if long_id != "" and not bonds.has(long_id):
		bonds.append(long_id)
	_gm._build.bond_pool = bonds
	_gm._bond_pool_bar.refresh()
	var found_card: Control = null
	var card_text: String = ""
	for c in _gm._bond_pool_bar._root.get_children():
		if c is HBoxContainer:
			for gc in c.get_children():
				if gc is Panel and gc.custom_minimum_size.x >= 78.0:
					for ch in gc.get_children():
						if ch is Label and ch.text.length() > card_text.length():
							card_text = ch.text
							found_card = gc
	_check(found_card != null and found_card.custom_minimum_size.x >= 78.0 and card_text.length() > 4,
		"迷你卡加宽到 78、标签显示超过 4 个字", "卡 %s / 文字「%s」" % [found_card != null, card_text])
	_hud._toast_label.visible = false
	_gm._bond_pool_bar._inspect_bond(long_id, "UR", "青莲地心火·异火初拥", "法术伤害 +30%")
	_check(_hud._toast_label.visible and _hud._toast_label.text.contains("青莲地心火·异火初拥") and _hud._toast_label.text.contains("法术伤害 +30%"),
		"迷你卡详情弹 Toast（全名 + 效果，触屏可用）", _hud._toast_label.text)
	_hud._toast_label.visible = false
	_gm._build.bond_pool.clear()
	_gm._bond_pool_bar.refresh()

	print("\n[测试4] 升境大字：写「已突破 N 境」而不是「（N 境）」")
	_hud._breakthrough_timer = 0.0
	_hud._on_bond_devoured("doupo", 1, "斗之气")
	_check(_hud._breakthrough_label.text.contains("已突破 1 境") and not _hud._breakthrough_label.text.contains("（1 境）"),
		"升境横幅文案清楚", _hud._breakthrough_label.text)
	_hud._breakthrough_label.visible = false
	_hud._breakthrough_timer = 0.0


func _finish() -> void:
	# 还原用户设置（测试里点过静音开关会写 user://settings.cfg）
	_sm.set_muted(_orig_muted)
	print("\n========================================")
	print("  结果: %d passed, %d failed" % [_passed, _failed])
	if _failed == 0:
		print("  🎉 全部通过！")
	else:
		print("  ⚠️ 有 %d 个失败" % _failed)
	print("========================================")
	quit(1 if _failed > 0 else 0)
