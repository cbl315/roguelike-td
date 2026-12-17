## effect_resolver.gd — 把 effect dict 累加进 CombatStats（与 balance/td_balance/combat_stats.py 的 _apply 同口径）
## 覆盖全部战斗类 key：进攻/暴击/速度/防御。经济/结构类由 BuildState._sum_effect 汇总。
## 两端的 key 集合由 tests/test_effect_keys.gd / balance/tests/test_effect_key_parity.py 对着数据校验。
extends RefCounted
class_name EffectResolver

const CombatStats := preload("res://src/core/combat_stats.gd")


## 把一个 effect dict 累加进 stats（原地修改）。
static func accumulate(stats, effect: Dictionary) -> void:
	for key in effect.keys():
		_apply(stats, key, effect[key])


static func _apply(stats, key: String, val) -> void:
	var v: float = float(val)
	match key:
		# 进攻 → CombatStats
		"atk_pct_delta":
			stats.atk_pct_bonus += v
		"atk_ratio_delta":
			stats.atk_ratio += v   # 技能倍率（累加 delta，默认 atk_ratio=1.0）
		"crit_rate_delta":
			stats.crit_rate += v
		"crit_dmg_delta":
			stats.crit_dmg += v
		"attack_speed_delta":
			stats.attack_speed += v
		"skill_mult_pct_delta":
			stats.skill_mult_pct += v
		"magic_dmg_pct_delta":
			stats.magic_dmg_pct += v
		"physical_dmg_pct_delta":
			stats.physical_dmg_pct += v
		"elemental_dmg_mult", "elemental_pct":
			stats.elemental_pct += v
		"final_dmg_mult":
			stats.final_dmg_mults.append(v)
		"true_dmg_pct_delta":
			stats.true_dmg_pct += v
		"armor_pen_delta":
			stats.armor_pen += v
		"chain_extra_bounces":
			stats.chain_extra_bounces += int(v)
		"all_stats_pct_delta":
			stats.atk_pct_bonus += v
			stats.crit_rate += v * 0.5
		"hp_pct_delta":
			stats.hp_pct_bonus += v
		"pet_atk_pct_delta":
			stats.pet_atk_pct += v   # 召唤系：宠物攻击%（本体不吃，宠物组装读取）
		# 弹数：符文吞噬奖励 projectile_delta（唯一的弹数键；多重射是纯 AoE，额外弹伤害倍率 MULTISHOT_PER_PROJ_DMG_MULT）
		"projectile_delta":
			stats.projectile_count = maxi(1, stats.projectile_count + int(v))
		"per_hit_dmg_mult":
			stats.atk_ratio += v   # 单次伤害 ×(1+v)：与 atk_ratio_delta 同一加法乘区（诅咒「时之刃」）
		"damage_reduction_delta":
			stats.damage_reduction = minf(0.75, stats.damage_reduction + v)   # 封顶 75%（可为负）
		"dmg_taken_mult":
			stats.dmg_taken_mult += v
		"hp_regen_pct_per_5s":
			stats.regen_per_5s += v
		"heal_on_kill_pct":
			stats.heal_on_kill_pct += v
		"core_hp_loss_per_5s":
			stats.core_hp_loss_per_5s += v
		"lifesteal_pct":
			stats.lifesteal_pct += v
		"lifesteal_cap_pct_per_sec":
			stats.lifesteal_cap_pct_per_sec += v
		"dodge_chance":
			stats.dodge_chance = minf(0.75, maxf(0.0, stats.dodge_chance + v))
		"final_dmg_per_devour":
			stats.final_dmg_per_devour += v   # 词条「吞噬共鸣」：BuildState.assemble_stats 按已吞噬境数折算进 final 乘区
		# 其余 key 不进 CombatStats：经济/结构类由 BuildState._sum_effect 汇总
		# （gold_mult/gold_gain_mult/double_gold_chance/bond_draw_cost_delta/draw_cost_mult/
		#   equip_upgrade_cost_delta/bond_pool_capacity_delta/per_bond_effect_mult/
		#   synergy_effect_mult/legendary_draw_chance_mult/reroll_cap_delta/gold_lump）
		_:
			pass


## 效果数值整体缩放（词条「断舍离」每羁绊 +30% / 「联动增幅」+20% 用）：
## 数值型字段 ×mult，非数值原样返回。
static func scaled(effect: Dictionary, mult: float) -> Dictionary:
	if effect.is_empty() or is_equal_approx(mult, 1.0):
		return effect
	var out: Dictionary = {}
	for key in effect.keys():
		var v = effect[key]
		if v is int or v is float:
			out[key] = float(v) * mult
		else:
			out[key] = v
	return out


## 从 effect 列表批量累加。
static func accumulate_all(stats, effects: Array) -> void:
	for e in effects:
		if e is Dictionary:
			accumulate(stats, e)
