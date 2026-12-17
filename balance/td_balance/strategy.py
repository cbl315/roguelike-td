"""玩家策略 — 镜像客户端大厅流程（以实际运行的客户端为准）+ 玩家画像。

Strategy.spend_lobby(state, pools, econ, wave, wave_params, reroll_delta) -> list[Action]
  在一波开始前的大厅里按客户端规则花钱，返回操作记录。

客户端大厅规则（lobby.gd / build_state.gd）：
  - 点"羁绊"：付 bond_draw_cost（30 + 10×本局已抽，封顶 60；每波前若干张按这个价，超出后每张加价、
    下一波重置，额度从 w18 起每波 +1；词条增减），本次已抽 +1，出 3 张候选；
    之后 3 选 1 与刷新都免费（每次抽卡 1 次免费刷新，词条「三思后行」+1，封印之手 −1）。
  - 池未满：选卡入池；池满：替换模式——选一张丢弃来换，或取消并原额退款（已抽次数回退）。
  - 没拿卡就关面板（稍后再选 / ESC / 池满取消）= 退全款，候选锁定到下一波开始。
  - 选卡/替换后自动吞噬：当前境界的羁绊集齐全部 → 升境 + 境界奖励，免费；被吞噬羁绊效果保留。
    羁绊池只有 10 格、境界有 3–6 张，同时修几个体系时池子会满——「先修满哪个境界、哪张先让位」
    是玩家的决策（2026-12-06 五从「满 3 张即吞噬」改回原设计：那个规则下池子永远不会满）。
  - 点"装备"：付 20 + 8×等级 → 升一级并拿该级固定收入；+5/10/15/20 是里程碑，
    先打赢守关者（模拟用 DPS 阈值等价），升级时三选一词条（+20 保底正面）。
  - 开局不选体系（种子流，2026-12-06 确认为正式流程）：直接开第 1 波，池里只有 4 张种子和初级符文；
    抽到种子才解锁对应体系（返 30 金，不加属性）。英雄全程 1.0 倍技能倍率——没有「起点技能」。

玩家模型：
  SimpleStrategy    会玩的玩家（greedy）：下一波 DPS 没到所需的 SAFETY_MARGIN 倍 → 钱都投羁绊保命；
                    够安全 → 有钱就升装备（逐级收入回本极快），买不起就攒钱。
                    里程碑词条只看输出（在「这一局打到满配」的构筑上算输出提升，见 affix_dps_gain），
                    一张净正的都没有才按经济估值兜底（生存词条不折成金币）。
  NoviceStrategy    半新手：30% 乱选、不用免费刷新；进大厅金币 >200 才想起升装备；词条按金币估值选。
  MonoPathStrategy  纯单修：只在主体系卡里挑。
"""
from __future__ import annotations

from dataclasses import replace as _replace

from .combat import damage as _dmg_mod
from .combat_stats import PlayerCombat, effect_sum, resolve_player, resolve_pets
from .curves import WaveParams, required_dps
from .economy import EconomyParams, bond_draw_cost, equip_upgrade_cost, load_economy_params
from .loader import load_equipment, load_wave_params
from .player import Action, ActionType, PlayerState
from .rogue_pools import RoguePools
from .synergy_engine import SynergyEngine, apply_synergies

# 装备里程碑守卫考核：DPS ≥ 当前波 required_dps × 此系数视为能打赢守关者
# （客户端是真实怪物战斗；模拟用 DPS 阈值等价建模。scan_params 可运行时覆盖）
BREAKTHROUGH_DPS_REQ = 0.55

# 贪心玩家的"安全边际"：DPS 达到下一波所需的这么多倍，才认为有余力去投资装备
SAFETY_MARGIN = 1.30
# 例外：开局前几级装备总价不到 200、每级一两波就回本——再难的局也值得先升到这里
# （否则曲线一陡，"不安全就不买"会让自己永远没有经济，情景对比失真）
EARLY_EQUIP_RUSH = 5

# 需要种子解锁的四个体系（bonds.yaml 的种子卡 seed_path）。开局无体系：本局第一个种子解锁的体系
# 叫「起点」（starting_path）。2026-12-06 前模拟器按「开局免费选体系 + 起点技能 +50% 攻击」校准——
# 那是 GDD 的写法，客户端的种子流从未实现（种子只返 30 金，不加属性），整体高估了 1/3 伤害。
SYSTEM_PATHS = ("zhutian", "xingchenbian", "chongmei", "doupo")
STARTING_PATHS = SYSTEM_PATHS   # 兼容旧名
# 千年境第三魂宠三选一：选中即得的专属卡（进已吞噬池，效果归本体区）
THIRD_PET_CARDS = {"dragon": "cm_third_dragon", "flower": "cm_third_flower", "wind": "cm_third_wind"}

# 装备里程碑（从 data/equipment.yaml 读，与客户端同源）
_EQUIP = load_equipment()
EQUIP_MILESTONES = tuple(int(m) for m in _EQUIP["milestones"])
EQUIP_MAX_LEVEL = int(_EQUIP["upgrade_curve"]["max_level"])
EQUIP_GUARANTEE_POSITIVE_AT = int(_EQUIP["milestone_guarantee_positive_at"])
BOND_POOL_CAPACITY_BASE = 10   # bonds.yaml bond_pool.capacity（与客户端 BuildState 同值）

# 默认曲线（模块级加载一次；参数扫描通过 wave_params 注入）
_DEFAULT_WAVES = load_wave_params()

# 三伤害类型：主体系 → 弹道类型（星辰变/斗破=法术，遮天/宠魅=物理）
_PATH_DAMAGE_TYPE = {"zhutian": "physical", "chongmei": "physical",
                     "xingchenbian": "magic", "doupo": "magic"}
_ENEMY_ARMOR = 20.0   # 客户端 enemy.gd：护甲恒定 20

_ENGINE: SynergyEngine | None = None


def _engine() -> SynergyEngine:
    """联动引擎单例（避免每次重算都重新解析 yaml）。"""
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = SynergyEngine()
    return _ENGINE


# ── 持续效果池 / 经济属性（客户端 BuildState 同口径）──

def gold_mult_of(state) -> float:
    """金币乘区：gold_mult 与 gold_gain_mult（诅咒「血祭」）同一加法乘区，作用于所有收入。"""
    return 1.0 + effect_sum(state, "gold_mult") + effect_sum(state, "gold_gain_mult")


def double_gold_chance_of(state) -> float:
    return min(1.0, max(0.0, effect_sum(state, "double_gold_chance")))


def gold_per_sec_of(state) -> float:
    return effect_sum(state, "gold_per_sec_delta")


def per_kill_bonus_of(state) -> float:
    return effect_sum(state, "per_kill_gold_delta")


def earn(state, amount: float, econ: EconomyParams | None = None) -> float:
    """收入结算（客户端 BuildState.earn + add_gold）：
    × 金币乘区 × (1 + 双倍金币概率的期望) × econ_mult。所有"收入"走这里。"""
    mult = econ.econ_mult if econ is not None else load_economy_params().econ_mult
    gained = amount * gold_mult_of(state) * (1.0 + double_gold_chance_of(state)) * mult
    state.add_gold(gained)
    return gained


def add_gold(state, amount: float, econ: EconomyParams | None = None) -> float:
    """原始到账（种子金币）：只乘 econ_mult，不吃金币乘区与双倍。"""
    mult = econ.econ_mult if econ is not None else load_economy_params().econ_mult
    state.add_gold(amount * mult)
    return amount * mult


def bond_draw_cost_with_affixes(times_drawn: int, econ: EconomyParams, state) -> float:
    """抽羁绊成本：基础曲线（含本波超出原价额度的加价）→ + 词条固定增减 → × 词条倍率，
    下限 1（客户端 BuildState.bond_draw_cost 同式）。"""
    cost = bond_draw_cost(times_drawn, econ, wave=state.wave,
                          wave_draws=state.wave_bonds_drawn) + effect_sum(state, "bond_draw_cost_delta")
    cost *= 1.0 + effect_sum(state, "draw_cost_mult")
    return max(1.0, cost)


def current_bond_draw_cost(state, econ: EconomyParams) -> float:
    return bond_draw_cost_with_affixes(state.bonds_drawn, econ, state)


def equip_upgrade_cost_with_affixes(level: int, econ: EconomyParams, state) -> float:
    return max(1.0, equip_upgrade_cost(level, econ) + effect_sum(state, "equip_upgrade_cost_delta"))


def reroll_cap_of(state, econ: EconomyParams, debuff_delta: int = 0) -> int:
    """本次抽卡的免费刷新次数：基础 + 词条「三思后行」+ Boss Debuff 增减（封印之手 −1），下限 0。"""
    return max(0, econ.reroll_cap_per_draw + int(effect_sum(state, "reroll_cap_delta")) + debuff_delta)


def take_affix(state, aff, econ: EconomyParams | None = None, pools: RoguePools | None = None,
               do=None) -> int:
    """选中一条装备里程碑词条（客户端 BuildState.take_milestone_affix + 大厅丢弃流程同口径）：
    记 id；一次性金币立即结算，其余进持续属性池；池容量随词条重算。

    词条把池上限压到持有数以下时，必须丢到不超为止（客户端丢够才能关面板，GDD §6.2）。现行词条池里
    没有词条动池上限（断舍离 2026-12-13 改成金币 −20%），这条只是和客户端对齐。
    模拟玩家按 _pick_discard 的取舍丢（先丢通用符文，再丢当前境界用不上的，全是当前境界要用的卡时
    丢进度最少的体系的一张）；池里没别的可丢时照样得丢（客户端同样强制），丢池首。
    返回被迫丢弃的张数。"""
    state.equip_affix_ids.append(aff.id)
    if "gold_lump" in aff.effect:
        earn(state, float(aff.effect["gold_lump"]), econ)
    else:
        state.equip_affixes.append(dict(aff.effect))
    state.bond_pool_capacity = pool_capacity_of(state)
    forced = 0
    while len(state.bond_pool) > state.bond_pool_capacity:
        discard = _pick_discard(state.bond_pool, state.path_realm, pools, "") if pools else None
        discard = discard or state.bond_pool[0]
        state.bond_pool.remove(discard)
        forced += 1
        if do is not None:
            do(Action(ActionType.DISCARD_BOND, detail=f"池上限：丢弃 {discard}"))
    return forced


# 兼容旧名
affix_sum = effect_sum


# ── 词条估值：模拟玩家"三选一"怎么取舍（金币当量）──
# 只求方向正确——经济词条随剩余波数增值并折现、诅咒按"代价 ↔ 收益"净值决定是否携带；
# 不追求精确。 H = 向前看的波数，INCOME = 单波收入量级。
_VALUE_HORIZON_WAVES = 8
_VALUE_INCOME_PER_WAVE = 180.0
_VALUE_DISCOUNT = 0.6
# 生存类 key 每 1.0 数值的金币当量
_VALUE_SURVIVAL_PER_UNIT = {
    "hp_pct_delta": 300.0, "dmg_taken_mult": -400.0, "damage_reduction_delta": 400.0,
    "hp_regen_pct_per_5s": 1000.0, "heal_on_kill_pct": 1000.0, "core_hp_loss_per_5s": -2000.0,
}
# 每 1.0 数值的金币当量（未列出的 key 一律按 0 计）
_VALUE_PER_UNIT = {
    # 战斗
    "atk_pct_delta": 800.0, "crit_rate_delta": 400.0, "crit_dmg_delta": 150.0,
    "final_dmg_mult": 800.0, "per_hit_dmg_mult": 800.0, "attack_speed_delta": 800.0,
    # 生存（只给按金币估值的画像用；会玩的兜底时也不把它们折成金币，见 economy_value）
    **_VALUE_SURVIVAL_PER_UNIT,
    # 结构
    "per_bond_effect_mult": 7000.0,   # 断舍离 +4% ≈ +37% 输出（全乘区同时放大）
    "bond_pool_capacity_delta": 12.0,
    "legendary_draw_chance_mult": 40.0, "synergy_effect_mult": 40.0,
}
# 「吞噬共鸣」：一局预期还能吞噬的境界数（用于把"每境 +X"折成整体价值）
_VALUE_DEVOUR_REALMS = 8.0
# 「三思后行」：每次额外刷新的金币当量（约等于多看 3 张卡抽到所需羁绊的机会）
_VALUE_REROLL = 40.0


def affix_value(eff: dict, wave: int, equip_level: int = 0) -> float:
    """一条词条对玩家的金币当量价值（越高越该选；负数 = 净代价）。"""
    horizon = min(_VALUE_HORIZON_WAVES, max(0, 31 - wave)) * _VALUE_DISCOUNT
    total = 0.0
    for key, val in eff.items():
        x = float(val)
        if key == "gold_lump":
            total += x
        elif key == "gold_per_sec_delta":
            total += x * 25.0 * horizon
        elif key == "per_kill_gold_delta":
            total += x * 20.0 * horizon
        elif key in ("gold_mult", "gold_gain_mult", "double_gold_chance"):
            total += x * _VALUE_INCOME_PER_WAVE * horizon
        elif key == "equip_upgrade_cost_delta":
            total += -x * min(_VALUE_HORIZON_WAVES, max(0, EQUIP_MAX_LEVEL - equip_level))
        elif key == "bond_draw_cost_delta":
            total += -x * 1.5 * horizon
        elif key == "reroll_cap_delta":
            total += x * _VALUE_REROLL * horizon
        elif key == "final_dmg_per_devour":
            total += x * _VALUE_DEVOUR_REALMS * _VALUE_PER_UNIT["final_dmg_mult"]
        else:
            total += x * _VALUE_PER_UNIT.get(key, 0.0)
    return total


def economy_value(eff: dict, wave: int, equip_level: int = 0) -> float:
    """一条词条里经济部分的金币当量——生存类 key 不折成金币。会玩的画像没有输出词条可选时的兜底（只看输出）。"""
    return affix_value({k: v for k, v in eff.items() if k not in _VALUE_SURVIVAL_PER_UNIT}, wave, equip_level)


# ── 词条怎么选（会玩的；2026-12-13）──
# 里程碑三选一先看「输出增益」：在「这一局打到满配」的构筑上，这条词条让输出提升多少（按真实的伤害公式算，
# 联动一起算）。净正的选项里取最高；一张净正的都没有，才在不伤输出的选项里按经济估值（economy_value）挑。
# 只看输出，承伤不进估值：模拟器里承伤几乎不决定生死（清完的波有 25% 保底、没清完的看残怪数），把承伤折成输出
#   的权重取多少都只能靠假设。试过 1:1：圣泉 / 生机核心会排到经济词条前面、玻璃大炮不拿，通关率比只看输出低
#   7 个多点（86.0% 对 93.5%；四条 EX 还挂在联动增幅上时的中间读数，GDD §14.16）——所以「会玩的」就按
#   「把输出拉满」建模，承伤在实机值多少留给真人试玩。
#   纯经济的代价（断舍离的金币 −20%）同样不进估值：满配是买完之后的构筑，钱到那时候买不到战力。
# 为什么按满配算：词条是永久的，真正决定生死的是终局，那时全部内容都买完了——
#   加法池早被羁绊堆满（「财气」+5% 攻击在满配上只剩 +0.3%），乘法项和「每境 / 每张」类才是大头。
# 此前估值表把战斗类也折成金币，但定得太小（时之刃 200 金 < 财源滚滚 600 金），贪心四次全选经济——
# 那时的满配倒在终局三波（四条 EX 还挂在联动增幅上），通关率 42.8% 是「不拿战斗词条」的读数（GDD §14.16）。
#
# 代价不能是羁绊池上限：诅咒「断舍离」原来的代价是羁绊位 −2，拿两张池子只剩 6 格、三张只剩 4 格，而遮天
#   每个境界至少 5 张——第三张等于把遮天永远锁在第 1 境之前，估值里怎么算都是在给一个陷阱定价。
#   2026-12-13 换成金币收入 −20%（GDD §14.16）。


def pool_capacity_of(state) -> int:
    """羁绊池上限：基础 10 + 词条增减，下限 4（客户端 BuildState._refresh_bond_pool_capacity 同式）。
    现行词条池里没有词条动池子上限。"""
    return max(4, BOND_POOL_CAPACITY_BASE + int(effect_sum(state, "bond_pool_capacity_delta")))


def full_build_projection(state, pools) -> PlayerState:
    """这一局打到满配时的构筑：羁绊的效果都在（吞噬后保留）、四体系和三条符文修满、装备 +20、
    第三魂宠已选。只用来给词条估值，不模拟购买过程；起点体系排在 path_realm 第一位——它决定弹道的伤害类型。"""
    main = main_path_of(state)
    ordered: dict[str, int] = {}
    if main:
        ordered[main] = next((len(p.realms) for p in pools.paths if p.id == main), 0)
    for p in pools.paths:
        if p.realms:
            ordered.setdefault(p.id, len(p.realms))
    return PlayerState(
        bond_pool=[],
        devoured_bonds=[b.id for b in pools.bonds if b.effect],
        accumulated_effects=list(state.accumulated_effects),
        equip_affixes=list(state.equip_affixes),
        equip_affix_ids=list(state.equip_affix_ids),
        equip_level=EQUIP_MAX_LEVEL,
        path_realm=ordered,
        third_pet_id=state.third_pet_id or "dragon",
    )


def _build_dps(state, pools, armor: float = _ENEMY_ARMOR) -> tuple[float, PlayerCombat]:
    """解算后的构筑（本体 + 宠物 + 联动）对护甲怪的期望 DPS，连同本体解算后的战斗属性。"""
    pc = resolve_player(state, pools)
    apply_synergies(pc, state, pools, _engine())
    pc.offense.damage_type = _PATH_DAMAGE_TYPE.get(main_path_of(state), "physical")
    enemy = _dmg_mod.EnemyStats(armor=armor)
    dps = _dmg_mod.expected_dps(pc.offense, enemy)
    for pp in resolve_pets(state, pools).values():
        dps += _dmg_mod.expected_dps(pp.offense, enemy)
    return dps, pc


def build_power(state, pools) -> float:
    """构筑的输出，和战斗判定同式：player_dps 再乘连锁乘数（run_sim._battle_outcome）。"""
    dps, pc = _build_dps(state, pools)
    return dps * pc.special.chain_mult()


def affix_dps_gain(aff, full, pools, base: float | None = None) -> float:
    """把这条词条叠到满配构筑 full 上，输出的相对提升。纯经济词条是 0；一次性金币只算金币，不算战斗。"""
    eff = {k: v for k, v in aff.effect.items() if k != "gold_lump"}
    if not eff:
        return 0.0
    if base is None:
        base = build_power(full, pools)
    full.equip_affixes.append(dict(eff))
    full.equip_affix_ids.append(aff.id)
    try:
        return build_power(full, pools) / base - 1.0
    finally:
        full.equip_affixes.pop()
        full.equip_affix_ids.pop()


def _pick_discard(bond_pool: list[str], path_realm: dict, pools: RoguePools, incoming: str) -> str | None:
    """池满时选一个最该丢的羁绊（模拟玩家合理选择）。

    优先级（最该丢 → 最不该丢）：
      1. generic 符文（不助体系境界突破）
      2. 当前各体系境界都不需要的羁绊
      3. 池里全是当前境界要用的卡：丢「当前境界进度最少」的体系的一张（之后还得再抽回来）
    """
    if not bond_pool:
        return None
    bond_to_set = {b.id: b.set for b in pools.bonds}
    needed_now: set[str] = set()
    for p in pools.paths:
        idx = path_realm.get(p.id, 0)
        if idx < len(p.realms):
            needed_now.update(p.realms[idx].bonds)
    for bid in bond_pool:
        if bond_to_set.get(bid) == "generic":
            return bid
    for bid in bond_pool:
        if bid not in needed_now and bid != incoming:
            return bid
    held: dict[str, int] = {}
    for pid, idx in path_realm.items():
        realm = pools.current_realm_bonds(pid, idx)
        if realm:
            held[pid] = sum(1 for b in realm if b in bond_pool) / len(realm)

    def realm_of(bid: str) -> str:
        return next((pid for pid, idx in path_realm.items() if bid in pools.current_realm_bonds(pid, idx)), "")

    rest = [bid for bid in bond_pool if bid != incoming]
    return min(rest, key=lambda bid: held.get(realm_of(bid), 0.0)) if rest else None


def main_path_of(state) -> str:
    """主体系 = path_realm 里第一个非符文体系（客户端 hero.gd 取首个非 generic 键，即第一个种子解锁的）。"""
    for pid in state.path_realm:
        if not pid.startswith("generic_"):
            return pid
    return ""


def player_dps(state, pools, armor: float = _ENEMY_ARMOR) -> float:
    """当前构筑对基础护甲怪的期望 DPS（本体 + 联动 + 宠物），用于安全边际与守关者考核。"""
    return _build_dps(state, pools, armor)[0]


class Strategy:
    """策略接口（Protocol 风格）。子类实现 spend_lobby。"""

    def spend_lobby(
        self,
        state: PlayerState,
        pools: RoguePools,
        econ: EconomyParams,
        wave: int = 1,
        wave_params: WaveParams | None = None,
        reroll_delta: int = 0,
    ) -> list[Action]:
        raise NotImplementedError


class SimpleStrategy(Strategy):
    """会玩的玩家（greedy）。fixed_path：诊断用，指定主修体系。"""

    # 金币挑战什么时候按（wave_sim.simulate_wave 的 challenge_mode）：会玩的开了能打完才开，打不完就不开、不挨金币弹
    challenge_mode = "smart"

    def __init__(self, fixed_path: str | None = None) -> None:
        self.fixed_path = fixed_path          # 诊断用：指定主修体系
        self.commit_path = fixed_path         # 想主修的体系（已解锁的体系里优先；没解锁的先抓种子）
        self.starting_path: str | None = None  # 本局第一个种子解锁的体系
        self._state = None                    # 画像钩子可访问
        self._lobby_gold = 0.0                # 进大厅时的金币（画像钩子的判断基准）
        self._reroll_delta = 0                # 封印之手：本次大厅的刷新次数增减

    ## ── 画像钩子（子类覆写）──
    def uses_reroll(self) -> bool:
        return True

    def want_equipment(self, state) -> bool:
        return True

    def requires_safety(self) -> bool:
        """DPS 不安全时是否拒绝投资装备（会玩的玩家先保命；新手不管这些）。"""
        return True

    def pick_third_pet(self, state, pools) -> str:
        return pools.rng.choice(("dragon", "flower", "wind"))

    def pick_affix(self, options: list, state, wave: int, pools: RoguePools):
        """里程碑三选一（会玩的）：只看输出增益，一张净正的都没有才按金币估值（见 affix_dps_gain）。"""
        if not options:
            return None
        # 不重复拿同一条词条（会玩的不会把同一条诅咒叠三张；第二次起改看其它候选）
        owned = set(getattr(state, "equip_affix_ids", []))
        fresh = [a for a in options if a.id not in owned]
        if fresh:
            options = fresh
        full = full_build_projection(state, pools)
        base = build_power(full, pools)
        gains = {a.id: affix_dps_gain(a, full, pools, base) for a in options}
        gold = {a.id: economy_value(a.effect, wave, state.equip_level) for a in options}
        # 金币惩罚（如「断舍离」每张收入 −20%）折进输出比较：满配估值只看输出会把三张断舍离
        # 排在最前，但 −60% 收入会把升级/抽卡拖垮（2026-12-15 校准里第 18 号种子因此倒在 w25）。
        # 按「拿完后的金币乘区 / 当前乘区」的平方折算输出收益——第一次 ×0.8 → 折算 0.64，
        # 第二次再乘 ×0.75 → 0.56，避免无脑叠金币诅咒。
        def _net(a) -> float:
            g = float(a.effect.get("gold_mult", 0.0) or 0.0) + float(a.effect.get("gold_gain_mult", 0.0) or 0.0)
            cur = max(1e-9, gold_mult_of(state))
            ratio = max(0.0, (cur + min(0.0, g)) / cur)
            return gains[a.id] * (ratio * ratio)
        if max(gains.values()) > 0.0:
            # 净正的里取增益最高的（并列看经济）
            return max((a for a in options if gains[a.id] > 0.0), key=lambda a: (_net(a), gold[a.id]))
        harmless = [a for a in options if gains[a.id] >= 0.0]
        if harmless:
            return max(harmless, key=lambda a: gold[a.id])   # 都不动输出：经济估值最高的（生存不折成金币）
        return max(options, key=lambda a: gains[a.id])       # 都伤输出：取伤得最轻的

    def wanted_needed(self, state, pools) -> list[str]:
        """当前各已选体系境界还缺的羁绊（去重，保持顺序）。"""
        out: list[str] = []
        for pid, idx in state.path_realm.items():
            if pid.startswith("generic_"):
                continue
            for b in pools.current_realm_bonds(pid, idx):
                if b not in state.bond_pool and b not in out:
                    out.append(b)
        return out

    def score_offer(self, offer, needed: list[str], pools: RoguePools) -> float:
        """候选卡对玩家的价值：当前境界所需 3 > 种子（新体系）1.5 > 符文 1（0 = 不想要）。"""
        if offer.id in needed:
            return 3.0
        if pools._bond_to_set.get(offer.id, "") == "seed":
            seed = pools.get_seed(offer.id)
            # 种子 = 解锁一个新体系（终局最强构筑是四体系全修满）：任何还没解锁的体系的种子都要。
            # 2026-12-06 前只认"主修 / 已选体系 < 2"，第 3、4 个体系的种子靠"钱已经花了，拿相对
            # 最好的一张"的兜底才被拿下；客户端改成没想要的卡可退款后兜底没了，贪心画像只剩两个体系、
            # 战力塌了一截（1000 局 0% 胜）——所以要在这里显式想要。
            if seed and seed.seed_path not in self._state.path_realm:
                return 1.5
            return 0.0
        return 1.0

    def good_enough(self, score: float, pool_full: bool) -> bool:
        """值得停下（不再刷新）的标准：池未满要体系卡以上；池满只在拿到当前境界所需时才替换。"""
        return score >= (3.0 if pool_full else 2.0)

    def pick_offer(self, offers: list, needed: list[str], pools: RoguePools):
        return max(offers, key=lambda o: self.score_offer(o, needed, pools)) if offers else None

    ## ── 大厅主流程 ──
    def spend_lobby(self, state, pools, econ, wave: int = 1, wave_params=None, reroll_delta: int = 0) -> list[Action]:
        self._state = state
        self._lobby_gold = state.gold
        self._reroll_delta = reroll_delta
        state.wave = wave   # 本波原价额度按这个波次算（每波的张数在 PlayerState.begin_wave 清零）
        actions: list[Action] = []

        def do(action: Action) -> None:
            actions.append(action)
            state.record(action)

        # 种子流：还没解锁任何体系 → 先抽卡找种子（种子返 30 金，第一抽等于不花钱）
        if not main_path_of(state):
            self._hunt_seed(state, pools, econ, do)
        self._auto_devour(state, pools, do)

        guard = 0
        while state.gold > 0 and guard < 200:
            guard += 1
            outcome = self._try_equipment(state, pools, econ, wave, wave_params, do)
            if outcome == "bought":
                continue
            if outcome == "save":       # DPS 安全但买不起装备 → 攒钱，不把钱花在抽卡上
                break
            if not self._draw_bond(state, pools, econ, do):
                break
        return actions

    ## ── 找种子（开局无体系时进大厅的第一件事）──
    def _seed_gate(self, state):
        """诊断用：fixed_path 指定的体系还没解锁时，候选里的种子一律算它的种子（= 「本局第一个种子是它」）。
        只换归属、不改抽取概率（种子还是 4 张同权重），与真实对局同分布。"""
        if self.fixed_path and self.fixed_path not in state.path_realm:
            return self.fixed_path
        return None

    def pick_seed(self, offers: list, pools: RoguePools):
        """候选里有种子时拿哪张：没解锁的体系的种子里随机挑（玩家看流派标签凭喜好选）。"""
        seeds = [o for o in offers if (pools.get_seed(o.id) or None) and pools.get_seed(o.id).seed_path not in self._state.path_realm]
        return pools.rng.choice(seeds) if seeds else None

    def _hunt_seed(self, state, pools, econ, do) -> None:
        """客户端 open_bond → 3 选 1（可免费刷新）→ 拿种子 / 没抽到就关面板退全款（候选锁定到下一波）。"""
        offers = self._offers(state, pools, [])
        if not offers:
            return
        cost = current_bond_draw_cost(state, econ)
        if not state.spend(cost):
            return
        state.mark_bond_draw(cost)
        rerolls_left = reroll_cap_of(state, econ, self._reroll_delta) if self.uses_reroll() else 0
        seed = self.pick_seed(offers, pools)
        while seed is None and rerolls_left > 0:
            rerolls_left -= 1
            offers = self._offers(state, pools, [])
            do(Action(ActionType.BOND_REROLL, detail="免费刷新（找种子）"))
            seed = self.pick_seed(offers, pools)
        if seed is None:
            state.refund_bond_draw()
            do(Action(ActionType.REFUND_DRAW, cost=cost, detail="没抽到种子 → 关面板退款"))
            return
        do(Action(ActionType.DRAW_BOND, cost=cost, detail=seed.name))
        self._take(state, pools, seed, econ, do)

    ## ── 自动吞噬（免费）──
    def _auto_devour(self, state, pools, do) -> None:
        """客户端 BuildState._try_devour：当前境界凑齐即升境，循环到无可吞噬；被吞噬羁绊效果保留。"""
        while True:
            dev = pools.find_devourable(state.bond_pool, state.path_realm)
            if not dev:
                return
            path_id, idx, needed = dev
            for b in needed:
                if b in state.bond_pool:
                    state.bond_pool.remove(b)
                if b not in state.devoured_bonds:
                    state.devoured_bonds.append(b)
            state.path_realm[path_id] = idx + 1
            if path_id == "chongmei" and idx + 1 == 7 and not state.third_pet_id:
                state.third_pet_id = self.pick_third_pet(state, pools)
                card = THIRD_PET_CARDS[state.third_pet_id]
                if any(b.id == card for b in pools.bonds) and card not in state.devoured_bonds:
                    state.devoured_bonds.append(card)
            do(Action(ActionType.DEVOUR, detail=f"{path_id} realm{idx}→{idx + 1}"))

    ## ── 装备 ──
    def _try_equipment(self, state, pools, econ, wave, wave_params, do) -> str:
        """返回 "bought"（已升级/精炼，继续循环）/ "save"（攒钱等装备）/ "skip"（这轮去抽羁绊）。"""
        if not self.want_equipment(state):
            return "skip"
        if state.equip_level >= pools.equip_max_level():
            return self._try_refinement(state, pools, wave, do)
        safe = self._dps_safe(state, pools, wave, wave_params)
        if self.requires_safety() and not safe and state.equip_level >= EARLY_EQUIP_RUSH:
            return "skip"   # DPS 不安全：先保命，钱投羁绊
        next_level = state.equip_level + 1
        if pools.is_milestone_level(next_level) and state.equip_guard_cleared < next_level:
            wp = wave_params or _DEFAULT_WAVES
            if player_dps(state, pools) < required_dps(wave, wp) * BREAKTHROUGH_DPS_REQ:
                return "skip"   # 守关者打不过：需要输出，去抽羁绊
            state.equip_guard_cleared = next_level
        cost = equip_upgrade_cost_with_affixes(state.equip_level, econ, state)
        if not state.spend(cost):
            return "save" if safe else "skip"
        state.equip_level += 1
        detail = f"+{state.equip_level}"
        reward = pools.equip_level_reward(state.equip_level)
        if reward:
            state.accumulated_effects.append(dict(reward))
        if pools.is_milestone_level(state.equip_level):
            guaranteed = pools.is_guaranteed_positive(state.equip_level)
            aff = self.pick_affix(pools.draw_milestone_affix_options(guaranteed_positive=guaranteed),
                                  state, wave, pools)
            if aff is not None:
                take_affix(state, aff, econ, pools, do)
                detail += f"·{aff.name}" + ("(诅咒)" if aff.polarity == "curse" else "")
        do(Action(ActionType.UPGRADE_EQUIP, cost=cost, detail=detail))
        return "bought"

    ## ── 精炼（+24 之后；一次性、贵但超值）──
    def pick_refinement(self, state, pools: RoguePools):
        """从可用且买得起的精炼里挑一个；返回 refinement dict 或 None。"""
        bought = set(state.equip_refinements)
        for r in pools.equip_refinements():
            rid = str(r.get("id", ""))
            if rid in bought:
                continue
            if float(r.get("cost", 0.0)) <= state.gold:
                return r
        return None

    def _try_refinement(self, state, pools: RoguePools, wave: int, do) -> str:
        if state.equip_level < pools.equip_max_level():
            return "skip"
        r = self.pick_refinement(state, pools)
        if r is None:
            return "skip"
        cost = float(r.get("cost", 0.0))
        if cost <= 0.0 or not state.spend(cost):
            return "skip"
        rid = str(r.get("id", ""))
        state.equip_refinements.append(rid)
        eff = dict(r.get("effect", {}))
        if eff:
            state.accumulated_effects.append(eff)
        do(Action(ActionType.REFINE_EQUIP, cost=cost, detail=str(r.get("name", rid))))
        return "bought"

    def _dps_safe(self, state, pools, wave, wave_params) -> bool:
        wp = wave_params or _DEFAULT_WAVES
        return player_dps(state, pools) >= required_dps(wave, wp) * SAFETY_MARGIN

    ## ── 抽羁绊（一次付费抽卡）──
    @staticmethod
    def _no_slot(offer, state, pools) -> bool:
        """这张卡拿了不占羁绊池位：种子。"""
        return bool(pools.get_seed(offer.id))

    @staticmethod
    def _completes_realm(offer, state, pools) -> bool:
        """池满时：拿下这张卡能不能立刻凑满一个境界（吞噬后腾出格数）。"""
        held = set(state.bond_pool) | {offer.id}
        for p in pools.paths:
            idx = state.path_realm.get(p.id, 0)
            if idx < len(p.realms) and p.realms[idx].bonds and all(b in held for b in p.realms[idx].bonds):
                return True
        return False

    def _worth_replacing(self, offer, state, pools) -> bool:
        """池满时这张卡值不值得进来：不占格（种子）；或拿下它能凑满一个境界（吞噬后腾出格数）；
        或池里有不心疼的卡可丢。符文路径（generic_*）也按当前境界推进：池里全是符文卡时，
        允许用另一条符文路径的卡换进来（否则三条符文路各自卡一半永远凑不满——2026-12-17）。"""
        if self._no_slot(offer, state, pools) or self._completes_realm(offer, state, pools):
            return True
        if pools._bond_to_set.get(offer.id, "") == "generic":
            # 找到这张符文属于哪条符文路径的当前境界（还没进 path_realm 的按第 0 境）
            offer_path = ""
            offer_need: set[str] = set()
            for p in pools.paths:
                idx = state.path_realm.get(p.id, 0)
                if idx < len(p.realms) and offer.id in p.realms[idx].bonds:
                    offer_path = p.id
                    offer_need = set(p.realms[idx].bonds)
                    break
            if not offer_path:
                return False
            # 只接受离凑满最近的符文路径的卡；池里必须有一张别的卡可丢（同路径换卡没进展）
            missing = {}
            for p in pools.paths:
                if not p.id.startswith("generic_"):
                    continue
                idx = state.path_realm.get(p.id, 0)
                if idx >= len(p.realms):
                    continue
                miss = set(p.realms[idx].bonds) - set(state.bond_pool)
                if miss:
                    missing[p.id] = miss
            if offer_path in missing:
                focus = min(missing, key=lambda pid: (len(missing[pid]), list(missing).index(pid)))
                if focus != offer_path:
                    return False
            # 只和另一条符文路径的卡互换（不挤掉体系卡）；否则换同路径卡没有进展
            return any(b not in offer_need and pools._bond_to_set.get(b, "") == "generic"
                       for b in state.bond_pool)
        needed_now: set[str] = set()
        for pid, idx in state.path_realm.items():
            if not pid.startswith("generic_"):
                needed_now.update(pools.current_realm_bonds(pid, idx))
        return any(b not in needed_now for b in state.bond_pool)

    def _offers(self, state, pools, needed: list[str]):
        """3 张候选：阶梯抽取 + 排除（池中 + 已吞噬 + 已选体系种子）+ 偏好（主体系当前境界）×4。
        无体系时只有 4 张种子和初级符文；诊断用 _seed_gate 把第一个种子固定成指定体系。"""
        main = main_path_of(state)
        prefer = pools.current_realm_bonds(main, state.path_realm.get(main, 0)) if main else []
        offers = pools.draw_bond_offers(
            3,
            path_realm=state.path_realm,
            owned_bond_ids=state.owned_bond_ids(),
            prefer_ids=prefer,
            legendary_mult=effect_sum(state, "legendary_draw_chance_mult"),
        )
        gate = self._seed_gate(state)
        if gate:
            seed = next((b for b in pools.bonds if b.is_seed and b.seed_path == gate), None)
            if seed is not None:
                offers = [_replace(o, id=seed.id, name=seed.name) if pools.get_seed(o.id) else o for o in offers]
        return offers

    def _draw_bond(self, state, pools, econ, do) -> bool:
        """客户端 open_bond → 3 选 1（可免费刷新）→ 池满则替换，否则拿一张或关面板退款。
        返回 False = 本次大厅不再抽（没拿卡就关面板后候选被锁定，再抽也是同样的候选）。"""
        needed = self.wanted_needed(state, pools)
        if not self._offers(state, pools, needed):
            return False   # 没有可抽的卡（全拥有）：理性玩家不会点开
        cost = current_bond_draw_cost(state, econ)
        if not state.spend(cost):
            return False
        state.mark_bond_draw(cost)
        rerolls_left = reroll_cap_of(state, econ, self._reroll_delta) if self.uses_reroll() else 0

        offers = self._offers(state, pools, needed)
        best = self.pick_offer(offers, needed, pools)
        while (best is not None and rerolls_left > 0
               and not self.good_enough(self.score_offer(best, needed, pools), state.bond_pool_full)):
            rerolls_left -= 1
            offers = self._offers(state, pools, needed)
            do(Action(ActionType.BOND_REROLL, detail="免费刷新"))
            best = self.pick_offer(offers, needed, pools)
        score = self.score_offer(best, needed, pools) if best is not None else -1.0
        wanted = [o for o in offers if self.score_offer(o, needed, pools) > 0.0]
        # 没拿卡就关面板（稍后再选 / ESC / 池满取消）→ 客户端退全款、候选锁定到下一波开始（lobby.close）：
        # 池满且不值得替换，或 3 张里没有一张想要的。再抽也是同样的候选，所以本次大厅不再抽。
        if not wanted or (state.bond_pool_full and not self._worth_replacing(best, state, pools)):
            state.refund_bond_draw()
            do(Action(ActionType.REFUND_DRAW, cost=cost,
                      detail="池满且无更优卡 → 关面板退款" if wanted else "没有想要的卡 → 关面板退款"))
            return False
        if score <= 0.0:
            # 新手 30% 乱选到不想要的卡：仍按"钱不白花"取相对最好的一张
            best = max(wanted, key=lambda o: self.score_offer(o, needed, pools))
        do(Action(ActionType.DRAW_BOND, cost=cost, detail=best.name))
        self._take(state, pools, best, econ, do)
        return True

    def _take(self, state, pools, offer, econ, do) -> None:
        """选卡入池（客户端 take_bond_offer / replace_bond）：种子直接解锁体系；池满先丢一张。"""
        seed = pools.get_seed(offer.id)
        if seed:
            if self.starting_path is None:
                self.starting_path = seed.seed_path
            state.path_realm.setdefault(seed.seed_path, 0)
            got = add_gold(state, float(seed.seed_gold), econ)
            do(Action(ActionType.CHOOSE_PATH, cost=got, detail=f"🌱 {seed.name}（解锁 {seed.seed_path}）"))
            return
        if state.bond_pool_full:
            discard = _pick_discard(state.bond_pool, state.path_realm, pools, offer.id)
            if discard:
                state.bond_pool.remove(discard)
                do(Action(ActionType.DISCARD_BOND, detail=f"池满替换：丢弃 {discard}"))
        state.bond_pool.append(offer.id)
        self._auto_devour(state, pools, do)


# ══ 玩家画像（业界平衡惯例：分层模拟不同水平/偏好的玩家）══


class NoviceStrategy(SimpleStrategy):
    # 新手：看到按钮就按（开波就开）——打不打得完都开，挑战怪整个波次都在朝英雄扔金币弹
    challenge_mode = "immediate"

    """半新手画像：30% 概率乱选（不看 needed）、不用免费刷新；进大厅时金币 >200 才想起来升装备。
    平衡含义：新手体验护栏。"""

    def uses_reroll(self) -> bool:
        return False

    def want_equipment(self, state) -> bool:
        return self._lobby_gold > 200.0

    def requires_safety(self) -> bool:
        return False   # 新手：有钱就升装备，不看 DPS 够不够

    def pick_offer(self, offers: list, needed: list[str], pools: RoguePools):
        if pools.rng.float() < 0.3:
            return pools.rng.choice(offers)
        return super().pick_offer(offers, needed, pools)

    def pick_refinement(self, state, pools: RoguePools):
        bought = set(state.equip_refinements)
        avail = [r for r in pools.equip_refinements()
                 if str(r.get("id", "")) not in bought and float(r.get("cost", 0.0)) <= state.gold]
        if not avail:
            return None
        # 新手：30% 乱选，其余挑最便宜买得起的（先买得起再说）
        if pools.rng.float() < 0.3:
            return pools.rng.choice(avail)
        return min(avail, key=lambda r: float(r.get("cost", 0.0)))

    def pick_affix(self, options: list, state, wave: int, pools: RoguePools):
        """新手：30% 概率在三选一里乱选（可能误拿诅咒）；其余按金币估值——看到金币加成就拿，
        不认战斗词条（和 2026-12-13 之前所有画像的选法一样，新手的校准读数因此不变）。"""
        if not options:
            return None
        if pools.rng.float() < 0.3:
            return pools.rng.choice(options)
        return max(options, key=lambda a: affix_value(a.effect, wave, state.equip_level))


class MonoPathStrategy(SimpleStrategy):
    """纯单修画像：只在主体系卡里挑（含解锁它的种子）。
    平衡含义：单修可行性；对照 greedy 度量混修的收益。"""

    def _main(self) -> str:
        return self.commit_path or self.starting_path or ""

    def wanted_needed(self, state, pools) -> list[str]:
        main = self._main()
        if main not in state.path_realm:
            return []
        return [b for b in pools.current_realm_bonds(main, state.path_realm[main]) if b not in state.bond_pool]

    def score_offer(self, offer, needed: list[str], pools: RoguePools) -> float:
        if offer.id in needed:
            return 3.0
        bset = pools._bond_to_set.get(offer.id, "")
        if bset == self._main():
            return 2.0
        if bset == "seed":
            seed = pools.get_seed(offer.id)
            if seed and seed.seed_path == self._main():
                return 2.5
        return 0.0
