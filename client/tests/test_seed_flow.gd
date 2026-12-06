## test_seed_flow.gd — 种子流开局 + 升境规则「集齐当前境界的全部羁绊」（headless）
##
## 种子流（2026-12-06 确认为正式流程）：开局不选体系、直接开第 1 波；无体系时羁绊池里只有
## 4 张种子和初级符文；抽到种子才解锁对应体系——返 30 金、不加属性、不占羁绊池。
## 背景：GDD 曾写「选体系获得起点技能 +50% 攻击」，客户端的种子流从未实现（eec2ec8「种子优化」起
## 种子只给金币），模拟器却按 +50% 校准了一个多月。这里把真实口径锁住；模拟端同口径见
## balance/tests/test_seed_flow.py。
##
## 升境规则：集齐当前境界的全部羁绊才吞噬升境（2026-12-06 五从「满 3 张」改回原设计）。
## 「满 3 张」的规则下 4 个体系同时在修也只占 8 格，10 格的羁绊池永远不满，玩家没有「池子不够、
## 先修哪个 / 哪张让位」的决策。四体系每境界张数不同（遮天 5–6 / 斗破 3–4 / 宠魅 3–4 / 星辰变 3），
## 同时修几个体系时池子会满：池满后新卡必须替换掉池里的一张才能进。
## Python rogue_pools.find_devourable 同式。
##
## 运行：godot --headless --path client -s tests/test_seed_flow.gd
extends SceneTree

const SEEDS := ["seed_zhutian", "seed_xingchenbian", "seed_chongmei", "seed_doupo"]
const SYSTEMS := ["zhutian", "xingchenbian", "chongmei", "doupo"]

var _passed := 0
var _failed := 0


func _init() -> void:
	print("========================================")
	print("  种子流开局 / 升境规则测试")
	print("========================================")
	var rng := RandomNumberGenerator.new()
	rng.seed = 20261206
	var pools := RoguePools.new(rng)
	var build := BuildState.new()
	build.setup(pools, rng)

	# ── 1. 开局无体系：没有起点技能加成 ──
	var st: CombatStats = build.assemble_stats()
	_check(not build.path_realm.has("zhutian") and build.accumulated_effects.is_empty()
			and is_equal_approx(st.atk_ratio, 1.0),
		"开局无体系：没有起点技能加成，技能倍率 1.0",
		"开局就带了体系或属性（path_realm %s，效果 %d 条，倍率 %.2f）" % [
			str(build.path_realm.keys()), build.accumulated_effects.size(), st.atk_ratio])

	# ── 2. 无体系时的合法池：4 张种子 + 6 张初级符文（符文三系各 2 张）──
	var seen := {}
	var legal_only := true
	for _i in range(300):
		for o in pools.draw_bond_offers(3, [], [], build.path_realm):
			var bid: String = str(o.get("id", ""))
			seen[bid] = true
			if not o.get("is_seed", false):
				if pools.bond_set(bid) != "generic" or pools._rune_realm_index(bid) != 0:
					legal_only = false
	var all_seeds := true
	for sid in SEEDS:
		if not seen.has(sid):
			all_seeds = false
	_check(legal_only and all_seeds and seen.size() == 10,
		"无体系时 300 次抽卡只出 4 张种子 + 6 张初级符文（共 %d 种，含宠魅 / 斗破的种子）" % seen.size(),
		"无体系时的池不对（只出合法卡 %s，种子齐 %s，种类 %d）" % [legal_only, all_seeds, seen.size()])

	# ── 3. 拿种子：解锁 + 返 30 金（吃 1.03 收入系数）+ 不占池 + 不加属性 ──
	var summoned: Array = []
	build.summon_unit_requested.connect(func(uid: String, _n: String): summoned.append(uid))
	var g0: float = build.gold
	var ok: bool = build.take_bond_offer({"id": "seed_chongmei", "is_seed": true, "seed_path": "chongmei", "seed_gold": 30})
	_check(ok and int(build.path_realm.get("chongmei", -1)) == 0 and is_equal_approx(build.gold - g0, 30.9)
			and build.bond_pool.is_empty() and build.accumulated_effects.is_empty()
			and is_equal_approx(build.assemble_stats().atk_ratio, 1.0) and summoned == ["moxie"],
		"拿宠魅种子：解锁宠魅，金币 +30.9，不占池、不加属性，召唤莫邪",
		"种子结算不对（ok %s，境界 %d，金币 +%.1f，池 %d，召唤 %s）" % [
			ok, int(build.path_realm.get("chongmei", -1)), build.gold - g0, build.bond_pool.size(), str(summoned)])

	# ── 4. 种子之后：体系第 1 境的羁绊进池，已选种子不再出现，别的体系仍锁着 ──
	seen = {}
	var owned: Array = build.bond_pool + build.devoured_bonds
	for _i in range(300):
		for o in pools.draw_bond_offers(3, [], owned, build.path_realm):
			var bid: String = str(o.get("id", ""))
			seen[bid] = true
	var realm0: Array = pools.current_realm_bonds("chongmei", 0)
	var realm0_seen := true
	for bid in realm0:
		if not seen.has(bid):
			realm0_seen = false
	var others_seeds := true
	for sid in SEEDS:
		if sid != "seed_chongmei" and not seen.has(sid):
			others_seeds = false
	var foreign := false
	for bid in seen:
		if not str(bid).begins_with("seed_") and pools.bond_set(str(bid)) != "generic" \
				and not pools.bond_in_path(str(bid), "chongmei"):
			foreign = true
	_check(realm0_seen and others_seeds and not seen.has("seed_chongmei") and not foreign,
		"拿宠魅种子后：宠魅第 1 境的卡进池，其余 3 张种子仍在，已选种子和别的体系不出",
		"种子之后的池不对（宠魅第 1 境 %s，其余种子 %s，种子重现 %s，串体系 %s）" % [
			realm0_seen, others_seeds, seen.has("seed_chongmei"), foreign])

	# ── 5. 升境规则：集齐当前境界的全部羁绊才升境（BuildState 全流程）──
	var b3 := BuildState.new()
	b3.setup(pools, rng)
	b3.take_bond_offer({"id": "seed_zhutian", "is_seed": true, "seed_path": "zhutian", "seed_gold": 30})
	var r0: Array = pools.current_realm_bonds("zhutian", 0)   # 轮海 5 张
	for i in range(4):
		b3.take_bond_offer({"id": r0[i]})
	_check(int(b3.path_realm["zhutian"]) == 0 and b3.bond_pool.size() == 4 and b3.devoured_bonds.is_empty(),
		"遮天·轮海（5 张）拿到 4 张：还不升境",
		"没集齐就升境了（境界 %d，池 %d）" % [int(b3.path_realm["zhutian"]), b3.bond_pool.size()])
	b3.take_bond_offer({"id": r0[4]})
	_check(int(b3.path_realm["zhutian"]) == 1 and b3.bond_pool.is_empty() and b3.devoured_bonds.size() == 5
			and b3.accumulated_effects.size() == 1,
		"第 5 张（集齐）：升境到道宫，5 张一起被吞噬、境界奖励入账",
		"集齐没升境（境界 %d，池 %d，已吞噬 %d，效果 %d 条）" % [
			int(b3.path_realm["zhutian"]), b3.bond_pool.size(), b3.devoured_bonds.size(), b3.accumulated_effects.size()])

	# ── 6. 升境后轮海的卡不再出现（整个境界都吞噬了，没有剩下的卡），道宫 6 张进池 ──
	seen = {}
	owned = b3.bond_pool + b3.devoured_bonds
	for _i in range(300):
		for o in pools.draw_bond_offers(3, [], owned, b3.path_realm):
			seen[str(o.get("id", ""))] = true
	var r1: Array = pools.current_realm_bonds("zhutian", 1)
	var r1_seen := true
	var r0_again := false
	for bid in r1:
		if not seen.has(bid):
			r1_seen = false
	for bid in r0:
		if seen.has(bid):
			r0_again = true
	_check(r1.size() == 6 and r1_seen and not r0_again,
		"升境后：道宫 6 张进池，轮海 5 张不再出现",
		"升境后的池不对（道宫 %s，轮海重现 %s）" % [r1_seen, r0_again])

	# ── 6b. 池满：新卡被挡下，必须选一张池里的卡让位才能进 ──
	var rune_id: String = ""
	for b in pools._bonds:
		if str(b.get("set", "")) == "generic":
			rune_id = str(b.get("id", ""))
			break
	for i in range(5):
		b3.take_bond_offer({"id": r1[i]})                     # 道宫 5/6，缺 r1[5]
	b3.bond_pool.push_front(rune_id)                          # 池里还有 1 张符文
	b3.bond_pool_capacity = b3.bond_pool.size()               # 6/6：满
	var blocked: bool = b3.take_bond_offer({"id": r1[5]})
	var kept_pool: Array = b3.bond_pool.duplicate()
	b3.replace_bond(r1[0], {"id": r1[5]})                    # 让位的是道宫自己的卡：仍缺 r1[0]，不升境
	var still_one_short: bool = int(b3.path_realm["zhutian"]) == 1 and not b3.bond_pool.has(r1[0])
	b3.replace_bond(rune_id, {"id": r1[0]})                   # 让位的是符文：道宫集齐 → 升境
	_check(not blocked and kept_pool.size() == 6 and still_one_short
			and int(b3.path_realm["zhutian"]) == 2 and b3.bond_pool.is_empty() and b3.devoured_bonds.size() == 11,
		"池满（6/6，含 1 张符文）：道宫第 6 张进不来；让掉道宫自己的卡仍缺一张、不升境；让掉符文才凑齐 → 升境",
		"池满处理不对（挡下 %s，替换后池 %d，让位道宫卡后缺 %s，境界 %d，池 %d，已吞噬 %d）" % [
			not blocked, kept_pool.size(), not b3.bond_pool.has(r1[0]), int(b3.path_realm["zhutian"]),
			b3.bond_pool.size(), b3.devoured_bonds.size()])

	# ── 7. 3 张的境界、2 张的符文境界都是全要 ──
	var pr7 := {"xingchenbian": 0}
	var x0: Array = pools.current_realm_bonds("xingchenbian", 0)
	var gp: Array = pools.all_paths().filter(func(p): return str(p.get("id", "")) == "generic_phys")
	var rune0: Array = gp[0].get("realms", [])[0].get("bonds", [])
	_check(x0.size() == 3 and pools.find_devourable([x0[0], x0[1]], pr7) == null
			and pools.find_devourable(x0, pr7) != null
			and rune0.size() == 2 and pools.find_devourable([rune0[0]], {}) == null
			and pools.find_devourable(rune0, {}) != null,
		"星辰变 3 张要 3 张、初级符文 2 张要 2 张",
		"全要规则不对（星辰变 2 张可升 %s / 3 张可升 %s；符文 1 张可升 %s / 2 张可升 %s）" % [
			pools.find_devourable([x0[0], x0[1]], pr7) != null, pools.find_devourable(x0, pr7) != null,
			pools.find_devourable([rune0[0]], {}) != null, pools.find_devourable(rune0, {}) != null])

	# ── 8. 遮天·道宫 6 张：差一张不行，吞噬的是整个境界 ──
	var pr8 := {"zhutian": 1}
	var five: Array = [r1[0], r1[1], r1[2], r1[3], r1[4]]
	var dev8: Variant = pools.find_devourable(r1, pr8)
	_check(pools.find_devourable(five, pr8) == null and dev8 != null and int(dev8.realm_idx) == 1
			and (dev8.needed as Array).size() == 6,
		"道宫 6 张里 5 张不升境；6 张全在才可吞噬，needed 是整个境界",
		"集齐规则不对（5 张可升 %s，dev %s）" % [pools.find_devourable(five, pr8) != null, str(dev8)])

	# ── 9. 各体系修满所需张数不同（遮天 43 / 斗破 33 / 宠魅 30 / 星辰变 27），进度显示的分母是境界的全部张数 ──
	var costs: Dictionary = {}
	for pid in SYSTEMS:
		var total := 0
		for i in range(pools.path_max_realm(pid)):
			total += pools.current_realm_bonds(pid, i).size()
		costs[pid] = total
	var prog: Dictionary = pools.cultivation_progress_for([r1[0], r1[3]], "zhutian", 1)
	_check(costs["zhutian"] == 43 and costs["doupo"] == 33 and costs["chongmei"] == 30 and costs["xingchenbian"] == 27
			and int(prog.get("total_count", 0)) == 6 and int(prog.get("owned_count", 0)) == 2
			and (prog.get("missing", []) as Array).size() == 4 and not prog.has("has_extra"),
		"修满所需：遮天 43 / 斗破 33 / 宠魅 30 / 星辰变 27（%s）；道宫进度显示 2/6、缺 4 张，没有「可选」标记" % str(costs),
		"张数或进度显示不对（%s；进度 %s）" % [str(costs), str(prog)])

	print("\n========================================")
	print("  结果: %d passed, %d failed" % [_passed, _failed])
	if _failed == 0:
		print("  🎉 全部通过！")
	else:
		print("  ⚠️ 有 %d 个失败" % _failed)
	print("========================================")
	quit(1 if _failed > 0 or _passed == 0 else 0)


func _check(cond: bool, title: String, detail: String) -> void:
	if cond:
		print("  ✅ PASS: %s" % title)
		_passed += 1
	else:
		print("  ❌ FAIL: %s（%s）" % [title, detail])
		_failed += 1
