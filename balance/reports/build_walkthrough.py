"""第 15 波公式走查 — 复现 GDD §8（每个数值可追溯）。

它验证的是伤害公式自洽（各乘区口径与客户端一致），不是现行对局里真实凑得出的 build——
示例里的羁绊 / 词条名字只是给数值贴的标签。结论按第 15 波的所需 DPS 现算（note 字段），不写死。

设计：数据与展示分离。
  - build_mid_game_stats()  示例 build 的 CombatStats（供 tests/test_walkthrough.py 复算）
  - get_walkthrough_data()  返回结构化 dict（供 build_site / 测试消费）
  - print_walkthrough()     人类可读打印（调 get_*）
  - write_json()            写 reports/out/walkthrough.json（供 CI/站点）
"""
from __future__ import annotations

import json
from pathlib import Path

from td_balance import curves
from td_balance.combat.damage import CombatStats, EnemyStats, breakdown, single_target_dps
from td_balance.loader import load_wave_params

OUT_DIR = Path(__file__).resolve().parent / "out"
TARGET_WAVE = 15


def build_mid_game_stats() -> CombatStats:
    """构造 GDD §8 的示例 build（每个数值可追溯；名字只是标签，不是现行羁绊）。

    基础数值：
      ATK +15% 与 +20% → ATK = 50×1.35 = 67.5
      暴击率 +10%
      攻速 +20%
      技能倍率 +25%
      暴击伤害 +60%
    额外乘区：物伤+60%、最终伤害+15%、多重射+1、暴击率+15%
    """
    atk_pct = 0.15 + 0.20
    atk = 50.0 * (1.0 + atk_pct)                # = 67.5
    crit_rate = 0.05 + 0.10 + 0.15              # 基础 + 羁绊 + 词条
    crit_dmg = 1.50 + 0.60                      # 基础 150% + 羁绊
    attack_speed = 1.0 * (1.0 + 0.20)

    return CombatStats(
        atk=atk,
        atk_ratio=1.0,
        physical_dmg_pct=0.60,                  # 物伤词条
        skill_mult_pct=0.25,                    # 技能倍率
        final_dmg_mults=[0.15],                 # 最终伤害词条
        crit_rate=crit_rate,
        crit_dmg=crit_dmg,
        attack_speed=attack_speed,
        projectile_count=2,                     # 多重射 +1
    )


def get_walkthrough_data() -> dict:
    """返回走查的结构化数据（不打印）。供 build_site / 测试消费。"""
    p = load_wave_params()
    need = curves.required_dps(TARGET_WAVE, p)
    enemy = EnemyStats(armor=33.0)              # mitigation≈25%
    stats = build_mid_game_stats()
    b = breakdown(stats, enemy)

    # 最终伤害再 +100% 后的 DPS（对照联动量级）
    synergy_stats = stats.with_final_mult(1.0)
    synergy_dps = breakdown(synergy_stats, enemy)["dps"]

    if b["dps"] >= need:
        note = f"示例 build 能清第 {TARGET_WAVE} 波，富余 {(b['dps'] / need - 1) * 100:.0f}%；真正的墙在 w28–30（GDD §14.7）。"
    else:
        note = f"示例 build 打不过第 {TARGET_WAVE} 波（差 {need - b['dps']:,.0f} DPS）；真实对局靠羁绊 + 境界奖励 + 弹数补足。"
    return {
        "wave": TARGET_WAVE,
        "required_dps": round(need, 1),
        "build_dps": round(b["dps"], 1),            # 满场 DPS（含多重射额外弹）
        "single_dps": round(single_target_dps(stats, enemy), 1),   # 单体 DPS：多重射是纯 AoE，不乘弹数
        "ratio": round(b["dps"] / need, 3),
        "synergy_dps": round(synergy_dps, 1),
        "synergy_ratio": round(synergy_dps / need, 3),
        "breakdown": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in b.items()},
        "build_description": {
            "bonds": ["ATK +15%", "ATK +20%", "暴击率 +10%", "攻速 +20%", "技能倍率 +25%", "暴击伤害 +60%"],
            "affixes": ["物伤 +60%", "最终伤害 +15%", "多重射 +1", "暴击率 +15%"],
        },
        "note": note,
    }


def write_json(data: dict | None = None) -> Path:
    """写 reports/out/walkthrough.json。"""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / "walkthrough.json"
    if data is None:
        data = get_walkthrough_data()
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return path


def print_walkthrough() -> dict:
    """人类可读打印（调 get_walkthrough_data）。返回同 dict。"""
    d = get_walkthrough_data()
    b = d["breakdown"]

    print(f"\n═══ 第 {d['wave']} 波公式走查（对照 GDD §8）═══\n")
    print("【示例 build（名字只是标签）】")
    print("  基础数值: ATK+15%/+20%  暴击率+10%  攻速+20%  技能倍率+25%  暴击伤害+60%")
    print("  额外乘区: 物伤+60%  最终伤害+15%  多重射+1  暴击率+15%")
    print()
    print("【逐步展开（伤害公式每一步乘区）】")
    print(f"  ATK × ratio             = {b['atk']:.1f} × {b['atk_ratio']:.2f} = {b['base']:.2f}")
    print(f"  × dmg_type(1+物伤+法伤)  = × {b['dmg_type_mult']:.2f}")
    print(f"  × skill_mult(1+技能倍率) = × {b['skill_mult']:.2f}")
    print(f"  × final_mult(Π)         = × {b['final_mult']:.4f}")
    print(f"  × elemental(1+属性)     = × {b['elemental_mult']:.2f}")
    print(f"  × crit_factor(期望)     = × {b['crit_factor']:.4f}")
    print(f"  = 护甲前(无减伤)         = {b['pre_def']:.2f}")
    print(f"  × defense_mult(护甲)    = × {b['defense_mult']:.4f}")
    print(f"  = 护甲后(单发期望)       = {b['after_def']:.2f}")
    print(f"  × projectile(弹数有效，满场) = × {b['proj_mult']:.2f}  (弹数={b['projectile_count']:.0f})")
    print(f"  × attack_speed          = × {b['attack_speed']:.2f}")
    print(f"  = 满场 DPS               = {b['dps']:.1f}")
    print(f"  （单体 DPS 不乘弹数        = {d['single_dps']:.1f}——多重射是纯 AoE，只多打别的敌人）")
    print()
    print("【对照】")
    print(f"  第 {d['wave']} 波所需 DPS = {d['required_dps']:,.0f}")
    print(f"  build DPS / 所需        = {d['ratio']:.2f}×")
    print(f"  {'✅ 富余' if d['ratio'] >= 1 else '❌ 差'} "
          f"{abs(d['required_dps'] - d['build_dps']):,.0f} DPS")
    print(f"  最终伤害再 +100% → DPS×2 ≈ {d['synergy_dps']:,.0f}，达成 {d['synergy_ratio'] * 100:.0f}%")
    print()
    return d


def main() -> None:
    d = print_walkthrough()
    path = write_json(d)
    print(f"JSON 已导出：{path}")


if __name__ == "__main__":
    main()
