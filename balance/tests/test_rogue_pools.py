"""抽取池单测 — 验证羁绊 3 选 1 生成 + 重投。"""
from __future__ import annotations

from td_balance.rng import RNG
from td_balance.rogue_pools import KIND_BOND, RoguePools


def test_bond_offers():
    """羁绊 3 选 1 返回 3 个羁绊。"""
    pools = RoguePools(RNG(seed=3))
    offers = pools.draw_bond_offers()
    assert len(offers) == 3
    assert all(o.kind == KIND_BOND for o in offers)


def test_reroll_replaces_all_when_no_lock():
    """无锁定时，重投替换全部 3 个。"""
    pools = RoguePools(RNG(seed=99))
    first = pools.draw_bond_offers()
    second = pools.reroll(first, lambda: pools.draw_bond_offers())
    assert len(second) == 3
    # 极大概率不同（id 集合）
    assert {o.id for o in first} != {o.id for o in second}


def test_reproducible_with_same_seed():
    """同种子 → 同序列（可复现）。"""
    p1 = RoguePools(RNG(seed=123))
    p2 = RoguePools(RNG(seed=123))
    o1 = p1.draw_bond_offers()
    o2 = p2.draw_bond_offers()
    assert [o.id for o in o1] == [o.id for o in o2]
