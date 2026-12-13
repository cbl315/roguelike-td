## test_side_buttons.gd — 左下角三个按钮：点在按钮的哪里，开的都是对应的面板（headless）
## 2026-12-13 回归：「羁绊」按钮下面加了一行额度小字（hud.gd update_bond_quota），
## 装备 / 角色面板两个按钮整体下移 40 像素；game_manager._input 里写死的判定区没跟着动——
## 点「装备」的中间和下半截（y ≥ 940）开的是角色面板。
## 现在 _input 问 HUD 按钮的真实位置。这里把三个按钮各取 9 个点（四角 / 四边中点 / 中心）喂给
## game_manager._input，看开出来的是什么；按钮以外的位置不响应。
## 运行：godot --headless --path client -s tests/test_side_buttons.gd
extends SceneTree

const _FRACS := [0.03, 0.5, 0.97]
const _NAMES := ["羁绊", "装备", "角色面板"]
const _WANT := ["lobby:bond", "lobby:equipment", "char"]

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


## 整个主场景起来（三个按钮和额度小字都挂在 main.tscn 的 HUD 上）；波次还没开，只借布局和入口
func _build() -> void:
	print("========================================")
	print("  左下角按钮：点哪里开什么")
	print("========================================")
	var main: Node = load("res://src/scenes/main.tscn").instantiate()
	root.add_child(main)
	_gm = main.get_node("GameManager")
	_hud = _gm._hud
	_lobby = _gm._lobby


func _run() -> void:
	var buttons: Array = [_hud._bond_btn, _hud._equip_btn, _hud._char_btn]
	var bond_r: Rect2 = (buttons[0] as Control).get_global_rect()
	var equip_r: Rect2 = (buttons[1] as Control).get_global_rect()
	var char_r: Rect2 = (buttons[2] as Control).get_global_rect()
	print("布局：羁绊 %s / 装备 %s / 角色面板 %s" % [bond_r, equip_r, char_r])
	_check(equip_r.position.y >= bond_r.end.y + 20.0,
		"前提：装备按钮顶边（%.0f）在羁绊按钮底边（%.0f）下方 20 像素以外——中间隔着额度小字" % [
			equip_r.position.y, bond_r.end.y])

	print("\n[测试1] 三个按钮各取 9 个点：开的都是自己的面板")
	for i in buttons.size():
		var c: Control = buttons[i]
		var r: Rect2 = c.get_global_rect()
		for fy in _FRACS:
			for fx in _FRACS:
				_reset()
				var pos := Vector2(r.position.x + r.size.x * fx, r.position.y + r.size.y * fy)
				_press(pos)
				_check(_opened() == _WANT[i], "点「%s」(%.0f, %.0f) → %s" % [_NAMES[i], pos.x, pos.y, _WANT[i]],
					"实际开的是 %s" % _opened())

	print("\n[测试2] 按钮以外的位置：什么都不开")
	var gaps: Array = [
		Vector2(bond_r.get_center().x, (bond_r.end.y + equip_r.position.y) * 0.5),   # 额度小字那一行
		Vector2(char_r.get_center().x, char_r.end.y + 8.0),                            # 角色面板按钮下面
		Vector2(equip_r.end.x + 20.0, equip_r.get_center().y),                         # 按钮右边
		Vector2(960.0, 540.0),                                                          # 场地中间
	]
	for pos_v in gaps:
		var pos: Vector2 = pos_v
		_reset()
		_press(pos)
		_check(_opened() == "nothing", "点 (%.0f, %.0f) → 不开面板" % [pos.x, pos.y], "实际开的是 %s" % _opened())

	print("\n========================================")
	print("  结果: %d passed, %d failed" % [_passed, _failed])
	if _failed == 0:
		print("  🎉 全部通过！")
	else:
		print("  ⚠️ 有 %d 个失败" % _failed)
	print("========================================")
	_done = true
	quit(1 if _failed > 0 else 0)


## 和鼠标按下走到 _input 时一样的事件
func _press(pos: Vector2) -> void:
	var ev := InputEventMouseButton.new()
	ev.button_index = MOUSE_BUTTON_LEFT
	ev.pressed = true
	ev.position = pos
	_gm._input(ev)


## 开出来的是什么
func _opened() -> String:
	if _lobby.visible:
		return "lobby:%s" % _lobby._current_tab
	if _hud.is_char_panel_open():
		return "char"
	return "nothing"


## 每个点从干净的状态开始：面板关掉、取消暂停、金币够（羁绊 / 装备入口都先查金币）
func _reset() -> void:
	_gm._build.gold = 1e6
	if _hud.is_char_panel_open():
		_gm.toggle_char_panel()
	if _lobby.visible:
		_lobby.visible = false
		_lobby._draw_paid = false   # 没走 close()：把「已付费、候选待锁定」清掉
	paused = false
