"""PlayerCombat 聚合体 + effect resolver (B-3)。

把 bond / 境界 reward / 装备词条 / synergy 的 effect dict 解析成玩家战斗属性。
- offense（进攻）：复用 combat.damage.CombatStats（一字不改）
- survival（生存）：hp/减伤/吸血/回复
- economy（经济）：gold_mult 等
- special（特殊）：连锁弹射 / 词条增幅

设计：accumulate() 接收一串 effect dict，累加进 PlayerCombat。
resolve_player() 从 PlayerState（bond_pool + path_realm + 装备）构造完整 PlayerCombat。

未知 key：不抛异常（避免数据小改炸模拟），但记进 PlayerCombat.unknown_keys——
tests/test_effect_key_parity.py 扫全量数据断言它为空。此前是静默忽略：兵字秘把
armor_pen_delta 写成 armor_pen，两个多月没人发现这张 UR 一直没效果。
与客户端 EffectResolver 同口径。纯逻辑、可单测。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .combat.damage import CombatStats


# 英雄自带的节拍回复：波内每 5 秒回复最大生命的 1%（客户端 CombatStats.BASE_REGEN_PCT_PER_5S）。
# 2026-12-14 取代吸血（GDD §14.19）：按最大生命算、不随伤害膨胀。诅咒「焚天」每 5 秒流失 1%，正好抵掉它。
BASE_REGEN_PCT_PER_5S: float = 0.01


@dataclass
class Survival:
    """生存属性（CombatStats 不含的部分）。"""
    max_hp: float = 1000.0          # 核心初始血量
    damage_reduction: float = 0.0   # 减伤 0..0.75（封顶）
    regen_per_5s: float = BASE_REGEN_PCT_PER_5S   # 每 5s 回血（占 max_hp 比例；含英雄自带的基线）
    # 装备词条引入的生存项（与客户端 CombatStats 同名字段一致）
    dmg_taken_mult: float = 0.0     # 受伤倍率（诅咒「血祭」+25% → ×1.25，与减伤相乘）
    core_hp_loss_per_5s: float = 0.0  # 每 5s 流失生命（占 max_hp 比例；诅咒「焚天」）
    heal_on_kill_pct: float = 0.0   # 击杀回血（占 max_hp 比例；「圣泉」）
    # 精炼机制（2026-12-17）：吸血 / 闪避
    lifesteal_pct: float = 0.0      # 造成伤害转为生命的比例
    lifesteal_cap_pct_per_sec: float = 0.0   # 每秒吸血上限（占 max_hp 比例）
    dodge_chance: float = 0.0       # 闪避概率 0..0.75
    # 基础属性增益（百分比，用于 all_stats_pct_delta）
    _hp_pct_bonus: float = 0.0      # hp_pct_delta 累积 → 放大 max_hp

    @property
    def effective_max_hp(self) -> float:
        return self.max_hp * (1.0 + self._hp_pct_bonus)


@dataclass
class Economy:
    """经济属性（装备/羁绊的经济加成累积）。"""
    gold_mult: float = 1.0          # 所有金币 ×此值（乘法叠加 → 累加增量）
    per_kill_gold_delta: float = 0.0
    gold_per_sec_delta: float = 0.0
    double_gold_chance: float = 0.0  # 双倍金币概率（每笔收入独立掷骰 → 期望 ×(1+p)）


@dataclass
class Special:
    """特殊效果（精确建模为 DPS 乘数）。

    2026-12-06：status / transform / followup 随遗留的 affixes.yaml 一并删除——
    客户端没有这些机制，模拟端却按它们给 DPS 乘倍率。
    """
    # chain（连锁弹射）：每次命中额外弹射，递减伤害（客户端 hero.gd）
    chain_extra_bounces: int = 0
    # 词条增幅（装备里程碑词条）
    per_bond_effect_mult: float = 0.0    # 每张羁绊卡效果 ×(1+m)（诅咒「断舍离」）
    synergy_effect_mult: float = 0.0     # 所有联动效果 ×(1+m)（「联动增幅」）
    final_dmg_per_devour: float = 0.0    # 词条「吞噬共鸣」：每个已吞噬境界的最终伤害加成

    def chain_mult(self, decay: float = 0.7) -> float:
        """连锁弹射的 DPS 乘数。每次弹射伤害 ×decay（递减）。
        原始 1 发 + N 弹 × decay^k → 1 + Σ decay^k。
        """
        if self.chain_extra_bounces <= 0:
            return 1.0
        return 1.0 + sum(decay ** (k + 1) for k in range(self.chain_extra_bounces))


# 不进战斗属性的 key：经济/结构类词条由 strategy.effect_sum 直接读持续效果池
# （抽卡成本/升级折扣/池容量/传说权重/刷新次数），一次性金币 gold_lump 由 strategy 加金。
NON_COMBAT_KEYS: frozenset[str] = frozenset({
    "gold_lump",
    "bond_draw_cost_delta",
    "equip_upgrade_cost_delta",
    "reroll_cap_delta",
    "draw_cost_mult",
    "legendary_draw_chance_mult",
    "bond_pool_capacity_delta",
})


@dataclass
class PlayerCombat:
    """玩家完整战斗属性 = 进攻 + 生存 + 经济 + 特殊。"""
    offense: CombatStats = field(default_factory=CombatStats)
    survival: Survival = field(default_factory=Survival)
    economy: Economy = field(default_factory=Economy)
    special: Special = field(default_factory=Special)
    unknown_keys: set[str] = field(default_factory=set)   # accumulate 遇到的不认识的 key（见模块说明）

    def accumulate(self, effect: dict) -> None:
        """把一个 effect dict 累加进来。覆盖全部已知 key；未知 key 记进 unknown_keys。"""
        for key, val in effect.items():
            self._apply(key, val)

    # ── key → 字段映射 ──
    def _apply(self, key: str, val) -> None:
        o = self.offense
        s = self.survival
        e = self.economy
        sp = self.special

        # 进攻 → CombatStats
        if key == "atk_pct_delta":
            # CombatStats.atk 是绝对值；这里累加百分比，resolve_player 时再乘 base
            o._atk_pct_bonus = getattr(o, "_atk_pct_bonus", 0.0) + val
        elif key == "crit_rate_delta":
            o.crit_rate += val
        elif key == "crit_dmg_delta":
            o.crit_dmg += val
        elif key == "attack_speed_delta":
            o.attack_speed += val
        elif key == "skill_mult_pct_delta":
            o.skill_mult_pct += val
        elif key == "magic_dmg_pct_delta":
            o.magic_dmg_pct += val
        elif key == "physical_dmg_pct_delta":
            o.physical_dmg_pct += val
        elif key == "elemental_dmg_mult":
            # synergy 用 elemental_dmg_mult（与 CombatStats.elemental_pct 同义）
            o.elemental_pct += val
        elif key == "elemental_pct":
            o.elemental_pct += val
        elif key == "final_dmg_mult":
            # 进 final_dmg_mults 乘区（ CombatStats.final_mult 做 Π(1+x)）
            o.final_dmg_mults.append(val)
        elif key == "true_dmg_pct_delta":
            o.true_dmg_pct += val
        elif key == "armor_pen_delta":
            o.armor_pen += val
        # 生存 → Survival
        elif key == "hp_pct_delta":
            s._hp_pct_bonus += val
        elif key == "damage_reduction_delta":
            s.damage_reduction = min(0.75, s.damage_reduction + val)  # 封顶 75%
        elif key == "pet_atk_pct_delta":
            # 召唤系符文：宠物攻击%（本体不吃，resolve_pets 读取）
            o._pet_atk_pct = getattr(o, "_pet_atk_pct", 0.0) + val
        # 弹数：符文吞噬奖励 projectile_delta（唯一的弹数键；多重射是纯 AoE，额外弹伤害倍率 damage.MULTISHOT_PER_PROJECTILE_DMG_MULT）
        elif key == "projectile_delta":
            o.projectile_count = max(1, o.projectile_count + int(val))
        elif key == "hp_regen_pct_per_5s":
            s.regen_per_5s += val
        elif key == "lifesteal_pct":
            s.lifesteal_pct += val
        elif key == "lifesteal_cap_pct_per_sec":
            s.lifesteal_cap_pct_per_sec += val
        elif key == "dodge_chance":
            s.dodge_chance = min(0.75, max(0.0, s.dodge_chance + val))
        # 经济 → Economy
        elif key == "gold_mult":
            e.gold_mult += val              # gold_mult 初值 1.0，增量累加
        elif key == "gold_gain_mult":
            e.gold_mult += val              # 与 gold_mult 同一加法乘区（诅咒「血祭」）
        elif key == "double_gold_chance":
            e.double_gold_chance += val
        elif key == "per_kill_gold_delta":
            e.per_kill_gold_delta += val
        elif key == "gold_per_sec_delta":
            e.gold_per_sec_delta += val
        # 全属性百分比（客户端 EffectResolver 同口径：攻击 + 少量暴击，不含生命）
        elif key == "all_stats_pct_delta":
            o._atk_pct_bonus = getattr(o, "_atk_pct_bonus", 0.0) + val
            o.crit_rate += val * 0.5        # 全属性含少量暴击
        # 特殊
        elif key == "chain_extra_bounces":
            sp.chain_extra_bounces += int(val)   # 计数型取整（联动增幅缩放后可能带小数，与客户端 int(v) 一致）
        # 装备词条引入的进攻/生存/增幅项（与客户端 EffectResolver 同口径）
        elif key == "per_hit_dmg_mult":
            o.atk_ratio += val             # 单次伤害 ×(1+v)：与 atk_ratio 同一加法乘区（诅咒「时之刃」）
        elif key == "atk_ratio_delta":
            o.atk_ratio += val             # 技能倍率（数据里的羁绊用；没有「起点技能」来源），同一加法乘区
        elif key == "final_dmg_per_devour":
            sp.final_dmg_per_devour += val   # 词条「吞噬共鸣」：resolve_player 按已吞噬境数折算进 final 乘区
        elif key == "dmg_taken_mult":
            s.dmg_taken_mult += val
        elif key == "core_hp_loss_per_5s":
            s.core_hp_loss_per_5s += val
        elif key == "heal_on_kill_pct":
            s.heal_on_kill_pct += val
        elif key == "per_bond_effect_mult":
            sp.per_bond_effect_mult += val
        elif key == "synergy_effect_mult":
            sp.synergy_effect_mult += val
        elif key in NON_COMBAT_KEYS:
            pass   # 经济/结构类：由 strategy 读持续效果池（见 NON_COMBAT_KEYS）
        else:
            # 未知 key：不报错（避免数据小改炸模拟），但记下来——parity 测试会抓到
            self.unknown_keys.add(key)


def scaled_effect(effect: dict, mult: float) -> dict:
    """效果数值整体缩放（词条「断舍离」每羁绊 / 「联动增幅」用；
    与客户端 EffectResolver.scaled 同口径）：数值型 value ×mult，非数值原样。"""
    if not effect or abs(mult - 1.0) < 1e-12:
        return effect
    return {k: (v * mult if isinstance(v, (int, float)) and not isinstance(v, bool) else v)
            for k, v in effect.items()}


def effect_sum(state, key: str) -> float:
    """持续效果池里某 key 的总和：装备词条 + 境界奖励/装备逐级收入
    （客户端 BuildState._sum_effect 读的是同一个 accumulated_effects 池）。"""
    total = 0.0
    for eff in getattr(state, "equip_affixes", []):
        if eff:
            total += float(eff.get(key, 0.0))
    for eff in getattr(state, "accumulated_effects", []):
        if eff:
            total += float(eff.get(key, 0.0))
    return total


# ── 从 PlayerState 构造完整 PlayerCombat ──

# 方案对比开关（仅用于校准讨论的情景分析；默认 1.0 = 客户端实际行为：被吞噬羁绊效果全额保留）
DEVOURED_EFFECT_MULT: float = 1.0


def resolve_player(state, pools) -> PlayerCombat:
    """从 PlayerState + RoguePools 构造完整 PlayerCombat（本体区）。

    与客户端 BuildState.assemble_stats 同口径，汇总来源：
    - accumulated_effects：境界奖励 + 装备逐级收入
    - 羁绊池 + 已吞噬羁绊的 effect（吞噬后属性保留；宠魅三区卡按 pet_scope 分流到 resolve_pets）
    - 已修炼境界的 reward（path_realm[id] 累积所有已过境界的 reward）
    - 宠魅魂朽境（realm 6）吞噬白魇魔 → 白魇魔加成合并进本体
    - 装备里程碑词条（state.equip_affixes，equipment.yaml 池）
    - 词条「吞噬共鸣」：每个已吞噬境界叠一条 final_dmg_mult
    联动由 synergy_engine.apply_synergies 追加（词条「联动增幅」在此缩放）。
    """
    pc = PlayerCombat()
    bond_map = {b.id: b for b in pools.bonds}
    devoured_bym = state.path_realm.get("chongmei", 0) >= 6   # 魂朽境：白魇魔已吞噬
    bond_mult = 1.0 + effect_sum(state, "per_bond_effect_mult")

    def _feed(bid: str, keep: float = 1.0) -> None:
        b = bond_map.get(bid)
        if not (b and b.effect):
            return
        if b.pet_scope == "moxie":
            return   # 莫邪：独立实体（resolve_pets）
        if b.pet_scope == "baiyanmeng" and not devoured_bym:
            return   # 白魇魔：realm 1-5 独立实体；吞噬后并入本体
        pc.accumulate(scaled_effect(b.effect, bond_mult * keep))

    # 1) 持续效果池：境界奖励 + 装备逐级收入 + 装备词条（客户端 BuildState.accumulated_effects）
    for eff in getattr(state, "accumulated_effects", []):
        if eff:
            pc.accumulate(eff)
    # 2) 羁绊池 + 已吞噬羁绊（客户端：吞噬后属性保留）
    for bid in state.bond_pool:
        _feed(bid)
    for bid in getattr(state, "devoured_bonds", []):
        _feed(bid, DEVOURED_EFFECT_MULT)
    # 3) 已修炼境界的 reward（path_realm[id] = 已通过的境界数；reward 是 0..idx-1）
    for p in pools.paths:
        reached = state.path_realm.get(p.id, 0)
        for idx in range(reached):
            if idx < len(p.realms):
                reward = p.realms[idx].reward
                if reward:
                    pc.accumulate(reward)
    # 4) 装备里程碑词条（持续类；gold_lump 一次性已在 strategy 加金）
    for eff in getattr(state, "equip_affixes", []):
        if eff:
            pc.accumulate(eff)
    # 5) 词条「吞噬共鸣」：按全体系已吞噬境界数折算
    n_devoured = state.devoured_realm_count()
    if pc.special.final_dmg_per_devour > 0.0 and n_devoured > 0:
        pc.offense.final_dmg_mults.append(pc.special.final_dmg_per_devour * n_devoured)

    # 6) 应用 ATK 百分比加成（base × (1+Σ%)）
    atk_pct = getattr(pc.offense, "_atk_pct_bonus", 0.0)
    if atk_pct:
        pc.offense.atk = CombatStats().atk * (1.0 + atk_pct)
    return pc


# 宠物基础攻击系数（宠物是副输出单位：基础 = 英雄裸基础 × 此系数，
# 客户端 build_state.gd SUMMON_BASE_ATK_RATIO 同值）
SUMMON_BASE_ATK_RATIO = 0.65


def resolve_pets(state, pools) -> dict:
    """宠魅宠物区 stats（独立于本体，客户端 assemble_pet_stats 同口径）。

    - moxie 莫邪：选宠魅种子即存在（realm 0 起）
    - baiyanmeng 白魇魔：魂士境（realm 1）降生 → 魂朽境（realm 6）被吞噬
    - third_*：千年境（realm 7）三选一；专属卡 pet_scope="third" 不进任何单只宠物，
      其效果归本体区（pet_atk_pct → 全宠物攻击上浮）
    - 基础 = 裸 CombatStats × SUMMON_BASE_ATK_RATIO，叠加各自 pet_scope 池（池中 + 已吞噬）的 effect
    """
    if "chongmei" not in state.path_realm:
        return {}
    bond_map = {b.id: b for b in pools.bonds}
    realm = state.path_realm.get("chongmei", 0)
    bond_mult = 1.0 + effect_sum(state, "per_bond_effect_mult")   # 词条「断舍离」同样作用于宠物区羁绊卡
    owned = list(state.bond_pool) + list(getattr(state, "devoured_bonds", []))

    def _pet(scope: str) -> "PlayerCombat":
        p = PlayerCombat()
        for bid in owned:
            b = bond_map.get(bid)
            if b and b.effect and b.pet_scope == scope:
                p.accumulate(scaled_effect(b.effect, bond_mult))
        atk_pct = getattr(p.offense, "_atk_pct_bonus", 0.0)
        p.offense.atk = CombatStats().atk * SUMMON_BASE_ATK_RATIO * (1.0 + atk_pct)
        return p

    pets: dict = {"moxie": _pet("moxie")}
    if 1 <= realm < 6:
        pets["baiyanmeng"] = _pet("baiyanmeng")
    # 第三魂宠（千年境 realm7+ 三选一）：物理高攻/法术速攻/控制折算
    third = getattr(state, "third_pet_id", "")
    if realm >= 7 and third:
        tp = _pet(f"third_{third}")
        if third == "dragon":
            tp.offense.atk *= 1.35            # 物理高攻（AOE 折算）
        elif third == "flower":
            tp.offense.atk *= 1.15            # 控制系：减速的等效 DPS 折算
        elif third == "wind":
            tp.offense.attack_speed += 0.50   # 法术速攻
        pets["third"] = tp
    # 召唤系符文/专属卡：本体聚合的宠物攻击%叠加（build_state.gd 同构）
    pet_boost = getattr(resolve_player(state, pools).offense, "_pet_atk_pct", 0.0)
    if pet_boost > 0.0:
        for p in pets.values():
            p.offense.atk *= (1.0 + pet_boost)
    return pets
