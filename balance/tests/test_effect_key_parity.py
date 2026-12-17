"""效果键守卫 — 数据里的每个 effect key，模拟端与客户端都必须真的处理。

背景（2026-12-06）：UR 羁绊「兵字秘·御万兵」把 armor_pen_delta 写成 armor_pen，
两端的解析器都"未知 key 静默忽略"，这张卡挂了两个多月没有任何效果，没有任何测试发现。

三向校验（键集合全部从源码 / 数据现读，没有手维护的清单，不会随改动过期）：
  1. 数据 key ⊆ 模拟端处理 ∪ 经济/结构类
  2. 数据 key ⊆ 客户端 EffectResolver 处理 ∪ BuildState 经济类
  3. 两端"进战斗属性"的键集合完全一致；解析器里不留数据已不用的死分支
另外校验 Boss Debuff 的 key 在两端都有消费方、导出的 JSON 与 yaml 源一致。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

from td_balance.combat_stats import NON_COMBAT_KEYS, PlayerCombat

BALANCE = Path(__file__).resolve().parent.parent
ROOT = BALANCE.parent
DATA = BALANCE / "data"
CLIENT_SRC = ROOT / "client" / "src"

META_KEYS = {"level", "milestone", "milestone_guaranteed_positive"}

# 模拟端 PlayerCombat 里只改经济/增幅、不进战斗属性的 key（客户端由 BuildState 读）
PY_ECONOMY_ONLY = {
    "gold_mult", "gold_gain_mult", "double_gold_chance", "per_kill_gold_delta",
    "gold_per_sec_delta", "per_bond_effect_mult", "synergy_effect_mult",
}


def _yaml(name: str) -> dict:
    with (DATA / f"{name}.yaml").open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def _data_effects() -> dict[str, set[str]]:
    """key → 来源（报错时指出处）。"""
    out: dict[str, set[str]] = {}

    def add(effect: dict | None, src: str) -> None:
        for k in (effect or {}):
            if k not in META_KEYS:
                out.setdefault(k, set()).add(src)

    bonds = _yaml("bonds")
    for b in bonds["bonds"]:
        add(b.get("effect"), "bonds")
    for p in bonds["paths"]:
        for r in p.get("realms", []):
            add(r.get("reward"), "bonds(realm reward)")
    eq = _yaml("equipment")
    for a in eq["affixes"]:
        for part in ("effect", "cost", "benefit"):
            add(a.get(part), f"equipment(affix {a['id']})")
    for row in eq["upgrade_curve"].get("per_level_income", []):
        add(row, "equipment(per_level_income)")
    for r in eq.get("refinements", []):
        add(r.get("effect"), f"equipment(refinement {r.get('id', '?')})")
    for syn in _yaml("synergies")["synergies"]:
        add(syn.get("effect"), f"synergies({syn['id']})")
    return out


def _py_handled() -> set[str]:
    """combat_stats._apply 里进战斗属性的分支（解析源码）。"""
    src = (BALANCE / "td_balance" / "combat_stats.py").read_text(encoding="utf-8")
    body = src[src.index("    def _apply("):src.index("def scaled_effect(")]
    keys = set(re.findall(r'key == "([a-z_0-9]+)"', body))
    for group in re.findall(r"key in \(([^)]*)\)", body):
        keys.update(re.findall(r'"([a-z_0-9]+)"', group))
    return keys


def _py_economy() -> set[str]:
    """strategy 直接从持续效果池读的经济/结构类 key + PlayerCombat 的经济项。"""
    src = (BALANCE / "td_balance" / "strategy.py").read_text(encoding="utf-8")
    return set(re.findall(r'effect_sum\([^,]+, "([a-z_0-9]+)"', src)) | {"gold_lump"} | PY_ECONOMY_ONLY


def _gd_handled() -> set[str]:
    """EffectResolver._apply 的 match 分支（解析源码；含多模式分支 "a", "b":）。"""
    src = (CLIENT_SRC / "core" / "effect_resolver.gd").read_text(encoding="utf-8")
    keys: set[str] = set()
    for line in src.splitlines():
        m = re.match(r'^\t\t((?:"[a-z_0-9]+"(?:, )?)+):\s*$', line)
        if m:
            keys.update(re.findall(r'"([a-z_0-9]+)"', m.group(1)))
    return keys


def _gd_economy() -> set[str]:
    """客户端经济/结构类 key：BuildState._sum_effect / effect_sum 读的 + 一次性金币 gold_lump。"""
    src = "".join(f.read_text(encoding="utf-8") for f in CLIENT_SRC.rglob("*.gd"))
    return set(re.findall(r'(?:_sum_effect|effect_sum)\("([a-z_0-9]+)"', src)) | {"gold_lump"}


def _snap(obj):
    """深快照（含动态属性：atk_pct_delta 落在 CombatStats._atk_pct_bonus 这个非字段属性上）。"""
    if hasattr(obj, "__dict__"):
        return {k: _snap(v) for k, v in vars(obj).items()}
    if isinstance(obj, (list, tuple)):
        return [_snap(v) for v in obj]
    if isinstance(obj, dict):
        return {k: _snap(v) for k, v in obj.items()}
    return obj


def _combat_view(pc: PlayerCombat):
    """战斗属性视图：offense + survival + Special 里两个战斗项（连锁弹数 / 吞噬共鸣，后者 resolve 时折进 final 乘区）。"""
    return _snap(pc.offense), _snap(pc.survival), pc.special.chain_extra_bounces, pc.special.final_dmg_per_devour


def _probe_value(key: str) -> float:
    """整数型 key（弹数 / 弹射）用 2.0 探测——喂 0.1 取整后是 0，看不出变化。"""
    return 2.0 if key in ("projectile_delta", "chain_extra_bounces") else 0.1


def _py_split() -> tuple[set[str], set[str]]:
    """模拟端：喂每个数据 key，按"改了战斗属性"还是"只改别的"分两组。"""
    combat: set[str] = set()
    other: set[str] = set()
    base = PlayerCombat()
    for key in _data_effects():
        pc = PlayerCombat()
        pc.accumulate({key: _probe_value(key)})
        if _combat_view(pc) != _combat_view(base):
            combat.add(key)
        elif _snap(pc) != _snap(base):
            other.add(key)
    return combat, other


def test_data_keys_are_all_handled_by_both_engines():
    data = _data_effects()
    py_ok = _py_handled() | _py_economy() | NON_COMBAT_KEYS
    gd_ok = _gd_handled() | _gd_economy()
    py_missing = {k: sorted(v) for k, v in data.items() if k not in py_ok}
    gd_missing = {k: sorted(v) for k, v in data.items() if k not in gd_ok}
    assert not py_missing, f"模拟端不处理的数据 key：{py_missing}"
    assert not gd_missing, f"客户端不处理的数据 key：{gd_missing}"


def test_combat_key_sets_match_between_engines():
    """两端"进战斗属性"的数据 key 集合必须一致（差一个就是单端失效）；
    模拟端只改经济的 key，必须正好是客户端 BuildState 读的那批。"""
    data_keys = set(_data_effects())
    py_combat, py_other = _py_split()
    py_other |= NON_COMBAT_KEYS & data_keys   # 结构类：PlayerCombat 不碰，由 strategy.effect_sum 读
    gd_combat = _gd_handled() & data_keys
    assert py_combat - gd_combat == set(), f"只有模拟端进战斗属性：{py_combat - gd_combat}"
    assert gd_combat - py_combat == set(), f"只有客户端进战斗属性：{gd_combat - py_combat}"
    gd_other = _gd_economy() & data_keys
    assert py_other == gd_other, (
        f"经济类 key 两端不一致：模拟端 {sorted(py_other)} vs 客户端 {sorted(gd_other)}")


def test_resolvers_have_no_dead_branches():
    """解析器里的战斗 key 必须有数据在用（不留数据删了、分支还活着的死代码）。

    skill_mult_pct_delta 例外：damage 公式两端的同名字段都读它，数据暂时没用。
    """
    used = set(_data_effects())
    dead_py = _py_handled() - used - {"skill_mult_pct_delta"}
    dead_gd = _gd_handled() - used - {"skill_mult_pct_delta"}
    assert not dead_py, f"模拟端解析器的死分支：{dead_py}"
    assert not dead_gd, f"客户端解析器的死分支：{dead_gd}"


def test_every_combat_key_actually_changes_stats():
    """数据里不在经济清单里的每个 key，喂进 PlayerCombat 后战斗属性都必须有变化（防"分支在但没接上"）。"""
    data = _data_effects()
    py_combat, _ = _py_split()
    missing = {k: sorted(v) for k, v in data.items() if k not in _py_economy() and k not in py_combat}
    assert not missing, f"喂进 PlayerCombat 后战斗属性没有任何变化的 key：{missing}"


def test_unknown_key_is_recorded_not_silently_dropped():
    pc = PlayerCombat()
    pc.accumulate({"armor_pen": 0.15})   # 兵字秘当年的错键
    assert pc.unknown_keys == {"armor_pen"}


def test_client_json_matches_yaml():
    """客户端读的是 client/data/*.json：导出后必须与 yaml 源一致（防改了 yaml 忘了导出、删了 yaml 忘了删 json）。"""
    client_data = ROOT / "client" / "data"
    names = sorted(p.stem for p in DATA.glob("*.yaml"))
    for name in names:
        with (client_data / f"{name}.json").open(encoding="utf-8") as f:
            exported = json.load(f)
        # JSON 的对象键只能是字符串（waves.yaml 的 growth_table 用整数波次做键）→ 过一遍 JSON 再比
        assert exported == json.loads(json.dumps(_yaml(name))), \
            f"client/data/{name}.json 与 balance/data/{name}.yaml 不一致，请重新导出"
    exported_names = sorted(p.stem for p in client_data.glob("*.json"))
    assert exported_names == names, f"client/data 多出/缺少文件：{exported_names} vs {names}"


def _debuff_keys() -> dict[str, str]:
    out: dict[str, str] = {}
    for boss in _yaml("boss_debuffs")["bosses"]:
        for k in boss.get("debuff", {}):
            out.setdefault(k, boss["name"])
    return out


def test_boss_debuff_keys_are_consumed_by_both_engines():
    """Boss Debuff 的 key 不走 EffectResolver，由两端按名直接读：每个 key 两端都得有消费方。"""
    sim_src = "".join(
        (BALANCE / "td_balance" / f).read_text(encoding="utf-8")
        for f in ("run_sim.py", "wave_sim.py", "strategy.py", "economy.py")
    )
    client_src = "".join(f.read_text(encoding="utf-8") for f in CLIENT_SRC.rglob("*.gd"))
    for key, boss in _debuff_keys().items():
        assert f'"{key}"' in sim_src, f"Boss Debuff「{boss}」的 {key} 模拟端没有消费方"
        assert f'"{key}"' in client_src, f"Boss Debuff「{boss}」的 {key} 客户端没有消费方"
