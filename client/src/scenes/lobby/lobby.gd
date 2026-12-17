## lobby.gd — 按需触发的选择器面板（M2 重构：不自动弹，玩家点 HUD 按钮打开）
## 羁绊选择器（需 build.bond_draw_cost() 金，递增 30→60；每波超出原价额度的部分每张 +100）/ 装备升级。
## （技能选择器已移除：技能不走抽取——体系入口是种子卡。）
##
## 羁绊候选的三条规则（2026-12-06，见下方 _draw_paid / _locked_offers 注释）：
##   ① 候选只能由付费抽卡产生，只有已付费的候选才能拿 / 刷新；
##   ② 没拿卡就关面板 = 退全款，不再白扣钱；
##   ③ 退款时候选锁定到下一波开始——再抽卡是同样的候选，不能 0 成本反复重抽。
extends Control
class_name Lobby

signal confirmed()

## 封印之手（Boss Debuff）：本会话刷新次数增减（game_manager 注入，波后大厅 -1）
var reroll_delta: int = 0

const NumFmt := preload("res://src/core/num_fmt.gd")   # 大数缩写（顶栏 DPS）


func _reroll_cap() -> int:
	# 基础 1 次 + 词条「三思后行」由 BuildState.reroll_cap 计算（纯逻辑，可 headless 单测）
	if build == null:
		return maxi(0, 1 + reroll_delta)
	return build.reroll_cap(reroll_delta)

var build: BuildState
var pools: RoguePools

var _bond_offers: Array = []
var _rerolls_this_wave: int = 0
# 候选只能来自付费抽卡（2026-12-06 MCP 实测：此前免费打开装备页再按 Tab 切到羁绊页，就会不付钱
# 重新随机出 3 张候选，每按一次 Tab 刷一轮，点选直接白拿——抽卡成本 / 递增价格 / 免费刷新次数全被绕过）。
#   _draw_paid      本次抽卡已付费、还没拿卡。只有这时 _bond_offers 才有内容、才能拿卡 / 刷新；
#                   没拿卡就关面板 = 退全款（此前「稍后再选 / ESC」直接丢掉抽卡钱）。
#   _locked_offers  退款时留下的候选：下次付费抽卡原样重开（不重新随机、免费刷新次数不重置），
#                   到下一波开始才作废——否则取消退款后可以 0 成本无限重抽，刷到想要的卡再拿。
var _draw_paid: bool = false
var _locked_offers: Array = []
var _locked_rerolls: int = 0
var _current_tab: String = "bond"   # "bond" or "equipment"
var _replace_mode: bool = false       # 池满替换模式：显示池子让玩家选扔哪个
var _pending_offer: Dictionary = {}   # 替换模式下待入池的新羁绊
var _milestone_select_mode: bool = false  # 装备里程碑 3 选 1 模式
var _pending_milestone_options: Array = [] # 里程碑候选词条
var _discard_mode: bool = false                # 池上限超额：词条把池上限压到持有数以下，丢够才能关面板（GDD §6.2）

@onready var _gold_label: Label = $TopBar/GoldLabel
@onready var _info_label: Label = $TopBar/InfoLabel
@onready var _dps_label: Label = $TopBar/DPSLabel
@onready var _build_label: Label = $TopBar/BuildLabel
@onready var _cards_container: HBoxContainer = $CardsContainer
@onready var _actions: VBoxContainer = $Actions
@onready var _realm_label: Label = $SidePanel/RealmLabel
var _draw_hint_label: Label = null  # 左栏：抽卡额度提示（本轮原价几张 / 再抽一张多少钱）


func setup(p_build: BuildState, p_pools: RoguePools) -> void:
	# 兼容旧调用（game_manager 现在用 set_build_ref）
	set_build_ref(p_build, p_pools)


func _ready() -> void:
	# 方案 A 暗色主题此前只挂在 HUD 上；大厅这棵树一直走的是 Godot 默认样式
	theme = GameTheme.build_theme()
	# 卡框的托角 / 外发光画在卡片矩形外约 18px，卡片之间要留出这个间距
	_cards_container.add_theme_constant_override("separation", 28)
	visibility_changed.connect(_sync_hud_labels)
	# 抽卡额度提示：每波前几张原价、超出每张加价、下一波重置（GDD §14.8）——面板里再抽一张之前看得见
	_draw_hint_label = Label.new()
	_draw_hint_label.add_theme_font_size_override("font_size", GameTheme.FS_BODY)
	_draw_hint_label.add_theme_color_override("font_color", GameTheme.TEXT_WARM_DIM)
	_draw_hint_label.add_theme_constant_override("line_spacing", 4)
	_draw_hint_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_draw_hint_label.custom_minimum_size = Vector2(320, 0)
	_realm_label.get_parent().add_child(_draw_hint_label)


## 大厅打开时藏掉 HUD 左上角那组战况标签 / 右上信息区 / 左下按钮列：
## 它们透过半透明遮罩和大厅顶栏的「金币」叠在一起，看起来也像还能点。
func _sync_hud_labels() -> void:
	var hud := get_node_or_null("../HUD")
	if hud != null and hud.has_method("set_status_labels_visible"):
		hud.set_status_labels_visible(not visible)
	if hud != null and hud.has_method("set_lobby_open"):
		hud.set_lobby_open(visible)


func set_build_ref(p_build: BuildState, p_pools: RoguePools) -> void:
	build = p_build
	pools = p_pools
	if build and not build.changed.is_connected(_render):
		build.changed.connect(_render)


## HUD 按钮「羁绊」触发：打开即扣 bond_draw_cost() 金，之后 3 选 1 和刷新都免费。
## 上次没拿卡就关面板的候选还在（_locked_offers）→ 这次付费后原样重开，不重新随机。
func open_bond() -> void:
	if build == null:
		return
	var cost: float = build.bond_draw_cost()
	if not build.spend(cost):
		return   # 金币不足
	build.bonds_drawn += 1   # 递增下一次抽羁绊成本
	build.wave_bonds_drawn += 1   # 本波已拿的张数 +1（超出原价额度后每张加价；退款时回退）
	build.last_bond_draw_paid = cost   # 没拿卡就关面板时按实付原额退款
	_draw_paid = true
	_current_tab = "bond"
	_replace_mode = false
	_pending_offer = {}
	if _locked_offers.is_empty():
		_rerolls_this_wave = 0
		_refresh_bond_offers()
	else:
		_bond_offers = _locked_offers
		_locked_offers = []
		_rerolls_this_wave = _locked_rerolls   # 免费刷新次数沿用（用掉了就是用掉了）
		_render()
	visible = true


## 新一波开始（game_manager._start_next_wave 调用）：上一波没拿卡的候选到此作废。
## 没拿卡的抽卡因此每波至多免费看一次，不能在同一波里反复白看。
func on_wave_started() -> void:
	_locked_offers = []
	_locked_rerolls = 0


## M3: HUD 按钮「装备」触发：装备升级界面（免费打开；切到羁绊页不会凭空刷出候选，见 _on_toggle_tab）
func open_equipment() -> void:
	_current_tab = "equipment"
	_render()
	visible = true


## 关面板。里程碑词条三选一期间不许关（关了等于把已经付过钱的词条丢掉）；
## 池上限超额没丢够也不许关（丢了才能继续，否则超出的羁绊白吃加成）。
## 付费抽卡后还没拿卡就关（稍后再选 / ESC / 切去装备页再关 / 池满取消）：退全款，
## 候选锁定到下一波开始（_locked_offers）——再抽卡看到的是同样的候选，刷不出新的。
func close() -> void:
	if _milestone_select_mode:
		return
	if _discard_mode:
		return
	if _draw_paid:
		_draw_paid = false
		_locked_offers = _bond_offers.duplicate()
		_locked_rerolls = _rerolls_this_wave
		_bond_offers = []
		build.refund_bond_draw()
	_replace_mode = false
	_pending_offer = {}
	visible = false
	get_tree().paused = false
	confirmed.emit()


func _refresh_bond_offers() -> void:
	# 阶梯抽取：引擎只给当前境界的羁绊 + generic（硬限制，不会越级出 EX）
	# prefer：当前境界还缺的羁绊（加权，加快凑齐突破）
	var prefer: Array = []
	var prog: Dictionary = pools.cultivation_progress(build.bond_pool, build.path_realm)
	if not prog.is_empty():
		prefer = prog.get("needed", [])
	# 排除：已拥有 + 已吞噬 + 已选体系的种子（引擎内部也排已拥有）
	var excluded: Array = build.bond_pool.duplicate()
	for b in build.devoured_bonds:
		if not excluded.has(b):
			excluded.append(b)
	# 已选体系的种子不再出现
	for b in pools._bonds:
		if b.get("is_seed", false) and build.path_realm.has(b.get("seed_path", "")):
			excluded.append(b.get("id", ""))
	# 词条「厄运契约」：传说卡（UR/EX）出现率上浮
	_bond_offers = pools.draw_bond_offers(3, prefer, excluded, build.path_realm,
		build.effect_sum("legendary_draw_chance_mult"))
	_render()


## 卡片容器布局：
##   普通模式（3 选 1 / 装备 / 里程碑）单行居中，左右各留 200；
##   窄卡模式（池满替换 / 丢弃，最多 11 张 120 宽）从 x=380 起排、右缘贴到 -30，让开左栏文字。
##   11×120 + 10×10 = 1420，1920 宽下容器 1510 放得下；宽屏下左右余量更大。
func _set_cards_layout(compact: bool) -> void:
	if compact:
		if _cards_container.anchor_right > 0.0:
			_cards_container.offset_left = 380.0
			_cards_container.offset_right = -30.0
		_cards_container.add_theme_constant_override("separation", 10)
	else:
		if _cards_container.anchor_right > 0.0:
			_cards_container.offset_left = 200.0
			_cards_container.offset_right = -200.0
		_cards_container.add_theme_constant_override("separation", 28)


func _render() -> void:
	_set_cards_layout(false)
	if build:
		_gold_label.text = "金币: %d" % int(build.gold)
		_build_label.text = build.summary()
		var stats := build.assemble_stats()
		# 多重射是纯 AoE：满场 DPS 含额外弹，单体 DPS 只算主弹——两个都给，Boss 波看后者
		_dps_label.text = "DPS: %s · 单体 %s" % [
			NumFmt.short(stats.expected_dps(20.0)), NumFmt.short(stats.single_target_dps(20.0))]
		_realm_label.text = _realm_text()
		_update_draw_hint()
	# 池上限超额：丢够之前只渲染丢弃界面；刚丢够（overflow 归 0）则退出丢弃模式回到普通界面
	if _discard_mode:
		if build.pool_overflow() > 0:
			_render_discard_mode()
			return
		_discard_mode = false
	# 替换模式：池满了，让玩家选一个羁绊扔掉换新的
	if _replace_mode:
		_render_replace_mode()
		return
	if _milestone_select_mode:
		_render_milestone_select()
		return
	if _current_tab == "equipment":
		_render_equipment_tab()
		return
	_clear_actions()   # 动作按钮在各渲染函数末尾按需重建
	# 默认/羁绊 tab
	var offers: Array = _bond_offers
	var prog: Dictionary = pools.cultivation_progress(build.bond_pool, build.path_realm)
	if not prog.is_empty():
		_info_label.text = "【%s·%s】境界进度: %d/%d  缺: %s" % [
			prog.get("path_name", ""), prog.get("realm_name", ""),
			prog.get("owned_count", 0), prog.get("total_count", 0),
			", ".join(prog.get("missing_names", []))
		]
	else:
		_info_label.text = "[羁绊] 未修炼任何体系（凑齐同体系羁绊自动吞噬升境）"
	# 清空卡片
	for c in _cards_container.get_children():
		c.queue_free()
	# 渲染卡片：羁绊模式在有钱抽时显示
	var show_cards := true
	if offers.is_empty():
		var empty := Label.new()
		if _draw_paid:
			empty.text = "当前可抽羁绊已全拥有\n请先突破境界解锁更多，或关闭继续战斗"
		elif not _locked_offers.is_empty():
			empty.text = "上次没拿卡的候选已保留：再点「羁绊」抽卡，看到的还是那几张\n（想要新的候选：先从里面拿一张，或等下一波开始）"
		else:
			empty.text = "羁绊候选要先抽卡：关掉面板，点左下角「羁绊」按钮"
		empty.horizontal_alignment = 1   # CENTER
		_cards_container.add_child(empty)
		show_cards = false
	if show_cards:
		for i in offers.size():
			var offer: Dictionary = offers[i]
			var card: Control = _make_card(offer, i)
			_cards_container.add_child(card)
	_add_bond_tab_actions()


## 羁绊页底部的动作按钮（刷新 / 切页 / 稍后再选）。
func _add_bond_tab_actions() -> void:
	if _current_tab != "bond":
		return
	var cap := _reroll_cap()
	_add_action("刷新羁绊 (免费 %d/%d)" % [_rerolls_this_wave, cap], "_on_reroll_bond",
		_draw_paid and _rerolls_this_wave < cap)
	_add_action("切换 羁绊/装备 (Tab)", "_on_toggle_tab", true)
	_add_action("稍后再选", "_on_confirm", true)


## 替换模式渲染：羁绊池满了，显示当前池中所有羁绊，玩家点一个 = 扔掉它换 pending_offer。
## pending_offer 显示在最右侧（不可点，只展示将要获得的）。
func _render_replace_mode() -> void:
	_set_cards_layout(true)
	# 新羁绊名
	var new_name: String = _pending_offer.get("name", "?")
	_info_label.text = "⚠️ 羁绊池已满！选一个【丢弃】来换取【%s】" % new_name
	# 清空卡片容器
	for c in _cards_container.get_children():
		c.queue_free()
	# 渲染池中现有羁绊（可点 = 丢弃它）
	for i in build.bond_pool.size():
		var bid: String = build.bond_pool[i]
		var b: Dictionary = pools._find_bond(bid)
		var fake_offer: Dictionary = {
			"id": bid, "name": b.get("name", bid), "rarity": b.get("rarity", "N"),
			"effect": b.get("effect", {})
		}
		var card: Control = _make_card(fake_offer, i, true)
		# 标记为丢弃卡片（红框）
		card.modulate = Color(1.0, 0.7, 0.7)
		_cards_container.add_child(card)
	# 最右侧显示将要获得的新羁绊（不可点，展示用）
	var new_card: Control = _make_card(_pending_offer, -1, true)
	new_card.modulate = Color(0.7, 1.0, 0.7)
	_cards_container.add_child(new_card)
	# actions 区只留"取消"
	for c in _actions.get_children():
		c.queue_free()
	var cancel_btn := Button.new()
	cancel_btn.text = "取消（不替换）"
	cancel_btn.pressed.connect(_on_replace_cancel)
	_actions.add_child(cancel_btn)


## 第三魂宠三选一（千年境）：小蛰龙/善恶花王/缚风灵——选一永久拥有
signal third_pet_chosen(pet_key: String)

var _third_pet_mode: bool = false

func open_third_pet_select() -> void:
	_third_pet_mode = true
	get_tree().paused = true
	process_mode = Node.PROCESS_MODE_ALWAYS
	_refresh_third_pet_ui()


func _refresh_third_pet_ui() -> void:
	_set_cards_layout(false)
	_info_label.text = "选择第三魂宠（永久，三选一）"
	for c in _cards_container.get_children():
		c.queue_free()
	for c in _actions.get_children():
		c.queue_free()
	var defs := [
		{"key": "dragon", "id": "third_dragon", "name": "小蛰龙", "rarity": "UR", "pet_scope": "third",
			"effect": {"pet_atk_pct_delta": 0.18, "physical_dmg_pct_delta": 0.08},
			"desc": "物理·AOE——高攻击成长，清群流（进化终点：天苍青蛰龙）"},
		{"key": "flower", "id": "third_flower", "name": "善恶花王", "rarity": "UR", "pet_scope": "third",
			"effect": {"pet_atk_pct_delta": 0.14, "hp_pct_delta": 0.08},
			"desc": "控制——弹道减速敌人 30%×1.5s，控制流（进化终点：善恶始祖）"},
		{"key": "wind", "id": "third_wind", "name": "缚风灵", "rarity": "UR", "pet_scope": "third",
			"effect": {"pet_atk_pct_delta": 0.16, "attack_speed_delta": 0.08},
			"desc": "法术·速攻——攻速+50% 高频弹道（进化终点：七图圣兽）"},
	]
	for i in range(defs.size()):
		var card: Control = _make_card(defs[i], i)
		_cards_container.add_child(card)


func _pick_third_pet(idx: int) -> void:
	var keys := ["dragon", "flower", "wind"]
	if idx < 0 or idx >= keys.size():
		return
	_third_pet_mode = false
	third_pet_chosen.emit(keys[idx])
	close()


## 替换模式：点了某张池中羁绊卡片 = 丢弃它换 pending_offer。
func _on_replace_pick(idx: int) -> void:
	if idx < 0 or idx >= build.bond_pool.size():
		return
	var discard_id: String = build.bond_pool[idx]
	build.replace_bond(discard_id, _pending_offer)
	# 拿到卡了：这次抽卡消费完毕（close 里不再退款）
	_draw_paid = false
	_bond_offers = []
	# 退出替换模式
	_replace_mode = false
	_pending_offer = {}
	close()


## 替换模式：取消 = 没拿卡就关面板 → 退全款 + 候选锁定到下一波开始（close 里统一处理）。
func _on_replace_cancel() -> void:
	close()


## 词条把羁绊池上限压到持有数以下：列出池中羁绊，点一张丢一张，丢够才能关面板（GDD §6.2）。
## 此前不处理——池满时拿「断舍离」，10 张全留着白吃「每羁绊」加成，代价从不生效。
## 断舍离 2026-12-13 改成金币 −20%、不再动池子；现行词条池里没有词条动池上限，这条流程留着。
func _render_discard_mode() -> void:
	_set_cards_layout(true)
	for c in _cards_container.get_children():
		c.queue_free()
	_clear_actions()   # 丢够之前没有任何可关面板的按钮
	var overflow: int = build.pool_overflow()
	_info_label.text = "⚠️ 羁绊池上限降为 %d：请丢弃 %d 张羁绊（点卡片丢弃）" % [build.bond_pool_capacity, overflow]
	for i in build.bond_pool.size():
		var bid: String = build.bond_pool[i]
		var b: Dictionary = pools._find_bond(bid)
		var fake_offer: Dictionary = {
			"id": bid, "name": b.get("name", bid), "rarity": b.get("rarity", "N"),
			"effect": b.get("effect", {})
		}
		var card: Control = _make_card(fake_offer, i, true)
		card.modulate = Color(1.0, 0.7, 0.7)
		_cards_container.add_child(card)


## 池上限超额：点了池中某张卡 = 丢弃它
func _on_discard_pick(idx: int) -> void:
	if idx < 0 or idx >= build.bond_pool.size():
		return
	build.discard_bond(build.bond_pool[idx])   # changed → _render：还超就继续列
	SoundManager.play("card_pick")
	if not _discard_mode:
		close()   # 刚丢够（_render 里 overflow 归 0 退出了丢弃模式）：和普通里程碑选完一样关面板


## M3: 装备 tab 渲染（升级界面，非 3 选 1）
## 2026-12-15：PanelContainer 按内容自适应高度 + 文本自动换行 + 按钮铺满内容宽（原先 Panel 固定 400×360 + 固定偏移 VBox，
## 里程碑守卫的长按钮文字 / 4 条词条会顶出面板右边和下边）。
func _render_equipment_tab() -> void:
	var next_level: int = build.equip_level + 1
	var cost: float = pools.equip_upgrade_cost(build.equip_level)
	var maxed: bool = build.equip_level >= pools.equip_max_level()
	_info_label.text = "[装备] 当前 +%d / +%d" % [build.equip_level, pools.equip_max_level()]
	# 清空卡片容器
	for c in _cards_container.get_children():
		c.queue_free()
	# 构造装备升级卡片：PanelContainer 自适应高度，内边距 24（面板贴图四周仍留 14px 按钮外发光）
	var panel := PanelContainer.new()
	panel.custom_minimum_size = Vector2(520, 0)
	var sb: StyleBox = GameTheme.panel_style()
	sb.content_margin_left = 24
	sb.content_margin_right = 24
	sb.content_margin_top = 20
	sb.content_margin_bottom = 20
	panel.add_theme_stylebox_override("panel", sb)
	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 10)
	vbox.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	panel.add_child(vbox)
	# 当前等级
	var lv_label := Label.new()
	lv_label.text = "当前等级: +%d" % build.equip_level
	lv_label.add_theme_font_size_override("font_size", GameTheme.FS_H2)
	vbox.add_child(lv_label)
	if maxed:
		var maxed_label := Label.new()
		maxed_label.text = "已达最高等级！可进行精炼（每项限一次，贵但超值）"
		maxed_label.add_theme_color_override("font_color", Color(0.9, 0.85, 0.3))
		maxed_label.add_theme_font_size_override("font_size", GameTheme.FS_LG)
		maxed_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		vbox.add_child(maxed_label)
		var refinements: Array = pools.equip_refinements()
		for r in refinements:
			var rid: String = str(r.get("id", ""))
			var rname: String = str(r.get("name", rid))
			var rcost: float = float(r.get("cost", 0.0))
			var rdesc: String = str(r.get("desc", pools._effect_to_text(r.get("effect", {}))))
			var owned: bool = build.equip_refinements.has(rid)
			var rbtn := Button.new()
			if owned:
				rbtn.text = "【已精炼】%s\n%s" % [rname, rdesc]
				rbtn.disabled = true
			else:
				rbtn.text = "精炼：%s（%d 金）\n%s" % [rname, int(rcost), rdesc]
				rbtn.disabled = build.gold < rcost
				rbtn.pressed.connect(_on_buy_refinement.bind(rid))
			rbtn.custom_minimum_size = Vector2(0, 64)
			rbtn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
			rbtn.size_flags_vertical = Control.SIZE_SHRINK_BEGIN
			if owned:
				rbtn.add_theme_color_override("font_disabled_color", Color(0.55, 0.9, 0.65))
			vbox.add_child(rbtn)
		if not refinements.is_empty():
			vbox.add_child(HSeparator.new())
	else:
		# 下级奖励
		var reward: Dictionary = pools.equip_level_reward(next_level)
		var is_milestone: bool = pools.is_milestone_level(next_level)
		var next_label := Label.new()
		var reward_desc: String = pools._effect_to_text(_clean_reward(reward))
		next_label.text = "升级到 +%d:\n  %s%s" % [next_level, reward_desc, "\n  ◆ 里程碑！抽词条" if is_milestone else ""]
		next_label.add_theme_color_override("font_color", Color(0.4, 1.0, 0.5) if not is_milestone else GameTheme.TEXT_GOLD)
		next_label.add_theme_font_size_override("font_size", GameTheme.FS_LG)
		next_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		next_label.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		vbox.add_child(next_label)
		# 成本
		var cost_label := Label.new()
		cost_label.text = "成本: %d 金（你有 %d 金）" % [int(cost), int(build.gold)]
		cost_label.add_theme_color_override("font_color", GameTheme.TEXT_ORANGE if build.gold < cost else Color(0.5, 1.0, 0.5))
		cost_label.add_theme_font_size_override("font_size", GameTheme.FS_LG)
		vbox.add_child(cost_label)
		# 升级按钮：铺满内容宽（长文案不再撑出面板），留 56 高
		var btn := Button.new()
		var guard_pending: bool = pools.is_milestone_level(next_level) and build.equip_guard_cleared < next_level
		btn.text = ("★ 守卫看守 +%d（先击杀守关者）" % next_level) if guard_pending else ("升级到 +%d (%d金)" % [next_level, int(cost)])
		btn.disabled = build.gold < cost
		btn.custom_minimum_size = Vector2(0, 56)
		btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		btn.size_flags_vertical = Control.SIZE_SHRINK_BEGIN   # 原先撑满整块面板高，贴图按钮撑到 130px 高就不像按钮了
		btn.pressed.connect(_on_equip_upgrade)
		vbox.add_child(btn)
	# 已有词条（自动换行，长词条不再把面板撑宽）
	if build.equip_affixes.size() > 0:
		var affix_header := Label.new()
		affix_header.text = "已有词条 (%d):" % build.equip_affixes.size()
		affix_header.add_theme_font_size_override("font_size", GameTheme.FS_LG)
		vbox.add_child(affix_header)
		for affix in build.equip_affixes:
			var tag: String = "【诅咒】" if affix.get("polarity") == "curse" else "【正面】"
			var al := Label.new()
			var eff_desc: String = pools._effect_to_text(affix.get("effect", {}))
			al.text = "  %s %s %s" % [tag, affix.get("name", ""), eff_desc]
			al.add_theme_font_size_override("font_size", GameTheme.FS_BODY)
			al.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
			al.size_flags_horizontal = Control.SIZE_EXPAND_FILL
			vbox.add_child(al)
	_cards_container.add_child(panel)
	# 动作按钮
	_clear_actions()
	_add_action("切换 羁绊/装备 (Tab)", "_on_toggle_tab", true)
	_add_action("稍后再选", "_on_confirm", true)


## 过滤 reward dict 中的非 effect 字段
func _clean_reward(reward: Dictionary) -> Dictionary:
	var out: Dictionary = {}
	for k in reward:
		if k != "level" and k != "milestone" and k != "milestone_guaranteed_positive":
			out[k] = reward[k]
	return out


## +24 后精炼：买一项（一次性），面板保持打开可连续购买
func _on_buy_refinement(refinement_id: String) -> void:
	var result: Dictionary = build.buy_refinement(refinement_id)
	if not result.has("id"):
		if str(result.get("error", "")) == "gold":
			_info_label.text = "金币不足，无法精炼 %s" % refinement_id
		return
	SoundManager.play("breakthrough", -4.0)
	_info_label.text = "◆ 精炼成功：%s" % str(result.get("name", refinement_id))
	# 面板保持打开（刷新金币 / 已精炼状态；英雄属性在大厅关闭时刷新）
	_render()


## M3: 装备升级
func _on_equip_upgrade() -> void:
	var result: Dictionary = build.equip_upgrade()
	if result.is_empty():
		return
	# 里程碑守卫拦截：守关者已由 game_manager 生成（equip_guard_required 信号），
	# 面板关闭去打怪，赢了再来升级
	if result.get("blocked", false):
		_info_label.text = "★ +%d 词条被突破守关者看守——先击杀它！" % int(result.get("milestone", 0))
		close()
		return
	# 里程碑触发：展示 3 张词条候选让玩家选
	var options: Array = result.get("milestone_options", [])
	if not options.is_empty():
		_pending_milestone_options = options
		_milestone_select_mode = true
		_render_milestone_select()
	else:
		close()   # 普通升级，关闭面板


## 里程碑词条 3 选 1 渲染
func _render_milestone_select() -> void:
	_set_cards_layout(false)
	for c in _cards_container.get_children():
		c.queue_free()
	for c in _actions.get_children():
		c.queue_free()
	_info_label.text = "◆ 装备里程碑！选择一个词条"
	for i in _pending_milestone_options.size():
		var affix: Dictionary = _pending_milestone_options[i]
		var polarity: String = affix.get("polarity", "positive")
		var tag: String = "【诅咒】" if polarity == "curse" else "【正面】"
		var eff_desc: String = pools._effect_to_text(affix.get("effect", {}))
		# 用羁绊卡片样式展示
		var fake_offer: Dictionary = {
			"id": affix.get("id", ""), "name": affix.get("name", ""),
			"rarity": "SSR" if polarity != "curse" else "UR",
			"effect": affix.get("effect", {}),
			"desc": "%s %s" % [tag, eff_desc]
		}
		var card: Control = _make_card(fake_offer, i)
		_cards_container.add_child(card)


## 里程碑词条选择：点了某张卡片
func _on_milestone_pick(idx: int) -> void:
	if idx < 0 or idx >= _pending_milestone_options.size():
		return
	var chosen: Dictionary = _pending_milestone_options[idx]
	# 先退出三选一再入账：入账触发 changed → _render，不能让旧的里程碑卡片留下点击区域
	_milestone_select_mode = false
	_pending_milestone_options = []
	# 事先进入丢弃模式：词条把池上限压到持有数以下时，入账触发的 _render 直接渲染丢弃界面
	_discard_mode = true
	if build.take_milestone_affix(chosen) > 0:
		return   # 超额：丢弃界面已渲染，丢够才能关面板（GDD §6.2）
	_discard_mode = false   # 没超额：_render 已回到普通页
	close()


## 本轮渲染已经用掉的卡面（同屏不重图）。一批卡片都从 idx 0 开始建，在那儿清空。
var _art_used: Array = []


func _make_card(offer: Dictionary, idx: int, compact: bool = false) -> Control:
	if idx == 0:
		_art_used.clear()
	var panel := Panel.new()
	# compact：替换 / 丢弃模式的窄卡（11 张全展示；宽 120，容器从 x=380 起排，不再压左栏文字）
	panel.custom_minimum_size = Vector2(120, 360) if compact else Vector2(280, 360)
	var rarity: String = str(offer.get("rarity", "N"))
	var color: Color = GameTheme.RARITY.get(rarity, GameTheme.RARITY["N"])
	# #2: 高亮——三层：当前境界需求（金）> 同体系（青）> 无关
	var highlight_level := 0   # 0=普通, 1=同体系, 2=当前境界
	var will_trigger_devour := false
	var synergy_names: Array = []   # 选了这张会立刻触发的联动（卡片徽标「⚡ 选此触发联动」）
	if _current_tab == "bond":
		var prog: Dictionary = pools.cultivation_progress(build.bond_pool, build.path_realm)
		if not prog.is_empty():
			var pid: String = prog.get("path_id", "")
			var bid: String = offer.get("id", "")
			var needed: Array = prog.get("needed", [])
			if needed.has(bid):
				highlight_level = 2
				# 判断选了这个后是否凑齐 → 触发吞噬
				var sim_pool: Array = build.bond_pool.duplicate()
				sim_pool.append(bid)
				var dev: Variant = pools.find_devourable(sim_pool, build.path_realm)
				will_trigger_devour = dev != null
			elif pools.bond_in_path(bid, pid):
				highlight_level = 1
		if build.synergy_engine != null:
			for syn in build.synergy_preview(str(offer.get("id", ""))):
				synergy_names.append(str(syn.get("name", "")))
	# 边框：稀有度色 + 外侧托角（金 = 当前境界 / 青 = 同体系）；贴图没生成时退回色块
	panel.add_theme_stylebox_override("panel", GameTheme.card_frame_style(rarity, highlight_level))
	var desc: String = offer.get("desc", "")
	if desc == "":
		# 兜底：从 effect 字典现算
		desc = pools._effect_to_text(offer.get("effect", {}))
	if compact:
		_fill_compact_card(panel, offer, idx, highlight_level, will_trigger_devour, desc)
	else:
		_fill_wide_card(panel, offer, idx, rarity, color, highlight_level, will_trigger_devour, desc, synergy_names)
	return panel


## 压在卡面图上的文字统一描一层深色边，图再亮也读得清。
func _outline(l: Label, size: int = 6) -> void:
	l.add_theme_color_override("font_outline_color", Color(0.02, 0.03, 0.08, 0.95))
	l.add_theme_constant_override("outline_size", size)


func _tag_label(text: String, col: Color, font_size: int) -> Label:
	var l := Label.new()
	l.text = text
	l.add_theme_color_override("font_color", col)
	l.add_theme_font_size_override("font_size", font_size)
	_outline(l, 5)
	return l


## 高亮说明行：当前境界（金）/ 同体系（青）/ 选此触发联动（亮青，2026-12-12 联动 v1）
func _highlight_tags(vbox: VBoxContainer, highlight_level: int, will_trigger_devour: bool, synergy_names: Array = []) -> void:
	if highlight_level == 2:
		vbox.add_child(_tag_label("◆ 选此触发吞噬升境！" if will_trigger_devour else "◆ 当前境界", GameTheme.TEXT_GOLD, GameTheme.FS_MD))
	elif highlight_level == 1:
		vbox.add_child(_tag_label("◆ 同体系羁绊", GameTheme.TEXT_SKY, GameTheme.FS_MD))
	if not synergy_names.is_empty():
		# 固定两行（卡片高度固定，多一行都会把「选择」按钮顶出去）：标题 + 首个名字；全名拼成一行会被卡片宽度截断
		vbox.add_child(_tag_label("◆ 选此触发联动" if synergy_names.size() == 1 else "◆ 选此触发联动 ×%d" % synergy_names.size(),
			GameTheme.TEXT_CYAN, GameTheme.FS_MD))
		var first: String = str(synergy_names[0])
		vbox.add_child(_tag_label("    · %s" % (first if synergy_names.size() == 1 else "%s 等" % first),
			GameTheme.TEXT_CYAN, GameTheme.FS_BODY))


## 词条图标（首个 effect key 检索）
func _effect_icon(offer: Dictionary) -> Texture2D:
	var atlas := get_node_or_null("/root/SpriteAtlas")
	if atlas == null:
		return null
	for ek in offer.get("effect", {}).keys():
		return atlas.get_effect_icon(str(ek))
	return null


func _card_button(offer: Dictionary, idx: int) -> Button:
	var btn := Button.new()
	if idx < 0:
		btn.text = "（待获得）"
		btn.disabled = true
	elif _replace_mode:
		btn.text = "丢弃换新"
	elif _discard_mode:
		btn.text = "丢弃"
	else:
		btn.text = "选择"
	if idx >= 0:
		btn.pressed.connect(_on_pick.bind(idx))
	return btn


## 窄卡（替换 / 丢弃模式）：不放卡面，纯文字。按钮固定 40 高贴底，不再被拉成半张卡高的空框。
func _fill_compact_card(panel: Panel, offer: Dictionary, idx: int, highlight_level: int,
		will_trigger_devour: bool, desc: String, synergy_names: Array = []) -> void:
	var vbox := VBoxContainer.new()
	vbox.offset_left = 6; vbox.offset_right = 114
	vbox.offset_top = 10; vbox.offset_bottom = 350
	vbox.add_theme_constant_override("separation", 6)
	panel.add_child(vbox)
	var playstyle: String = offer.get("playstyle", "")
	if playstyle != "":
		vbox.add_child(_tag_label("【%s】" % playstyle, GameTheme.TEXT_GREEN, GameTheme.FS_BODY))
	_highlight_compact_tags(vbox, highlight_level, will_trigger_devour, synergy_names)
	var name_label := Label.new()
	name_label.text = offer.get("name", "")
	name_label.add_theme_font_size_override("font_size", GameTheme.FS_SMALL)
	name_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	name_label.custom_minimum_size = Vector2(108, 0)
	vbox.add_child(name_label)
	if desc != "":
		var desc_label := Label.new()
		desc_label.text = desc
		desc_label.add_theme_color_override("font_color", GameTheme.TEXT_CREAM)
		desc_label.add_theme_font_size_override("font_size", GameTheme.FS_MICRO)
		desc_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		desc_label.custom_minimum_size = Vector2(108, 0)
		vbox.add_child(desc_label)
	var spacer := Control.new()
	spacer.size_flags_vertical = Control.SIZE_EXPAND_FILL
	vbox.add_child(spacer)
	var btn := _card_button(offer, idx)
	btn.custom_minimum_size = Vector2(0, 40)
	btn.size_flags_vertical = Control.SIZE_SHRINK_END
	vbox.add_child(btn)


## 窄卡的高亮行：字号比宽卡小一档（16/15），放得进 120 宽。
func _highlight_compact_tags(vbox: VBoxContainer, highlight_level: int, will_trigger_devour: bool, synergy_names: Array = []) -> void:
	if highlight_level == 2:
		vbox.add_child(_tag_label("◆ 当前境界" if not will_trigger_devour else "◆ 选此吞噬升境", GameTheme.TEXT_GOLD, GameTheme.FS_BODY))
	elif highlight_level == 1:
		vbox.add_child(_tag_label("◆ 同体系", GameTheme.TEXT_SKY, GameTheme.FS_BODY))
	if not synergy_names.is_empty():
		vbox.add_child(_tag_label("◆ 触发联动" if synergy_names.size() == 1 else "◆ 触发联动 ×%d" % synergy_names.size(),
			GameTheme.TEXT_CYAN, GameTheme.FS_BODY))
		var first: String = str(synergy_names[0])
		vbox.add_child(_tag_label("· %s" % (first if synergy_names.size() == 1 else "%s 等" % first),
			GameTheme.TEXT_CYAN, GameTheme.FS_SMALL))


## 宽卡：卡面图全出血垫底，名字压在图上方，下半部（压暗层）放 说明 + 按钮。
## 卡面 336×432 → 270×350：比卡框内沿小 5px，不盖边框。下半部靠 ui/card_shade.png 压暗保证可读。
func _fill_wide_card(panel: Panel, offer: Dictionary, idx: int, rarity: String, color: Color,
		highlight_level: int, will_trigger_devour: bool, desc: String, synergy_names: Array = []) -> void:
	var picked: Array = GameTheme.card_art(str(offer.get("id", "")), _art_used)
	if picked[0] != null:
		_art_used.append(picked[1])
		for tex in [picked[0], GameTheme.ui_texture("card_shade.png")]:
			if tex == null:
				continue
			var tr := TextureRect.new()
			tr.texture = tex
			tr.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
			tr.position = Vector2(5, 5)
			tr.size = Vector2(270, 350)
			tr.mouse_filter = Control.MOUSE_FILTER_IGNORE
			panel.add_child(tr)
	var name_label := Label.new()
	name_label.text = offer.get("name", "")
	name_label.add_theme_font_size_override("font_size", GameTheme.FS_XL)
	GameTheme.make_bold(name_label)
	name_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	name_label.custom_minimum_size = Vector2(252, 0)
	name_label.position = Vector2(14, 10)
	_outline(name_label, 7)
	panel.add_child(name_label)
	var vbox := VBoxContainer.new()
	vbox.offset_left = 14; vbox.offset_right = 266
	vbox.offset_top = 168; vbox.offset_bottom = 354
	vbox.add_theme_constant_override("separation", 6)
	panel.add_child(vbox)
	# 元信息行：[稀有度] 类型
	var meta := HBoxContainer.new()
	meta.add_theme_constant_override("separation", 8)
	var rarity_label := Label.new()
	rarity_label.text = "[%s]" % rarity
	rarity_label.add_theme_color_override("font_color", color.lightened(0.25))   # 压在图上，稀有度色提亮一档
	_outline(rarity_label, 5)
	meta.add_child(rarity_label)
	var raw_kind: String = str(offer.get("kind", ""))
	var kind: String = "羁绊" if raw_kind == "bond" else raw_kind
	if kind != "":
		var kind_label := Label.new()
		kind_label.text = kind
		kind_label.add_theme_color_override("font_color", Color(0.8, 0.86, 1.0))
		_outline(kind_label, 5)
		meta.add_child(kind_label)
	vbox.add_child(meta)
	_highlight_tags(vbox, highlight_level, will_trigger_devour, synergy_names)
	var playstyle: String = offer.get("playstyle", "")
	if playstyle != "":
		vbox.add_child(_tag_label("【%s】" % playstyle, GameTheme.TEXT_GREEN, GameTheme.FS_LG))
	# 说明区永远在（没有说明时是空的）：它是唯一撑开的元素，按钮靠它贴底——
	# VBox 里没有撑开元素时，多余空间全给第一个子节点，按钮会紧贴在标签下面
	var clip := Control.new()
	clip.size_flags_vertical = Control.SIZE_EXPAND_FILL
	clip.clip_contents = true
	vbox.add_child(clip)
	if desc != "":
		# 图标与说明同行；说明区定高裁切——文字再长也不会把按钮挤出卡片
		clip.custom_minimum_size = Vector2(0, 40)
		var row := HBoxContainer.new()
		row.set_anchors_preset(Control.PRESET_FULL_RECT)
		row.add_theme_constant_override("separation", 6)
		clip.add_child(row)
		var eic: Texture2D = _effect_icon(offer)
		if eic:
			var itr := TextureRect.new()
			itr.texture = eic
			itr.custom_minimum_size = Vector2(26, 26)
			itr.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
			itr.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
			row.add_child(itr)
		var desc_label := Label.new()
		desc_label.text = desc
		desc_label.add_theme_color_override("font_color", Color(0.98, 0.9, 0.6))
		desc_label.add_theme_font_size_override("font_size", GameTheme.FS_MD)
		desc_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		desc_label.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		_outline(desc_label, 5)
		row.add_child(desc_label)
	var btn := _card_button(offer, idx)
	btn.custom_minimum_size = Vector2(0, 42)
	btn.size_flags_vertical = Control.SIZE_SHRINK_END
	vbox.add_child(btn)


func _clear_actions() -> void:
	for c in _actions.get_children():
		c.queue_free()


func _add_action(text: String, method: String, enabled: bool) -> void:
	var btn := Button.new()
	btn.text = text
	btn.disabled = not enabled
	btn.pressed.connect(Callable(self, method))
	_actions.add_child(btn)


## 左栏的抽卡额度提示：本轮已抽几张 / 原价额度几张，再抽一张多少钱；超出的那几张写明加价。
## 面板开着时 wave_bonds_drawn 已经算了这一张（没拿卡就关面板会退），所以「再抽一张」是第 used + 1 张。
func _update_draw_hint() -> void:
	if _draw_hint_label == null or build == null:
		return
	var over: int = build.bond_wave_overdraw()
	if over > 0:
		_draw_hint_label.text = "抽卡：本轮原价额度已用完\n再抽一张 %d 金（超出每张 +%d）" % [
			int(build.bond_draw_cost()), int(BuildState.BOND_WAVE_OVERAGE * over)]
		_draw_hint_label.add_theme_color_override("font_color", GameTheme.TEXT_WARN)
	else:
		_draw_hint_label.text = "抽卡：本轮原价 %d/%d 张\n再抽一张 %d 金（超出每张 +%d）" % [
			build.wave_bonds_drawn, build.bond_wave_allowance(), int(build.bond_draw_cost()), int(BuildState.BOND_WAVE_OVERAGE)]
		_draw_hint_label.add_theme_color_override("font_color", GameTheme.TEXT_WARM_DIM)


func _realm_text() -> String:
	if build.path_realm.is_empty():
		return "未修炼任何体系"
	var lines: Array = []
	for pid in build.path_realm.keys():
		# generic_fusion 是默认解锁的通用吞噬槽，不是修炼体系（与角色面板 / 英雄光环同口径跳过），
		# 否则这里会直接露出内部 id「generic_fusion: 第1境(圆满) 0/0」。
		if pid == "generic_fusion":
			continue
		var idx: int = build.path_realm[pid]
		var maxr: int = pools.path_max_realm(pid)
		var rname := pools.realm_name(pid, mini(idx, maxr - 1)) if idx < maxr else "圆满"
		lines.append("%s: 第%d境(%s) %d/%d" % [pools.path_name(pid), idx + 1, rname, idx, maxr])
	if lines.is_empty():
		return "未修炼任何体系"
	return "\n".join(lines)


# ── 动作 ──
## 公开选卡入口（game_manager 手动点击检测转发用；原 _on_pick 私有调用修复）
func pick_card(idx: int) -> void:
	_on_pick(idx)


func _on_pick(idx: int) -> void:
	if _third_pet_mode:
		_pick_third_pet(idx)
		return
	# 里程碑词条选择模式
	if _milestone_select_mode:
		_on_milestone_pick(idx)
		return
	# 替换模式：点击池中卡片 = 丢弃它换 pending_offer
	if _replace_mode:
		_on_replace_pick(idx)
		return
	# 池上限超额：点击池中卡片 = 丢弃它
	if _discard_mode:
		_on_discard_pick(idx)
		return
	# 羁绊：只有付费抽卡产生的候选才能拿。此前这里不设防——免费打开装备页再按 Tab 切过来，
	# 候选是可以直接点选白拿的。
	if not _draw_paid:
		return
	var offers: Array = _bond_offers
	if idx >= offers.size():
		return
	var offer: Dictionary = offers[idx]
	SoundManager.play("card_pick")
	var ok: bool = build.take_bond_offer(offer)
	if not ok:
		# 池满 → 进替换模式：让玩家选一个扔掉换新的
		_pending_offer = offer
		_replace_mode = true
		_render()
		return
	# 拿到卡了：这次抽卡消费完毕（close 里不再退款）
	_draw_paid = false
	_bond_offers = []
	# 选了种子：不自动刷新，给金币后关闭面板（用户自己再点羁绊按钮）
	if offer.get("is_seed", false):
		close()
		return
	# 普通羁绊：选一次即关闭面板
	close()


func _on_reroll_bond() -> void:
	# 刷新免费（open_bond 时已付 bond_draw_cost）；没有付费抽卡就没有可刷新的候选
	if _draw_paid and _rerolls_this_wave < _reroll_cap():
		_rerolls_this_wave += 1
		_refresh_bond_offers()


func _on_toggle_tab() -> void:
	# 两路循环: bond ↔ equipment。切回羁绊页不重新抽卡：有付费抽卡的候选就原样显示
	# （去装备页升个级再回来，候选和免费刷新次数都不变）；没有就只给提示。
	# 回归（2026-12-06 MCP 实测）：此前这里不付钱就重新随机 3 张候选，每按一次 Tab 刷一轮。
	match _current_tab:
		"bond":
			_current_tab = "equipment"
			_render()
		_:
			_current_tab = "bond"
			if not _draw_paid:
				_bond_offers = []
			_render()


func _on_confirm() -> void:
	close()


func _unhandled_input(event: InputEvent) -> void:
	if not visible:
		return
	if _discard_mode:
		return   # 池上限超额没丢够：Tab / ESC 都不响应，只能点卡片丢弃
	if event is InputEventKey and event.pressed and event.keycode == KEY_TAB:
		_on_toggle_tab()
		get_viewport().set_input_as_handled()
	elif event is InputEventKey and event.pressed and event.keycode == KEY_ESCAPE:
		close()
		get_viewport().set_input_as_handled()
