## bond_pool_bar.gd — 底部羁绊池展示条（按体系分组 + 体系色边框）。
## 显示当前 bond_pool 未吞噬羁绊的迷你卡：组头=体系名×数量，卡边框=体系色。
## 数据驱动：build.changed / 波次开始时刷新；tooltip 显示卡名与效果。
extends CanvasLayer
class_name BondPoolBar

const GROUP_ORDER := ["zhutian", "xingchenbian", "chongmei", "doupo", "generic"]
const GROUP_COLORS := {
	"zhutian": Color(1.0, 0.78, 0.35),      # 遮天·金
	"xingchenbian": Color(0.4, 0.65, 1.0),  # 星辰变·蓝
	"chongmei": Color(0.8, 0.45, 0.95),     # 宠魅·紫
	"doupo": GameTheme.TEXT_ORANGE,          # 斗破·焰红
	"generic": Color(0.55, 0.7, 0.6),       # 符文·灰绿
}
const GROUP_NAMES := {
	"zhutian": "遮天", "xingchenbian": "星辰变", "chongmei": "宠魅",
	"doupo": "斗破", "generic": "符文",
}

var _root: HBoxContainer = null
var _build = null
var _pools = null
var hud_ref: Control = null   # 由 GameManager 注入：点迷你卡 / 空槽时弹 HUD Toast 显示完整说明（触屏没有 hover）


func setup(build, pools) -> void:
	_build = build
	_pools = pools
	layer = 8   # HUD 之上、lobby 遮罩之下
	_root = HBoxContainer.new()
	# 底部通栏：锚底边 + 左右各 16px 边距（1920 宽下 x=16..1904、y=1004..1072，与原写死值一致）；宽屏自动拉通
	_root.anchor_left = 0.0
	_root.anchor_right = 1.0
	_root.anchor_top = 1.0
	_root.anchor_bottom = 1.0
	_root.offset_left = 16.0
	_root.offset_right = -16.0
	_root.offset_top = -76.0
	_root.offset_bottom = -8.0
	_root.alignment = BoxContainer.ALIGNMENT_CENTER
	_root.add_theme_constant_override("separation", 10)
	add_child(_root)
	if build != null:
		build.changed.connect(refresh)
	refresh()


func refresh() -> void:
	if _root == null or _build == null or _pools == null:
		return
	for c in _root.get_children():
		c.queue_free()
	if _build.bond_pool.is_empty():
		var empty := Label.new()
		empty.text = "羁绊池空（抽羁绊/凑齐同体系触发吞噬）"
		empty.add_theme_font_size_override("font_size", GameTheme.FS_SMALL)
		empty.add_theme_color_override("font_color", Color(0.6, 0.65, 0.7))
		_root.add_child(empty)
		return
	# 按 set 分组（保持抽取顺序的组内排序）
	var groups: Dictionary = {}
	for bid in _build.bond_pool:
		var set_id: String = "generic"
		var b: Dictionary = _pools._find_bond(bid)
		if not b.is_empty():
			set_id = str(b.get("set", "generic"))
		if set_id not in GROUP_ORDER:
			set_id = "generic"
		if not groups.has(set_id):
			groups[set_id] = []
		groups[set_id].append(bid)
	# 组渲染（固定体系顺序）
	for set_id in GROUP_ORDER:
		if not groups.has(set_id):
			continue
		_root.add_child(_make_group(set_id, groups[set_id]))
	# 空槽占位：显示剩余容量（池上限 - 已有），玩家一眼看清还能抽几张
	var free_slots: int = _build.bond_pool_capacity - _build.bond_pool.size()
	for i in range(free_slots):
		_root.add_child(_make_empty_slot())


func _make_group(set_id: String, bids: Array) -> Control:
	var box := HBoxContainer.new()
	box.add_theme_constant_override("separation", 4)
	# 组头：体系徽章（VFX 批次二）+ 体系名 ×数量（体系色）
	var head_box := VBoxContainer.new()
	head_box.custom_minimum_size = Vector2(44, 60)
	var atlas := get_node_or_null("/root/SpriteAtlas")
	if atlas != null and set_id in GROUP_ORDER:
		var badge: Texture2D = atlas.get_realm_badge(_tier_for(set_id))
		if badge:
			var tr := TextureRect.new()
			tr.texture = badge
			tr.custom_minimum_size = Vector2(36, 36)
			tr.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
			tr.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
			head_box.add_child(tr)
	var head := Label.new()
	head.text = "%s ×%d" % [GROUP_NAMES.get(set_id, set_id), bids.size()]
	head.add_theme_font_size_override("font_size", GameTheme.FS_MICRO)
	head.add_theme_color_override("font_color", GROUP_COLORS.get(set_id, Color.WHITE))
	head.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	head_box.add_child(head)
	box.add_child(head_box)
	for bid in bids:
		box.add_child(_make_mini_card(bid, set_id))
	return box


func _make_empty_slot() -> Control:
	var panel := Panel.new()
	panel.custom_minimum_size = Vector2(78, 62)
	var style := StyleBoxFlat.new()
	style.bg_color = Color(0.06, 0.08, 0.11, 0.5)
	style.border_width_left = 2; style.border_width_right = 2
	style.border_width_top = 2; style.border_width_bottom = 2
	style.border_color = Color(0.3, 0.35, 0.42, 0.8)
	style.set_corner_radius_all(3)
	style.set_border_width_all(2)
	style.set_border_blend(0)   # 虚线感：暗色细边
	panel.add_theme_stylebox_override("panel", style)
	var lbl := Label.new()
	lbl.text = "+"   # 原为全角「＋」——不在 UI 字体子集里，会走系统字体回退
	lbl.add_theme_font_size_override("font_size", GameTheme.FS_MD)
	lbl.add_theme_color_override("font_color", Color(0.35, 0.4, 0.48))
	lbl.set_anchors_preset(Control.PRESET_FULL_RECT)
	lbl.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	lbl.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	panel.add_child(lbl)
	panel.tooltip_text = "空槽位（羁绊池上限 %d）" % _build.bond_pool_capacity
	return panel


func _make_mini_card(bid: String, set_id: String) -> Control:
	var b: Dictionary = _pools._find_bond(bid)
	var rar: String = str(b.get("rarity", "N"))
	var name: String = str(b.get("name", bid))
	var panel := Panel.new()
	panel.custom_minimum_size = Vector2(78, 62)
	var style := StyleBoxFlat.new()
	var border: Color = GROUP_COLORS.get(set_id, Color.WHITE)
	style.bg_color = Color(0.08, 0.1, 0.14, 0.85)
	style.border_width_left = 3; style.border_width_right = 3
	style.border_width_top = 2; style.border_width_bottom = 2
	style.border_color = border
	style.set_corner_radius_all(3)
	panel.add_theme_stylebox_override("panel", style)
	var lbl := Label.new()
	# 78 宽能放 6 字 × 12 号：截到 8 字并自动换行（原先 58 宽截 4 字，名字基本认不出）
	lbl.text = name.substr(0, mini(8, name.length()))
	lbl.add_theme_font_size_override("font_size", GameTheme.FS_MICRO)
	lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	lbl.set_anchors_preset(Control.PRESET_FULL_RECT)
	lbl.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	lbl.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	panel.add_child(lbl)
	# tooltip：全名 + 效果文本 + 品质；触屏没有 hover → 点击也弹一条 Toast
	var eff_text: String = ""
	if _pools != null:
		eff_text = _pools._effect_to_text(b.get("effect", {}))
	panel.tooltip_text = "[%s] %s\n%s" % [rar, name, eff_text]
	panel.mouse_filter = Control.MOUSE_FILTER_STOP
	panel.gui_input.connect(func(ev: InputEvent):
		if ev is InputEventMouseButton and ev.pressed and ev.button_index == MOUSE_BUTTON_LEFT:
			_inspect_bond(bid, rar, name, eff_text))
	return panel


func _inspect_bond(_bid: String, rar: String, name: String, eff_text: String) -> void:
	if hud_ref != null and hud_ref.has_method("show_toast"):
		var col: Color = GameTheme.RARITY.get(rar, GameTheme.TEXT_MAIN)
		hud_ref.show_toast("【%s】%s：%s" % [rar, name, eff_text if eff_text != "" else "无属性效果"], col.lightened(0.2), 3.0)


## 组头徽章档位：按该体系已修境界（1-4 档：1-2/3-4/5-6/7+ 境）
func _tier_for(set_id: String) -> int:
	if _build == null:
		return 1
	var r: int = int(_build.path_realm.get(set_id, 0))
	return 1 if r < 2 else (2 if r < 4 else (3 if r < 6 else 4))
