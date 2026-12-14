## boss_debuffs.gd — Boss Debuff 系统（GDD §12，Balatro 式规则破坏）。
## 每局从池中抽 3 个 debuff 绑定到 Boss 波（10/20/30），Boss 波内生效、波结束自动恢复。
## 三原则：可见性（波前横幅预告）/ 应变性（削弱一方面逼多元构筑）/ 痛但不致命（减免非失效）。
##
## 效果挂接（17 个全部进池）：
##   CombatStats×4   暴伤/暴率/穿甲/弹数 → modify_stats()（波内每次 assemble 后叠加）
##   乘区×1          羁绊压制 → modify_stats() 塞 final_dmg_mults
##   经济×1          贪婪之噬 → modify_gold()
##   敌人×4          急行/不灭/回春/不动如山 → modify_enemy()
##   惩罚×3          镜面之甲/反噬之力/禁疗之印 → mirror_drain()/extra_core_loss()/healing_mult()
##   抽取×1          封印之手 → reroll_cap_delta()
##   大招×1          大招禁制 → ult_energy_mult()（game_manager._gain_ult）
extends RefCounted
class_name BossDebuffs

const DATA_PATH := "res://data/boss_debuffs.json"

## 依赖系统未落地、暂不进入抽取池的效果 key。现为空：
##   immune_cc（不动如山）2026-12-06 起启用——客户端已有受击僵直 / 击退 / 善恶花王减速，
##   Boss 波内全部敌人免疫这些控制（Enemy.cc_immune）。此前以"无控制技能"为由过滤，理由早已过期；
##   magic/physical_dmg_taken_mult 已随三伤害类型轮启用（2026-10）；
##   ult_energy_mult 已随大招系统启用（2026-12-06）。
const _UNSUPPORTED_KEYS: Array = []

var _pool: Array = []            # 可抽取的 boss debuff 定义（过滤后）
var _picked: Array = []          # 本局抽中的 3 个（顺序=波次顺序）
var _identities: Array = []      # Boss 本体身份（立绘顺序：blind_eye / regen_core / immortal_body）
var _boss_waves: Array = [10, 20, 30]
var _active_idx: int = -1        # 当前生效的 _picked 下标（-1 = 非 Boss 波）


func setup(rng: RandomNumberGenerator) -> void:
	_load_pool()
	_pick_three(rng)


func _load_pool() -> void:
	_pool.clear()   # setup 可能被重复调用（单测 / 重开一局）：不清会把池子越叠越多
	var f := FileAccess.open(DATA_PATH, FileAccess.READ)
	if f == null:
		push_error("boss_debuffs: 无法读取 %s" % DATA_PATH)
		return
	var parsed: Variant = JSON.parse_string(f.get_as_text())
	f.close()
	if parsed is Dictionary:
		_boss_waves = parsed.get("main_quest", {}).get("boss_waves", [10, 20, 30])
		_identities = parsed.get("boss_identities", [])
		for b in parsed.get("bosses", []):
			var keys: Dictionary = b.get("debuff", {})
			# 过滤依赖缺失系统的（含任一 unsupported key 则整条不进池）
			var supported := true
			for k in keys:
				if k in _UNSUPPORTED_KEYS:
					supported = false
					break
			if supported:
				_pool.append(b)


## 每局抽 3 个（顺序随机 = 出场顺序随机，天然由抽序决定）
func _pick_three(rng: RandomNumberGenerator) -> void:
	_picked.clear()
	var shuffled := _pool.duplicate()
	shuffled.shuffle()
	var count: int = mini(3, shuffled.size())
	for i in count:
		_picked.append(shuffled[i])


# ── 波次生命周期（game_manager 调用）──

## 波次开始：若是 Boss 波则激活对应 debuff，返回 debuff（非 Boss 波返回 null）
func on_wave_started(wave: int) -> Dictionary:
	_active_idx = -1
	for i in _picked.size():
		if int(_boss_waves[i]) == wave:
			_active_idx = i
			return _picked[i]
	return {}

## 波次结束：清除激活（属性类效果随下次 assemble_stats 自然恢复）
func on_wave_finished() -> void:
	_active_idx = -1


## Boss 本体名字（按立绘下标 wave % 3；与 SpriteAtlas.get_boss_enemy_tex 的贴图顺序一致）。
## Boss 波的 debuff 是随机抽的，和 Boss 身份无关——名字不再拿 debuff 名代替。
func boss_name_for_wave(wave: int) -> String:
	if _identities.is_empty():
		return "BOSS"
	var it: Dictionary = _identities[absi(wave) % _identities.size()]
	return str(it.get("name", "BOSS"))


func active() -> Dictionary:
	if _active_idx >= 0 and _active_idx < _picked.size():
		return _picked[_active_idx]
	return {}

func is_active() -> bool:
	return not active().is_empty()


## 下一个 Boss 波的预告信息（当前 wave 之后）。无则返回 {}
func next_boss(wave: int) -> Dictionary:
	for i in _picked.size():
		var bw: int = int(_boss_waves[i])
		if bw > wave:
			var slot: Dictionary = _picked[i]
			return {
				"wave": bw,
				"idx": i,
				"name": slot.get("name", "（已消除）"),
				"id": slot.get("id", ""),
				"desc": slot.get("desc", ""),   # 效果说明（HUD 预告条 / Boss 波常驻）
				"removed": slot.is_empty(),
			}
	return {}


# ── 应对道具（GDD §13：换/删，波间大厅操作即将到来的 debuff）──

## 换：重抽该槽位（不排除更糟的，赌博定位）。返回新 debuff。
## 不会换回同一个（GDD §13：换"一个新的"）——原先是全池随机，1/16 的概率花 40 金原地不动。
func reroll_slot(idx: int, rng: RandomNumberGenerator) -> Dictionary:
	if _pool.is_empty() or idx < 0 or idx >= _picked.size():
		return {}
	var old_id: String = str(_picked[idx].get("id", ""))
	var candidates: Array = _pool.filter(func(d: Dictionary) -> bool: return str(d.get("id", "")) != old_id)
	if candidates.is_empty():
		candidates = _pool   # 池里只有它一个：只能换回自己
	var new_deb: Dictionary = candidates[rng.randi() % candidates.size()]
	_picked[idx] = new_deb
	return new_deb


## 删：该槽位 debuff 完全失效（Boss 波无 debuff）。不可逆。
func remove_slot(idx: int) -> void:
	if idx >= 0 and idx < _picked.size():
		_picked[idx] = {}


# ── 效果应用（Boss 波内 game_manager/spawner 调用，非 Boss 波全部空操作）──

func _d(key: String, default: Variant = null) -> Variant:
	var deb: Dictionary = active()
	if deb.is_empty():
		return default
	return deb.get("debuff", {}).get(key, default)


## 属性类：叠加到 CombatStats（暴伤/暴率/穿甲/弹数/羁绊压制乘区/双抗）
## modify_stats 每波开始调一次（game_manager._start_next_wave / 大厅确认后各一次），叠在 assemble_stats 的结果上。
func modify_stats(stats: CombatStats) -> void:
	if not is_active():
		return
	var cd: float = _d("crit_dmg_mult_delta", 0.0)
	if cd != 0.0:
		stats.crit_dmg = maxf(1.0, stats.crit_dmg + cd)
	var cr: float = _d("crit_rate_delta", 0.0)
	if cr != 0.0:
		stats.crit_rate = maxf(0.0, stats.crit_rate + cr)
	var ap: float = _d("armor_pen_mult_delta", 0.0)
	if ap != 0.0:
		stats.armor_pen = maxf(0.0, stats.armor_pen + ap)
	var pj: int = _d("projectile_delta", 0)
	if pj != 0:
		stats.projectile_count = maxi(1, stats.projectile_count + pj)
	# 单发之咒（2026-12-13 加强）：弹数乘以倍率，向下取整，至少保留 1 发。多重射是纯 AoE——只削清场，不碰单体伤害
	var pm: float = _d("projectile_mult", 1.0)
	if pm != 1.0:
		stats.projectile_count = maxi(1, floori(stats.projectile_count * pm))
	var be: float = _d("bond_effect_mult_delta", 0.0)
	if be != 0.0:
		# 羁绊压制：造成的伤害 ×(1 + x)。final_dmg_mults 每一条是「+x」增量（CombatStats.final_mult 做 Π(1+x)），
		# 所以原样塞 -0.3。回归（2026-12-13）：原先塞的是 1.0 + be（= 0.7），算出来是 ×1.7——Boss 波里反而 +70% 增伤。
		stats.final_dmg_mults.append(be)
	# 三伤害类型双抗：法术抗性削法术弹道，物理抗性削物理弹道（真伤不受影响）
	if stats.damage_type == "magic":
		var mr: float = _d("magic_dmg_taken_mult", 0.0)
		if mr > 0.0:
			stats.type_resist_mult = mr
	else:
		var pr: float = _d("physical_dmg_taken_mult", 0.0)
		if pr > 0.0:
			stats.type_resist_mult = pr


## 经济类：贪婪之噬（Boss 波内击杀金币）
func modify_gold(reward: float) -> float:
	var g: float = _d("gold_gain_mult_delta", 0.0)
	if g == 0.0:
		return reward
	return reward * (1.0 + g)


## 敌人类：急行之令（全怪移速）/ 不灭之躯（Boss 血量）/ 回春之核（Boss 回血）/ 不动如山（全怪免疫控制）
func modify_enemy(enemy: Enemy, is_boss: bool) -> void:
	if not is_active():
		return
	if _d("immune_cc", false):
		enemy.cc_immune = true   # 不动如山：Boss 召唤物、分裂 mini 同样生效（都经过这里）
	var sp: float = _d("enemy_speed_mult", 0.0)
	if sp > 0.0:
		enemy.move_speed *= sp
	if is_boss:
		var hm: float = _d("boss_hp_mult", 0.0)
		if hm > 0.0:
			enemy.max_hp *= hm
			enemy.current_hp = enemy.max_hp
		var rg: float = _d("boss_regen_pct_per_5s", 0.0)
		if rg > 0.0:
			enemy.regen_pct_per_5s = rg


## 镜面之甲（2026-12-06 重做）：每次弹道命中扣英雄最大生命的 reflect_hp_pct_per_hit，
## 任意 MIRROR_WINDOW 秒内合计不超过 reflect_hp_pct_per_sec。
## 旧实现是"命中伤害 × 20%"且无视无敌帧——伤害随构筑指数涨而血量不涨，中后期构筑在 Boss 波
## 开打几秒内就被自己打死（越强死得越快）。现在与伤害量脱钩，只跟命中次数有关（克制高频 / 多重射）。
const MIRROR_WINDOW := 1.0


## 本次弹道命中应扣的血量。window 是最近 MIRROR_WINDOW 秒内的 [[时刻, 已扣], …]，会原地修剪；
## 返回值 > 0 时由调用方把 [now, 返回值] 记进 window。cap_per_sec ≤ 0 = 不设上限。
## 纯逻辑（headless 可测，模拟端 wave_sim.mirror_hit 同式）；时刻由 game_manager 提供。
static func mirror_drain(window: Array, now: float, per_hit: float, cap_per_sec: float) -> float:
	if per_hit <= 0.0:
		return 0.0
	while not window.is_empty() and now - float(window[0][0]) >= MIRROR_WINDOW:
		window.pop_front()
	if cap_per_sec <= 0.0:
		return per_hit
	var used: float = 0.0
	for rec in window:
		used += float(rec[1])
	return minf(per_hit, maxf(0.0, cap_per_sec - used))


## 镜面之甲：每次命中扣多少血（未生效 = 0）
func reflect_per_hit(max_hp: float) -> float:
	var p: float = _d("reflect_hp_pct_per_hit", 0.0)
	return max_hp * p if p > 0.0 else 0.0


## 镜面之甲：任意 1 秒内的扣除上限（未生效 / 不设上限 = 0）
func reflect_cap_per_sec(max_hp: float) -> float:
	var c: float = _d("reflect_hp_pct_per_sec", 0.0)
	return max_hp * c if c > 0.0 else 0.0


## 大招禁制：大招能量获取倍率（被动 / 击杀 / 受击充能一并乘；未生效 = 1）
func ult_energy_mult() -> float:
	return _d("ult_energy_mult", 1.0)


## 反噬之力：英雄被怪碰时额外掉核心血（返回额外伤害）
func extra_core_loss(max_hp: float) -> float:
	var p: float = _d("core_hp_loss_per_hit", 0.0)
	if p <= 0.0:
		return 0.0
	return max_hp * p


## 禁疗之印：回血效果倍率（客户端里所有走 Hero.heal 的回血都乘：节拍回复（基线 / 生机核心 / 联动）/ 圣泉击杀回血）
func healing_mult() -> float:
	return _d("healing_mult", 1.0)


## 封印之手：Boss 波后的大厅刷新次数增减
func reroll_cap_delta() -> int:
	return _d("draw_reroll_delta", 0)
