## test_synergy.gd — 客户端联动引擎测试（Godot headless 可跑）
## 用法: godot --headless --path client -s tests/test_synergy.gd
##
## 注意：技能系统已重构。联动现在统一走 bond_devoured_set（修满体系），
## 不再有 skill_owned / skill_tag 条件；九秘已改为羁绊（zt_jm_*）。
extends SceneTree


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

	# ── 测试 2：修满遮天 → 天帝之拳 / 九秘合一 ──
	print("\n[测试2] 修满遮天 → 天帝之拳 (final_dmg_mult) / 九秘合一")
	build.path_realm = {"zhutian": 9}   # 9 境全满 = bond_devoured_set:zhutian 成立
	build.bond_pool = []
	build.devoured_bonds = _ZHUTIAN_DEVOURED.duplicate()
	var stats2: Object = build.assemble_stats()
	if _has_synergy(build, "zhutian_emperor_fist") and _has_synergy(build, "zhutian_nine_secrets"):
		print("  ✅ PASS: 天帝之拳 + 九秘合一触发, final_mult=%.2f" % _final_mult(stats2))
		passed += 1
	else:
		_print_active(build)
		print("  ❌ FAIL: 联动未触发")
		failed += 1
	# 反向断言：没选「联动增幅」时，组合联动「天帝雷罚」不该触发
	# （旧实现 _has_affix 恒为 true → 无需词条即可白拿；2026-12 改为按已选词条精确判断）
	if _has_synergy(build, "emperor_thunder_judgment"):
		print("  ❌ FAIL: 未选「联动增幅」却触发了天帝雷罚")
		failed += 1
	else:
		print("  ✅ PASS: 无「联动增幅」→ 天帝雷罚不触发")

	# ── 测试 3：修满遮天 + 装备词条 → 天帝雷罚 ──
	print("\n[测试3] 修满遮天 + 装备词条(synergy_amp) → 天帝雷罚 (final +200%)")
	build.path_realm = {"zhutian": 9}
	build.bond_pool = []
	build.devoured_bonds = _ZHUTIAN_DEVOURED.duplicate()
	# 真的选上「联动增幅」（走里程碑选词条的正式入口）
	build.take_milestone_affix({"id": "synergy_amp", "name": "联动增幅", "polarity": "positive",
		"effect": {"synergy_effect_mult": 0.20}})
	var stats3: Object = build.assemble_stats()
	if _has_synergy(build, "emperor_thunder_judgment"):
		print("  ✅ PASS: 天帝雷罚触发, final_mult=%.2f" % _final_mult(stats3))
		passed += 1
	else:
		_print_active(build)
		print("  ❌ FAIL: 天帝雷罚未触发")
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

	# ── 总结 ──
	print("\n========================================")
	print("  结果: %d passed, %d failed" % [passed, failed])
	if failed == 0:
		print("  🎉 全部通过！")
	else:
		print("  ⚠️ 有 %d 个失败" % failed)
	print("========================================")
	quit(1 if failed > 0 else 0)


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
