"""+24 精炼系统（2026-12-17）：满级后一次性、贵但超值的机制/数值强化。"""
from __future__ import annotations

from td_balance import run_sim as rs
from td_balance import run_sim_flags
from td_balance import wave_sim as ws
from td_balance.combat_stats import resolve_player
from td_balance.economy import load_economy_params
from td_balance.loader import load_wave_params
from td_balance.player import ActionType, PlayerState
from td_balance.rogue_pools import RoguePools
from td_balance.rng import RNG
from td_balance.strategy import SimpleStrategy, earn, gold_mult_of


DEFS = {r["id"]: r for r in RoguePools(RNG(seed=1)).equip_refinements()}
POOLS = RoguePools(RNG(seed=2))
ECON = load_economy_params()
P = load_wave_params()


def test_refinement_catalog_has_mechanic_and_stat_choices():
    assert set(DEFS) == {"refine_lifesteal", "refine_dodge", "refine_fortify", "refine_might", "refine_vitality"}
    # 贵但是超值：单项 9000–14000 金，效果明显（吸血/闪避/减伤 或 大输出/大生存）
    assert all(9000 <= float(d["cost"]) <= 14000 for d in DEFS.values())
    assert float(DEFS["refine_might"]["cost"]) >= 10000
    assert DEFS["refine_lifesteal"]["effect"]["lifesteal_pct"] > 0.0
    assert DEFS["refine_dodge"]["effect"]["dodge_chance"] >= 0.15
    assert DEFS["refine_fortify"]["effect"]["dmg_taken_mult"] < 0.0
    assert DEFS["refine_might"]["effect"]["final_dmg_mult"] >= 1.0
    assert DEFS["refine_vitality"]["effect"]["hp_pct_delta"] >= 0.5


def test_refinement_locked_until_max_and_one_time_purchase():
    strat = SimpleStrategy()
    state = PlayerState(gold=50000.0)
    state.equip_level = 23
    state.path_realm = {"zhutian": 0}
    acts: list = []
    assert strat._try_refinement(state, POOLS, 20, acts.append) == "skip"
    assert state.equip_refinements == [] and acts == []
    state.equip_level = 24
    assert strat._try_refinement(state, POOLS, 20, acts.append) == "bought"
    assert len(state.equip_refinements) == 1 and state.equip_refinements[0] == "refine_lifesteal"
    assert acts[-1].type == ActionType.REFINE_EQUIP
    assert acts[-1].cost == float(DEFS["refine_lifesteal"]["cost"])
    assert state.gold == 50000.0 - float(DEFS["refine_lifesteal"]["cost"])
    # 已买过的不会再买第二次（pick_refinement 跳过）
    first = state.equip_refinements[0]
    r = strat.pick_refinement(state, POOLS)
    assert r is None or r["id"] != first


def test_refinement_effects_flow_into_combat_and_survival():
    state = PlayerState(gold=0.0)
    for rid in ("refine_lifesteal", "refine_dodge", "refine_fortify", "refine_might", "refine_vitality"):
        state.accumulated_effects.append(dict(DEFS[rid]["effect"]))
    pc = resolve_player(state, POOLS)
    s = pc.survival
    assert abs(s.lifesteal_pct - 0.02) < 1e-9 and abs(s.lifesteal_cap_pct_per_sec - 0.08) < 1e-9
    assert abs(s.dodge_chance - 0.20) < 1e-9
    assert abs(s.dmg_taken_mult - (-0.30)) < 1e-9
    assert abs(s._hp_pct_bonus - 0.80) < 1e-9
    assert abs(s.regen_per_5s - (0.01 + 0.02)) < 1e-9
    assert 1.5 in pc.offense.final_dmg_mults


def test_dodge_reduces_expected_damage_in_wave_sim():
    def hit_damage(dodge: float) -> float:
        o = ws.simulate_wave(1, 1.0e9, 0.0, 15.0, wave=21, dps=0.0, hit=0.0, attack_speed=1.0, projectiles=1,
                             use_ult=False, damage_mult=1.0,
                             hero=ws.Hero(hp=1.0e6, max_hp=1.0e6, dodge_chance=dodge))
        return o.hero_damage
    plain, dodged = hit_damage(0.0), hit_damage(0.20)
    assert plain > 0.0 and abs(dodged - plain * 0.80) < 1e-6


def test_lifesteal_heals_with_per_second_cap_in_wave_sim():
    hero = ws.Hero(hp=500.0, max_hp=1000.0, lifesteal_pct=0.02, lifesteal_cap_pct_per_sec=0.08)
    tr = ws._HeroTrack(hero)
    tr.lifesteal(1000.0, 0.0)          # 20 hp
    assert abs(tr.hp - 520.0) < 1e-9
    tr.lifesteal(1.0e9, 0.2)           # 本秒上限 80，剩 60
    assert abs(tr.hp - 580.0) < 1e-9
    tr.lifesteal(1.0e9, 0.4)           # 预算用完
    assert abs(tr.hp - 580.0) < 1e-9
    tr.lifesteal(1000.0, 1.1)          # 窗口滑出，重新有额度
    assert abs(tr.hp - 600.0) < 1e-9


def test_refinement_greedy_only_buys_when_affordable():
    state = PlayerState(gold=100.0)
    state.equip_level = 24
    state.path_realm = {"zhutian": 0}
    strat = SimpleStrategy()
    acts: list = []
    assert strat._try_refinement(state, POOLS, 20, acts.append) == "skip"
    assert state.equip_refinements == [] and state.gold == 100.0
