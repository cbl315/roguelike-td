## test_hud_info_overlays.gd — 大厅 / 角色面板开着时，HUD 左上信息栏整组收起（headless）
## 2026-12-13：大厅的遮罩是半透明的，左上角的「金币挑战」按钮 / 挑战进度行 / 联动条隔着遮罩透出来，
## 正好压在大厅左侧的境界标签和抽卡提示上（字叠字）。原先只藏了四个战况标签，这三个是后加的没跟上。
## 盯：面板开 → 三个都收；面板开着时每帧刷新（show_challenge_*）不会把它们刷回来；
## 面板关 → 回到刷新想要的样子；结算画面收掉的联动条不会被开合面板带回来。
## 运行：godot --headless --path client -s tests/test_hud_info_overlays.gd
extends SceneTree

var _frames := 0
var _passed := 0
var _failed := 0
var _done := false
var _gm: Node = null
var _hud: Control = null
var _lobby: Control = null


func _process(_delta: float) -> bool:
	_frames += 1
	if _frames == 3:
		_build()
	elif _frames == 8:
		_run()
	return _done


func _check(ok: bool, title: String, detail: String = "") -> void:
	if ok:
		_passed += 1
		print("  ✅ PASS: %s" % title)
	else:
		_failed += 1
		print("  ❌ FAIL: %s%s" % [title, "　→ " + detail if detail != "" else ""])


## 整个主场景起来（HUD、大厅、入口都挂在 main.tscn 上）；波次还没开，只借 HUD 的状态机
func _build() -> void:
	print("========================================")
	print("  左上信息栏 × 大厅 / 角色面板：不叠字")
	print("========================================")
	var main: Node = load("res://src/scenes/main.tscn").instantiate()
	root.add_child(main)
	_gm = main.get_node("GameManager")
	_hud = _gm._hud
	_lobby = _gm._lobby


func _btn() -> Button:
	return _hud._challenge_btn


func _lbl() -> Label:
	return _hud._challenge_label


func _bar() -> Label:
	return _hud._synergy_bar


func _run() -> void:
	var wave_label: CanvasItem = _hud.get_node("WaveLabel")

	print("\n[测试1] 没有面板压着：刷新要显示的就显示")
	_lobby.visible = false
	_hud.show_challenge_offer(1, 11.0)
	_hud.update_synergy_bar([{"id": "probe_a", "name": "天帝之拳"}], 0.5)
	_check(_btn() != null and _btn().visible, "本波可开：挑战按钮亮")
	_check(_bar() != null and _bar().visible, "有联动：联动条显示")
	_check(wave_label.visible, "战况标签显示")

	print("\n[测试2] 大厅打开（走真实入口「装备」）：整组收起，每帧刷新也刷不回来")
	_gm._build.gold = 1e6
	_gm.open_equipment_picker()
	_check(_lobby.visible and not _btn().visible, "大厅打开：挑战按钮收起",
		"大厅 %s / 按钮 %s" % [_lobby.visible, _btn().visible])
	_check(_bar() != null and not _bar().visible, "大厅打开：联动条收起")
	_check(not wave_label.visible, "大厅打开：战况标签收起（原有行为）")
	# 波间的大厅不暂停，game_manager 每帧把按钮刷成「冷却 Ns」；挑战进行中也能点左下角按钮开大厅
	_hud.show_challenge_cooldown(3)
	_check(not _btn().visible, "大厅开着时刷「冷却 3s」：按钮仍然收着", "按钮 %s" % _btn().visible)
	_hud.update_challenge(1, 2, 30.0)
	_check(_lbl() != null and not _lbl().visible, "大厅开着时挑战进度来了：进度行也收着")
	_hud.update_challenge_clock(7.0)   # 秒数向上取整（剩 7.0 秒写 7s）

	print("\n[测试3] 大厅关掉：回到刷新想要的样子")
	_lobby.visible = false
	paused = false
	_check(_btn().visible and _btn().text == "¥ 金币挑战 · 冷却 3s", "挑战按钮回来，文字是最新一次刷新的",
		"按钮 %s「%s」" % [_btn().visible, _btn().text])
	_check(_lbl().visible and _lbl().text.contains("剩 7s"), "进度行回来，秒数是遮着的时候照常走到的 7s",
		"进度行 %s「%s」" % [_lbl().visible, _lbl().text])
	_check(_bar().visible and wave_label.visible, "联动条、战况标签回来")

	print("\n[测试4] 角色面板：同理；已经收掉的挑战不会被面板开合带回来")
	_hud.hide_challenge_offer()
	_check(not _btn().visible and not _lbl().visible, "挑战收掉")
	_hud.open_character_panel(_gm._build, _gm._pools)
	_check(_hud.is_char_panel_open() and not _bar().visible, "角色面板打开：联动条收起")
	_hud.close_character_panel()
	_check(_bar().visible, "角色面板关掉：联动条回来")
	_check(not _btn().visible and not _lbl().visible, "角色面板开合没把挑战按钮 / 进度行带回来")

	print("\n[测试5] 结算画面收掉的联动条，不会被开合面板带回来")
	_hud.show_result(false, 3, {})
	_check(not _bar().visible, "结算画面：联动条收起")
	_hud.open_character_panel(_gm._build, _gm._pools)
	_hud.close_character_panel()
	_check(not _bar().visible, "结算画面上开合角色面板：联动条不回来")

	print("\n========================================")
	print("  结果: %d passed, %d failed" % [_passed, _failed])
	if _failed == 0:
		print("  🎉 全部通过！")
	else:
		print("  ⚠️ 有 %d 个失败" % _failed)
	print("========================================")
	_done = true
	quit(1 if _failed > 0 else 0)
