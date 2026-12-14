"""两端公式对拍向量 — Python SSOT 生成期望值，客户端 headless 测试读同一份断言。

为什么需要：效果键守卫只证明「键都有人处理」，常量对照只证明「字面同值」；
模拟端（Python）和客户端（GDScript）各写了一遍公式，真正的保证是同一组输入算出同一个输出。
这份 JSON 是两份引擎共用的测试向量：
  1. 30 波曲线（血量 / 怪数 / 时长 / 总血量 / 所需 DPS / Boss·精英 / 后段伤害倍率）
  2. 伤害主公式（物 / 法 / 真伤 / 暴击上限 / 多重射 / 穿甲 / 双抗）
  3. 经济公式（抽卡价含每波节流、装备升级价、金币挑战只数·血量·奖励、开局金币）

用法：
  uv run python reports/gen_vectors.py        # 重新生成 client/tests/fixtures/spec_vectors.json
  uv run pytest tests/test_spec_vectors.py     # Python 侧校验向量没过期
  godot --headless --path client -s tests/test_spec_vectors.gd   # 客户端侧对拍
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BALANCE = HERE.parent
if str(BALANCE) not in sys.path:
    sys.path.insert(0, str(BALANCE))

from td_balance import curves  # noqa: E402
from td_balance.combat.damage import (  # noqa: E402
    CombatStats, EnemyStats, crit_factor, defense_mult, expected_dps, expected_hit_dmg,
    final_mult, mitigation, single_target_dps,
)
from td_balance.economy import (  # noqa: E402
    bond_draw_cost, challenge_count, challenge_reward, challenge_unit_hp, equip_upgrade_cost,
    load_economy_params,
)
from td_balance.loader import load_wave_params  # noqa: E402

FIXTURE_PATH = BALANCE.parent / "client" / "tests" / "fixtures" / "spec_vectors.json"


def _wave_vectors() -> list[dict]:
    p = load_wave_params()
    rows = []
    for w in range(1, p.main_quest_waves + 1):
        rows.append({
            "wave": w,
            "enemy_hp": curves.enemy_hp(w, p),
            "enemy_count": curves.enemy_count(w, p),
            "wave_duration": curves.wave_duration(w, p),
            "wave_total_hp": curves.wave_total_hp(w, p),
            "required_dps": curves.required_dps(w, p),
            "is_boss_wave": curves.is_boss_wave(w, p),
            "is_elite_wave": curves.is_elite_wave(w, p),
            "enemy_damage_mult": curves.enemy_damage_mult(w, p),
        })
    return rows


_COMBAT_CASES = [
    ("物理基础（护甲 20、基础暴击期望）", dict(atk=50.0, atk_ratio=1.0, armor=20.0)),
    ("物理满乘区（物伤 / 技能 / final / 元素 / 暴击 / 穿甲 / 多重射）", dict(
        atk=67.5, atk_ratio=1.0, physical_dmg_pct=0.6, skill_mult_pct=0.25,
        elemental_pct=0.1, final_dmg_mults=[0.15, 0.2], crit_rate=0.3, crit_dmg=2.1,
        attack_speed=1.2, projectile_count=3, armor_pen=0.15, armor=20.0)),
    ("法术 + Boss 双抗 0.5（物伤 % 不乘法术弹道）", dict(
        atk=80.0, atk_ratio=0.8, magic_dmg_pct=0.8, physical_dmg_pct=0.5,
        damage_type="magic", type_resist_mult=0.5, crit_rate=0.2, crit_dmg=1.8,
        attack_speed=1.1, projectile_count=2, armor=20.0)),
    ("真伤 35% 跳过护甲与双抗（护甲 60、穿甲 0.25）", dict(
        atk=120.0, atk_ratio=1.3, physical_dmg_pct=0.4, final_dmg_mults=[0.1],
        true_dmg_pct=0.35, armor_pen=0.25, crit_rate=0.1, armor=60.0, type_resist_mult=0.5)),
    ("暴击率封顶 100% + 护甲 0", dict(
        atk=50.0, atk_ratio=1.0, crit_rate=1.5, crit_dmg=2.0, armor=0.0)),
    ("多重射 5 根 / 无护甲 / 高攻速", dict(
        atk=50.0, atk_ratio=1.0, attack_speed=2.5, projectile_count=5, armor=0.0)),
]


def _combat_vectors() -> list[dict]:
    out = []
    for name, kw in _COMBAT_CASES:
        kw = dict(kw)
        armor = float(kw.pop("armor"))
        stats = CombatStats(**kw)
        enemy = EnemyStats(armor=armor)
        out.append({
            "name": name,
            "stats": {
                "atk": stats.atk, "atk_ratio": stats.atk_ratio,
                "physical_dmg_pct": stats.physical_dmg_pct, "magic_dmg_pct": stats.magic_dmg_pct,
                "skill_mult_pct": stats.skill_mult_pct, "elemental_pct": stats.elemental_pct,
                "final_dmg_mults": list(stats.final_dmg_mults),
                "crit_rate": stats.crit_rate, "crit_dmg": stats.crit_dmg,
                "attack_speed": stats.attack_speed,
                "projectile_count": int(stats.projectile_count),
                "armor_pen": stats.armor_pen, "true_dmg_pct": stats.true_dmg_pct,
                "damage_type": stats.damage_type, "type_resist_mult": stats.type_resist_mult,
                "armor": armor,
            },
            "expected": {
                "mitigation": mitigation(armor),
                "defense_mult": defense_mult(armor, stats.armor_pen),
                "crit_factor": crit_factor(stats.crit_rate, stats.crit_dmg),
                "final_mult": final_mult(stats.final_dmg_mults),
                "hit": expected_hit_dmg(stats, enemy),
                "dps": expected_dps(stats, enemy),
                "single_dps": single_target_dps(stats, enemy),
            },
        })
    return out


def _economy_vectors() -> dict:
    econ = load_economy_params()
    p = load_wave_params()
    draws = []
    for times, wave, draws_this_wave in (
        (0, 1, 0), (0, 1, 5), (0, 1, 6), (1, 1, 0), (5, 10, 0), (5, 10, 6),
        (10, 17, 0), (10, 18, 8), (10, 25, 3), (100, 30, 0),
    ):
        draws.append({
            "bonds_drawn": times, "wave": wave, "wave_draws": draws_this_wave,
            "cost": bond_draw_cost(times, econ, wave=wave, wave_draws=draws_this_wave),
        })
    equips = [{"level": lv, "cost": equip_upgrade_cost(lv, econ)} for lv in (0, 1, 5, 10, 19, 20)]
    challenges = []
    for wave in (1, 5, 6, 10, 12, 13, 19, 20, 21, 30):
        challenges.append({
            "wave": wave,
            "count": challenge_count(wave, econ),
            "unit_hp": challenge_unit_hp(wave, econ, p),
            "reward": challenge_reward(wave, econ),
        })
    return {
        "starting_gold": econ.starting_gold,
        "draw_costs": draws,
        "equip_costs": equips,
        "challenges": challenges,
    }


def build_vectors() -> dict:
    return {
        "about": "由 balance/reports/gen_vectors.py 生成；Python SSOT 期望值，client/tests/test_spec_vectors.gd 对拍",
        "waves": _wave_vectors(),
        "combat": _combat_vectors(),
        "economy": _economy_vectors(),
    }


def write_fixture(path: Path | str = FIXTURE_PATH) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(build_vectors(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def main() -> None:
    path = write_fixture()
    data = json.loads(path.read_text(encoding="utf-8"))
    print(f"✅ 对拍向量已生成：{path}")
    print(f"   波次 {len(data['waves'])} 条 · 伤害 {len(data['combat'])} 组 · "
          f"经济 {len(data['economy']['draw_costs'])} 抽卡价 / {len(data['economy']['equip_costs'])} 升级价 / "
          f"{len(data['economy']['challenges'])} 挑战")


if __name__ == "__main__":
    main()
