"""联动引擎单测 — 验证境界树对齐后的触发判定。"""
from __future__ import annotations

from td_balance.player import PlayerState
from td_balance.rng import RNG
from td_balance.rogue_pools import RoguePools
from td_balance.synergy_engine import SynergyEngine


def _state_with_skills(skills: dict[str, int]) -> PlayerState:
    s = PlayerState()
    s.skills = skills
    return s


def test_bond_devoured_set_requires_max_realm():
    """修满顶级境界才触发 bond_devoured_set。"""
    pools = RoguePools(RNG(seed=1))
    engine = SynergyEngine()
    # zhutian 有 9 境界，需 path_realm=9（全部完成）
    s = _state_with_skills({"emperor_fist": 1})
    s.path_realm = {"zhutian": 8}   # 未满（第 8 境，差 1）
    active = engine.active(s, pools)
    ids = [a.id for a in active]
    assert "zhutian_emperor_fist" not in ids

    s.path_realm = {"zhutian": 9}   # 修满
    active = engine.active(s, pools)
    ids = [a.id for a in active]
    assert "zhutian_emperor_fist" in ids


def test_no_trigger_when_conditions_unmet():
    pools = RoguePools(RNG(seed=1))
    engine = SynergyEngine()
    s = _state_with_skills({"emperor_fist": 1})
    s.path_realm = {}   # 没修任何体系
    active = engine.active(s, pools)
    assert all(a.id != "zhutian_emperor_fist" for a in active)


def test_triple_synergy_emperor_thunder():
    """三重联动：天帝雷罚（遮天 + 天帝拳 + 联动增幅）。"""
    pools = RoguePools(RNG(seed=1))
    engine = SynergyEngine()
    s = PlayerState()
    s.path_realm = {"zhutian": 9}
    # 没选词条「联动增幅」：天帝之拳（两重）触发，天帝雷罚（三重）不触发
    ids = [a.id for a in engine.active(s, pools)]
    assert "zhutian_emperor_fist" in ids
    assert "emperor_thunder_judgment" not in ids
    # 选了词条「联动增幅」（equipment_affix: synergy_amp）→ 三重触发
    s.equip_affix_ids = ["synergy_amp"]
    ids = [a.id for a in engine.active(s, pools)]
    assert "emperor_thunder_judgment" in ids


def test_all_synergies_require_devoured_set():
    """所有联动都必须有 bond_devoured_set 条件（取消 bond_owned / skill_owned 后的回归测试）。
    重构后：技能改为体系入口，修满体系 = 自动拥有起点技能，故不再有纯 skill_owned 联动。
    """
    pools = RoguePools(RNG(seed=1))
    engine = SynergyEngine()
    for syn in engine.synergies:
        conditions = syn.trigger.get("all", [])
        has_devoured = any("bond_devoured_set" in c for c in conditions)
        assert has_devoured, f"联动 {syn.id} 缺少 bond_devoured_set 条件"


def test_synergy_count():
    """联动总数 = 11（遮天3 + 星辰变3 + 宠魅3 + 斗破2）。"""
    engine = SynergyEngine()
    assert len(engine.synergies) == 11


# ── Bug 回归测试 ──

def test_bond_owned_not_in_synergy_triggers():
    """Bug: bond_owned 门槛太低（一个羁绊+词条就触发），已取消。
    回归：所有联动都不含 bond_owned 条件。
    """
    engine = SynergyEngine()
    for syn in engine.synergies:
        conditions = syn.trigger.get("all", [])
        for cond in conditions:
            assert "bond_owned" not in cond, f"{syn.id} still has bond_owned"


def test_devour_does_not_disable_synergy():
    """Bug: 吞噬后 bond_owned 联动丢失。已改为 bond_devoured_set。
    回归：修满体系后联动仍触发（bond_devoured_set 不依赖 bond_pool）。
    """
    pools = RoguePools(RNG(seed=1))
    engine = SynergyEngine()
    s = _state_with_skills({"emperor_fist": 1})
    s.path_realm = {"zhutian": 9}  # 修满
    # 即使 bond_pool 为空（全部吞噬了），联动仍然触发
    s.bond_pool = []
    active = engine.active(s, pools)
    ids = [a.id for a in active]
    assert "zhutian_emperor_fist" in ids, "synergy should trigger even with empty bond_pool after devour"


def test_triple_synergies_have_3_conditions():
    """EX 联动的条件数检查（重构后九秘合一=1条件，天帝雷罚=2条件）。"""
    engine = SynergyEngine()
    for syn in engine.synergies:
        conditions = syn.trigger.get("all", [])
        if syn.rarity and syn.rarity.upper() == "EX":
            # 重构后：九秘合一=1条件(bond_devoured_set)，天帝雷罚=2条件(+equipment_affix)
            assert len(conditions) <= 2, f"EX 联动 {syn.id} 条件数 {len(conditions)}，预期 ≤2"


# ── 2026-12：本体系联动（path_realm 条件）+ 可达性守卫 ──


def _ids(engine: SynergyEngine, state: PlayerState, pools: RoguePools) -> set[str]:
    return {a.id for a in engine.active(state, pools)}


def _realms(pools: RoguePools, pid: str) -> int:
    return len(next(p for p in pools.paths if p.id == pid).realms)


def test_blackhole_requires_matching_rune_series():
    """「黑洞·吞噬万物」：星辰变修满 + 符文·奥术已完成 ≥2 境。
    原条件 equipment_affix: magic_amp——词条池里不存在，永不可达。"""
    pools = RoguePools(RNG(seed=1))
    engine = SynergyEngine()
    full = _realms(pools, "xingchenbian")
    s = PlayerState()
    s.path_realm = {"xingchenbian": full}
    assert "xingchenbian_blackhole" not in _ids(engine, s, pools)
    s.path_realm = {"xingchenbian": full, "generic_magic": 1}
    assert "xingchenbian_blackhole" not in _ids(engine, s, pools)    # 1 境不够
    s.path_realm = {"xingchenbian": full, "generic_summon": 4}
    assert "xingchenbian_blackhole" not in _ids(engine, s, pools)    # 错系的符文不算
    s.path_realm = {"xingchenbian": full, "generic_magic": 2}
    assert "xingchenbian_blackhole" in _ids(engine, s, pools)


def test_zidi_requires_summon_rune_series():
    """「紫帝降临」：宠魅修满 + 符文·灵契已完成 ≥2 境。"""
    pools = RoguePools(RNG(seed=1))
    engine = SynergyEngine()
    full = _realms(pools, "chongmei")
    s = PlayerState()
    s.path_realm = {"chongmei": full}
    assert "chongmei_zidi" not in _ids(engine, s, pools)
    s.path_realm = {"chongmei": full, "generic_summon": 2}
    assert "chongmei_zidi" in _ids(engine, s, pools)


def test_every_synergy_condition_is_reachable():
    """可达性守卫：equipment_affix 引用的词条必须在装备池里；
    bond_devoured_set / path_realm 引用的体系必须存在（防止再出现 magic_amp 这类池外引用）。"""
    pools = RoguePools(RNG(seed=1))
    engine = SynergyEngine()
    affix_ids = {a.id for a in pools.equip_affixes}
    path_ids = {p.id for p in pools.paths}
    for syn in engine.synergies:
        for cond in syn.trigger.get("all", []):
            if "equipment_affix" in cond:
                assert cond["equipment_affix"] in affix_ids, f"{syn.id} 引用了池外词条"
            if "bond_devoured_set" in cond:
                assert cond["bond_devoured_set"] in path_ids, f"{syn.id} 引用了不存在的体系"
            if "path_realm" in cond:
                assert all(pid in path_ids for pid in cond["path_realm"]), f"{syn.id} 引用了不存在的体系"


def test_affix_condition_only_counts_equipment_milestones():
    """联动词条条件只认装备里程碑已选词条（客户端 SynergyEngine._has_affix 同口径）。"""
    pools = RoguePools(RNG(seed=1))
    engine = SynergyEngine()
    s = PlayerState()
    s.path_realm = {"zhutian": _realms(pools, "zhutian")}
    s.skills = {"emperor_fist": 1}                           # 技能不算
    assert "emperor_thunder_judgment" not in _ids(engine, s, pools)
    s.equip_affix_ids.append("synergy_amp")
    assert "emperor_thunder_judgment" in _ids(engine, s, pools)
