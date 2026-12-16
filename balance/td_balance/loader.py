"""YAML → dataclass 加载器。

把 data/*.yaml 读成 td_balance.schemas 的 dataclass，
供后续模块（抽取池/联动引擎）使用。B-1 仅加载 waves（曲线用）；
其余 schema 已定义但加载逻辑在 B-2 完善。

路径默认指向本包同级 ./data。
"""
from __future__ import annotations

from pathlib import Path

import yaml

from .curves import WaveParams
from .schemas import (
    BondDef,
    CostDef,
    EnemyCountCurve,
    EnemyHpCurve,
    EquipAffixDef,
    IncomeDef,
    PathDef,
    RealmDef,
    SetDef,
    SetTier,
    SkillDef,
    SynergyDef,
    WaveConfig,
    WaveDurationCurve,
)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _load(name: str) -> dict:
    path = DATA_DIR / f"{name}.yaml"
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


# ── waves ──（B-1 核心：curves.py 需要）

def _int_key_table(section: dict, key: str) -> dict[int, float] | None:
    """waves.yaml 里的逐波表（键是波次）。没有这一段 / 这张表 = None（用 WaveParams 的默认值）。"""
    table = (section or {}).get(key)
    return {int(k): float(v) for k, v in table.items()} if table else None


def load_wave_params() -> WaveParams:
    """从 data/waves.yaml 构造 WaveParams。"""
    d = _load("waves")
    hp = d["enemy_hp"]
    cnt = d["enemy_count"]
    dur = d["wave_duration"]
    boss = d["boss"]
    elite = d["elite"]
    mq = d["main_quest"]
    late = hp.get("late") or {}
    early_dmg = (d.get("enemy_damage") or {}).get("early") or {}
    return WaveParams(
        hp_base=hp["base"],
        hp_growth=hp["growth"],
        late_from_wave=int(late.get("from_wave", 10 ** 9)),
        late_accel=float(late.get("accel", 1.0)),
        late_peak_wave=int(late.get("peak_wave", 0)),
        late_growth_table=({int(k): float(v) for k, v in late["growth_table"].items()}
                           if late.get("growth_table") else None),
        early_damage_mult=float(early_dmg.get("mult", 1.0)),
        early_damage_until_wave=int(early_dmg.get("until_wave", 0)),
        late_damage_mult_table=_int_key_table((d.get("enemy_damage") or {}).get("late", {}), "mult_table"),
        count_base=cnt["base"],
        count_per_wave=cnt["per_wave"],
        duration_base=dur["base_seconds"],
        duration_per_wave=dur["per_wave_seconds"],
        boss_every_n=boss["every_n_waves"],
        boss_share=boss["total_hp_share"],
        elite_every_n=elite["every_n_waves"],
        main_quest_waves=mq["waves"],
    )


def load_wave_config() -> WaveConfig:
    """完整 WaveConfig（schemas），供需要原始结构的模块用。"""
    d = _load("waves")
    return WaveConfig(
        enemy_hp=EnemyHpCurve(
            base=d["enemy_hp"]["base"], growth=d["enemy_hp"]["growth"],
            late=dict(d["enemy_hp"].get("late") or {}) or None),
        enemy_count=EnemyCountCurve(**d["enemy_count"]),
        wave_duration=WaveDurationCurve(**d["wave_duration"]),
        boss_every_n=d["boss"]["every_n_waves"],
        boss_total_hp_share=d["boss"]["total_hp_share"],
        elite_every_n=d["elite"]["every_n_waves"],
        main_quest_waves=d["main_quest"]["waves"],
    )


# ── economy ──

_CHALLENGE_SCALARS = ("hp_share_base", "hp_share_per_level", "reward_base", "reward_per_level",
                      "telegraph_sec", "fire_cd_sec", "proj_dmg_mult", "min_time_left_sec",
                      "proj_dmg_base", "proj_dmg_per_level")


def load_income() -> IncomeDef:
    """income 段 + challenge 段（金币挑战怪）并成一个 IncomeDef：challenge 段的键加 challenge_ 前缀。"""
    raw = _load("economy")
    d = dict(raw["income"])
    ch = raw.get("challenge") or {}
    d["challenge_count_tiers"] = tuple((int(t["from"]), int(t["count"])) for t in ch["count_tiers"])
    d["challenge_max_wave"] = int(ch["max_wave"])     # 金币挑战只到第几波（过了没有挑战）
    for k in _CHALLENGE_SCALARS:
        d["challenge_" + k] = ch[k]
    return IncomeDef(**d)


def load_costs() -> CostDef:
    d = _load("economy")["costs"]
    return CostDef(**d)


# ── equipment（装备里程碑词条池 = 客户端 equipment.json 的 affixes，两端同一池）──

def load_equipment() -> dict:
    return _load("equipment")


def load_equipment_affixes() -> list[EquipAffixDef]:
    """装备里程碑 3 选 1 的词条池（equipment.yaml affixes）。

    诅咒词条的 cost + benefit 在此合并为 effect（与客户端
    RoguePools.draw_milestone_affix_options 同口径）。
    """
    out: list[EquipAffixDef] = []
    for a in load_equipment()["affixes"]:
        polarity = a.get("polarity", "positive")
        effect = dict(a.get("effect") or {})
        if polarity == "curse" and not effect:
            for part in ("cost", "benefit"):
                effect.update(a.get(part) or {})
        out.append(EquipAffixDef(id=a["id"], name=a["name"], polarity=polarity, effect=effect))
    return out


# ── skills ──

def load_skills() -> list[SkillDef]:
    d = _load("skills")
    return [
        SkillDef(
            id=s["id"],
            name=s["name"],
            rarity=s["rarity"],
            tags=s.get("tags", []),
            atk_ratio=s.get("atk_ratio", 1.0),
            note=s.get("note", ""),
        )
        for s in d["skills"]
    ]


# ── bonds ──

def load_bonds() -> list[BondDef]:
    d = _load("bonds")
    return [
        BondDef(
            id=b["id"],
            name=b["name"],
            set=b["set"],
            effect=b.get("effect", {}),
            rarity=b.get("rarity", "N"),
            is_seed=b.get("is_seed", False),
            seed_path=b.get("seed_path", ""),
            seed_gold=b.get("seed_gold", 0.0),
            pet_scope=b.get("pet_scope", "body"),
        )
        for b in d["bonds"]
    ]


def load_sets() -> list[SetDef]:
    """旧：平铺套系（已弃用，保留兼容）。新逻辑用 load_paths()。"""
    # bonds.yaml 已重构为 paths；此函数返回空以防旧调用报错
    return []


def load_paths() -> list[PathDef]:
    """加载修炼路径（境界树）。"""
    d = _load("bonds")
    paths = []
    for p in d.get("paths", []):
        realms = [
            RealmDef(
                name=r["name"],
                bonds=r.get("bonds", []),
                reward=r.get("reward", {}),
            )
            for r in p.get("realms", [])
        ]
        paths.append(PathDef(id=p["id"], name=p["name"], realms=realms))
    return paths


# ── synergies ──

def load_synergies() -> list[SynergyDef]:
    d = _load("synergies")
    return [
        SynergyDef(
            id=s["id"],
            name=s["name"],
            trigger=s.get("trigger", {}),
            effect=s.get("effect", {}),
            note=s.get("note", ""),
            rarity=s.get("rarity", s.get("tier", "N")),  # 兼容旧 tier 字段
        )
        for s in d["synergies"]
    ]
