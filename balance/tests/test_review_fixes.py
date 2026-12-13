"""2026-12-06 review 修复的回归测试（实现与设计不符的 8 条里落在模拟端的几项）。

每一项都对应一处"纸面有、实际没有"：
  - 兵字秘·御万兵：effect 键写错（armor_pen），两端静默忽略，UR 两个多月没效果
  - 池上限被压到持有数以下时不强制丢弃 → 超出的羁绊白吃加成（当时的触发方是断舍离；它 2026-12-13 换成了
    金币 −20% 的代价，现行词条池里没有词条再压池子上限，引擎两端仍支持——下面用一条合成的词条守着）
  - 不动如山：以"无控制技能"为由过滤，理由早已过期
  - 禁疗之印：只乘弹道吸血，节拍回复 / 击杀回血不乘（设计是回血全部 -70%）
  - 宠魅 / 斗破：数据齐全却不能选为起点
"""
from __future__ import annotations

from dataclasses import replace

from td_balance import run_sim as rs
from td_balance import curves
from td_balance.combat_stats import PlayerCombat, resolve_player
from td_balance.economy import load_economy_params
from td_balance.loader import load_equipment_affixes, load_wave_params
from td_balance.player import ActionType, PlayerState
from td_balance.rogue_pools import RoguePools
from td_balance.rng import RNG
from td_balance.strategy import (STARTING_PATHS, SimpleStrategy, take_affix)

AFFIX = {a.id: a for a in load_equipment_affixes()}
POOL_SHRINK = replace(AFFIX["minimalism"], id="pool_shrink", name="压缩池子",
                      effect={"bond_pool_capacity_delta": -2})   # 合成的：现行词条池里没有词条动池子上限
P = load_wave_params()
ECON = load_economy_params()


def test_bing_secret_grants_armor_pen():
    """兵字秘·御万兵（UR）必须真的加穿甲——两端解析器同口径。"""
    pools = RoguePools(RNG(seed=1))
    state = PlayerState()
    state.path_realm = {"zhutian": 0}
    state.bond_pool = ["zt_jm_bing"]
    pc = resolve_player(state, pools)
    assert abs(pc.offense.armor_pen - 0.15) < 1e-9


def test_pool_shrinking_affix_forces_discard_down_to_new_capacity():
    """池满（10 张）时拿到压池子上限的词条：上限降到 8，必须立刻丢到 8 张（客户端丢够才能关面板）。"""
    pools = RoguePools(RNG(seed=1))
    state = PlayerState()
    state.path_realm = {"zhutian": 0, "generic_phys": 0}
    state.bond_pool = ["rw_p1", "rw_p2", "rw_p3", "rw_p4"]          # 通用符文：最该丢
    state.bond_pool += ["zt_lunhai_daojing", "zt_lunhai_kuhai", "zt_lunhai_mingquan", "zt_lunhai_shenqiao",
                        "zt_hualong_spine_1", "zt_hualong_spine_2"]  # 其余是体系卡
    generic = {b.id for b in pools.bonds if b.set == "generic"}
    state.bond_pool = [b for b in state.bond_pool if b in {x.id for x in pools.bonds}]
    assert len(state.bond_pool) == 10
    actions: list = []
    forced = take_affix(state, POOL_SHRINK, ECON, pools, actions.append)
    assert forced == 2 and len(state.bond_pool) == 8 == state.bond_pool_capacity
    left_generic = [b for b in state.bond_pool if b in generic]
    assert len(left_generic) == 2, "先丢通用符文"
    assert [a.type for a in actions] == [ActionType.DISCARD_BOND] * 2


def test_pool_shrinking_affix_without_overflow_discards_nothing():
    pools = RoguePools(RNG(seed=1))
    state = PlayerState()
    state.path_realm = {"zhutian": 0}
    state.bond_pool = ["zt_lunhai_daojing", "zt_lunhai_kuhai"]
    assert take_affix(state, POOL_SHRINK, ECON, pools) == 0
    assert len(state.bond_pool) == 2 and state.bond_pool_capacity == 8


def test_immovable_removes_stagger_relief_and_is_in_pool():
    """不动如山：波内敌人免疫控制 → 受击硬直带来的压力减免归零。"""
    pc = PlayerCombat()
    pc.offense.atk = 5.0e9
    base = rs._stagger_relief(pc, 10, P, None)
    assert base > 0.0
    assert rs._stagger_relief(pc, 10, P, {"debuff": {"immune_cc": True}}) == 0.0
    assert any(b.get("debuff", {}).get("immune_cc") for b in rs._load_debuff_pool())


def _heal_seal_pc() -> PlayerCombat:
    """足够清场的英雄 + 三种回血各给一点（弹道吸血 / 节拍回复 / 击杀回血）。"""
    pc = PlayerCombat()
    pc.offense.atk = 5.0e9
    pc.survival.lifesteal_pct = 0.01
    pc.survival.regen_per_5s = 0.02
    pc.survival.heal_on_kill_pct = 0.004
    return pc


def test_heal_seal_multiplies_every_healing_source():
    """禁疗之印：三处回血一起 ×0.3（回归：此前只乘弹道吸血，节拍回复 / 击杀回血照常）。"""
    debuff = next(b for b in rs._load_debuff_pool() if b["id"] == "heal_seal")
    plain = rs._battle_outcome(_heal_seal_pc(), 3, P, 500.0, econ=ECON)
    sealed = rs._battle_outcome(_heal_seal_pc(), 3, P, 500.0, deb=debuff, econ=ECON)
    assert plain["cleared"] and sealed["cleared"]
    # 只乘吸血的旧实现也能回一部分血；三处都乘之后明显回得更少
    assert sealed["core_damage"] > plain["core_damage"] + 0.5 * 1000.0 * 0.02
    pc = _heal_seal_pc()
    pc.survival.lifesteal_pct = 0.0                     # 去掉吸血：剩下的节拍回复 / 击杀回血也必须被乘
    regen_only = rs._battle_outcome(pc, 3, P, 500.0, econ=ECON)
    regen_sealed = rs._battle_outcome(pc, 3, P, 500.0, deb=debuff, econ=ECON)
    assert regen_only["core_damage"] < regen_sealed["core_damage"]


def test_every_starting_path_runs_a_full_run():
    """四个体系都能当起点（第一个种子）跑完整局（宠魅 / 斗破不再是"数据在、进不去"）。"""
    for pid in STARTING_PATHS:
        result = rs.simulate_run(seed=11, strategy=SimpleStrategy(fixed_path=pid))
        assert result.death_wave >= 2, pid   # 至少活过第一波（death_wave = 死在第几波，通关 = 31）
    assert set(STARTING_PATHS) == {"zhutian", "xingchenbian", "chongmei", "doupo"}
