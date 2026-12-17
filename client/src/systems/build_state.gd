## build_state.gd — 玩家 build 状态（M2 核心）
## 跟踪：金币、累积的 effect、羁绊池、修炼境界进度。
## （技能抽取/九秘解锁字段已移除：技能改为每体系 1 个起点技能；九秘改为羁绊。）
## hero 每波从这里 assemble CombatStats（完整管线）。
extends RefCounted
class_name BuildState

signal changed

# 召唤单位（宠魅体系）：build_state 不直接创建节点，通过信号通知 game_manager
signal summon_unit_requested(unit_id: String, unit_name: String)
signal summon_unit_devoured(unit_id: String)   # 白魇魔被吞噬
# 境界吞噬完成（不直接引用 EventBus autoload——headless -s 测试模式不加载 autoload，
# 由 game_manager 桥接到 EventBus.bond_devoured）
signal realm_devoured(path_id: String, realm_idx: int, realm_name: String)
# 突破怪机制：集齐境界卡 → pending（卡池锁定）→ 打赢突破怪 → apply_breakthrough 才升境
signal breakthrough_ready(path_id: String, realm_idx: int)
signal equip_guard_required(milestone_level: int)   # 装备里程碑守卫：打赢才可升级拿词条
signal third_pet_required()   # 千年境（realm7）：第三魂宠三选一（小蛰龙/善恶花王/缚风灵）
signal synergy_triggered(syn: Dictionary)   # 某条联动在本局首次生效（game_manager 桥接到 HUD 横幅）
var _announced_synergies: Array = []        # 本局已提示过的联动 id
var third_pet_id: String = ""   # 选中的第三魂宠（dragon/flower/wind；空=未选）
var equip_guard_milestone: int = 0   # 待挑战的里程碑级（5/10/15/20；0=无）
var equip_guard_cleared: int = 0     # 已通过的里程碑级（本级守卫已死）

# 开局金币（economy.yaml income.starting_gold）：升境改回「集齐当前境界的全部羁绊」后第一次升境要凑满
# 3–5 张卡，开局 0 金时新手约六成在 w12 前出局。180 = 种子 30 + 前三张卡 40/50/60。GDD §14.9。
const STARTING_GOLD := 180.0
var gold: float = STARTING_GOLD
var accumulated_effects: Array = []    # Array[Dictionary] 累积的 effect（境界 reward + 装备词条）
const BOND_POOL_CAPACITY_BASE := 10   # bonds.yaml bond_pool.capacity
var bond_pool: Array = []              # Array[String] 当前羁绊 id（容量见 bond_pool_capacity）
var bond_pool_capacity: int = BOND_POOL_CAPACITY_BASE   # 基础 10 + 词条增减，下限 4（现行词条池里没有词条动它）
var devoured_bonds: Array = []         # Array[String] 已吞噬的羁绊 id（仍算 owned，联动不丢失）
var bonds_drawn: int = 0               # 本局已抽羁绊次数（用于递增成本）
var draw_cycle_wave: int = 1           # 当前这轮抽卡对应的波次（大厅里买的卡属于下一波；开局默认第 1 波）
var wave_bonds_drawn: int = 0          # 本轮已拿卡的抽卡次数（每波原价额度用；每轮清零）
var last_bond_draw_paid: float = 0.0   # 最近一次抽羁绊的实付金额（池满取消时原额退款用）
var path_realm: Dictionary = {}        # {path_id: 已完成境界数}
var rng: RandomNumberGenerator
var pools: RoguePools = null
var synergy_engine: SynergyEngine = null  # 联动引擎
const SYNERGY_PREVIEW_ARMOR := 20.0   # 联动输出对照按敌人护甲算（enemy.gd 护甲恒定 20）
var active_synergies: Array = []       # 当前已触发的联动（缓存，供 UI 显示）
var equip_level: int = 0               # 装备等级（0..max_level）
var equip_affixes: Array = []          # 里程碑抽到的词条 [{id, name, polarity, effect}]
var equip_refinements: Array = []      # +24 后已购买的精炼 id（每种一次）

# 抽羁绊成本：30 + 10×已抽次数，上限 60；每波前 6 张按这个价，超出后每张 +100，下一波重置，
# 原价额度从 w18 起每波 +1（GDD §4.4 / DESIGN L145,L158；每波节流见 GDD §14.8）
const BOND_DRAW_BASE := 30.0
const BOND_DRAW_INC := 10.0
const BOND_DRAW_CAP := 60.0
const BOND_WAVE_ALLOWANCE := 6            # 每波按原价的张数
const BOND_WAVE_OVERAGE := 100.0          # 超出后每张加价
const BOND_ALLOWANCE_GROWTH_FROM := 18    # 从这一波起，每波的原价额度 +1
const REROLL_BASE := 1   # 每次付费抽卡的免费刷新次数（刷新本就免费，稀缺的是次数）


## 本次抽卡的免费刷新次数：基础 1 + 词条「三思后行」+ Boss Debuff 增减（封印之手 -1），下限 0。
## debuff_delta 只在 Boss 波后的那次大厅会话生效（game_manager 注入）。
func reroll_cap(debuff_delta: int = 0) -> int:
	return maxi(0, REROLL_BASE + debuff_delta + int(_sum_effect("reroll_cap_delta")))


## 开新一轮抽卡额度：这一轮买的卡属于第 for_wave 波（game_manager 在每波结算进大厅时调用）。
## 一轮 = 上次结算到下次结算：波内暂停买的卡和之后大厅里的卡算同一轮。开局默认第 1 轮，不用调。
func begin_draw_cycle(for_wave: int) -> void:
	draw_cycle_wave = for_wave
	wave_bonds_drawn = 0


## 这一波按原价的抽卡张数：6，w18 起每波 +1——涨价只节流开局就滚起来的快购买，
## 启动慢的玩家后期每波能原价买的更多，有追上来的通道。
func bond_wave_allowance() -> int:
	return BOND_WAVE_ALLOWANCE + maxi(0, draw_cycle_wave - BOND_ALLOWANCE_GROWTH_FROM)


## 下一次抽羁绊的成本：30 + 10×已抽次数，上限 60，再加本轮超出原价额度的部分每张 +100
## （这是本轮第 wave_bonds_drawn + 1 张：前 6 张原价 = 第 7 张起加价）；
## 再叠加词条（固定增减 → 倍率），下限 1（与 Python strategy 的抽卡成本同式）
## 这一张超出本轮原价额度几张（0 = 按原价）：本轮第 wave_bonds_drawn + 1 张 − 额度。HUD / 大厅的额度提示用它。
func bond_wave_overdraw() -> int:
	return maxi(0, wave_bonds_drawn + 1 - bond_wave_allowance())


func bond_draw_cost() -> float:
	var over: int = bond_wave_overdraw()
	var cost: float = minf(BOND_DRAW_CAP, BOND_DRAW_BASE + BOND_DRAW_INC * bonds_drawn) + BOND_WAVE_OVERAGE * over
	cost += _sum_effect("bond_draw_cost_delta")
	cost *= 1.0 + _sum_effect("draw_cost_mult")
	return maxf(1.0, cost)


## 羁绊池容量 = 基础 10 + 词条增减，下限 4。
## 容量被词条压到持有数以下时，调用方必须让玩家丢弃超额的羁绊（pool_overflow / GDD §6.2）。
## 此前不处理：池满时拿「断舍离」等于白拿「每羁绊」加成——10 张全留着，代价从不生效。
## 断舍离 2026-12-13 改成金币 −20%、不再动池子（拿三张只剩 4 格，遮天 5 张一境永远集不齐）；这条流程留着。
func _refresh_bond_pool_capacity() -> void:
	bond_pool_capacity = maxi(4, BOND_POOL_CAPACITY_BASE + int(_sum_effect("bond_pool_capacity_delta")))


## 池中羁绊超出当前上限的张数（0 = 不超）。词条把上限压到持有数以下时 > 0。
func pool_overflow() -> int:
	return maxi(0, bond_pool.size() - bond_pool_capacity)


## 丢弃一张池中羁绊（池上限被压到持有数以下时由玩家选）。返回是否成功（不在池里 = false）。
func discard_bond(bid: String) -> bool:
	if not bond_pool.has(bid):
		return false   # 不在池里（Array.erase 无返回值，不能拿它判断）
	bond_pool.erase(bid)
	changed.emit()
	return true

## 退回上一次抽羁绊的扣款（取消选择时用）：原额退款 + 回退 bonds_drawn 和本轮张数
## （退款的抽卡不占本轮原价额度）。
## 不走 add_gold——它对到账金币 ×1.03，会比实付多退 3%，配合计数回退可无限刷金币。
func refund_bond_draw() -> void:
	if bonds_drawn > 0:
		bonds_drawn -= 1
		wave_bonds_drawn = maxi(0, wave_bonds_drawn - 1)
		gold += last_bond_draw_paid
		last_bond_draw_paid = 0.0
		changed.emit()


func setup(p_pools: Variant, p_rng: RandomNumberGenerator) -> void:
	pools = p_pools
	rng = p_rng
	synergy_engine = SynergyEngine.new()
	# generic_fusion 默认解锁（所有玩家可吞噬 generic 羁绊）
	path_realm["generic_fusion"] = 0


func add_gold(amount: float) -> void:
	# 数值轮定稿：所有收入 ×1.03（敌人行为多样化后的玩家侧补偿，与模拟 PLAYER_ECON_MULT 一致）
	gold += amount * 1.03
	changed.emit()


func spend(amount: float) -> bool:
	if gold < amount:
		return false
	gold -= amount
	changed.emit()
	return true


## 选了一个羁绊 offer。池满时返回 false（调用方应进替换流程）。
## 羁绊 effect 不存 accumulated_effects——assemble_stats 时从 bond_pool 实时查，
## 这样丢弃/替换羁绊自动更新属性（无需反向撤销）。
func take_bond_offer(offer: Dictionary) -> bool:
	var bid: String = offer.get("id")
	# 种子卡：不进 bond_pool，直接解锁体系 + 给金币（不加属性）。
	# 这是体系唯一的解锁途径（2026-12-06 确认：开局不选体系）——种子返 30 金，英雄不因此变强。
	if offer.get("is_seed", false):
		var seed_path: String = offer.get("seed_path", "")
		var seed_gold: float = float(offer.get("seed_gold", 0))
		path_realm[seed_path] = 0   # 解锁体系
		add_gold(seed_gold)          # 给金币奖励（种子固定金额，不吃金币乘区）
		# 宠魅种子：生成莫邪召唤单位
		if seed_path == "chongmei":
			summon_unit_requested.emit("moxie", "莫邪")
		changed.emit()
		return true
	if bond_pool.size() >= bond_pool_capacity:
		return false   # 池满——调用方应弹替换 UI（先修满哪个境界、哪张让位，由玩家决定）
	bond_pool.append(bid)
	# bonds_drawn 在 open_bond 时已递增（扣款时机 = 打开面板）
	# 检查境界吞噬
	_try_devour()
	changed.emit()
	return true


## 替换羁绊：丢掉 discard_id，加入 offer（池满时用）。
func replace_bond(discard_id: String, offer: Dictionary) -> void:
	var bid: String = offer.get("id")
	bond_pool.erase(discard_id)
	bond_pool.append(bid)
	# bonds_drawn 在 open_bond 时已递增
	_try_devour()
	changed.emit()


## 尝试境界吞噬（凑齐当前境界 → 升境，reward 累加）。
func _try_devour() -> void:
	if pools == null:
		return
	while true:
		var dev: Variant = pools.find_devourable(bond_pool, path_realm)
		if dev == null or not dev is Dictionary or dev.is_empty():
			break
		var dev_d: Dictionary = dev
		var pid: String = dev_d.get("path_id")
		var idx: int = int(dev_d.get("realm_idx"))
		var needed: Array = dev_d.get("needed", [])
		# 羁绊突破：自动升境（爽感优先——2026-11-03 改版：守关者考核移到装备里程碑）
		_apply_devour(pid, idx, needed)


## 吞噬升境（自动）：移卡/reward/演出/召唤事件
func _apply_devour(pid: String, idx: int, needed: Array) -> void:
	for b in needed:
		bond_pool.erase(b)
		if not devoured_bonds.has(b):
			devoured_bonds.append(b)
	path_realm[pid] = idx + 1
	var reward: Dictionary = pools.realm_reward(pid, idx)
	if not reward.is_empty():
		accumulated_effects.append(reward)
	realm_devoured.emit(pid, idx + 1, pools.realm_name(pid, idx))
	if pid == "chongmei":
		if idx + 1 == 1:
			summon_unit_requested.emit("baiyanmeng", "白魇魔")
		elif idx + 1 == 6:
			summon_unit_devoured.emit("baiyanmeng")
		elif idx + 1 == 7:
			third_pet_required.emit()   # 千年境：白魇魔已吞噬，第三魂宠登场三选一


## 第三魂宠三选一（千年境）：选中即得实体 + 专属卡直接入池（另两张永不出现）
const THIRD_PETS := {
	"dragon": {"name": "小蛰龙", "card": "cm_third_dragon", "buff": {"pet_atk_pct_delta": 0.18, "physical_dmg_pct_delta": 0.08}},
	"flower": {"name": "善恶花王", "card": "cm_third_flower", "buff": {"pet_atk_pct_delta": 0.14, "hp_pct_delta": 0.08}},
	"wind":   {"name": "缚风灵", "card": "cm_third_wind", "buff": {"pet_atk_pct_delta": 0.16, "attack_speed_delta": 0.08}},
}


func choose_third_pet(pet_key: String) -> void:
	if not THIRD_PETS.has(pet_key) or not third_pet_id.is_empty():
		return
	third_pet_id = pet_key
	var def: Dictionary = THIRD_PETS[pet_key]
	# 专属卡直接入 devoured（视为已拥有的强化，不占池/不占吞噬）
	if not devoured_bonds.has(def["card"]):
		devoured_bonds.append(def["card"])
	summon_unit_requested.emit("third_" + pet_key, def["name"])
	changed.emit()


## 宠魅三区：宠物基础攻击系数（与 Python 端 SUMMON_BASE_ATK_RATIO 一致）
const SUMMON_BASE_ATK_RATIO := 0.65   # 与 Python 严格一致（宠魅中期塌方轮 0.55→0.65）


## 卡的 pet_scope（宠魅三区；非宠魅卡恒为 body）
func _bond_scope(bid: String) -> String:
	if pools == null:
		return "body"
	var b: Dictionary = pools._find_bond(bid)
	return str(b.get("pet_scope", "body"))


## 已吞噬境界总数：path_realm 的值即该体系已完成的境界数（起点 0 不计）
func devoured_realm_count() -> int:
	var n := 0
	for pid in path_realm:
		n += maxi(0, int(path_realm[pid]))
	return n


## 白魇魔是否已被吞噬（魂朽境 realm 6 → 半魔，加成并入本体）
func baiyanmeng_devoured() -> bool:
	return int(path_realm.get("chongmei", 0)) >= 6


## 组装当前 CombatStats（完整管线 + 联动重算）——本体区。
## 宠魅三区卡不进本体：莫邪恒为独立实体；白魇魔在 realm 2-5 独立，
## 魂朽境（realm 6）吞噬后并入本体（半魔）。
## include_synergy = false：不叠联动、也不重算 / 不提示（给「联动合计带来多少输出」当对照）。
## announce = false：重算联动但不发「首次生效」信号——synergy_triggered 的处理方里要重入这里算输出对照，
## 不然会把外层循环还没走到的联动提前认领，演出卡的顺序倒过来。
func assemble_stats(include_synergy: bool = true, announce: bool = true) -> CombatStats:
	var stats := CombatStats.new()
	# 累加所有 effect（技能词条 + 境界 reward + 装备词条）
	EffectResolver.accumulate_all(stats, accumulated_effects)
	# 羁绊 effect 从 bond_pool + devoured_bonds 实时查（吞噬后属性保留）
	if pools != null:
		var bym_merged := baiyanmeng_devoured()
		# 词条「断舍离」：每张羁绊卡的效果 ×(1+per_bond_effect_mult)
		var bond_mult: float = 1.0 + _sum_effect("per_bond_effect_mult")
		for bid in bond_pool:
			var scope := _bond_scope(bid)
			if scope == "moxie":
				continue   # 莫邪：独立实体
			if scope == "baiyanmeng" and not bym_merged:
				continue   # 白魇魔：realm 1-5 独立；吞噬后并入本体
			var b: Dictionary = pools._find_bond(bid)
			if not b.is_empty():
				var eff: Dictionary = b.get("effect", {})
				if not eff.is_empty():
					EffectResolver.accumulate_all(stats, [EffectResolver.scaled(eff, bond_mult)])
		for bid in devoured_bonds:
			var scope := _bond_scope(bid)
			if scope == "moxie":
				continue
			if scope == "baiyanmeng" and not bym_merged:
				continue
			var b: Dictionary = pools._find_bond(bid)
			if not b.is_empty():
				var eff: Dictionary = b.get("effect", {})
				if not eff.is_empty():
					EffectResolver.accumulate_all(stats, [EffectResolver.scaled(eff, bond_mult)])
	# 词条「吞噬共鸣」：每个已吞噬境界（全体系合计）叠一条 final_dmg_mult（宠物区不吃）
	var devoured: int = devoured_realm_count()
	if stats.final_dmg_per_devour > 0.0 and devoured > 0:
		stats.final_dmg_mults.append(stats.final_dmg_per_devour * devoured)
	# 联动重算：检查当前状态触发了哪些联动，追加其 effect
	# （词条「联动增幅」：联动效果 ×(1+synergy_effect_mult)）
	if include_synergy and synergy_engine != null and pools != null:
		var active: Array = synergy_engine.active(self, pools)
		active_synergies = active
		for syn in active:
			# 本局首次生效的联动发信号（HUD 出横幅）。每条只发一次；条件是单调的，不会反复触发
			var sid: String = str(syn.get("id", ""))
			if announce and sid != "" and not _announced_synergies.has(sid):
				_announced_synergies.append(sid)
				synergy_triggered.emit(syn)
			var eff: Dictionary = syn.get("effect", {})
			if not eff.is_empty():
				EffectResolver.accumulate_all(stats, [EffectResolver.scaled(eff, 1.0 + _sum_effect("synergy_effect_mult"))])
	# 应用 ATK 百分比加成
	stats.apply_atk_bonus()
	return stats


## 联动合计带来的输出变化（面板 DPS 口径，敌人护甲 20）：{before 不叠联动, after 叠了联动, bonus 提升比例}。
## 联动全是属性乘区，光看数字玩家没感觉——触发时拿它写「输出 A → B（+X%）」（HUD 联动演出卡 / 常驻条）。
func synergy_output_report() -> Dictionary:
	if active_synergies.is_empty():
		return {"before": 0.0, "after": 0.0, "bonus": 0.0}
	var with: CombatStats = assemble_stats(true, false)
	var without: CombatStats = assemble_stats(false)
	var before: float = without.expected_dps(SYNERGY_PREVIEW_ARMOR)
	var after: float = with.expected_dps(SYNERGY_PREVIEW_ARMOR)
	return {"before": before, "after": after, "bonus": after / before - 1.0 if before > 0.0 else 0.0}


## 大厅卡片预览：选了这张羁绊会「立刻新触发」哪些联动（Array[Dictionary]；空 = 不会）。
## 只看选它之后凑齐当前境界 → 吞噬升境 → 体系进度变化让联动条件成立的那一步。
## 联动条件是单调的，所以这里的新联动 = 玩家选卡时真实会触发的那些。
func synergy_preview(bond_id: String) -> Array:
	if synergy_engine == null or pools == null:
		return []
	var sim_pool: Array = bond_pool.duplicate()
	sim_pool.append(bond_id)
	var dev: Variant = pools.find_devourable(sim_pool, path_realm)
	if dev == null:
		return []
	var sim_realm: Dictionary = path_realm.duplicate()
	var pid: String = str(dev.get("path_id", ""))
	sim_realm[pid] = int(sim_realm.get(pid, 0)) + 1
	var now: Array = []
	for syn in synergy_engine.active(self, pools):
		now.append(str(syn.get("id", "")))
	var out: Array = []
	for syn in synergy_engine.active(self, pools, sim_realm):
		if not now.has(str(syn.get("id", ""))):
			out.append(syn)
	return out


## 组装宠物区 CombatStats（宠魅三区独立数值）。
## pet: "moxie"（莫邪，常驻）| "baiyanmeng"（白魇魔，realm 2-5；吞噬后返回 null stats → 实体已被移除）
## 基础 = 裸 CombatStats × SUMMON_BASE_ATK_RATIO + 该 pet_scope 池（bond_pool + devoured_bonds）的 effect。
## 不吃境界 reward / 装备词条 / 联动（那些是本体的）。
func assemble_pet_stats(pet: String) -> CombatStats:
	var stats := CombatStats.new()
	# 第三魂宠：基础攻速/伤害倾向按类型分化（物理高攻/法术高速/控制中庸）
	if pet.begins_with("third_"):
		match pet:
			"third_dragon":
				stats.atk_pct_bonus += 0.35   # 物理高攻（AOE 折算）
			"third_flower":
				stats.atk_pct_bonus += 0.15
				stats.hp_pct_bonus += 0.30   # 控制系肉度（贴身减速）
			"third_wind":
				stats.atk_pct_bonus += 0.20
				stats.attack_speed += 0.50   # 法术速攻
	if pools != null:
		var bond_mult: float = 1.0 + _sum_effect("per_bond_effect_mult")   # 词条「断舍离」同样作用于宠物区羁绊卡
		for bid in bond_pool:
			if _bond_scope(bid) == pet:
				var b: Dictionary = pools._find_bond(bid)
				var eff: Dictionary = b.get("effect", {})
				if not eff.is_empty():
					EffectResolver.accumulate_all(stats, [EffectResolver.scaled(eff, bond_mult)])
		for bid in devoured_bonds:
			if _bond_scope(bid) == pet:
				var b: Dictionary = pools._find_bond(bid)
				var eff: Dictionary = b.get("effect", {})
				if not eff.is_empty():
					EffectResolver.accumulate_all(stats, [EffectResolver.scaled(eff, bond_mult)])
	# apply_atk_bonus 会重置为 BASE_ATK×(1+Σ)——先加成、再乘宠物基础比例
	stats.apply_atk_bonus()
	stats.atk = stats.atk * SUMMON_BASE_ATK_RATIO
	# 召唤系符文加成：宠物攻击 ×(1 + pet_atk_pct)（本体 assemble_stats 聚合后传入）
	var body: CombatStats = assemble_stats()
	if body.pet_atk_pct > 0.0:
		stats.atk *= (1.0 + body.pet_atk_pct)
	return stats


# ── 装备系统（M3）──

## 装备升级：花金币 → 升级 → 固定经济加成 → 里程碑抽词条
func equip_upgrade() -> Dictionary:
	if pools == null or equip_level >= pools.equip_max_level():
		return {}
	# 里程碑守卫：下一级是里程碑(+5/10/15/20)且该级守卫未通过 → 拦截，
	# 通知 game_manager 生成突破守关者（不扣费；打赢后 clear_equip_guard 升级）
	var next_level: int = equip_level + 1
	if pools.is_milestone_level(next_level) and equip_guard_cleared < next_level:
		# 每次被拦都发：守关者已经在场上时由控制器去重（不重复召唤）；它活到波末撤退之后，
		# 玩家再点这个按钮就重新召唤。2026-12-13 回归：原先只在「第一次被看守」时发一次，
		# 挑战失败后再点按钮什么都不发生，这一档词条就永远卡住。
		equip_guard_milestone = next_level
		equip_guard_required.emit(next_level)
		return {"blocked": true, "milestone": next_level}
	# 算成本（含 equip_upgrade_cost_delta 折扣）
	var cost: float = pools.equip_upgrade_cost(equip_level)
	cost += _sum_effect("equip_upgrade_cost_delta")
	cost = maxf(1.0, cost)
	if not spend(cost):
		return {}
	equip_level += 1
	# 累加该级固定经济奖励
	var reward: Dictionary = pools.equip_level_reward(equip_level)
	# per_level_income 里的 level/milestone/milestone_guaranteed_positive 字段不是 effect，过滤掉
	var clean_reward: Dictionary = {}
	for k in reward:
		if k != "level" and k != "milestone" and k != "milestone_guaranteed_positive":
			clean_reward[k] = reward[k]
	if not clean_reward.is_empty():
		accumulated_effects.append(clean_reward)
	# 里程碑（+5/+10/+15/+20）抽词条——返回 3 选 1 候选，不直接抽
	var milestone_options: Array = []
	if pools.is_milestone_level(equip_level):
		var gp: bool = pools.is_guaranteed_positive(equip_level)
		milestone_options = pools.draw_milestone_affix_options(gp, 3)
	changed.emit()
	return {"level": equip_level, "cost": cost, "reward": clean_reward, "milestone_options": milestone_options}


## +24 后精炼：一次性购买，效果进持续效果池（与装备词条/境界奖励同一套解析）。
## 返回 {id, name, cost, effect}；失败返回 {error: "locked"|"owned"|"gold"|"unknown"}。
func buy_refinement(refinement_id: String) -> Dictionary:
	if pools == null or equip_level < pools.equip_max_level():
		return {"error": "locked"}
	if equip_refinements.has(refinement_id):
		return {"error": "owned"}
	var def: Dictionary = pools.equip_refinement(refinement_id)
	if def.is_empty():
		return {"error": "unknown"}
	var cost: float = float(def.get("cost", 0.0))
	if not spend(cost):
		return {"error": "gold"}
	equip_refinements.append(refinement_id)
	var eff: Dictionary = (def.get("effect", {}) as Dictionary).duplicate()
	if not eff.is_empty():
		accumulated_effects.append(eff)
		_refresh_bond_pool_capacity()
	changed.emit()
	return {"id": refinement_id, "name": def.get("name", ""), "cost": cost, "effect": eff}


## 装备里程碑守卫被击杀 → 解锁该里程碑（下一次 equip_upgrade 正常通过并出词条）
func clear_equip_guard(milestone: int) -> void:
	equip_guard_cleared = maxi(equip_guard_cleared, milestone)
	equip_guard_milestone = 0
	changed.emit()


## 玩家从里程碑 3 选 1 里选了一张词条。
## 返回池超额张数（0 = 正常）：> 0 表示词条把池上限压到持有数以下，调用方要让玩家丢弃超额的（GDD §6.2）。
func take_milestone_affix(affix: Dictionary) -> int:
	equip_affixes.append(affix)
	var aff: Dictionary = affix.get("effect", {})
	if not aff.is_empty():
		# 一次性词条（GDD §5）：立即结算，不进持续属性池
		if aff.has("gold_lump"):
			earn(float(aff["gold_lump"]))   # 一次性金币是收入：吃金币乘区 + 双倍金币
		else:
			accumulated_effects.append(aff)
		_refresh_bond_pool_capacity()   # 带池上限增减的词条会改池容量
		changed.emit()
	return pool_overflow()


# ── 经济属性 getter（从 accumulated_effects 汇总）──

func gold_per_sec() -> float:
	return _sum_effect("gold_per_sec_delta")

func per_kill_bonus() -> float:
	return _sum_effect("per_kill_gold_delta")

## 金币乘区：gold_mult 与 gold_gain_mult（诅咒「血祭」）同一加法乘区，作用于所有收入
func gold_multiplier() -> float:
	return 1.0 + _sum_effect("gold_mult") + _sum_effect("gold_gain_mult")


## 收入结算：× 金币乘区，再按双倍金币概率掷骰。
## 所有"收入"走这里（击杀/被动/清波/一次性金币）；退款与调试给金走 add_gold（原始值）。
func earn(amount: float) -> void:
	var g: float = amount * gold_multiplier()
	if randf() < double_gold_chance():
		g *= 2.0
	add_gold(g)


## 单个 effect key 在持续属性池里的总和（抽取池/大厅读取词条用）
func effect_sum(key: String) -> float:
	return _sum_effect(key)

func double_gold_chance() -> float:
	return clampf(_sum_effect("double_gold_chance"), 0.0, 1.0)


## 从 accumulated_effects 汇总某 key 的总和
func _sum_effect(key: String) -> float:
	var total := 0.0
	for eff in accumulated_effects:
		var v: Variant = eff.get(key, null)
		if v != null:
			total += float(v)
	return total


## 概要字符串（HUD 用）。金币已由大厅顶栏的金币标签单独显示，这里不重复；
## 境界数只数真正的修炼体系——generic_fusion 是默认解锁的通用吞噬槽，不算（否则开局就写「境界1」）。
func summary() -> String:
	var realms: int = 0
	for pid in path_realm.keys():
		if pid != "generic_fusion":
			realms += 1
	return "羁绊%d 境界%d" % [bond_pool.size(), realms]
