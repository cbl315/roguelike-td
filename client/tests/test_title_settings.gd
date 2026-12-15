## test_title_settings.gd — 标题画面 + 设置（headless）
## 2026-12-15：入口场景改成 title.tscn（main.tscn 保持原样供测试 / 工具直接加载）。
## 盯：标题 / 开始游戏 / 设置按钮；设置面板打开（主音量、音乐音量滑条 + 音效开关）并实时写 SoundManager；
## 测试结束还原用户音量设置；ESC / 返回关设置；点「开始游戏」切到 main.tscn。
## 运行：godot --headless --path client -s tests/test_title_settings.gd
extends SceneTree

var _frames := 0
var _passed := 0
var _failed := 0
var _title: Control = null
var _sm: Node = null
var _orig_master := 1.0
var _orig_bgm := 0.25
var _orig_muted := false
var _started := [0]


func _process(_delta: float) -> bool:
	_frames += 1
	if _frames == 3:
		_build()
	elif _frames == 8:
		_phase_open()
	elif _frames == 10:
		_phase_controls()
	elif _frames == 12:
		_phase_close_and_start()
	elif _frames == 16:
		_phase_after_start()
	return false


func _check(ok: bool, title: String, detail: String = "") -> void:
	if ok:
		_passed += 1
		print("  ✅ PASS: %s" % title)
	else:
		_failed += 1
		print("  ❌ FAIL: %s%s" % [title, "　→ " + detail if detail != "" else ""])


func _click(ctrl: Control) -> void:
	var pos: Vector2 = ctrl.get_global_rect().get_center()
	for down in [true, false]:
		var ev := InputEventMouseButton.new()
		ev.button_index = MOUSE_BUTTON_LEFT
		ev.pressed = down
		ev.position = pos
		ev.global_position = pos
		root.push_input(ev, true)


func _build() -> void:
	print("========================================")
	print("  标题画面 + 设置")
	print("========================================")
	_sm = root.get_node("SoundManager")
	_orig_master = float(_sm.get("master_volume"))
	_orig_bgm = float(_sm.get("bgm_volume"))
	_orig_muted = bool(_sm.get("muted"))
	_title = load("res://src/scenes/title.tscn").instantiate()
	root.add_child(_title)
	current_scene = _title
	_title.start_requested.connect(func(): _started[0] += 1)


func _phase_open() -> void:
	_check(_title.get_node_or_null("Content/TitleLabel") != null and _title.get_node("Content/StartButton") != null
		and _title.get_node_or_null("Content/SettingsButton") != null,
		"标题场景有标题 / 开始游戏 / 设置按钮")
	_check(not _title.is_settings_open(), "初始：设置面板关着")
	_click(_title.get_node("Content/SettingsButton"))
	_check(_title.is_settings_open(), "点「设置」：设置面板打开")
	var box: SettingsBox = _title._settings_box
	_check(box != null and box.master_slider != null and box.bgm_slider != null and box.mute_btn != null and box.fullscreen_btn != null,
		"设置面板有主音量 / 音乐音量滑条、音效开关和全屏开关")
	_check(is_equal_approx(box.master_slider.value, round(_orig_master * 100.0)) and is_equal_approx(box.bgm_slider.value, round(_orig_bgm * 100.0)),
		"滑条初始值与 SoundManager 当前音量一致",
		"滑条 %.0f / %.0f；实际 %.2f / %.2f" % [box.master_slider.value, box.bgm_slider.value, _orig_master, _orig_bgm])


func _phase_controls() -> void:
	var box: SettingsBox = _title._settings_box
	box.master_slider.value = 60.0
	box.bgm_slider.value = 40.0
	_check(is_equal_approx(float(_sm.get("master_volume")), 0.6) and is_equal_approx(float(_sm.get("bgm_volume")), 0.4),
		"拖主音量 / 音乐音量滑条：SoundManager 实时更新",
		"master %.2f / bgm %.2f" % [float(_sm.get("master_volume")), float(_sm.get("bgm_volume"))])
	_check(box._master_val.text == "60%" and box._bgm_val.text == "40%", "滑条右侧百分比跟着变",
		"%s / %s" % [box._master_val.text, box._bgm_val.text])
	var before_muted: bool = bool(_sm.get("muted"))
	_click(box.mute_btn)
	_check(bool(_sm.get("muted")) == (not before_muted) and box.mute_btn.text.ends_with("关" if not before_muted else "开"),
		"音效开关：muted 取反、按钮文字跟着变", "%s / %s" % [str(_sm.get("muted")), box.mute_btn.text])
	_click(box.mute_btn)
	# 还原用户音量设置
	_sm.set_master_volume(_orig_master)
	_sm.set_bgm_volume(_orig_bgm)
	_sm.set_muted(_orig_muted)


func _phase_close_and_start() -> void:
	# ESC 关设置，再打开用返回按钮关
	_title._unhandled_input(_key(KEY_ESCAPE))
	_check(not _title.is_settings_open(), "ESC：关掉设置面板")
	_title.open_settings()
	_check(_title.is_settings_open(), "再次打开设置")
	_click(_title._settings_back_btn)
	_check(not _title.is_settings_open(), "点「返回」：关掉设置面板")
	_click(_title.get_node("Content/StartButton"))


func _phase_after_start() -> void:
	_check(_started[0] == 1, "点「开始游戏」：发出 start_requested", "次数 %d" % _started[0])
	var cur: Node = current_scene
	_check(cur != null and cur.scene_file_path.ends_with("src/scenes/main.tscn"),
		"开始游戏后切到 main.tscn", cur.scene_file_path if cur != null else "current_scene=null")
	# 最后再保险还原一次音量（避免测试异常中途退出改动用户设置）
	_sm.set_master_volume(_orig_master)
	_sm.set_bgm_volume(_orig_bgm)
	_sm.set_muted(_orig_muted)
	print("\n========================================")
	print("  结果: %d passed, %d failed" % [_passed, _failed])
	if _failed == 0:
		print("  🎉 全部通过！")
	else:
		print("  ⚠️ 有 %d 个失败" % _failed)
	print("========================================")
	quit(1 if _failed > 0 else 0)


func _key(code: Key) -> InputEventKey:
	var ev := InputEventKey.new()
	ev.keycode = code
	ev.pressed = true
	return ev
