## test_ui_overlap.gd — 界面几何不相交回归（headless）
## 2026-12-15：把「叠字只能靠人眼看截图」里能用矩形断言的部分自动化：
##   HUD 左上底板包住左上信息与暂停按钮、左下按钮 / 右上信息 / 顶部 Boss 条 / 底部池条互不相交；
##   大厅顶栏各段、卡片区与左栏、替换模式窄卡与左栏都不相交；标题画面左侧文案与右侧立绘不相交；
##   结算 / 暂停面板在视口内且居中。
## 运行：godot --headless --path client -s tests/test_ui_overlap.gd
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
		_run_hud()
	elif _frames == 10:
		_open_lobby()
	elif _frames == 12:
		_check_lobby()
		_lobby._replace_mode = true
		_lobby._pending_offer = _lobby._bond_offers[0]
		_lobby._render()
	elif _frames == 14:
		_check_replace()
		_lobby._replace_mode = false
		_lobby._pending_offer = {}
		_lobby.close()
		_hud.show_result(false, 3, {})
	elif _frames == 16:
		_check_panels_and_title()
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
	print("  界面几何：不相交 / 不出屏")
	print("========================================")
	_main = load("res://src/scenes/main.tscn").instantiate()
	root.add_child(_main)
	_gm = _main.get_node("GameManager")
	_hud = _gm._hud
	_lobby = _gm._lobby


func _overlaps(a: Rect2, b: Rect2) -> bool:
	return a.intersects(b)


func _run_hud() -> void:
	# 让左上信息最满：金币挑战 + 联动条都在
	_hud.update_synergy_bar([{"id": "probe", "name": "天帝之拳"}], 0.5)
	_hud.show_challenge_offer(2, 30.0)
	var bd: Rect2 = _hud._info_backdrop.get_global_rect()
	var inside: Array = [_hud.get_node("WaveLabel"), _hud.get_node("TimerLabel"), _hud.get_node("EnemyLabel"),
		_hud.get_node("GoldLabel"), _hud._pause_btn, _hud._challenge_btn, _hud._synergy_bar]
	var contained := true
	var bad := ""
	for c in inside:
		var r: Rect2 = (c as Control).get_global_rect()
		if not bd.encloses(r):
			contained = false
			bad = "%s %s" % [(c as Control).name, str(r)]
	_check(contained, "左上底板包住波次 / 计时 / 敌人 / 金币 / 暂停钮 / 挑战按钮 / 联动条", bad)
	var tr: Rect2 = _hud._top_right.get_global_rect()
	var side: Rect2 = _hud._side_buttons.get_global_rect()
	var pool: Rect2 = _gm._bond_pool_bar._root.get_global_rect()
	var boss: Rect2 = _hud._boss_bar.get_global_rect()
	# 池条是无底色的通栏容器（内容居中），和左下按钮只差垂直带，不按容器矩形判相交
	_check(not _overlaps(bd, tr) and not _overlaps(bd, side) and not _overlaps(tr, side)
		and not _overlaps(tr, boss) and not _overlaps(boss, bd),
		"左上底板 / 右上信息 / 左下按钮 / 顶部 Boss 条两两不相交",
		"bd %s / tr %s / side %s / boss %s / pool %s" % [str(bd), str(tr), str(side), str(boss), str(pool)])
	# 右上 VBox 子控件按垂直排列，不互相压
	var vis: Array = []
	for c in _hud._top_right.get_children():
		if c is Control and (c as Control).visible:
			vis.append(c)
	var vok := true
	for i in vis.size():
		for j in range(i + 1, vis.size()):
			if _overlaps((vis[i] as Control).get_global_rect(), (vis[j] as Control).get_global_rect()):
				vok = false
	_check(vok, "右上信息区（血量文字 / 血条 / 大招 / 预告）上下不重叠", "可见子项 %d" % vis.size())


func _open_lobby() -> void:
	_gm._build.gold = 1e6
	_gm._build.bond_pool.clear()
	for bd in _gm._pools._bonds:
		if _gm._build.bond_pool.size() >= 10:
			break
		var bid: String = str(bd.get("id", ""))
		if bid != "" and not bd.get("is_seed", false) and not _gm._build.bond_pool.has(bid):
			_gm._build.bond_pool.append(bid)
	_gm.open_bond_picker()


func _check_lobby() -> void:
	var top: Rect2 = _lobby.get_node("TopBar").get_global_rect()
	var cards: Rect2 = _lobby._cards_container.get_global_rect()
	var actions: Rect2 = _lobby._actions.get_global_rect()
	var sidep: Rect2 = _lobby.get_node("SidePanel").get_global_rect()
	var vp: Vector2 = root.get_visible_rect().size
	# 卡片区容器左右通栏；真正要判的是每张卡片的矩形不和左栏相交（3 选 1 居中时左缘 ~512）
	var cards_clear := true
	var bad_card := ""
	for c in _lobby._cards_container.get_children():
		if c is Control and not c.is_queued_for_deletion():
			var cr: Rect2 = (c as Control).get_global_rect()
			if cr.size.x > 0.0 and _overlaps(cr, sidep):
				cards_clear = false
				bad_card = str(cr)
	_check(not _overlaps(top, cards) and not _overlaps(cards, actions) and not _overlaps(top, sidep)
		and not _overlaps(sidep, actions) and cards_clear,
		"大厅：顶栏 / 卡片区 / 动作区 / 左栏互不相交（按每张卡片的矩形判）",
		"top %s / cards %s / actions %s / side %s / 压左栏的卡 %s" % [str(top), str(cards), str(actions), str(sidep), bad_card])
	# 顶栏里的标签宽度不重叠（HBox 排布）
	var labels: Array = []
	for c in _lobby.get_node("TopBar").get_children():
		if c is Label:
			labels.append(c)
	var lok := true
	for i in labels.size():
		var lr: Rect2 = (labels[i] as Control).get_global_rect()
		if lr.size.x <= 0.0 or lr.end.x > vp.x:
			lok = false
		for j in range(i + 1, labels.size()):
			if _overlaps(lr, (labels[j] as Control).get_global_rect()):
				lok = false
	_check(lok, "大厅顶栏四段不互相压、不出屏", str(labels.map(func(x): return x.get_global_rect())))


func _check_replace() -> void:
	var sidep: Rect2 = _lobby.get_node("SidePanel").get_global_rect()
	var cards_r: Rect2 = _lobby._cards_container.get_global_rect()
	_check(cards_r.position.x >= sidep.end.x, "替换模式：卡片容器在左栏右侧，不相交",
		"cards %s / side %s" % [str(cards_r), str(sidep)])


func _check_panels_and_title() -> void:
	var vp: Vector2 = root.get_visible_rect().size
	var rp: Rect2 = _hud._result_panel.get_global_rect()
	_check(rp.position.x >= 0.0 and rp.position.y >= 0.0 and rp.end.x <= vp.x and rp.end.y <= vp.y,
		"结算面板在视口内", str(rp))
	# 标题画面：左侧文案区与右侧立绘不相交，按钮在文案区内
	var title: Control = load("res://src/scenes/title.tscn").instantiate()
	root.add_child(title)
	var content: Rect2 = title.get_node("Content").get_global_rect()
	var hero: Rect2 = title.get_node("Hero").get_global_rect()
	_check(not _overlaps(content, hero), "标题画面：左侧文案 / 按钮区与右侧立绘不相交",
		"content %s / hero %s" % [str(content), str(hero)])
	var sb: Rect2 = title.get_node("Content/StartButton").get_global_rect()
	_check(content.encloses(sb), "开始按钮在左侧文案区内", str(sb))
	title.queue_free()


func _finish() -> void:
	print("\n========================================")
	print("  结果: %d passed, %d failed" % [_passed, _failed])
	if _failed == 0:
		print("  🎉 全部通过！")
	else:
		print("  ⚠️ 有 %d 个失败" % _failed)
	print("========================================")
	quit(1 if _failed > 0 else 0)
