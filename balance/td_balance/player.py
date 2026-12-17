"""玩家状态 + 动作记录（与客户端 BuildState 同构）。

跟踪经济/构筑状态：金币、羁绊池、已吞噬羁绊、持续效果池、境界进度、装备。
战斗数值由 combat_stats.resolve_player 从这里构造。

2026-12 对齐轮（客户端为准）：新增 devoured_bonds（吞噬后效果保留）、accumulated_effects
（境界奖励 + 装备逐级收入）、bonds_drawn（整局累计的抽卡计数）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class ActionType(str, Enum):
    """大厅里玩家可做的操作（客户端 lobby.gd / build_state.gd）。"""
    CHOOSE_PATH = "choose_path"      # 开局选体系 / 抽到种子解锁体系
    DRAW_BOND = "draw_bond"          # 付费抽羁绊（3 选 1）
    BOND_REROLL = "bond_reroll"      # 抽卡内的免费刷新
    REFUND_DRAW = "refund_draw"      # 池满且没有更优的卡 → 取消替换，原额退款
    UPGRADE_EQUIP = "upgrade_equip"  # 升装备（逐级收入；里程碑出词条）
    REFINE_EQUIP = "refine_equip"    # +24 后精炼（贵的一次性强化）
    DEVOUR = "devour"                # 境界吞噬（自动、免费）
    DISCARD_BOND = "discard_bond"    # 池上限被压到持有数以下后被迫丢弃超额羁绊（2026-12-13 起现行词条池里没有词条动池上限）


@dataclass
class Action:
    """一次大厅操作的记录（供统计）。"""
    type: ActionType
    cost: float = 0.0          # 花的金币（收入类动作为正数额度）
    detail: str = ""           # 如抽到的羁绊名、升到几级


@dataclass
class PlayerState:
    """一局玩家的经济/构筑状态。"""
    gold: float = 0.0
    # 羁绊池（id 列表，上限 bond_pool_capacity）
    bond_pool: list[str] = field(default_factory=list)
    # 已吞噬的羁绊：效果保留（assemble 时与池中羁绊一起算）、不再抽到、联动仍算拥有
    devoured_bonds: list[str] = field(default_factory=list)
    # 持续效果池：境界奖励 + 装备逐级收入（客户端 BuildState.accumulated_effects）
    accumulated_effects: list[dict] = field(default_factory=list)
    # 装备里程碑词条（持续类 effect）与已选 id（联动 equipment_affix 触发用）
    equip_affixes: list[dict] = field(default_factory=list)
    equip_affix_ids: list[str] = field(default_factory=list)
    equip_refinements: list[str] = field(default_factory=list)   # 已购买的精炼 id（+24 后）
    equip_guard_cleared: int = 0   # 装备里程碑守卫已通过级（5/10/15/20）
    bond_pool_capacity: int = 10
    bonds_drawn: int = 0                   # 本局已抽羁绊次数（递增成本，整局累计不清零）
    wave: int = 0                          # 当前波次（大厅对应的那一波；strategy.spend_lobby 开头写入）
    wave_bonds_drawn: int = 0              # 本波已拿卡的抽卡次数（每波原价额度用；每波清零）
    last_bond_draw_paid: float = 0.0       # 最近一次抽卡的实付金额（取消替换时原额退款）
    # 已吞噬池（套系 id）—— 旧字段，保留兼容
    devoured_sets: list[str] = field(default_factory=list)
    # 修炼路径进度：{path_id: 已完成境界数}（境界树）
    path_realm: dict[str, int] = field(default_factory=dict)
    # 技能（id → level）—— 旧字段，保留兼容
    skills: dict[str, int] = field(default_factory=dict)
    # 装备等级（0–20）
    equip_level: int = 0
    # 第三魂宠（千年境三选一：dragon/flower/wind；空=未选）
    third_pet_id: str = ""
    # 全局操作历史（每波一组）
    history: list[list[Action]] = field(default_factory=list)

    @property
    def bond_pool_full(self) -> bool:
        return len(self.bond_pool) >= self.bond_pool_capacity

    def begin_wave(self) -> None:
        """每波开始：开新的操作组；本波的抽卡原价额度重新计。"""
        self.history.append([])
        self.wave_bonds_drawn = 0

    def mark_bond_draw(self, cost: float) -> None:
        """付费抽卡（客户端 lobby.open_bond）：本局计数 +1、本波计数 +1、记实付。"""
        self.bonds_drawn += 1
        self.wave_bonds_drawn += 1
        self.last_bond_draw_paid = cost

    def refund_bond_draw(self) -> None:
        """没拿卡就关面板（客户端 lobby.close → BuildState.refund_bond_draw）：原额退款，两个计数回退。"""
        self.bonds_drawn -= 1
        self.wave_bonds_drawn -= 1
        self.add_gold(self.last_bond_draw_paid)

    def add_gold(self, amount: float) -> None:
        self.gold += amount

    def spend(self, amount: float) -> bool:
        """花钱；不够返回 False 不扣。"""
        if self.gold < amount:
            return False
        self.gold -= amount
        return True

    def record(self, action: Action) -> None:
        if self.history:
            self.history[-1].append(action)

    def ops_this_wave(self) -> list[Action]:
        return self.history[-1] if self.history else []

    def devoured_realm_count(self) -> int:
        """已吞噬境界总数（各体系已完成境界数之和）。"""
        return sum(max(0, int(v)) for v in self.path_realm.values())

    def owned_bond_ids(self) -> list[str]:
        """池中 + 已吞噬的全部羁绊（抽取时需排除）。"""
        return list(self.bond_pool) + [b for b in self.devoured_bonds if b not in self.bond_pool]
