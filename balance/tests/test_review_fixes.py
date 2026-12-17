"""2026-12-06 review 修复的回归测试（实现与设计不符的 8 条里落在模拟端的几项）。

每一项都对应一处"纸面有、实际没有"：
  - 兵字秘·御万兵：effect 键写错（armor_pen），两端静默忽略，UR 两个多月没效果
  - 池上限被压到持有数以下时不强制丢弃 → 超出的羁绊白吃加成（当时的触发方是断舍离；它 2026-12-13 换成了
    金币 −20% 的代价，现行词条池里没有词条再压池子上限，引擎两端仍支持——下面用一条合成的词条守着）
  - 不动如山：以"无控制技能"为由过滤，理由早已过期
  - 禁疗之印：只乘弹道吸血，节拍回复 / 击杀回血不乘（设计是回血全部 -70%；2026-12-14 起英雄血量逐拍结算，这条改成对总回血量）
  - 宠魅 / 斗破：数据齐全却不能选为起点
"""
from __future__ import annotations

from dataclasses import replace

import pytest

from td_balance import run_sim as rs
from td_balance import run_sim_flags
from td_balance import wave_sim as ws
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


@pytest.fixture(autouse=True)
def _standing_hero(monkeypatch):
    """这一组测试里的英雄站桩不躲（纯规则，读数不随默认打法变）。"""
    monkeypatch.setattr(run_sim_flags, "HERO_KITE", False)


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


def test_immovable_removes_stagger():
    """不动如山：波内敌人免疫控制 → 受击不被僵直 / 击退，照原速贴身。
    一个打不死怪的弱英雄（6 攻）站到第 1 波：第一只怪 4.4s 进射程、边挨打边被击退僵直，约 10.3s 才贴身；
    免疫控制后 9.0s 就贴上了。英雄只有 30 血（第 1 波接触一下 35）→ 贴身那一下就死，死得早就等于贴得早。
    （2026-12-17 前 20 波接触伤害 ×0.35 后两边读数顺延到 13.1 / 12.3 秒；节拍回血也撑了一点。）"""
    pc = PlayerCombat()
    pc.offense.atk = 6.0
    normal = rs._battle_outcome(pc, 1, P, 30.0, econ=ECON, challenge_mode="none")
    immovable = rs._battle_outcome(pc, 1, P, 30.0, deb={"id": "immovable", "debuff": {"immune_cc": True}},
                                   econ=ECON, challenge_mode="none")
    assert normal["hero_dead"] and immovable["hero_dead"]
    assert abs(normal["hero_dead_at"] - 13.1) < 1e-6 and abs(immovable["hero_dead_at"] - 12.3) < 1e-6
    assert any(b.get("debuff", {}).get("immune_cc") for b in rs._load_debuff_pool())


def _heal_seal_pc() -> PlayerCombat:
    """足够清场的英雄 + 两种回血各给一点（节拍回复 / 击杀回血；吸血 2026-12-14 删除）。"""
    pc = PlayerCombat()
    pc.offense.atk = 5.0e9
    pc.survival.regen_per_5s = 0.02
    pc.survival.heal_on_kill_pct = 0.004
    return pc


def test_heal_seal_multiplies_every_healing_source():
    """禁疗之印：所有回血一起 ×0.3（回归：此前只乘弹道吸血，节拍回复 / 击杀回血照常）。
    同一波、同一串事件，回血倍率 0.3 的总回血正好是 0.3 倍。"""
    def wave(healing_mult: float) -> ws.WaveOutcome:
        return ws.simulate_wave(10, 100.0, 2.0, 26.0, dps=5.0e9, hit=5.0e9, attack_speed=1.0, projectiles=1,
                                 use_ult=False, crit=0.5,
                                 hero=ws.Hero(hp=100.0, max_hp=1000.0, regen_per_5s=0.02,
                                              heal_on_kill_pct=0.004, healing_mult=healing_mult))
    plain, sealed = wave(1.0), wave(0.3)
    assert plain.kills == sealed.kills == 8 and not plain.hero_dead and not sealed.hero_dead   # 计时结束杀 8 只、路上 2 只
    assert is_equal(plain.hero_heal, 136.0) and is_equal(sealed.hero_heal, 40.8)      # 两处回血合计 136 → ×0.3
    assert is_equal(sealed.hero_hp - 100.0, 0.3 * (plain.hero_hp - 100.0))
    # 接线：Boss Debuff 的 healing_mult 真的传到了英雄身上（节拍回复 / 击杀回血都被乘）
    debuff = next(b for b in rs._load_debuff_pool() if b["id"] == "heal_seal")
    assert debuff["debuff"]["healing_mult"] == 0.3
    pc = _heal_seal_pc()
    regen_only = rs._battle_outcome(pc, 3, P, 500.0, econ=ECON)
    regen_sealed = rs._battle_outcome(pc, 3, P, 500.0, deb=debuff, econ=ECON)
    assert regen_only["hero_heal"] > 0.0 and regen_sealed["hero_heal"] < regen_only["hero_heal"]
    assert regen_sealed["hero_hp"] < regen_only["hero_hp"]


def is_equal(a: float, b: float) -> bool:
    return abs(a - b) < 1e-6 * max(1.0, abs(a), abs(b))


def test_every_starting_path_runs_a_full_run():
    """四个体系都能当起点（第一个种子）跑完整局（宠魅 / 斗破不再是"数据在、进不去"）。"""
    for pid in STARTING_PATHS:
        result = rs.simulate_run(seed=11, strategy=SimpleStrategy(fixed_path=pid))
        assert result.death_wave >= 2, pid   # 至少活过第一波（death_wave = 死在第几波，通关 = 31）
    assert set(STARTING_PATHS) == {"zhutian", "xingchenbian", "chongmei", "doupo"}
