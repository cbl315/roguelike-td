## test_synergy.gd — 客户端联动引擎测试（Godot headless 可跑）
## 用法: godot --headless --path client -s tests/test_synergy.gd
##
## 注意：技能系统已重构。联动现在统一走 bond_devoured_set（修满体系），
## 不再有 skill_owned / skill_tag 条件；九秘已改为羁绊（zt_jm_*）。
extends SceneTree

const NumFmt := preload("res://src/core/num_fmt.gd")

const _ZHUTIAN_DEVOURED := [
	"zt_lunhai_daojing", "zt_lunhai_kuhai", "zt_lunhai_mingquan", "zt_lunhai_shenqiao",
	"zt_daogong_heart", "zt_daogong_liver", "zt_daogong_spleen", "zt_daogong_lung", "zt_daogong_kidney",
	"zt_siji_left_arm", "zt_siji_right_arm", "zt_siji_left_leg", "zt_siji_right_leg",
	"zt_hualong_spine_1", "zt_hualong_spine_2", "zt_hualong_spine_3",
	"zt_xiantai_zhandao", "zt_xiantai_saint", "zt_xiantai_dasheng",
	"zt_zhundi_tribulation", "zt_zhundi_curse_break",
	"zt_dadi_dao", "zt_dadi_cauldron", "zt_dadi_busiyao", "zt_dadi_diershi", "zt_dadi_xianlu",
	"zt_hongchen_nihuo", "zt_hongchen_zikhan", "zt_hongchen_jiqu", "zt_hongchen_xian",
	"zt_tiandi_wandao", "zt_tiandi_quan", "zt_tiandi_duduan", "zt_tiandi",
	# 九秘羁绊（zt_jm_*）也算遮天体系的羁绊
	"zt_jm_jie", "zt_jm_dou", "zt_jm_xing", "zt_jm_bing", "zt_jm_zu", "zt_jm_qian", "zt_jm_lin", "zt_jm_zhe", "zt_jm_shu",
]


func _init():
	print("========================================")
	print("  客户端联动引擎测试")
	print("========================================")

	# 用 load 显式加载，避免 -s 模式下类解析问题
	var BuildStateScript: Resource = load("res://src/systems/build_state.gd")
	var RoguePoolsScript: Resource = load("res://src/core/rogue_pools.gd")

	var rng := RandomNumberGenerator.new()
	rng.randomize()
	var pools: Object = RoguePoolsScript.new(rng)
	var build: Object = BuildStateScript.new()
	build.setup(pools, rng)

	var passed := 0
	var failed := 0

	# ── 测试 1：未修满体系 → 联动不触发 ──
	print("\n[测试1] 未修满体系 → 无联动")
	build.path_realm = {"zhutian": 3}   # 只修完 3 境，未修满（共 9 境）
	build.bond_pool = []
	build.devoured_bonds = _ZHUTIAN_DEVOURED.slice(0, 10)
	build.assemble_stats()
	if build.active_synergies.is_empty():
		print("  ✅ PASS: 无联动触发")
		passed += 1
	else:
		print("  ❌ FAIL: 不该有联动，但有 %d 条" % build.active_synergies.size())
		failed += 1

	# ── 测试 2：修满遮天 → 天帝之拳（单修只亮这一条）；九秘合一要符文·战魂 ≥2 境 ──
	print("\n[测试2] 修满遮天 → 天帝之拳；九秘/雷罚需符文·战魂 ≥2 境")
	build.path_realm = {"zhutian": 9}   # 9 境全满 = bond_devoured_set:zhutian 成立
	build.bond_pool = []
	build.devoured_bonds = _ZHUTIAN_DEVOURED.duplicate()
	var stats2: Object = build.assemble_stats()
	if _has_synergy(build, "zhutian_emperor_fist") and not _has_synergy(build, "zhutian_nine_secrets") \
			and not _has_synergy(build, "emperor_thunder_judgment"):
		print("  ✅ PASS: 天帝之拳触发（单修不再白拿九秘/雷罚）, final_mult=%.2f" % _final_mult(stats2))
		passed += 1
	else:
		_print_active(build)
		print("  ❌ FAIL: 单修联动不对（应只有天帝之拳）")
		failed += 1
	# 反向断言：符文·战魂没修到 2 境时，「天帝雷罚」不该触发
	# （2026-12-13 起它的条件是「遮天修满 + 战魂 ≥2 境」的固定搭配；此前是持有词条「联动增幅」）
	if _has_synergy(build, "emperor_thunder_judgment"):
		print("  ❌ FAIL: 战魂没修却触发了天帝雷罚")
		failed += 1
	else:
		print("  ✅ PASS: 战魂没修 → 天帝雷罚不触发")

	# ── 测试 3：修满遮天 + 符文·战魂 ≥2 境 → 天帝雷罚（固定搭配，不看词条）──
	print("\n[测试3] 修满遮天 + 符文·战魂 ≥2 境 → 天帝雷罚 (final +200%)")
	build.bond_pool = []
	build.devoured_bonds = _ZHUTIAN_DEVOURED.duplicate()
	build.path_realm = {"zhutian": 9, "generic_phys": 1}
	build.assemble_stats()
	var ok3a: bool = not _has_synergy(build, "emperor_thunder_judgment")   # 战魂才 1 境：不触发
	# 真的选上「联动增幅」（走里程碑选词条的正式入口，数据里的那一条）：它不再点亮任何联动
	var amp3: Dictionary = _data_affix(pools, "synergy_amp")
	if not amp3.is_empty():
		build.take_milestone_affix(amp3)
	build.path_realm = {"zhutian": 9}
	build.assemble_stats()
	var ok3b: bool = not _has_synergy(build, "emperor_thunder_judgment")   # 只有词条、没有战魂：不触发
	build.path_realm = {"zhutian": 9, "generic_phys": 2}
	var stats3: Object = build.assemble_stats()
	if ok3a and ok3b and not amp3.is_empty() and _has_synergy(build, "emperor_thunder_judgment"):
		print("  ✅ PASS: 战魂 1 境不触发 / 只有词条不触发 / 战魂 2 境触发, final_mult=%.2f" % _final_mult(stats3))
		passed += 1
	else:
		_print_active(build)
		print("  ❌ FAIL: 天帝雷罚触发不对（1 境不触发 %s / 只有词条不触发 %s / 数据里有联动增幅 %s）" % [
			ok3a, ok3b, not amp3.is_empty()])
		failed += 1

	# ── 测试 4：Bug回归 — 吞噬后联动仍触发（不丢失）──
	print("\n[测试4] Bug回归: 吞噬后联动仍触发")
	build.path_realm = {"zhutian": 9}
	build.bond_pool = []  # 全部吞噬了，池为空
	build.devoured_bonds = _ZHUTIAN_DEVOURED.duplicate()
	var stats4: Object = build.assemble_stats()
	if _has_synergy(build, "zhutian_emperor_fist"):
		print("  ✅ PASS: 联动在吞噬后仍触发")
		passed += 1
	else:
		print("  ❌ FAIL: 吞噬后联动丢失")
		failed += 1

	# ── 测试 5：Bug回归 — 无体系修满时无联动触发 ──
	print("\n[测试5] Bug回归: 无体系修满时无联动触发")
	build.path_realm = {}
	build.bond_pool = ["zt_saint_body"]
	build.devoured_bonds = []
	build.assemble_stats()
	if build.active_synergies.is_empty():
		print("  ✅ PASS: 无体系修满时无联动触发")
		passed += 1
	else:
		_print_active(build)
		print("  ❌ FAIL: 不该有联动触发")
		failed += 1

	# ── 测试 6：「黑洞·吞噬万物」本体系联动：星辰变修满 + 符文·奥术 ≥2 境 ──
	# （原条件 equipment_affix: magic_amp——词条池里不存在，永不可达；2026-12 改为本体系联动）
	print("\n[测试6] 黑洞·吞噬万物：星辰变修满 + 奥术已吞噬 2 境")
	build.equip_affixes = []
	build.bond_pool = []
	build.devoured_bonds = []
	build.path_realm = {"xingchenbian": pools.path_max_realm("xingchenbian")}
	build.assemble_stats()
	var ok6a: bool = not _has_synergy(build, "xingchenbian_blackhole")
	build.path_realm["generic_magic"] = 1
	build.assemble_stats()
	var ok6b: bool = not _has_synergy(build, "xingchenbian_blackhole")
	build.path_realm["generic_magic"] = 2
	build.assemble_stats()
	var ok6c: bool = _has_synergy(build, "xingchenbian_blackhole")
	if ok6a and ok6b and ok6c:
		print("  ✅ PASS: 0 境/1 境不触发，2 境触发")
		passed += 1
	else:
		_print_active(build)
		print("  ❌ FAIL: 无奥术=%s 1境=%s 2境=%s" % [ok6a, ok6b, ok6c])
		failed += 1

	# ── 测试 7：「紫帝降临」本体系联动：宠魅修满 + 符文·灵契 ≥2 境 ──
	print("\n[测试7] 紫帝降临：宠魅修满 + 灵契已吞噬 2 境")
	build.path_realm = {"chongmei": pools.path_max_realm("chongmei")}
	build.assemble_stats()
	var ok7a: bool = not _has_synergy(build, "chongmei_zidi")
	build.path_realm["generic_summon"] = 2
	build.assemble_stats()
	var ok7b: bool = _has_synergy(build, "chongmei_zidi")
	if ok7a and ok7b:
		print("  ✅ PASS: 无灵契不触发，灵契 2 境触发")
		passed += 1
	else:
		_print_active(build)
		print("  ❌ FAIL: 无灵契=%s 2境=%s" % [ok7a, ok7b])
		failed += 1

	# ── 测试 8：可达性守卫——联动条件引用的词条/体系必须真实存在 ──
	print("\n[测试8] 可达性守卫：条件引用的词条与体系必须存在")
	var affix_ids: Dictionary = {}
	for a in pools._equip_affixes:
		affix_ids[str(a.get("id", ""))] = true
	var path_ids: Dictionary = {}
	for p in pools._paths:
		path_ids[str(p.get("id", ""))] = true
	var bad_refs: Array = []
	for syn in build.synergy_engine._synergies:
		var sid: String = str(syn.get("id", "?"))
		for cond in syn.get("trigger", {}).get("all", []):
			for key in cond.keys():
				var raw: Variant = cond[key]
				if key == "equipment_affix" or key == "affix_owned":
					if not affix_ids.has(str(raw)):
						bad_refs.append("%s.%s=%s（词条池里没有）" % [sid, key, raw])
				elif key == "bond_devoured_set":
					if not path_ids.has(str(raw)):
						bad_refs.append("%s.%s=%s（体系不存在）" % [sid, key, raw])
				elif key == "path_realm" and raw is Dictionary:
					for pid in raw.keys():
						if not path_ids.has(str(pid)):
							bad_refs.append("%s.path_realm=%s（体系不存在）" % [sid, pid])
	if bad_refs.is_empty():
		print("  ✅ PASS: 所有联动条件引用的词条/体系均存在")
		passed += 1
	else:
		print("  ❌ FAIL: %s" % [bad_refs])
		failed += 1

	# ── 测试 9：联动图鉴（2026-12-12 联动 v1）——全部联动的触发进度 ──
	print("\n[测试9] progress()：全部联动 + 条件进度（角色面板用）")
	var fresh9: Object = BuildStateScript.new()
	fresh9.setup(pools, rng)
	fresh9.path_realm = {"zhutian": 4}
	var entries: Array = fresh9.synergy_engine.progress(fresh9, pools)
	var ok9: bool = entries.size() == 11
	for entry in entries:
		var conds: Array = entry["conditions"]
		ok9 = ok9 and not conds.is_empty() and not str(entry["conditions"][0]["text"]).is_empty()
		# active 的判定与 active() 一致；active 的联动所有条件都 met
		ok9 = ok9 and bool(entry["active"]) == _id_in(fresh9.synergy_engine.active(fresh9, pools), str(entry["id"]))
		for c in conds:
			if bool(entry["active"]):
				ok9 = ok9 and bool(c["met"])
	if ok9:
		var fist: Dictionary = _entry(entries, "zhutian_emperor_fist")
		print("  ✅ PASS: 11 条都有进度文字；例：%s — %s" % [fist["name"], fist["conditions"][0]["text"]])
		passed += 1
	else:
		print("  ❌ FAIL: 图鉴条目数 %d / 字段不全" % entries.size())
		failed += 1

	# ── 测试 10：输出对照——叠联动 vs 不叠（HUD 演出卡 / 常驻条写「输出 A → B」）──
	print("\n[测试10] synergy_output_report()：联动合计的输出提升")
	var b10: Object = BuildStateScript.new()
	b10.setup(pools, rng)
	b10.path_realm = {"zhutian": 9}
	b10.devoured_bonds = _ZHUTIAN_DEVOURED.duplicate()
	var none10: Dictionary = b10.synergy_output_report()   # 还没 assemble_stats → active_synergies 为空
	b10.assemble_stats()
	var rep10: Dictionary = b10.synergy_output_report()
	var with10: Object = b10.assemble_stats(true)
	var without10: Object = b10.assemble_stats(false)
	var ok10: bool = float(none10["bonus"]) == 0.0 and float(rep10["after"]) > float(rep10["before"]) \
		and float(rep10["bonus"]) > 0.0 and _final_mult(without10) < _final_mult(with10)
	if ok10:
		print("  ✅ PASS: 没联动 = 0；天帝之拳 + 九秘合一 → 输出 %s → %s（+%.0f%%）" % [
			NumFmt.short(float(rep10["before"])), NumFmt.short(float(rep10["after"])), float(rep10["bonus"]) * 100.0])
		passed += 1
	else:
		print("  ❌ FAIL: report=%s" % str(rep10))
		failed += 1

	# ── 测试 11：大厅卡片预览——选这张会立刻触发哪些联动 ──
	print("\n[测试11] synergy_preview()：卡片徽标「选此触发联动」")
	var b11: Object = BuildStateScript.new()
	b11.setup(pools, rng)
	var last_realm: Array = pools.current_realm_bonds("zhutian", 8)
	var earlier: Array = pools.all_bonds_in_path("zhutian").filter(func(b: String) -> bool: return not last_realm.has(b))
	b11.path_realm = {"zhutian": 8}   # 只差最后一境
	b11.devoured_bonds = earlier
	b11.bond_pool = last_realm.slice(0, last_realm.size() - 1)   # 这一境只差最后一张
	var final_bond: String = str(last_realm[last_realm.size() - 1])
	var ids11: Array = _ids(b11.synergy_preview(final_bond))
	var ok11a: bool = ids11.has("zhutian_emperor_fist") and not ids11.has("zhutian_nine_secrets") and not ids11.has("emperor_thunder_judgment")
	# 符文·战魂修到 2 境之后：九秘 / 雷罚一起亮（多修才有）
	b11.path_realm["generic_phys"] = 2
	var ids11b: Array = _ids(b11.synergy_preview(final_bond))
	var ok11b: bool = ids11b.has("emperor_thunder_judgment") and ids11b.has("zhutian_nine_secrets")
	# 不在当前境界里的卡 / 还差两境时：不会触发
	var ok11c: bool = b11.synergy_preview(str(earlier[0])).is_empty()
	b11.path_realm = {"zhutian": 7}
	var ok11d: bool = b11.synergy_preview(final_bond).is_empty()
	if ok11a and ok11b and ok11c and ok11d:
		print("  ✅ PASS: 最后一境差一张 → 预览出 %s；战魂修到 2 境再加九秘/雷罚；其余情况不预览" % str(ids11))
		passed += 1
	else:
		print("  ❌ FAIL: 预览=%s / 带战魂=%s / 已吞噬的卡=%s / 还差两境=%s" % [str(ids11), ok11b, ok11c, ok11d])
		failed += 1

	# ── 测试 12：重入守卫——synergy_triggered 的处理方里再调 assemble_stats 不会重复发信号 ──
	print("\n[测试12] 首次生效信号每条只发一次（处理方里重入 assemble_stats 也不重复）")
	var b12: Object = BuildStateScript.new()
	b12.setup(pools, rng)
	var fired: Array = []
	b12.synergy_triggered.connect(func(syn: Dictionary) -> void:
		fired.append(str(syn.get("id", "")))
		b12.synergy_output_report())   # game_manager 的处理方就是这么干的
	b12.path_realm = {"zhutian": 9, "generic_phys": 2}   # 单修 + 战魂 2 境：天帝之拳 / 雷罚 / 九秘一起亮
	b12.devoured_bonds = _ZHUTIAN_DEVOURED.duplicate()
	b12.assemble_stats()
	b12.assemble_stats()
	# 顺序也要是数据里的自然顺序：处理方重入 assemble_stats 不能把后面的联动提前认领（演出卡按这个顺序列）
	if fired == ["zhutian_emperor_fist", "emperor_thunder_judgment", "zhutian_nine_secrets"]:
		print("  ✅ PASS: 三条联动各发一次、按数据顺序（%s），再组装不重复" % str(fired))
		passed += 1
	else:
		print("  ❌ FAIL: 发了 %s，期望 [zhutian_emperor_fist, emperor_thunder_judgment, zhutian_nine_secrets]" % str(fired))
		failed += 1

	# ── 测试 13：四条 EX 挂在「体系 + 符文」上，不需要词条；联动增幅只放大联动效果（2026-12-13）──
	# 此前这四条要持有「联动增幅」才触发（满配上 ×85，而那条词条只是随机三选一里的一条）。
	# 模拟端同一份数据的读数见 balance/tests/test_synergy_engine.py、test_equipment_affixes.py。
	print("\n[测试13] 满配（四体系 + 三条符文修满）→ 11 条联动全亮；联动增幅只放大联动效果")
	var b13: Object = BuildStateScript.new()
	b13.setup(pools, rng)
	var all_bonds13: Array = []
	for bond in pools._bonds:
		if not (bond.get("effect", {}) as Dictionary).is_empty():
			all_bonds13.append(str(bond.get("id", "")))
	b13.devoured_bonds = all_bonds13
	var realms13: Dictionary = {}
	for p in pools._paths:
		realms13[str(p.get("id", ""))] = pools.path_max_realm(str(p.get("id", "")))
	b13.path_realm = realms13
	b13.third_pet_id = "dragon"
	var without13: Object = b13.assemble_stats(true, false)
	var ids13: Array = _ids(b13.active_synergies)
	ids13.sort()
	var want13: Array = ["chongmei_evolution", "chongmei_half_demon", "chongmei_zidi", "doupo_yandi",
		"doupo_yaolao_legacy", "emperor_thunder_judgment", "xingchenbian_blackhole", "xingchenbian_star",
		"xingchenbian_universe", "zhutian_emperor_fist", "zhutian_nine_secrets"]
	# 带上联动增幅（数据里的那一条；2026-12-14 起 +10%）：联动的条数不变；
	# 每条联动自己的最终伤害那一项 ×(1 + 增幅)，最终乘区按这个算
	var amp13: Dictionary = _data_affix(pools, "synergy_amp")
	var amp_mult13: float = 1.0 + float((amp13.get("effect", {}) as Dictionary).get("synergy_effect_mult", 0.0))
	var expected13 := 1.0
	for syn in b13.active_synergies:
		var eff: Dictionary = syn.get("effect", {})
		if eff.has("final_dmg_mult"):
			var x: float = float(eff["final_dmg_mult"])
			expected13 *= (1.0 + amp_mult13 * x) / (1.0 + x)
	b13.take_milestone_affix(amp13)
	var with13: Object = b13.assemble_stats(true, false)
	var ratio13: float = _final_mult(with13) / _final_mult(without13)
	if not amp13.is_empty() and ids13 == want13 and b13.active_synergies.size() == ids13.size() \
			and absf(ratio13 - expected13) < 1e-6:
		print("  ✅ PASS: %d 条联动全亮；带联动增幅（+%.0f%%）还是 %d 条，最终乘区 ×%.2f（= 各条联动的最终伤害项 ×%.1f）" % [
			ids13.size(), (amp_mult13 - 1.0) * 100.0, b13.active_synergies.size(), ratio13, amp_mult13])
		passed += 1
	else:
		_print_active(b13)
		print("  ❌ FAIL: 联动 %d 条 / 带词条后 %d 条；最终乘区 ×%.2f（期望 ×%.2f）" % [
			ids13.size(), b13.active_synergies.size(), ratio13, expected13])
		failed += 1

	# ── 总结 ──
	print("\n========================================")
	print("  结果: %d passed, %d failed" % [passed, failed])
	if failed == 0:
		print("  🎉 全部通过！")
	else:
		print("  ⚠️ 有 %d 个失败" % failed)
	print("========================================")
	quit(1 if failed > 0 else 0)


func _ids(syns: Array) -> Array:
	var out: Array = []
	for syn in syns:
		out.append(str(syn.get("id", "")))
	return out


func _id_in(syns: Array, sid: String) -> bool:
	return _ids(syns).has(sid)


## 装备词条池里的一条（equipment.json 的原样数据）：测试里选词条用数据里的那一条，不在这里手写数值
func _data_affix(pools: Object, aid: String) -> Dictionary:
	for a in pools._equip_affixes:
		if str(a.get("id", "")) == aid:
			return a
	return {}


func _entry(entries: Array, sid: String) -> Dictionary:
	for entry in entries:
		if str(entry["id"]) == sid:
			return entry
	return {}


func _has_synergy(build: Object, sid: String) -> bool:
	for syn in build.active_synergies:
		if syn.get("id") == sid:
			return true
	return false


func _final_mult(stats: Object) -> float:
	var result := 1.0
	for x in stats.final_dmg_mults:
		result *= (1.0 + float(x))
	return result


func _print_active(build: Object) -> void:
	var ids: Array = []
	for syn in build.active_synergies:
		ids.append(syn.get("id"))
	print("  (已触发: %s)" % str(ids))
