"""特殊效果精确建模单测 — 连锁弹射的 DPS 乘数。

（2026-12-06：变身 / 追击随遗留的 affixes.yaml 一并删除——客户端没有这些机制。）
"""
from __future__ import annotations

import math

from td_balance.combat_stats import Special


def test_chain_mult_no_bounces():
    sp = Special()
    assert sp.chain_mult() == 1.0


def test_chain_mult_with_bounces():
    """3 弹，decay 0.7：1 + 0.7 + 0.49 + 0.343 = 2.533。"""
    sp = Special(chain_extra_bounces=3)
    m = sp.chain_mult(decay=0.7)
    assert math.isclose(m, 2.533, rel_tol=0.01)


def test_resolve_player_picks_up_realm_reward():
    """resolve_player 应把境界 reward 的属性累加进 PlayerCombat。
    path_realm[id] = 已完成的境界数；修满 = len(realms)（全部完成）。
    以遮天体系为例：修满后各境界的 final_dmg_mult reward 应全部拾取。
    """
    from td_balance.combat_stats import resolve_player
    from td_balance.player import PlayerState
    from td_balance.rng import RNG
    from td_balance.rogue_pools import RoguePools
    pools = RoguePools(RNG(seed=1))
    state = PlayerState()
    # 找 zhutian path，设为全部完成（path_realm = len(realms)）
    for p in pools.paths:
        if p.id == "zhutian":
            state.path_realm = {"zhutian": len(p.realms)}   # 全部境界完成
            break
    pc = resolve_player(state, pools)
    # 遮天各境界 reward 累加进 offense.final_dmg_mults（王体 0.35 + 皇体 0.7 + 帝体 1.75 …）
    assert len(pc.offense.final_dmg_mults) > 0
