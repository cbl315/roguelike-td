## test_lobby_draw.gd — 大厅抽羁绊规则回归（headless）
## 三条规则（2026-12-06）：
##   ① 候选只能由付费抽卡产生，只有已付费的候选才能拿 / 刷新；
##   ② 没拿卡就关面板 = 退全款；
##   ③ 退款时候选锁定到下一波开始——再抽卡是同样的候选，免费刷新次数不重置。
## 每波节流（2026-12-06，测试 15–16）：每波前 6 张原价，之后每张 +100，下一波重置；额度 w18 起每波 +1。
## 背景（MCP 实测）：免费打开装备页再按 Tab 切到羁绊页，会不付钱刷出 3 张候选，每按一次 Tab 刷一轮，
## 点选直接白拿；池满取消退款后可以 0 成本无限重抽；「稍后再选 / ESC」白扣抽卡钱；
## 连续点取消会把抽卡计数刷回去。里程碑词条三选一期间按 ESC 会把词条丢掉。
## 运行：godot --headless --path client -s tests/test_lobby_draw.gd
extends SceneTree

var _frames := 0
var _passed := [0]
var _failed := [0]


func _process(_delta: float) -> bool:
	_frames += 1
	if _frames == 3:
		_run()
		return false
	if _frames >= 6:
		quit(1 if _failed[0] > 0 or _passed[0] == 0 else 0)
	return false


func _make_lobby() -> Node:
	## 单独构造大厅面板：补上 main.tscn 里的 TopBar / CardsContainer / Actions / SidePanel 子节点（@onready）
	var lb: Node = load("res://src/scenes/lobby/lobby.gd").new()
	var top := VBoxContainer.new()
	top.name = "TopBar"
	for n in ["GoldLabel", "InfoLabel", "DPSLabel", "BuildLabel"]:
		var l := Label.new()
		l.name = n
		top.add_child(l)
	lb.add_child(top)
	var cards := HBoxContainer.new()
	cards.name = "CardsContainer"
	lb.add_child(cards)
	var actions := VBoxContainer.new()
	actions.name = "Actions"
	lb.add_child(actions)
	var side := VBoxContainer.new()
	side.name = "SidePanel"
	var realm := Label.new()
	realm.name = "RealmLabel"
	side.add_child(realm)
	lb.add_child(side)
	root.add_child(lb)
	return lb


func _ids(offers: Array) -> Array:
	var out: Array = []
	for o in offers:
		out.append(str(o.get("id", "")))
	return out


## 动作区里还活着的按钮数（queue_free 的帧末才释放，不算）
func _live_actions(lb: Node) -> int:
	var n: int = 0
	for c in lb._actions.get_children():
		if not c.is_queued_for_deletion():
			n += 1
	return n


func _esc_event() -> InputEventKey:
	return _key_event(KEY_ESCAPE)


func _tab_event() -> InputEventKey:
	return _key_event(KEY_TAB)


func _key_event(code: Key) -> InputEventKey:
	var ev := InputEventKey.new()
	ev.keycode = code
	ev.pressed = true
	return ev


func _run() -> void:
	print("========================================")
	print("  大厅抽羁绊规则测试")
	print("========================================")

	var pools := RoguePools.new(RandomNumberGenerator.new())
	var build := BuildState.new()
	build.setup(pools, RandomNumberGenerator.new())
	build.take_bond_offer({"id": "seed_zhutian", "is_seed": true, "seed_path": "zhutian", "seed_gold": 30})   # 真实流程：种子解锁体系
	build.add_gold(2000.0)
	var lb: Node = _make_lobby()
	lb.set_build_ref(build, pools)

	# ── 测试 1：免费的装备页 → Tab 来回切：不刷候选、拿不了、也刷不了 ──
	print("\n[测试1] Tab 切页不再凭空出候选")
	lb.open_equipment()
	var g0: float = build.gold
	var n0: int = build.bond_pool.size()
	for _i in range(3):
		lb._on_toggle_tab()
		lb._on_toggle_tab()
	var no_offers: bool = lb._bond_offers.is_empty()
	lb._on_pick(0)
	lb._on_reroll_bond()
	_check(no_offers and lb._bond_offers.is_empty() and build.bond_pool.size() == n0
			and is_equal_approx(build.gold, g0) and build.bonds_drawn == 0,
		"来回切 6 次：没有候选，点选 / 刷新无效，金币 %.0f、抽卡计数 0 都不变" % g0,
		"Tab 切页出了候选或被白拿（候选 %d，池 %d → %d，金币 %.1f → %.1f）" % [
			lb._bond_offers.size(), n0, build.bond_pool.size(), g0, build.gold])
	lb.close()

	# ── 测试 2：付费抽卡 → 去装备页再回来：候选原样、免费刷新次数不变 ──
	print("\n[测试2] 付费后的候选在切页后保持不变")
	var g1: float = build.gold
	var cost: float = build.bond_draw_cost()
	var drawn0: int = build.bonds_drawn
	lb.open_bond()
	var ids_a: Array = _ids(lb._bond_offers)
	lb._on_toggle_tab()
	lb._on_toggle_tab()
	var ids_b: Array = _ids(lb._bond_offers)
	_check(not ids_a.is_empty() and ids_a == ids_b and is_equal_approx(build.gold, g1 - cost)
			and lb._rerolls_this_wave == 0 and build.bonds_drawn == drawn0 + 1,
		"付费 %.0f 后切页回来：%d 张候选不变，刷新次数仍为 0" % [cost, ids_a.size()],
		"切页后候选变了 / 没扣钱（a=%s b=%s 金币 %.1f → %.1f）" % [str(ids_a), str(ids_b), g1, build.gold])

	# ── 测试 3：没拿卡就关面板（稍后再选 / ESC）→ 退全款 + 候选锁定 ──
	print("\n[测试3] 没拿卡就关面板 = 退款 + 锁定")
	lb.close()
	_check(is_equal_approx(build.gold, g1) and build.bonds_drawn == drawn0
			and _ids(lb._locked_offers) == ids_a and lb._bond_offers.is_empty() and not lb._draw_paid,
		"关面板：金币回到 %.0f、抽卡计数回退到 %d、候选锁定" % [g1, drawn0],
		"退款 / 锁定不对（金币 %.1f，计数 %d，锁定 %d 张）" % [build.gold, build.bonds_drawn, lb._locked_offers.size()])

	# ── 测试 4：再付费 → 原样重开；免费刷新次数沿用；关了再开还是刷新后的那组 ──
	print("\n[测试4] 锁定的候选：原样重开、刷新次数不重置")
	lb.open_bond()
	var same: bool = _ids(lb._bond_offers) == ids_a and lb._locked_offers.is_empty()
	lb._on_reroll_bond()          # 免费刷新（上限 1 次）→ 新候选
	var ids_c: Array = _ids(lb._bond_offers)
	lb._on_reroll_bond()          # 第 2 次：超出免费次数，不该刷新
	var capped: bool = _ids(lb._bond_offers) == ids_c and lb._rerolls_this_wave == 1
	lb.close()                    # 关面板：锁定的应该是刷新后的那一组
	var locked_c: bool = _ids(lb._locked_offers) == ids_c and is_equal_approx(build.gold, g1)
	lb.open_bond()                # 再打开：还是那一组，而且免费刷新已经用完
	var same_c: bool = _ids(lb._bond_offers) == ids_c and lb._rerolls_this_wave == 1
	lb._on_reroll_bond()
	var still_c: bool = _ids(lb._bond_offers) == ids_c
	_check(same and capped and locked_c and same_c and still_c,
		"重开 = 同一组候选；免费刷新 1 次用完后第 2 次无效；关了再开仍是刷新后的候选且不能刷新",
		"重开 %s / 超次数不刷新 %s / 锁定刷新后的候选 %s / 再开同组 %s / 不能再刷新 %s" % [
			same, capped, locked_c, same_c, still_c])
	lb.close()

	# ── 测试 5：池满取消只退一次；连续点取消不会重复退款、不会把抽卡计数刷低 ──
	print("\n[测试5] 池满取消：只退一次")
	var filler: Array = []
	for b in pools._bonds:
		var bid: String = str(b.get("id", ""))
		if not b.get("is_seed", false) and not filler.has(bid):
			filler.append(bid)
		if filler.size() >= build.bond_pool_capacity:
			break
	build.bond_pool = filler.duplicate()   # 直接填满（不经过 take_bond_offer，免得触发吞噬）
	lb.on_wave_started()                   # 新一波：上一轮锁定的候选作废
	var g5: float = build.gold
	var d5: int = build.bonds_drawn
	lb.open_bond()
	var got_offers: bool = not lb._bond_offers.is_empty()
	var pick_idx: int = -1
	for i in range(lb._bond_offers.size()):
		if not lb._bond_offers[i].get("is_seed", false):
			pick_idx = i
	lb._on_pick(maxi(pick_idx, 0))         # 非种子卡：池满 → 进替换模式
	if not lb._replace_mode:
		lb._replace_mode = true            # 候选碰巧全是种子：直接按替换模式测取消
	lb._on_replace_cancel()               # 取消（不替换）→ 关面板 + 退款
	var once: bool = not lb.visible and is_equal_approx(build.gold, g5) and build.bonds_drawn == d5
	lb.open_bond()
	lb._on_pick(maxi(pick_idx, 0))
	if not lb._replace_mode:
		lb._replace_mode = true
	lb._on_replace_cancel()
	lb._on_replace_cancel()               # 面板已关：再点取消不应再退一次 / 再减一次计数
	lb._on_replace_cancel()
	var twice_ok: bool = is_equal_approx(build.gold, g5) and build.bonds_drawn == d5 \
			and build.bond_pool.size() == build.bond_pool_capacity
	_check(got_offers and once and twice_ok,
		"取消 → 关面板并退全款；连点 3 次取消金币（%.0f）与抽卡计数（%d）都只回退一次" % [g5, d5],
		"取消退款不对（有候选 %s，第一次 %s，连点 %s；金币 %.1f 计数 %d）" % [
			got_offers, once, twice_ok, build.gold, build.bonds_drawn])

	# ── 测试 6：下一波开始 → 锁定的候选作废，再抽卡是新候选 ──
	print("\n[测试6] 新一波开始后候选解锁")
	lb.on_wave_started()
	var unlocked: bool = lb._locked_offers.is_empty()
	lb.open_bond()
	var fresh: bool = not lb._bond_offers.is_empty() and lb._rerolls_this_wave == 0
	lb.close()
	_check(unlocked and fresh, "on_wave_started 后：锁定清空，再付费抽卡得到新候选、免费刷新重置",
		"解锁不对（清空 %s，新候选 %s）" % [unlocked, fresh])

	# ── 测试 7：拿了卡 = 这次抽卡消费完毕，关面板不退款 ──
	print("\n[测试7] 拿卡后关面板不退款")
	build.bond_pool = []
	lb.on_wave_started()
	var g7: float = build.gold
	var d7: int = build.bonds_drawn
	lb.open_bond()
	var offer0: Dictionary = lb._bond_offers[0]
	lb._on_pick(0)
	_check(not lb._draw_paid and lb._bond_offers.is_empty() and lb._locked_offers.is_empty()
			and build.bonds_drawn == d7 + 1,
		"选卡（%s）后：金币 %.0f → %.0f 不退，抽卡计数 %d → %d 不回退" % [
			offer0.get("name", "?"), g7, build.gold, d7, build.bonds_drawn],
		"拿卡后被当成没拿（计数 %d → %d，仍标记已付费 %s）" % [d7, build.bonds_drawn, lb._draw_paid])

	# ── 测试 8：没有付费抽卡时，残留的候选也拿不走 ──
	print("\n[测试8] 未付费时残留候选拿不走")
	lb._bond_offers = [{"id": "zt_lunhai_daojing", "name": "残留候选", "rarity": "N", "effect": {}}]
	lb._draw_paid = false
	var n8: int = build.bond_pool.size()
	lb._on_pick(0)
	_check(build.bond_pool.size() == n8, "未付费：点选残留候选无效（池 %d 张不变）" % n8,
		"未付费却拿到了卡（池 %d → %d）" % [n8, build.bond_pool.size()])
	lb._bond_offers = []

	# ── 测试 9：里程碑词条三选一期间不许关面板（关了 = 丢词条）──
	print("\n[测试9] 里程碑三选一期间关面板被挡下")
	lb._milestone_select_mode = true
	lb.visible = true
	lb.close()
	_check(lb.visible and lb._milestone_select_mode, "close() 被忽略：面板仍开着、仍在选择模式",
		"里程碑选择中被关掉了")
	lb._milestone_select_mode = false
	lb.visible = false

	# ── 测试 10：池满时拿诅咒「断舍离」→ 池上限 10 → 8，必须丢 2 张才能关面板（GDD §6.2）──
	# 回归（2026-12-06）：此前不处理——10 张全留着白吃「每羁绊 +30%」，代价从不生效。
	print("\n[测试10] 断舍离：丢够超额的羁绊才能关面板")
	var minimalism: Dictionary = {"id": "minimalism", "name": "断舍离", "polarity": "curse",
		"effect": {"bond_pool_capacity_delta": -2, "per_bond_effect_mult": 0.30}}
	build.bond_pool = filler.duplicate()               # 10 张（不触发吞噬）
	build.bond_pool_capacity = build.BOND_POOL_CAPACITY_BASE
	lb._discard_mode = false
	lb._current_tab = "equipment"
	lb._pending_milestone_options = [minimalism]
	lb._milestone_select_mode = true
	lb.visible = true
	lb._on_milestone_pick(0)
	var entered: bool = lb._discard_mode and lb.visible and build.bond_pool_capacity == 8 \
			and build.pool_overflow() == 2 and build.bond_pool.size() == 10 \
			and is_equal_approx(build.effect_sum("per_bond_effect_mult"), 0.30)
	lb.close()                                        # 没丢够：关面板 / ESC / Tab 都不生效
	lb._unhandled_input(_esc_event())
	lb._unhandled_input(_tab_event())
	var blocked: bool = lb.visible and lb._discard_mode and lb._current_tab == "equipment"
	var n_actions: int = 0
	for c in lb._actions.get_children():
		if not c.is_queued_for_deletion():
			n_actions += 1
	var cards_ok: bool = lb._cards_container.get_child_count() >= 10   # 旧卡片帧末才释放，新卡片已加进来
	lb._on_discard_pick(0)
	var one_left: bool = lb._discard_mode and lb.visible and build.pool_overflow() == 1 \
			and build.bond_pool.size() == 9
	lb._on_discard_pick(0)
	var done: bool = not lb._discard_mode and not lb.visible and build.bond_pool.size() == 8 \
			and build.pool_overflow() == 0 and not lb._milestone_select_mode
	_check(entered and blocked and n_actions == 0 and cards_ok and one_left and done,
		"拿断舍离 → 上限 8 / 持有 10：进丢弃流程，关面板 / ESC / Tab 被挡，无动作按钮；丢 2 张后自动关面板",
		"丢弃流程不对（进入 %s / 挡关 %s / 按钮 %d / 卡片 %s / 丢一张后 %s / 丢完 %s）" % [
			entered, blocked, n_actions, cards_ok, one_left, done])
	# 不超额时拿断舍离：正常关面板，不进丢弃流程
	build.bond_pool = ["zt_lunhai_daojing", "zt_lunhai_kuhai"]
	lb._pending_milestone_options = [minimalism]
	lb._milestone_select_mode = true
	lb.visible = true
	lb._on_milestone_pick(0)
	_check(not lb._discard_mode and not lb.visible and build.bond_pool.size() == 2,
		"没超额：拿断舍离直接关面板",
		"没超额却被拦住（丢弃模式 %s，面板 %s）" % [lb._discard_mode, lb.visible])

	# ── 测试 11：底部动作按钮由各渲染函数自己建，不再被延迟回调清掉 ──
	# 回归（2026-12-06）：_record_card_rect 每张卡片都触发一次，每次先清空动作区——
	# 装备页的「切换 / 稍后再选」首帧后就被清掉。
	print("\n[测试11] 动作按钮：延迟量完卡片区域后仍在")
	lb.open_equipment()
	lb._record_card_rect(_live_card(lb), 0)            # 手动触发延迟回调（帧末才跑的那一个）
	var equip_actions: int = _live_actions(lb)
	lb._current_tab = "bond"
	lb._draw_paid = true
	lb._bond_offers = [{"id": "zt_lunhai_daojing", "name": "苦海", "rarity": "SR", "effect": {}}]
	lb._render()
	for c in lb._cards_container.get_children():
		lb._record_card_rect(c, 0)
	var bond_actions: int = _live_actions(lb)
	lb._bond_offers = []
	lb._draw_paid = false
	lb.close()
	_check(equip_actions == 2 and bond_actions == 3,
		"装备页 2 个按钮、羁绊页 3 个按钮，延迟回调跑完都还在",
		"动作按钮被清掉了（装备页 %d 个，羁绊页 %d 个）" % [equip_actions, bond_actions])

	# ── 测试 12：同一帧内重渲染时，已 queue_free 的旧卡片不记点击区域（否则排在前面抢走点击）──
	print("\n[测试12] 已释放的旧卡片不残留点击区域")
	lb.open_equipment()
	var old_card: Control = _live_card(lb)
	lb._record_card_rect(old_card, 0)
	old_card.queue_free()
	lb._render()
	lb._record_card_rect(old_card, 0)                 # 上一批卡片的延迟回调此刻才跑
	var fresh_card: Control = _live_card(lb)
	lb._record_card_rect(fresh_card, 0)
	lb.close()
	_check(lb.card_click_rects.size() == 1 and lb.card_click_rects[0].idx == 0,
		"只记了新卡片的区域（%d 条）" % lb.card_click_rects.size(),
		"旧卡片的区域残留（%d 条）" % lb.card_click_rects.size())

	# ── 测试 13：种子流开局——无体系也能付费抽卡，拿到种子即解锁体系（2026-12-06 确认为正式流程）──
	# 开局不选体系、直接开第 1 波：池里只有 4 张种子和初级符文，抽到种子才解锁对应体系
	# （返 30 金、不加属性、不占羁绊池）。更底层的校验在 tests/test_seed_flow.gd。
	print("\n[测试13] 种子流开局：无体系可抽卡，种子解锁体系")
	var b2 := BuildState.new()
	b2.setup(pools, RandomNumberGenerator.new())
	lb.set_build_ref(b2, pools)
	b2.add_gold(100.0)
	var g13: float = b2.gold
	var seed_idx: int = -1
	for _i in range(20):
		lb.on_wave_started()
		lb.open_bond()
		for j in range(lb._bond_offers.size()):
			if lb._bond_offers[j].get("is_seed", false):
				seed_idx = j
				break
		if seed_idx >= 0:
			break
		lb.close()   # 没拿卡关面板：退全款
	var seed_offer: Dictionary = lb._bond_offers[seed_idx] if seed_idx >= 0 else {}
	var seed_path: String = str(seed_offer.get("seed_path", ""))
	lb._on_pick(seed_idx)
	var path_unlocked: bool = seed_path != "" and int(b2.path_realm.get(seed_path, -1)) == 0
	_check(seed_idx >= 0 and path_unlocked and b2.bond_pool.is_empty() and b2.accumulated_effects.is_empty()
			and is_equal_approx(b2.assemble_stats().atk_ratio, 1.0) and is_equal_approx(b2.gold, g13 + 0.9),
		"20 次抽卡内拿到种子「%s」：体系解锁，金币只多 0.9（抽卡 30 → 种子返 30×1.03），不占池、不加属性" % seed_offer.get("name", "?"),
		"种子流不对（找到 %s，解锁 %s，池 %d，金币 %.1f → %.1f）" % [seed_idx >= 0, path_unlocked, b2.bond_pool.size(), g13, b2.gold])

	# ── 测试 14：拿过种子之后——该种子不再出现，对应体系第 1 境的羁绊进池 ──
	print("\n[测试14] 种子之后：体系羁绊进池，已选种子不再出现")
	var seed_realm0: Array = pools.current_realm_bonds(seed_path, 0)
	var seen_path := false
	var seed_again := false
	for _i in range(20):
		lb.on_wave_started()
		lb.open_bond()
		for o in lb._bond_offers:
			var bid: String = str(o.get("id", ""))
			if bid == str(seed_offer.get("id", "")):
				seed_again = true
			if seed_realm0.has(bid):
				seen_path = true
		lb.close()
	_check(not seed_realm0.is_empty() and seen_path and not seed_again,
		"20 次抽卡：%s 第 1 境的羁绊出现，已选的种子卡不再出现" % seed_path,
		"种子之后抽卡不对（体系卡 %s，种子重现 %s）" % [seen_path, seed_again])
	lb.close()

	# ── 测试 15：每波节流——每波前 6 张原价，第 7 张起每张 +100；下一波重新计（2026-12-06 后半局购买决策）──
	# 此前会玩的 w15–17 就买完全部内容，之后十几波大厅空转。额度 w18 起每波 +1（GDD §14.8）。
	print("\n[测试15] 每波超出原价额度后加价，下一波重置")
	var b3 := BuildState.new()
	b3.setup(pools, RandomNumberGenerator.new())
	lb.set_build_ref(b3, pools)
	b3.add_gold(3000.0)
	var paid: Array = []
	for _i in range(8):
		lb.open_bond()
		paid.append(b3.last_bond_draw_paid)
		lb._on_pick(0)   # 拿一张卡 = 这次抽卡消费完毕
	_check(paid[3] == 60.0 and paid[5] == 60.0 and paid[6] == 160.0 and paid[7] == 260.0
			and b3.wave_bonds_drawn == 8 and b3.bonds_drawn == 8,
		"同一波连拿 8 张的实付 %s：前 6 张原价，第 7、8 张 160 / 260" % str(paid),
		"每波加价不对（实付 %s，本波 %d 张，本局 %d 张）" % [str(paid), b3.wave_bonds_drawn, b3.bonds_drawn])
	b3.begin_draw_cycle(2)    # 波次结算进大厅：开新一轮
	var reset_ok: bool = b3.wave_bonds_drawn == 0 and is_equal_approx(b3.bond_draw_cost(), 60.0)
	b3.begin_draw_cycle(24)   # w24 的原价额度 = 6 + (24 − 18)
	var allowance_ok: bool = b3.bond_wave_allowance() == 12
	b3.wave_bonds_drawn = 11          # 已拿 11 张 → 下一张是第 12 张
	var over_ok: bool = is_equal_approx(b3.bond_draw_cost(), 60.0)
	b3.wave_bonds_drawn = 12          # 第 13 张
	over_ok = over_ok and is_equal_approx(b3.bond_draw_cost(), 160.0)
	b3.wave_bonds_drawn = 13          # 第 14 张
	over_ok = over_ok and is_equal_approx(b3.bond_draw_cost(), 260.0)
	_check(reset_ok and allowance_ok and over_ok,
		"下一轮张数清零、回到原价 60；w24 额度 12：第 12 张仍 60，第 13 张 160",
		"额度重置 / 增长不对（重置 %s，w24 额度 %d，额度内 %s）" % [reset_ok, b3.bond_wave_allowance(), over_ok])

	# ── 测试 15b：抽卡额度提示（2026-12-13，试玩「为什么抽卡要 160 / 260」）──
	# 大厅左栏写明本轮原价几张、再抽一张多少钱、超出的每张加多少；超出额度时变橙色。
	print("\n[测试15b] 抽卡额度提示：大厅左栏写明原价额度与加价")
	var hint: Label = lb._draw_hint_label
	b3.begin_draw_cycle(3)     # 额度 6
	b3.wave_bonds_drawn = 4    # 本轮已抽 4 张
	lb._render()
	var overdraw_ok: bool = b3.bond_wave_overdraw() == 0
	b3.wave_bonds_drawn = 6           # 已抽满：下一张第 7 张，超出 1 张
	overdraw_ok = overdraw_ok and b3.bond_wave_overdraw() == 1
	b3.wave_bonds_drawn = 8           # 下一张第 9 张，超出 3 张
	overdraw_ok = overdraw_ok and b3.bond_wave_overdraw() == 3
	var hint_ok: bool = hint != null and hint.get_parent() == lb.get_node("SidePanel") \
		and hint.text.contains("本轮原价 4/6") and hint.text.contains("再抽一张 60 金")
	b3.wave_bonds_drawn = 6    # 第 7 张：超出额度
	lb._render()
	hint_ok = hint_ok and hint.text.contains("原价额度已用完") and hint.text.contains("再抽一张 160 金") \
		and hint.text.contains("超出每张 +100")
	_check(overdraw_ok and hint_ok, "额度内「本轮原价 4/6 张 · 再抽一张 60 金」；超出后「原价额度已用完 · 再抽一张 160 金（超出每张 +100）」",
		"超出张数 %s / 提示「%s」" % [str(overdraw_ok), (hint.text if hint != null else "无")])
	b3.begin_draw_cycle(24)   # 还原测试 15 的局面（w24 额度 12）

	# ── 测试 16：没拿卡就关面板 = 退款，不占本轮额度；词条的增减 / 倍率照常叠在加价之后的总价上 ──
	print("\n[测试16] 退款不占额度；词条照常叠加")
	b3.wave_bonds_drawn = 12          # 第 13 张刚付了 160，还没拿卡
	b3.bonds_drawn = 20
	b3.last_bond_draw_paid = 160.0
	var g16: float = b3.gold
	b3.refund_bond_draw()
	var refund_ok: bool = b3.wave_bonds_drawn == 11 and b3.bonds_drawn == 19 \
			and is_equal_approx(b3.gold, g16 + 160.0) and is_equal_approx(b3.bond_draw_cost(), 60.0)
	b3.wave_bonds_drawn = 12
	b3.accumulated_effects.append({"bond_draw_cost_delta": -5.0, "draw_cost_mult": -0.2})
	var affix_ok: bool = is_equal_approx(b3.bond_draw_cost(), 124.0)   # (160 − 5) × 0.8
	_check(refund_ok and affix_ok,
		"退款：本波 12 → 11 张、原额退回、下一张回到 60；带 −5 / ×0.8 词条时第 13 张 124",
		"退款或词条叠加不对（退款 %s，含词条 %.1f）" % [refund_ok, b3.bond_draw_cost()])
	lb.close()

	# ── 测试 17：卡面同屏不重图 ──
	# 回归（2026-12-07 MCP 实拍）：选取时的探测步长写成了 5，星辰变这组正好 5 张图，取模后一直落在同一张上——
	# 前两张用掉两张之后，第三张星辰变卡片的卡面是空的。
	print("\n[测试17] 卡面：同屏不重图")
	var art_ok := true
	var art_detail := ""
	for prefix in GameTheme.CARD_ART:
		var stems: Array = GameTheme.CARD_ART[prefix]
		var used: Array = []
		for i in 5:   # 连出 5 张：卡面最多的体系（星辰变）正好 5 张，第 5 张是出过 bug 的那张
			var pick: String = GameTheme.pick_card_art_stem(prefix + "_abcde"[i], used)
			# 卡面用完之后允许重复（宁可重复也不留空），但之前的每一张都得是新的
			var must_be_new: bool = i < stems.size()
			if pick == "" or not stems.has(pick) or (must_be_new and used.has(pick)):
				art_ok = false
				art_detail = "%s 第 %d 张挑到『%s』（已用 %s）" % [prefix, used.size(), pick, used]
			used.append(pick)
	_check(art_ok, "每个体系连出 5 张卡：卡面用完之前每张都不重复，且属于本体系",
		"有卡片提前重复或挑错了体系（%s）" % art_detail)

	lb.queue_free()
	print("\n========================================")
	print("  结果: %d passed, %d failed" % [_passed[0], _failed[0]])
	if _failed[0] == 0:
		print("  🎉 全部通过！")
	else:
		print("  ⚠️ 有 %d 个失败" % _failed[0])
	print("========================================")


## 卡片区里还活着的第一张卡片（queue_free 的帧末才释放，不算）
func _live_card(lb: Node) -> Control:
	for c in lb._cards_container.get_children():
		if not c.is_queued_for_deletion():
			return c
	return null


func _check(cond: bool, title: String, detail: String) -> void:
	if cond:
		print("  ✅ PASS: %s" % title)
		_passed[0] += 1
	else:
		print("  ❌ FAIL: %s（%s）" % [title, detail])
		_failed[0] += 1
