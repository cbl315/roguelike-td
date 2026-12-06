"""装备词条池统一回归 — 模拟端与客户端同一池、同一抽取规则、逐 key 生效。

背景（2026-12 词条池统一轮）：模拟端里程碑抽的是 affixes.yaml（技能词条，战斗向），
客户端三选一池是 equipment.json（经济向 + 诅咒）——两端不是同一个池；且 27 条装备词条里
13 个 effect key 两端都没实现（只有显示文案）。
"""
from __future__ import annotations

import json
from pathlib import Path

import yaml

from td_balance.combat_stats import PlayerCombat, resolve_player, scaled_effect
from td_balance.economy import load_economy_params
from td_balance.loader import load_equipment_affixes
from td_balance.player import PlayerState
from td_balance.rogue_pools import RoguePools
from td_balance.rng import RNG
from td_balance.strategy import (
    affix_value,
    bond_draw_cost_with_affixes,
    double_gold_chance_of,
    earn,
    equip_upgrade_cost_with_affixes,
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
    assert blood_pact.effect == {"dmg_taken_mult": 0.25, "gold_gain_mult": 0.60}
    assert AFFIXES["gold_per_sec_plus"].effect == {"gold_per_sec_delta": 3}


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
    assert abs(pc.economy.gold_mult - 1.60) < 1e-9            # gold_gain_mult 与 gold_mult 同一乘区
    pc.accumulate({"gold_mult": 0.15, "double_gold_chance": 0.15})
    assert abs(pc.economy.gold_mult - 1.75) < 1e-9
    assert abs(pc.economy.double_gold_chance - 0.15) < 1e-9
    pc.accumulate(AFFIXES["burn_heaven"].effect)
    assert abs(pc.survival.core_hp_loss_per_5s - 0.01) < 1e-9
    assert pc.offense.final_dmg_mults == [0.20]
    pc.accumulate(AFFIXES["holy_spring"].effect)
    assert abs(pc.survival.heal_on_kill_pct - 0.01) < 1e-9


def test_minimalism_scales_bond_effects_and_shrinks_pool():
    """断舍离：每张羁绊卡效果 ×1.04（全乘区同时放大，实际约 +37% 输出），羁绊池容量 10 → 8。"""
    pools = _pools()
    base = PlayerState()
    cursed = _state_with("minimalism")
    base.bond_pool.append("zt_lunhai_daojing")   # 道经：攻击 +10%
    cursed.bond_pool.append("zt_lunhai_daojing")
    assert abs(resolve_player(base, pools).offense._atk_pct_bonus - 0.10) < 1e-9
    assert abs(resolve_player(cursed, pools).offense._atk_pct_bonus - 0.104) < 1e-9
    assert cursed.bond_pool_capacity == 8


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
    assert abs(s.gold - 80.0 * 1.03) < 1e-9                 # 走收入结算：吃 econ_mult（客户端 add_gold ×1.03）
    take_affix(s, AFFIXES["gold_multiplier"])              # 金币 +15%
    take_affix(s, AFFIXES["double_gold_chance"])          # 双倍 15%
    assert abs(gold_mult_of(s) - 1.15) < 1e-9
    assert abs(double_gold_chance_of(s) - 0.15) < 1e-9
    s.gold = 0.0
    earn(s, 100.0)
    assert abs(s.gold - 100.0 * 1.15 * 1.15 * 1.03) < 1e-9   # × 乘区 × (1 + 双倍概率) 的期望值 × 1.03
    take_affix(s, AFFIXES["gold_lump_2"])                  # 一次性金币同样吃收入结算
    assert abs(s.gold - ((100.0 + 200.0) * 1.15 * 1.15 * 1.03)) < 1e-6


def test_affixes_modify_draw_and_upgrade_costs():
    econ = load_economy_params()
    plain = PlayerState()
    base_draw = bond_draw_cost_with_affixes(0, econ, plain)
    base_equip = equip_upgrade_cost_with_affixes(0, econ, plain)
    assert abs(bond_draw_cost_with_affixes(0, econ, _state_with("doom_pact")) - base_draw * 1.2) < 1e-9
    assert abs(bond_draw_cost_with_affixes(0, econ, _state_with("bond_draw_discount")) - (base_draw - 5.0)) < 1e-9
    assert abs(equip_upgrade_cost_with_affixes(0, econ, _state_with("equip_upgrade_discount"))
               - (base_equip - 3.0)) < 1e-9


# ── 联动：按词条 id 精确触发 + 联动增幅 ──


def test_synergy_requires_equipment_affix_and_is_amped():
    pools = _pools()
    engine = SynergyEngine()
    zhutian_max = len(next(p for p in pools.paths if p.id == "zhutian").realms)

    def active(state):
        pc = resolve_player(state, pools)
        return apply_synergies(pc, state, pools, engine), pc

    base = PlayerState()
    base.path_realm["zhutian"] = zhutian_max
    ids0, pc0 = active(base)
    assert "emperor_thunder_judgment" not in ids0        # 没有「联动增幅」→ 组合联动不触发

    amped = _state_with("synergy_amp")
    amped.path_realm["zhutian"] = zhutian_max
    ids1, pc1 = active(amped)
    assert "emperor_thunder_judgment" in ids1
    # 遮天三条联动各带一条 final_dmg_mult，排在境界 reward 之后：
    # 境界 reward 部分原样不变，只有联动贡献 ×1.2
    tail0 = pc0.offense.final_dmg_mults[-len(ids0):]
    tail1 = pc1.offense.final_dmg_mults[-len(ids1):]
    assert pc0.offense.final_dmg_mults[:-len(ids0)] == pc1.offense.final_dmg_mults[:-len(ids1)]
    assert all(any(abs(x - v * 1.2) < 1e-9 for x in tail1) for v in tail0)
    assert len(tail1) == len(ids1)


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
    """装备升级曲线与逐级收入 = 客户端 equipment.yaml：20 + 8×等级；奇数级 +1 金/秒、偶数级 +0.5/击杀。"""
    pools = RoguePools(RNG(seed=11))
    assert pools.equip_upgrade_cost(0) == 20.0 and pools.equip_upgrade_cost(19) == 172.0
    assert pools.equip_max_level() == 20
    assert pools.equip_level_reward(1) == {"gold_per_sec_delta": 1.0}
    assert pools.equip_level_reward(2) == {"per_kill_gold_delta": 0.5}
    assert "milestone" not in pools.equip_level_reward(5)   # 元字段滤掉，只剩 effect
    assert [pools.is_milestone_level(lv) for lv in (5, 10, 15, 20)] == [True] * 4
    assert not any(pools.is_milestone_level(lv) for lv in (4, 9, 16))
    assert pools.is_guaranteed_positive(20) and not pools.is_guaranteed_positive(15)   # 仅 +20 保底正面
    s = PlayerState()
    for lv in (1, 2):
        s.accumulated_effects.append(pools.equip_level_reward(lv))
    assert gold_per_sec_of(s) == 1.0 and per_kill_bonus_of(s) == 0.5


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
