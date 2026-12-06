"""联动引擎 (B-3) — 根据玩家状态重算 active 联动规则（与客户端 synergy_engine.gd 同口径）。

触发条件（GDD §7，对齐境界树）：
  - bond_devoured_set: <path_id>          → 该体系修满所有境界（path_realm[id] >= len(realms)）
  - path_realm: {path_id: ">=N"}          → 该体系已完成境界数 ≥ N（本体系联动）
  - affix_owned / equipment_affix: <id>   → 装备里程碑已选该词条（按 id 精确匹配；池外词条不可达）

效果：返回 active 联动的 effect dict 列表，供 resolve_player 累加。

纯逻辑、可单测。
"""
from __future__ import annotations

from .combat_stats import scaled_effect
from .loader import load_synergies
from .schemas import SynergyDef


def _min_realm(spec: str) -> int:
    """把 '>=2' 解析成 2；兼容裸数字 '2'。"""
    s = str(spec).strip()
    return int(s[2:]) if s.startswith(">=") else int(s)


class SynergyEngine:
    """联动规则引擎。加载一次，多次查询。"""

    def __init__(self) -> None:
        self.synergies: list[SynergyDef] = load_synergies()

    def active(self, state, pools) -> list[SynergyDef]:
        """返回当前所有满足触发条件的联动。"""
        result: list[SynergyDef] = []
        for syn in self.synergies:
            if self._check(syn, state, pools):
                result.append(syn)
        return result

    def _check(self, syn: SynergyDef, state, pools) -> bool:
        """检查一条联动：trigger.all 里所有条件都满足。"""
        conditions = syn.trigger.get("all", [])
        for cond in conditions:
            if not self._check_one(cond, state, pools):
                return False
        return True

    def _check_one(self, cond: dict, state, pools) -> bool:
        """检查单个触发条件。cond 是 {key: value} 单键 dict。"""
        for key, val in cond.items():
            if key == "bond_devoured_set":
                # 该体系修满顶级境界
                realms = self._path_realms(val, pools)
                if realms is None:
                    return False
                return state.path_realm.get(val, 0) >= len(realms)
            elif key == "path_realm":
                # 体系进度：{path_id: ">=N"} —— 已完成境界数 ≥ N，多项须全部满足
                if not isinstance(val, dict):
                    return False
                return all(state.path_realm.get(str(pid), 0) >= _min_realm(spec)
                           for pid, spec in val.items())
            elif key in ("affix_owned", "equipment_affix"):
                return self._has_affix(val, state)
            elif key == "bond_owned":
                # 兼容旧：羁绊在池中（含已吞噬——客户端 devoured_bonds 仍算 owned）
                return val in state.bond_pool or val in getattr(state, "devoured_bonds", [])
        return False

    def _path_realms(self, path_id: str, pools):
        for p in pools.paths:
            if p.id == path_id:
                return p.realms
        return None

    def _has_affix(self, affix_id: str, state) -> bool:
        """玩家是否已选该装备词条（equip_affix_ids，按 id 精确匹配）。
        与客户端 SynergyEngine._has_affix 同口径——只查装备里程碑词条。"""
        return affix_id in getattr(state, "equip_affix_ids", [])


def apply_synergies(pc, state, pools, engine: SynergyEngine) -> list[str]:
    """把 active 联动的 effect 累加进 PlayerCombat，返回触发的联动 id 列表。

    词条「联动增幅」：所有联动效果 ×(1 + synergy_effect_mult)（与客户端同口径）。
    """
    active = engine.active(state, pools)
    mult = 1.0 + pc.special.synergy_effect_mult
    for syn in active:
        if syn.effect:
            pc.accumulate(scaled_effect(syn.effect, mult))
    return [s.id for s in active]
