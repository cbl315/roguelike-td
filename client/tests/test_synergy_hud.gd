## test_synergy_hud.gd — 联动演出卡的摆位（headless）
## 2026-12-12：演出卡放屏幕底部居中，顶部那一段留给 Toast 和升境大字——同一次选卡两者会一起出，不能互相压
## （实测过两回：放顶部并到三条就压住了大字的上半截；底边锚点方案又把卡片压出了屏幕底边）。
## 这里锁：底边在屏幕内、顶边不进升境大字的区域、并条 / 换卡后仍然对、结算画面收掉。
## 运行：godot --headless --path client -s tests/test_synergy_hud.gd
extends SceneTree

const _SYNS := [
	{"id": "probe_a", "name": "天帝之拳", "rarity": "SSR", "effect": {"final_dmg_mult": 1.0}},
	{"id": "probe_b", "name": "天帝雷罚", "rarity": "EX", "effect": {"final_dmg_mult": 2.0}},
	{"id": "probe_c", "name": "九秘合一", "rarity": "EX", "effect": {"final_dmg_mult": 2.2}},
]

var _frames := 0
var _passed := 0
var _failed := 0
var _hud: Control = null


func _process(_delta: float) -> bool:
	_frames += 1
	if _frames == 3:
		_build()
	elif _frames == 5:
		_phase_show()
	elif _frames == 10:
		_phase_settled()
	return false


func _check(ok: bool, title: String, detail: String = "") -> void:
	if ok:
		_passed += 1
		print("  ✅ PASS: %s" % title)
	else:
		_failed += 1
		print("  ❌ FAIL: %s%s" % [title, "　→ " + detail if detail != "" else ""])


## 整个主场景起来（HUD 的节点都在 main.tscn 里）；波次还没开，只借 HUD 用
func _build() -> void:
	print("========================================")
	print("  联动演出卡摆位")
	print("========================================")
	var main: Node = load("res://src/scenes/main.tscn").instantiate()
	root.add_child(main)
	_hud = main.get_node("UILayer/HUD")


func _rect_ok(tag: String) -> void:
	var card: Control = _hud._synergy_card
	var bottom: float = card.position.y + card.size.y
	# 演出卡按实际视口锚底边（1920×1080 下即底边 1080−88、水平居中 960）；headless 视口是 1920×1920，取实测值算期望
	var vp: Vector2 = _hud.get_rect().size
	var want_bottom: float = vp.y - _hud.SYNERGY_CARD_BOTTOM
	var bt_bottom: float = _hud._breakthrough_label.position.y + _hud._breakthrough_label.size.y   # 升境大字的区域（360,380 1200×200）
	var centered: bool = absf(card.position.x + card.size.x * 0.5 - vp.x * 0.5) < 1.0
	_check(absf(bottom - want_bottom) < 0.5 and centered,
		"%s：底边贴在屏幕底边上方 %.0f、水平居中" % [tag, _hud.SYNERGY_CARD_BOTTOM],
		"卡片 %s / %s" % [str(card.position), str(card.size)])
	_check(card.position.y >= bt_bottom,
		"%s：顶边（%.0f）在升境大字区域（到 %.0f）之下，同一次选卡两者一起出也不压" % [tag, card.position.y, bt_bottom],
		"卡片顶边 %.0f，大字区域到 %.0f" % [card.position.y, bt_bottom])


## 同一次选卡连着触发三条 → 并成一张（建卡和并条发生在同一帧）
func _phase_show() -> void:
	print("\n[测试1] 同一帧建卡并连着并三条：当场就摆对")
	for syn in _SYNS:
		_hud.show_synergy_trigger(syn, "最终伤害 +100%", 0.5, "4.65万", "192.1万")
	var card: Control = _hud._synergy_card
	_check(card.visible and _hud._synergy_title.text == "◆ 联动触发 ×3 ◆" and _hud._synergy_list.get_child_count() == 3,
		"并成一张：标题 ×3、三行", "标题「%s」行数 %d" % [_hud._synergy_title.text, _hud._synergy_list.get_child_count()])
	_check(is_equal_approx(card.size.x, _hud.SYNERGY_CARD_WIDTH) and card.size.y > 100.0,
		"卡宽 %.0f、高度按内容撑开（%.0f）" % [_hud.SYNERGY_CARD_WIDTH, card.size.y], str(card.size))
	_rect_ok("出卡")


## 跑几帧（布局 / 最小尺寸的延迟更新都落地）+ 再并一条 + 换一张单条的卡
func _phase_settled() -> void:
	print("\n[测试2] 跑几帧之后、再并一条、换一张单条卡：底边都不动")
	_rect_ok("5 帧后")
	_hud.show_synergy_trigger({"id": "probe_d", "name": "黑洞·吞噬万物", "rarity": "EX", "effect": {}}, "星辰 +30%", 0.2, "1", "2")
	var four_top: float = _hud._synergy_card.position.y
	_check(_hud._synergy_list.get_child_count() == 4 and four_top < _hud.get_rect().size.y - _hud.SYNERGY_CARD_BOTTOM - 100.0,
		"并到四条：往上长（顶边 %.0f）" % four_top, str(_hud._synergy_card.size))
	_rect_ok("并第四条")
	_hud._synergy_card_timer = 0.0   # 上一张演完
	_hud.show_synergy_trigger(_SYNS[0], "最终伤害 +100%", 1.0, "3.07万", "27.9万")
	_check(_hud._synergy_list.get_child_count() == 1 and _hud._synergy_title.text == "◆ 联动触发 ◆",
		"演完再触发：新的一张（单条），不接着上一张并")
	_rect_ok("换卡")

	print("\n[测试3] 结算画面：演出卡和常驻联动条都收掉")
	_hud.update_synergy_bar([_SYNS[0], _SYNS[1]], 0.5)
	var bar_shown: bool = _hud._synergy_bar != null and _hud._synergy_bar.visible
	_hud.show_result(false, 3, {})
	_check(bar_shown and not _hud._synergy_card.visible and _hud._synergy_card_timer <= 0.0 and not _hud._synergy_bar.visible,
		"结算画面上看不到联动条和演出卡")

	print("\n========================================")
	print("  结果: %d passed, %d failed" % [_passed, _failed])
	if _failed == 0:
		print("  🎉 全部通过！")
	else:
		print("  ⚠️ 有 %d 个失败" % _failed)
	print("========================================")
	quit(1 if _failed > 0 else 0)
