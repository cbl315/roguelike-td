## combat_stats.gd — Master Damage Pipeline（移植自 balance/td_balance/combat/damage.py）
## 完整管线：ATK×ratio×物法伤×技能倍率×final×元素×暴击×护甲，含真伤拆分/多重射递减。
## 与 Python SSOT 一致（balance 已验证）。
extends RefCounted
class_name CombatStats

# 英雄基础属性（SSOT，对应 GDD §3.1）
const BASE_ATK := 50.0
const BASE_CRIT_RATE := 0.05
const BASE_CRIT_DMG := 1.5
const BASE_ATTACK_SPEED := 1.0
const ARMOR_K := 100.0
const CRIT_RATE_CAP := 1.0
const MULTISHOT_PER_PROJ_DMG_MULT := 0.85   # 每根额外弹的伤害倍率（额外弹只打别的敌人，见 expected_dps）

# 进攻属性
var atk: float = BASE_ATK
var atk_ratio: float = 1.0
var atk_pct_bonus: float = 0.0          # Σ atk% 加成（resolve 时乘 base）
var physical_dmg_pct: float = 0.0
var magic_dmg_pct: float = 0.0
## 三伤害类型（2026-10）：主体系决定弹道类型（星辰变/斗破=magic，遮天/宠魅=physical）
## 物伤%只乘物理弹道，法伤%只乘法术弹道；双抗（Boss Debuff）按类型削，真伤不受影响。
var damage_type: String = "physical"    # "physical" | "magic"
var type_resist_mult: float = 1.0       # Boss Debuff 法术/物理抗性倍率
var skill_mult_pct: float = 0.0
var elemental_pct: float = 0.0
var final_dmg_mults: Array = []          # Array[float]，每条 Π(1+x)
var crit_rate: float = BASE_CRIT_RATE
var crit_dmg: float = BASE_CRIT_DMG
var attack_speed: float = BASE_ATTACK_SPEED
var projectile_count: int = 1
var armor_pen: float = 0.0
var true_dmg_pct: float = 0.0
var chain_extra_bounces: int = 0          # 连锁弹射次数（联动）

# 生存属性
const BASE_MAX_HP := 1000.0
## 英雄自带的节拍回复：波内每 5 秒回复最大生命的 1%（2026-12-14 取代吸血，GDD §14.19）。诅咒「焚天」每 5 秒流失 1%，
## 正好抵掉它；词条「生机核心」再加 1%。回复按最大生命算、不随伤害膨胀——吸血曾是「一下回满」，后期就死不了。
const BASE_REGEN_PCT_PER_5S := 0.01
var hp_pct_bonus: float = 0.0             # Σ hp% 加成（effective_max_hp 时乘 base）
var pet_atk_pct: float = 0.0   # 召唤系加成（宠物组装时读取）
var damage_reduction: float = 0.0         # 减伤（受伤百分比减少；可为负=诅咒「易碎」）
var dmg_taken_mult: float = 0.0           # 受伤倍率（诅咒：受伤 +25% → ×1.25）
var regen_per_5s: float = BASE_REGEN_PCT_PER_5S   # 每 5s 回血（占最大血量比例；含英雄自带的基线）
var heal_on_kill_pct: float = 0.0         # 击杀回血（占最大血量比例）
var core_hp_loss_per_5s: float = 0.0      # 每 5s 流失生命（诅咒「焚天」）
var final_dmg_per_devour: float = 0.0     # 词条「吞噬共鸣」：每个已吞噬境界的最终伤害加成（assemble 时按境数折算）
# 精炼机制（2026-12-17）：吸血 / 闪避
var lifesteal_pct: float = 0.0             # 造成伤害转为生命的比例
var lifesteal_cap_pct_per_sec: float = 0.0 # 每秒吸血上限（占最大生命比例）
var dodge_chance: float = 0.0              # 闪避概率 0..0.75


## 算入 hp_pct 加成后的最大血量
func effective_max_hp() -> float:
	return BASE_MAX_HP * (1.0 + hp_pct_bonus)


func apply_atk_bonus() -> void:
	"""把累积的 atk_pct_bonus 应用到 atk（base × (1+Σ%)）。"""
	atk = BASE_ATK * (1.0 + atk_pct_bonus)


func duplicate() -> CombatStats:
	var c := CombatStats.new()
	c.atk = atk; c.atk_ratio = atk_ratio; c.atk_pct_bonus = atk_pct_bonus
	c.physical_dmg_pct = physical_dmg_pct; c.magic_dmg_pct = magic_dmg_pct
	c.skill_mult_pct = skill_mult_pct; c.elemental_pct = elemental_pct
	c.final_dmg_mults = final_dmg_mults.duplicate()
	c.crit_rate = crit_rate; c.crit_dmg = crit_dmg
	c.attack_speed = attack_speed; c.projectile_count = projectile_count
	c.armor_pen = armor_pen; c.true_dmg_pct = true_dmg_pct
	c.hp_pct_bonus = hp_pct_bonus; c.damage_reduction = damage_reduction; c.dmg_taken_mult = dmg_taken_mult
	c.regen_per_5s = regen_per_5s; c.heal_on_kill_pct = heal_on_kill_pct
	c.core_hp_loss_per_5s = core_hp_loss_per_5s; c.final_dmg_per_devour = final_dmg_per_devour
	c.lifesteal_pct = lifesteal_pct; c.lifesteal_cap_pct_per_sec = lifesteal_cap_pct_per_sec; c.dodge_chance = dodge_chance
	return c


# ── 公式分解（每步独立，便于走查）──

static func mitigation(armor: float) -> float:
	if armor <= 0.0:
		return 0.0
	return armor / (armor + ARMOR_K)


static func defense_mult(armor: float, armor_pen: float) -> float:
	var pen: float = clampf(armor_pen, 0.0, 1.0)
	return maxf(0.0, 1.0 - mitigation(armor) * (1.0 - pen))


static func crit_factor(crit_rate_: float, crit_dmg_: float) -> float:
	var rate: float = clampf(crit_rate_, 0.0, CRIT_RATE_CAP)
	return 1.0 + rate * (crit_dmg_ - 1.0)


static func final_mult(mults: Array) -> float:
	var result := 1.0
	for x in mults:
		result *= (1.0 + float(x))
	return result


## 类型专属增伤乘区：物理弹道吃物伤%，法术弹道吃法伤%
func type_mult() -> float:
	if damage_type == "magic":
		return 1.0 + magic_dmg_pct
	return 1.0 + physical_dmg_pct


func expected_hit_dmg(enemy_armor: float) -> float:
	"""单发期望伤害（三类型：类型增伤 × 护甲 × 双抗；真伤跳过护甲与双抗）。"""
	var cf: float = crit_factor(crit_rate, crit_dmg)
	var dm: float = defense_mult(enemy_armor, armor_pen)
	var fm: float = final_mult(final_dmg_mults)
	var tm: float = type_mult()
	var skill := 1.0 + skill_mult_pct
	var elem := 1.0 + elemental_pct
	var base := atk * atk_ratio
	var pre_def := base * tm * skill * fm * elem * cf
	var after_def := pre_def * dm * type_resist_mult   # 双抗（Boss Debuff）
	if true_dmg_pct > 0.0:
		var tp: float = clampf(true_dmg_pct, 0.0, 1.0)
		# 真伤部分跳过护甲与双抗
		return after_def * (1.0 - tp) + pre_def * tp
	return after_def


## 单发实际伤害（暴击掷骰版，供弹道结算+伤害数字用）。
## 与 expected_hit_dmg 同管线（三类型），唯一差异：暴击期望 → 真实掷骰。
func roll_hit_dmg(enemy_armor: float, rng: RandomNumberGenerator) -> Dictionary:
	var rate: float = clampf(crit_rate, 0.0, CRIT_RATE_CAP)
	var is_crit: bool = rng.randf() < rate
	var cf: float = crit_dmg if is_crit else 1.0
	var dm: float = defense_mult(enemy_armor, armor_pen)
	var fm: float = final_mult(final_dmg_mults)
	var tm: float = type_mult()
	var skill := 1.0 + skill_mult_pct
	var elem := 1.0 + elemental_pct
	var base := atk * atk_ratio
	var pre_def := base * tm * skill * fm * elem * cf
	var after_def := pre_def * dm * type_resist_mult
	if true_dmg_pct > 0.0:
		var tp: float = clampf(true_dmg_pct, 0.0, 1.0)
		var total: float = after_def * (1.0 - tp) + pre_def * tp
		return {"dmg": total, "crit": is_crit}
	return {"dmg": after_def, "crit": is_crit}


func expected_dps(enemy_armor: float) -> float:
	"""期望 DPS（满场）= 单发×攻速×(1 + (n−1)×0.85)：场上的敌人足够多、每根额外弹都有别的目标可打时。
	多重射是纯 AoE（额外弹只打别的敌人，一只怪最多吃一根），单体伤害不随弹数增加，见 single_target_dps。"""
	var n := maxi(1, projectile_count)
	var proj_mult := 1.0 + (n - 1) * MULTISHOT_PER_PROJ_DMG_MULT
	return expected_hit_dmg(enemy_armor) * attack_speed * proj_mult


func single_target_dps(enemy_armor: float) -> float:
	"""单体 DPS = 单发×攻速（周围只有一个怪时只发主弹）。"""
	return expected_hit_dmg(enemy_armor) * attack_speed
