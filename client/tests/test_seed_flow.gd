## test_seed_flow.gd — 种子流开局 + 升境规则「每境界集齐 3 张」（headless）
##
## 种子流（2026-12-06 确认为正式流程）：开局不选体系、直接开第 1 波；无体系时羁绊池里只有
## 4 张种子和初级符文；抽到种子才解锁对应体系——返 30 金、不加属性、不占羁绊池。
## 背景：GDD 曾写「选体系获得起点技能 +50% 攻击」，客户端的种子流从未实现（eec2ec8「种子优化」起
## 种子只给金币），模拟器却按 +50% 校准了一个多月。这里把真实口径锁住；模拟端同口径见
## balance/tests/test_seed_flow.py。
##
## 升境规则：当前境界集齐 RoguePools.REALM_REQUIRED（3）张即可吞噬升境，多出来的卡之后仍可抽到
## （补票卡：拿到即永久生效，不占羁绊池位）。
## 此前要求集齐全部，而四体系每境界张数不同（遮天 5–6 / 斗破 3–4 / 宠魅 3–4 / 星辰变 3），
## 同样的金币升境速度差一倍。Python rogue_pools.REALM_REQUIRED 同值。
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

	# ── 5. 升境规则：每境界集齐 3 张（BuildState 全流程）──
	var b3 := BuildState.new()
	b3.setup(pools, rng)
	b3.take_bond_offer({"id": "seed_zhutian", "is_seed": true, "seed_path": "zhutian", "seed_gold": 30})
	var r0: Array = pools.current_realm_bonds("zhutian", 0)   # 轮海 5 张
	b3.take_bond_offer({"id": r0[1]})
	b3.take_bond_offer({"id": r0[3]})
	_check(int(b3.path_realm["zhutian"]) == 0 and b3.bond_pool.size() == 2,
		"遮天·轮海（5 张）拿到 2 张：还不升境",
		"2 张就升境了（境界 %d）" % int(b3.path_realm["zhutian"]))
	b3.take_bond_offer({"id": r0[4]})
	_check(int(b3.path_realm["zhutian"]) == 1 and b3.bond_pool.is_empty() and b3.devoured_bonds.size() == 3
			and b3.accumulated_effects.size() == 1,
		"第 3 张（任选）：升境到道宫，3 张被吞噬、境界奖励入账",
		"第 3 张没升境（境界 %d，池 %d，已吞噬 %d，效果 %d 条）" % [
			int(b3.path_realm["zhutian"]), b3.bond_pool.size(), b3.devoured_bonds.size(), b3.accumulated_effects.size()])

	# ── 6. 升境后没选的那 2 张仍可抽到，下一境界的卡也进了池 ──
	seen = {}
	owned = b3.bond_pool + b3.devoured_bonds
	for _i in range(300):
		for o in pools.draw_bond_offers(3, [], owned, b3.path_realm):
			seen[str(o.get("id", ""))] = true
	var r1: Array = pools.current_realm_bonds("zhutian", 1)
	var r1_seen := true
	for bid in r1:
		if not seen.has(bid):
			r1_seen = false
	_check(seen.has(r0[0]) and seen.has(r0[2]) and r1_seen and not seen.has(r0[1]),
		"升境后：轮海没选的 2 张仍可抽到，道宫 6 张进池，已吞噬的不再出",
		"升境后的池不对（剩卡 %s/%s，道宫 %s，已吞噬重现 %s）" % [
			seen.has(r0[0]), seen.has(r0[2]), r1_seen, seen.has(r0[1])])

	# ── 6b. 补票卡：升境后剩下的卡拿到即永久，不占池位（池满也能拿）──
	var pool_before: int = b3.bond_pool.size()
	var ok6: bool = b3.take_bond_offer({"id": r0[0]})
	var r1_now: Array = pools.current_realm_bonds("zhutian", 1)
	_check(ok6 and b3.bond_pool.size() == pool_before and b3.devoured_bonds.has(r0[0])
			and pools.is_cleared_realm_bond(r0[2], b3.path_realm) and not pools.is_cleared_realm_bond(r1_now[0], b3.path_realm),
		"升境后拿到轮海剩下的卡：直接进已吞噬池、不占池位；当前境界（道宫）的卡不算补票卡",
		"补票卡不对（ok %s，池 %d → %d，永久 %s；判定 %s / %s）" % [
			ok6, pool_before, b3.bond_pool.size(), b3.devoured_bonds.has(r0[0]),
			pools.is_cleared_realm_bond(r0[2], b3.path_realm), pools.is_cleared_realm_bond(r1_now[0], b3.path_realm)])
	b3.bond_pool_capacity = b3.bond_pool.size()   # 池满
	var ok_full: bool = b3.take_bond_offer({"id": r0[2]})
	var ok_normal: bool = b3.take_bond_offer({"id": r1_now[1]})
	_check(ok_full and b3.devoured_bonds.has(r0[2]) and not ok_normal and not b3.bond_pool.has(r1_now[1]),
		"池满时：补票卡照拿，当前境界的普通卡被挡下",
		"池满时的处理不对（补票卡 %s，普通卡 %s）" % [ok_full, ok_normal])

	# ── 7. 只有 3 张的境界必须全要；符文 2 张的境界两张都要 ──
	var pr7 := {"xingchenbian": 0}
	var x0: Array = pools.current_realm_bonds("xingchenbian", 0)
	var gp: Array = pools.all_paths().filter(func(p): return str(p.get("id", "")) == "generic_phys")
	var rune0: Array = gp[0].get("realms", [])[0].get("bonds", [])
	_check(x0.size() == 3 and pools.find_devourable([x0[0], x0[1]], pr7) == null
			and pools.find_devourable(x0, pr7) != null
			and rune0.size() == 2 and pools.find_devourable([rune0[0]], {}) == null
			and pools.find_devourable(rune0, {}) != null
			and pools.realm_requirement(2) == 2 and pools.realm_requirement(3) == 3 and pools.realm_requirement(6) == 3,
		"3 张的境界要 3 张、2 张的境界要 2 张（门槛 = min(3, 张数)）",
		"门槛不对（星辰变 2 张可升 %s / 3 张可升 %s；符文 1 张可升 %s；requirement %d/%d/%d）" % [
			pools.find_devourable([x0[0], x0[1]], pr7) != null, pools.find_devourable(x0, pr7) != null,
			pools.find_devourable([rune0[0]], {}) != null,
			pools.realm_requirement(2), pools.realm_requirement(3), pools.realm_requirement(6)])

	# ── 8. 遮天·道宫 6 张里任选 3 张；吞噬只消耗持有的那 3 张 ──
	var pr8 := {"zhutian": 1}
	var pick3: Array = [r1[0], r1[3], r1[5]]
	var dev8: Variant = pools.find_devourable(pick3, pr8)
	_check(dev8 != null and int(dev8.realm_idx) == 1 and (dev8.needed as Array).size() == 3
			and pools.find_devourable([r1[0], r1[3]], pr8) == null,
		"道宫任选 3 张即可吞噬，needed 就是持有的那 3 张；2 张不行",
		"任选规则不对（%s）" % str(dev8))

	# ── 9. 四体系升境所需抽数一致（每体系 9 境 × 3 张 = 27），进度显示分母是门槛 ──
	var costs: Dictionary = {}
	for pid in SYSTEMS:
		var total := 0
		for i in range(pools.path_max_realm(pid)):
			total += pools.realm_requirement(pools.current_realm_bonds(pid, i).size())
		costs[pid] = total
	var prog: Dictionary = pools.cultivation_progress_for([r1[0], r1[3]], "zhutian", 1)
	_check(costs.values().count(27) == 4 and int(prog.get("total_count", 0)) == 3
			and int(prog.get("owned_count", 0)) == 2 and bool(prog.get("has_extra", false)),
		"四体系升境所需抽数都是 27（%s）；进度显示 2/3，并标出有可选卡" % str(costs),
		"抽数或进度显示不对（%s；进度 %s）" % [str(costs), str(prog)])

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
