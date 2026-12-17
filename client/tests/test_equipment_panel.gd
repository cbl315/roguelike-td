## test_equipment_panel.gd — 装备升级面板：按钮 / 文本不出面板边框（headless）
## 2026-12-15 试玩反馈：「装备升级的按钮超出边框了」——原先 Panel 固定 400×360 + 固定偏移 VBox，
## 里程碑守卫长文案（★ 守卫看守 +24（先击杀守关者））把按钮顶出右缘，4 条词条顶出底缘。
## 现在 PanelContainer 按内容自适应 + 标签自动换行 + 按钮铺满内容宽；这里锁住两种最满的状态。
## 运行：godot --headless --path client -s tests/test_equipment_panel.gd
extends SceneTree

var _frames := 0
var _passed := 0
var _failed := 0
var _main: Node = null
var _gm: Node = null
var _lobby: Control = null


func _process(_delta: float) -> bool:
	_frames += 1
	if _frames == 3:
		_build()
	elif _frames == 8:
		_open(23)
	elif _frames == 12:
		_check_panel("里程碑守卫 +24（4 词条）", true)
		_open(24)
	elif _frames == 16:
		_check_panel("满级 +24（4 词条 + 5 个精炼按钮）", true)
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
	print("  装备升级面板：内容不出边框")
	print("========================================")
	_main = load("res://src/scenes/main.tscn").instantiate()
	root.add_child(_main)
	_gm = _main.get_node("GameManager")
	_lobby = _gm._lobby


func _open(level: int) -> void:
	var b = _gm._build
	b.equip_level = level
	b.gold = 9999.0
	b.equip_guard_cleared = 0
	b.equip_affixes = []
	var n := 0
	for a in _gm._pools._equip_affixes:
		if n >= 4:
			break
		b.equip_affixes.append({"id": a.get("id", ""), "name": a.get("name", ""),
			"polarity": a.get("polarity", "positive"), "effect": a.get("effect", {})})
		n += 1
	_lobby.open_equipment()
	paused = true


func _live_panel() -> Control:
	var best: Control = null
	for c in _lobby._cards_container.get_children():
		if c is Control and not c.is_queued_for_deletion():
			best = c as Control
	return best


func _check_panel(tag: String, want_btn: bool) -> void:
	var panel := _live_panel()
	if panel == null:
		_check(false, "%s：找得到装备面板" % tag)
		return
	var pr: Rect2 = panel.get_global_rect()
	var vbox: Control = panel.get_child(0) if panel.get_child_count() > 0 else null
	var all_in := true
	var bad := ""
	var has_btn := false
	if vbox != null:
		for c in vbox.get_children():
			if c is Control and (c as Control).visible:
				var r: Rect2 = (c as Control).get_global_rect()
				if r.size.x > 0.0:
					if not pr.grow(1.0).encloses(r):
						all_in = false
						bad = "%s %s" % [(c as Control).name, str(r)]
					if c is Button:
						has_btn = true
	_check(panel is PanelContainer and all_in and (has_btn == want_btn),
		"%s：按钮与所有文本都在面板边框内" % tag,
		"panel %s / 越界 %s / 有按钮 %s（期望 %s）" % [str(pr), bad, has_btn, want_btn])


func _finish() -> void:
	_lobby.close()
	print("\n========================================")
	print("  结果: %d passed, %d failed" % [_passed, _failed])
	if _failed == 0:
		print("  🎉 全部通过！")
	else:
		print("  ⚠️ 有 %d 个失败" % _failed)
	print("========================================")
	quit(1 if _failed > 0 else 0)
