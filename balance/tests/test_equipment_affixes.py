"""装备词条池统一回归 — 模拟端与客户端同一池、同一抽取规则、逐 key 生效。

背景（2026-12 词条池统一轮）：模拟端里程碑抽的是 affixes.yaml（技能词条，战斗向），
客户端三选一池是 equipment.json（经济向 + 诅咒）——两端不是同一个池；且 27 条装备词条里
13 个 effect key 两端都没实现（只有显示文案）。
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import yaml

from td_balance.combat_stats import PlayerCombat, resolve_player, scaled_effect
from td_balance.economy import load_economy_params
from td_balance.loader import load_equipment_affixes
from td_balance.player import PlayerState
from td_balance.rogue_pools import RoguePools
from td_balance.rng import RNG
from td_balance.strategy import (
    EQUIP_MAX_LEVEL,
    NoviceStrategy,
    SimpleStrategy,
    affix_dps_gain,
    affix_value,
    bond_draw_cost_with_affixes,
    build_power,
    double_gold_chance_of,
    earn,
    economy_value,
    equip_upgrade_cost_with_affixes,
    full_build_projection,
    gold_mult_of,
    gold_per_sec_of,
    per_kill_bonus_of,
    take_affix,
)
from td_balance.synergy_engine import SynergyEngine, apply_synergies

REPO = Path(__file__).resolve().parents[2]
AFFIXES = {a.id: a for a in load_equipment_affixes()}


def _pools(seed: int = 11) -> RoguePools:
    return RoguePools(RNG(seed=seed))


def _state_with(*affix_ids: str) -> PlayerState:
    s = PlayerState()
    for aid in affix_ids:
        take_affix(s, AFFIXES[aid])
    return s


# ── 同一池 ──


def test_pool_parity_yaml_json_loader():
    """同一池：equipment.yaml ↔ 导出的 equipment.json ↔ 模拟端加载器，id 与数量完全一致。"""
    y = yaml.safe_load((REPO / "balance/data/equipment.yaml").read_text(encoding="utf-8"))["affixes"]
    j = json.loads((REPO / "client/data/equipment.json").read_text(encoding="utf-8"))["affixes"]
    assert [a["id"] for a in y] == [a["id"] for a in j]
    assert [a.id for a in load_equipment_affixes()] == [a["id"] for a in j]
    assert len(j) == 27
    assert sum(a.get("polarity", "positive") == "curse" for a in j) == 8


def test_curse_cost_benefit_merged():
    """诅咒的 cost + benefit 合并为 effect（与客户端抽取时合并同口径）。"""
    blood_pact = AFFIXES["blood_pact"]
    assert blood_pact.polarity == "curse"
    assert blood_pact.effect == {"dmg_taken_mult": 0.25, "gold_gain_mult": 0.40}
    assert AFFIXES["gold_per_sec_plus"].effect == {"gold_per_sec_delta": 2.0}


def test_draw_options_follow_client_rule():
    """三选一：每个候选 70% 正面 / 30% 诅咒；保底正面时全正面。"""
    pools = _pools()
    assert len(pools.draw_milestone_affix_options(guaranteed_positive=False)) == 3
    for _ in range(100):
        assert all(a.polarity != "curse" for a in pools.draw_milestone_affix_options(guaranteed_positive=True))
    n_curse = sum(a.polarity == "curse" for _ in range(2000) for a in pools.draw_milestone_affix_options(False))
    assert 0.22 * 6000 < n_curse < 0.38 * 6000   # 期望 30%


# ── 逐 key 生效（与客户端 EffectResolver 同口径）──


def test_resolver_handles_affix_offense_and_survival_keys():
    pc = PlayerCombat()
    pc.accumulate({"per_hit_dmg_mult": 0.40})
    assert abs(pc.offense.atk_ratio - 1.40) < 1e-9            # 时之刃：单次伤害 ×1.4
    pc.accumulate(AFFIXES["blood_pact"].effect)
    assert abs(pc.survival.dmg_taken_mult - 0.25) < 1e-9
    assert abs(pc.economy.gold_mult - 1.40) < 1e-9            # gold_gain_mult 与 gold_mult 同一乘区
    pc.accumulate({"gold_mult": 0.15, "double_gold_chance": 0.15})
    assert abs(pc.economy.gold_mult - 1.55) < 1e-9
    assert abs(pc.economy.double_gold_chance - 0.15) < 1e-9
    pc.accumulate(AFFIXES["burn_heaven"].effect)
    assert abs(pc.survival.core_hp_loss_per_5s - 0.01) < 1e-9
    assert pc.offense.final_dmg_mults == [0.20]
    pc.accumulate(AFFIXES["holy_spring"].effect)
    assert abs(pc.survival.heal_on_kill_pct - 0.01) < 1e-9


def test_minimalism_costs_gold_not_pool_slots():
    """断舍离：每张羁绊卡效果 ×1.04（全乘区同时放大，满配约 +37% 输出），代价是金币收入 −20%。
    2026-12-13 之前代价是羁绊池容量 −2：拿两张剩 6 格、三张剩 4 格，而遮天每个境界至少 5 张——第三张等于把遮天
    永远锁在第 1 境之前。现在没有任何词条动池子上限。"""
    pools = _pools()
    plain = PlayerState()
    cursed = _state_with("minimalism")
    plain.bond_pool.append("zt_lunhai_daojing")   # 道经：攻击 +10%
    cursed.bond_pool.append("zt_lunhai_daojing")
    assert abs(resolve_player(plain, pools).offense._atk_pct_bonus - 0.10) < 1e-9
    assert abs(resolve_player(cursed, pools).offense._atk_pct_bonus - 0.104) < 1e-9
    assert abs(gold_mult_of(cursed) - 0.8) < 1e-9
    for _ in range(3):
        take_affix(cursed, AFFIXES["minimalism"])
    assert cursed.bond_pool_capacity == plain.bond_pool_capacity == 10
    assert "bond_pool_capacity_delta" not in {k for a in AFFIXES.values() for k in a.effect}


def test_scaled_effect_keeps_non_numeric_and_survives_count_keys():
    assert scaled_effect({"final_dmg_mult": 0.15}, 1.2) == {"final_dmg_mult": 0.15 * 1.2}
    assert scaled_effect({"note": "x"}, 1.2) == {"note": "x"}   # 非数值原样
    assert scaled_effect({"atk_pct_delta": 0.1}, 1.0) == {"atk_pct_delta": 0.1}
    pc = PlayerCombat()
    pc.accumulate(scaled_effect({"chain_extra_bounces": 1}, 1.2))   # 计数型缩放后不崩
    assert pc.special.chain_extra_bounces == 1


# ── 收入与成本 ──


def test_take_affix_and_income_settlement():
    s = PlayerState()
    take_affix(s, AFFIXES["gold_lump"])                    # 一次性金币立即到账，不进持续池
    assert s.equip_affix_ids == ["gold_lump"] and s.equip_affixes == []
    assert abs(s.gold - 55.0 * 1.03) < 1e-9                 # 走收入结算：吃 econ_mult（客户端 add_gold ×1.03）
    take_affix(s, AFFIXES["gold_multiplier"])              # 金币 +10%
    take_affix(s, AFFIXES["double_gold_chance"])          # 双倍 10%
    assert abs(gold_mult_of(s) - 1.10) < 1e-9
    assert abs(double_gold_chance_of(s) - 0.10) < 1e-9
    s.gold = 0.0
    earn(s, 100.0)
    assert abs(s.gold - 100.0 * 1.10 * 1.10 * 1.03) < 1e-9   # × 乘区 × (1 + 双倍概率) 的期望值 × 1.03
    take_affix(s, AFFIXES["gold_lump_2"])                  # 一次性金币同样吃收入结算
    assert abs(s.gold - ((100.0 + 135.0) * 1.10 * 1.10 * 1.03)) < 1e-6


def test_affixes_modify_draw_and_upgrade_costs():
    econ = load_economy_params()
    plain = PlayerState()
    base_draw = bond_draw_cost_with_affixes(0, econ, plain)
    base_equip = equip_upgrade_cost_with_affixes(0, econ, plain)
    assert abs(bond_draw_cost_with_affixes(0, econ, _state_with("doom_pact")) - base_draw * 1.2) < 1e-9
    assert abs(bond_draw_cost_with_affixes(0, econ, _state_with("bond_draw_discount")) - (base_draw - 5.0)) < 1e-9
    assert abs(equip_upgrade_cost_with_affixes(0, econ, _state_with("equip_upgrade_discount"))
               - (base_equip - 3.0)) < 1e-9


# ── 联动：只看境界，不依赖词条；联动增幅只放大联动效果 ──


def test_synergies_need_no_affix_and_amp_only_scales_them():
    """2026-12-13：四条 EX 的触发条件从「持有联动增幅」换成本体系符文（固定搭配）；
    「联动增幅」只剩「联动效果 +20%」——同一份满配数据在客户端引擎里核对着（client/tests/test_synergy.gd）。"""
    pools = _pools()
    engine = SynergyEngine()
    zhutian_max = len(next(p for p in pools.paths if p.id == "zhutian").realms)

    def active(state):
        pc = resolve_player(state, pools)
        return apply_synergies(pc, state, pools, engine), pc

    base = PlayerState()
    base.path_realm = {"zhutian": zhutian_max}
    ids0, pc0 = active(base)
    assert "zhutian_emperor_fist" in ids0 and "emperor_thunder_judgment" not in ids0   # 战魂没修 → 雷罚不亮
    base.path_realm["generic_phys"] = 2
    ids1, pc1 = active(base)
    assert "emperor_thunder_judgment" in ids1                                       # 战魂 ≥2 境 → 亮，不需要词条

    amped = _state_with("synergy_amp")
    amped.path_realm = dict(base.path_realm)
    ids2, pc2 = active(amped)
    assert ids2 == ids1                                                            # 联动增幅不再点亮任何联动
    # 遮天三条联动各带一条 final_dmg_mult，排在境界 reward 之后：
    # 境界 reward 部分原样不变，只有联动贡献 ×(1 + 联动增幅)（2026-12-14 起是 +10%）
    amp = 1.0 + AFFIXES["synergy_amp"].effect["synergy_effect_mult"]
    assert math.isclose(amp, 1.1)               # 锚点：数据里是 +10%
    tail1 = pc1.offense.final_dmg_mults[-len(ids1):]
    tail2 = pc2.offense.final_dmg_mults[-len(ids2):]
    assert pc1.offense.final_dmg_mults[:-len(ids1)] == pc2.offense.final_dmg_mults[:-len(ids2)]
    assert len(tail1) == len(ids1) and all(abs(x - v * amp) < 1e-9 for x, v in zip(tail2, tail1))


# ── 抽取权重 / 估值 ──


def test_legendary_draw_chance_shifts_rarity_mix():
    pools = _pools(seed=5)

    def legendary_share(mult: float) -> float:
        hi = n = 0
        for _ in range(150):
            for o in pools.draw_bond_offers(3, path_realm={"zhutian": 5}, legendary_mult=mult):
                n += 1
                hi += o.rarity in ("UR", "EX")
        return hi / n

    assert legendary_share(0.5) > legendary_share(0.0)


def test_affix_value_ranks_income_and_prices_curse_costs():
    def v(aid: str) -> float:
        return affix_value(AFFIXES[aid].effect, wave=10, equip_level=5)

    assert v("gold_per_sec_plus_2") > v("gold_per_sec_plus")
    assert v("gold_lump_2") > v("gold_lump")
    assert v("blood_pact") > 0                            # 金币 +60% 值得 +25% 受伤
    assert v("fragility") < v("gold_lump")
    # 2026-12 重做的两条：「三思后行」按剩余抽卡次数估值；「吞噬共鸣」按可吞噬境界数折成最终伤害
    assert v("extra_reroll") > 0 and v("devour_resonance") > 0
    assert "reroll_discount" not in AFFIXES and "bond_devour_boost" not in AFFIXES
    assert len(AFFIXES) == 27                              # 19 正面 + 8 诅咒


def test_devour_resonance_scales_with_devoured_realms():
    """「吞噬共鸣」：每个已吞噬境界（全体系合计）+4% 最终伤害；0 境时无加成。"""
    pools = RoguePools(RNG(seed=11))
    s = PlayerState()
    take_affix(s, AFFIXES["devour_resonance"])
    assert resolve_player(s, pools).offense.final_dmg_mults == []
    s.path_realm = {"zhutian": 3, "generic_magic": 2}
    mults = resolve_player(s, pools).offense.final_dmg_mults
    assert len(mults) == 1 and abs(mults[0] - 0.01 * 5) < 1e-9


def test_equipment_levels_mirror_client():
    """装备升级曲线与逐级收入 = 客户端 equipment.yaml：22 + 8×等级，上限 +24；奇数级 +1 金/秒、偶数级 +0.5/击杀。"""
    pools = RoguePools(RNG(seed=11))
    assert pools.equip_upgrade_cost(0) == 22.0 and pools.equip_upgrade_cost(23) == 206.0
    assert pools.equip_max_level() == 24
    assert pools.equip_level_reward(1) == {"gold_per_sec_delta": 1.0}
    assert pools.equip_level_reward(2) == {"per_kill_gold_delta": 0.5}
    assert "milestone" not in pools.equip_level_reward(6)   # 元字段滤掉，只剩 effect
    assert [pools.is_milestone_level(lv) for lv in (6, 12, 18, 24)] == [True] * 4
    assert not any(pools.is_milestone_level(lv) for lv in (5, 11, 17, 23))
    assert pools.is_guaranteed_positive(24) and not pools.is_guaranteed_positive(18)   # 仅 +24 保底正面
    s = PlayerState()
    for lv in (1, 2):
        s.accumulated_effects.append(pools.equip_level_reward(lv))
    assert gold_per_sec_of(s) == 1.0 and per_kill_bonus_of(s) == 0.5


# ── 会玩的怎么选词条（2026-12-13）：在满配构筑上量输出增益，纯金币只作兜底 ──

DPS_AFFIXES = {"synergy_amp", "devour_resonance", "minimalism", "glass_cannon", "time_blade", "burn_heaven", "fragility"}


def _just_started(seed: int = 11) -> tuple[PlayerState, RoguePools]:
    """刚解锁遮天、一条词条都还没拿的状态——第一次里程碑三选一就在这前后。"""
    s = PlayerState(gold=180)
    s.path_realm["zhutian"] = 0
    return s, RoguePools(RNG(seed=seed))


def test_full_build_projection_is_the_endgame_build():
    s, pools = _just_started()
    full = full_build_projection(s, pools)
    assert full.path_realm == {p.id: len(p.realms) for p in pools.paths}
    assert next(iter(full.path_realm)) == "zhutian"            # 起点体系排第一：它决定弹道的伤害类型
    assert sorted(full.devoured_bonds) == sorted(b.id for b in pools.bonds if b.effect)
    assert full.equip_level == EQUIP_MAX_LEVEL and full.third_pet_id == "dragon" and full.bond_pool == []

    # 已经拿了的词条照带（效果 + id）；第三魂宠已选就用选中的
    take_affix(s, AFFIXES["time_blade"])
    s.third_pet_id = "wind"
    full = full_build_projection(s, pools)
    assert full.equip_affix_ids == ["time_blade"] and full.equip_affixes == [dict(AFFIXES["time_blade"].effect)]
    assert full.third_pet_id == "wind"
    # 和原状态不共用列表：估值时往满配上临时叠词条，不能改到真实状态
    full.equip_affixes.append({})
    full.equip_affix_ids.append("probe")
    assert s.equip_affix_ids == ["time_blade"] and len(s.equip_affixes) == 1
    assert s.path_realm == {"zhutian": 0} and s.equip_level == 0


def test_affix_dps_gain_measures_real_power_on_full_build():
    """满配上每条词条的输出增益（2026-12-13 的读数）。四条 EX 挂在体系 + 符文上，满配 11 条联动全亮、不需要词条。"""
    s, pools = _just_started()
    full = full_build_projection(s, pools)
    base = build_power(full, pools)
    assert len(SynergyEngine().active(full, pools)) == 11

    def gain(aid: str) -> float:
        return affix_dps_gain(AFFIXES[aid], full, pools, base)

    for aid in ("gold_per_sec_plus_2", "gold_lump_2", "extra_reroll", "doom_pact",
                "holy_spring", "vitality_core", "blood_pact"):
        assert gain(aid) == 0.0                                # 纯经济 / 生存：不动输出
    assert 0.55 < gain("synergy_amp") < 0.65                    # +10%：11 条联动的效果各 ×1.1，和吞噬共鸣同档
    assert 0.45 < gain("devour_resonance") < 0.5
    assert 0.3 < gain("minimalism") < 0.4
    assert 0.3 < gain("glass_cannon") < 0.4
    assert 0.25 < gain("time_blade") < 0.35                    # −15% 攻速换 +40% 单发：净赚
    assert 0.19 < gain("burn_heaven") < 0.21
    assert 0.0 < gain("atk_from_gold") < 0.01                  # 满配上加法池早满了，+5% 攻击不值钱
    assert gain("misers_curse") < 0.0
    # 量完还原；base 传不传结果一样
    assert full.equip_affixes == [] and full.equip_affix_ids == []
    assert affix_dps_gain(AFFIXES["time_blade"], full, pools) == gain("time_blade")


def test_greedy_pick_affix_maxes_output():
    s, pools = _just_started()
    strat = SimpleStrategy()

    def pick(*ids: str) -> str:
        return strat.pick_affix([AFFIXES[i] for i in ids], s, 5, pools).id

    # 旧规则只按金币估值：时之刃 200 金 < 财源滚滚 600 金，四张战斗词条一张不拿
    assert affix_value(AFFIXES["time_blade"].effect, 5, 5) < affix_value(AFFIXES["gold_per_sec_plus_2"].effect, 5, 5)
    assert pick("time_blade", "gold_per_sec_plus_2", "gold_lump_2") == "time_blade"
    assert pick("synergy_amp", "devour_resonance", "gold_per_sec_plus_2") == "synergy_amp"
    assert pick("glass_cannon", "holy_spring", "gold_per_sec_plus_2") == "glass_cannon"   # 只看输出：玻璃大炮拿，圣泉不算
    # 没有净正的：不伤输出的里挑经济估值最高的——生存词条不折成金币（只看输出）
    assert economy_value(AFFIXES["holy_spring"].effect, 5, 5) == 0.0
    assert economy_value(AFFIXES["blood_pact"].effect, 5, 5) > 0.0        # 血祭的经济部分（金币 +60%）照算
    assert pick("holy_spring", "gold_per_sec_plus", "gold_lump") == "gold_per_sec_plus"
    # 生机核心按金币估值是 40 金、抽卡折扣 36 金：按金币估值会拿生机核心，会玩的拿折扣
    assert affix_value(AFFIXES["vitality_core"].effect, 5, 5) > affix_value(AFFIXES["bond_draw_discount"].effect, 5, 5)
    assert pick("vitality_core", "bond_draw_discount", "holy_spring") == "bond_draw_discount"
    assert pick("gold_per_sec_plus", "gold_per_sec_plus_2", "gold_lump_2") == "gold_per_sec_plus_2"
    assert pick("blood_pact", "gold_lump", "doom_pact") == "blood_pact"                   # 血祭不伤输出：金币 +60%
    # 都伤输出（现行池里只有守财奴一条，另一条是合成的）：拿伤得最轻的
    heavy = SimpleNamespace(id="atk_down", effect={"atk_pct_delta": -0.5}, polarity="curse")
    assert strat.pick_affix([heavy, AFFIXES["misers_curse"]], s, 5, pools).id == "misers_curse"
    assert strat.pick_affix([], s, 5, pools) is None
    # 选词条只是在满配上试算，不改真实状态
    assert s.equip_affixes == [] and s.equip_affix_ids == [] and s.path_realm == {"zhutian": 0}


def test_novice_pick_affix_still_gold_only():
    """新手不认战斗词条（和 2026-12-13 之前所有画像一样）：看得懂金币加成就拿，30% 乱选。"""
    s, pools = _just_started()
    novice = NoviceStrategy()
    options = [AFFIXES[i] for i in ("time_blade", "gold_per_sec_plus_2", "gold_lump_2")]
    with patch.object(pools.rng, "float", return_value=0.9):                 # 不走乱选分支
        assert novice.pick_affix(options, s, 5, pools).id == "gold_per_sec_plus_2"
        # 金币估值表里生存词条也有当量：生机核心（40 金）排在抽卡折扣（36 金）前面——会玩的只看输出，不这么排
        assert novice.pick_affix([AFFIXES[i] for i in ("vitality_core", "bond_draw_discount", "holy_spring")],
                                 s, 5, pools).id == "vitality_core"
    with patch.object(pools.rng, "float", return_value=0.1), \
            patch.object(pools.rng, "choice", return_value=AFFIXES["time_blade"]):
        assert novice.pick_affix(options, s, 5, pools).id == "time_blade"


def test_greedy_takes_output_affix_whenever_offered():
    """整局回归：三选一里只要有输出词条，会玩的一定拿其中一条——输出词条在满配上都是净正的，经济 / 生存的是 0。"""
    from td_balance.run_sim import simulate_run

    seen: set[str] = set()
    wrong: list[str] = []

    class Recorder(SimpleStrategy):
        def pick_affix(self, options, state, wave, pools):
            aff = super().pick_affix(options, state, wave, pools)
            owned = set(state.equip_affix_ids)
            # 已拥有的同一条不再重复拿（2026-12-17 起重名诅咒会被跳过）——只看还新鲜的候选
            fresh = {a.id for a in options if a.id not in owned}
            if fresh & DPS_AFFIXES and aff.id not in DPS_AFFIXES:
                wrong.append(f"w{wave}: {sorted(fresh)} → {aff.id}")
            return aff

    for seed in range(24):
        seen.update(simulate_run(seed=seed, strategy=Recorder()).equip_affix_ids)
    assert not wrong, wrong
    assert seen & {"devour_resonance", "time_blade", "burn_heaven", "minimalism"}


# ── 集成：整局模拟只从装备池里拿词条 ──


def test_sim_run_draws_from_equipment_pool_only():
    from td_balance.run_sim import simulate_run
    from td_balance.strategy import SimpleStrategy

    seen: set[str] = set()
    for seed in range(40):
        r = simulate_run(seed=seed, strategy=SimpleStrategy())
        assert set(r.equip_affix_ids) <= set(AFFIXES)
        seen.update(r.equip_affix_ids)
    assert seen, "40 局里应当至少选到装备词条"
    assert not seen & {"multishot", "attack_speed", "crit_rate"}, "技能词条池不应再出现"


def test_novice_profile_actually_upgrades_equipment():
    """回归：新手画像「金币>200 才升装备」按进大厅时的金币判断。
    旧实现看循环内金币——循环先抽羁绊，金币永远低于下一抽（≤60），条件不可达：
    新手 0 次升装备、0 条词条（30% 乱选词条分支从未执行）。"""
    from td_balance.run_sim import simulate_run
    from td_balance.strategy import ActionType, NoviceStrategy

    upgrades = affixes = 0
    for seed in range(10):
        strat = NoviceStrategy()
        simulate_run(seed=seed, strategy=strat)
        upgrades += sum(1 for wave in strat._state.history
                        for a in wave if a.type == ActionType.UPGRADE_EQUIP)
        affixes += len(strat._state.equip_affix_ids)
    assert upgrades > 0, "新手画像应在进大厅金币>200 的波次升装备"
    assert affixes > 0, "新手画像应能拿到里程碑词条（乱选分支可达）"
