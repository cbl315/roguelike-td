"""数据 dataclass 定义（对应 data/*.yaml）。

这些是 content data 的类型；战斗运行态用 combat.damage.CombatStats。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class EquipAffixDef:
    """装备里程碑词条（equipment.yaml affixes——与客户端三选一同一池）。"""
    id: str
    name: str
    polarity: str               # positive / curse
    effect: dict[str, Any]      # 诅咒的 cost + benefit 已合并


@dataclass(frozen=True)
class SkillDef:
    id: str
    name: str
    rarity: str                 # N/SR/SSR/UR/EX
    tags: list[str]
    atk_ratio: float
    note: str = ""


@dataclass(frozen=True)
class BondDef:
    id: str
    name: str
    set: str
    effect: dict[str, Any]
    rarity: str = "N"           # N/SR/SSR/UR/EX（按 path 境界深度标档）
    is_seed: bool = False       # 是否体系种子（点了解锁体系）
    seed_path: str = ""         # 种子解锁的体系 path id
    seed_gold: float = 0.0      # 选了种子给的金币奖励
    pet_scope: str = "body"     # 宠魅三区：body 本体 / moxie 莫邪 / baiyanmeng 白魇魔（吞噬后并入本体）


@dataclass(frozen=True)
class RealmDef:
    """修炼路径里的一个境界。"""
    name: str
    bonds: list[str]              # 此境界需要的羁绊 id
    reward: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PathDef:
    """修炼路径（境界树）。由低→高多个境界组成。"""
    id: str
    name: str
    realms: list[RealmDef]


@dataclass(frozen=True)
class SetTier:          # 保留旧名兼容（已不再用于新逻辑，loader 仍提供）
    count: int
    devour: bool = False
    effect: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SetDef:
    id: str
    name: str
    tiers: list[SetTier]


@dataclass(frozen=True)
class SynergyDef:
    id: str
    name: str
    trigger: dict[str, Any]     # { all: [...] }
    effect: dict[str, Any]
    note: str = ""
    rarity: str = "N"           # N/SR/SSR/UR/EX（统一评价档；原 tier 字段合并，SS→EX）


@dataclass(frozen=True)
class EnemyHpCurve:
    base: float
    growth: float
    late: dict | None = None      # 后段超指数参数（from_wave / accel / peak_wave / growth_table），见 curves.late_hp_mult


@dataclass(frozen=True)
class EnemyCountCurve:
    base: int
    per_wave: float


@dataclass(frozen=True)
class WaveDurationCurve:
    base_seconds: int
    per_wave_seconds: int


@dataclass(frozen=True)
class WaveConfig:
    enemy_hp: EnemyHpCurve
    enemy_count: EnemyCountCurve
    wave_duration: WaveDurationCurve
    boss_every_n: int
    boss_total_hp_share: float
    elite_every_n: int
    main_quest_waves: int


@dataclass(frozen=True)
class IncomeDef:
    """收入参数与金币挑战怪参数（与客户端实际实现同口径，见 data/economy.yaml 注释）。
    2026-12-12：清波奖励 / 时间奖励取消（per_wave_clear / clear_per_wave / time_bonus_per_sec 已删），
    那份钱摊进击杀金币；挑战怪参数由 loader 从 economy.yaml 的 challenge 段并进来（都叫 challenge_*）。"""
    base_passive: float                 # 客户端无基础被动收入（=0；每秒金币只来自装备）
    per_kill: float                     # 普通怪击杀奖励（2026-12-12：原清波奖励摊进来，2.25 → 5.70）
    per_kill_elite: float = 7.45        # 精英波全精英
    per_kill_boss: float = 11.45        # Boss 本体
    econ_mult: float = 1.03             # 所有到账金币 ×此值（客户端 BuildState.add_gold）
    starting_gold: float = 0.0
    # 金币挑战怪（economy.yaml challenge 段；loader 从同名的 challenge_* 键填）
    challenge_count_tiers: tuple[tuple[int, int], ...] = ((1, 1), (6, 2), (13, 3))   # (from, count)
    challenge_max_wave: int = 20       # 金币挑战只到第几波；过了没有挑战（2026-12-13）
    challenge_hp_share_base: float = 0.08
    challenge_hp_share_per_level: float = 0.006
    challenge_reward_base: float = 8.0
    challenge_reward_per_level: float = 3.0
    challenge_telegraph_sec: float = 0.7
    challenge_fire_cd_sec: float = 2.6
    challenge_proj_dmg_mult: float = 0.8
    challenge_min_time_left_sec: float = 3.0
    challenge_proj_dmg_base: float = 40.0
    challenge_proj_dmg_per_level: float = 5.0


@dataclass(frozen=True)
class CostDef:
    draw_bond: float
    bond_draw_increment: float
    bond_draw_cap: float = 60.0          # 抽取成本上限（2026-12-15 校准回 60）
    bond_wave_allowance: int = 6         # 每波前 N 张按原价
    bond_wave_overage: float = 100.0     # 超出后每张加价（下一波重置）
    bond_wave_allowance_growth_from: int = 18   # 从这一波起每波原价额度 +1
    equipment_upgrade_base: float = 22.0
    equipment_upgrade_per_level: float = 8.0
    devour: float = 0.0                  # 客户端吞噬自动且免费
