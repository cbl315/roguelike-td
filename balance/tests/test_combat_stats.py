"""PlayerCombat + effect resolver 单测。"""
from __future__ import annotations

from pathlib import Path

from td_balance import combat_stats
from td_balance.combat.damage import CombatStats
from td_balance.combat_stats import PlayerCombat, Survival


def test_accumulate_offense_keys():
    pc = PlayerCombat()
    pc.accumulate({"atk_pct_delta": 0.20, "crit_rate_delta": 0.15, "crit_dmg_delta": 0.50})
    assert abs(pc.offense.crit_rate - 0.20) < 1e-9   # 0.05 + 0.15
    assert abs(pc.offense.crit_dmg - 2.0) < 1e-9      # 1.5 + 0.50


def test_accumulate_final_dmg_mult_into_list():
    pc = PlayerCombat()
    pc.accumulate({"final_dmg_mult": 0.15})
    pc.accumulate({"final_dmg_mult": 0.20})
    assert pc.offense.final_dmg_mults == [0.15, 0.20]


def test_accumulate_survival_keys():
    pc = PlayerCombat()
    pc.accumulate({"hp_pct_delta": 0.30, "damage_reduction_delta": 0.15, "hp_regen_pct_per_5s": 0.03})
    assert abs(pc.survival._hp_pct_bonus - 0.30) < 1e-9
    assert abs(pc.survival.damage_reduction - 0.15) < 1e-9
    assert abs(pc.survival.regen_per_5s - 0.04) < 1e-9     # 英雄自带的 1% + 生机核心 3%（叠在基线上）
    # effective_max_hp 受 hp_pct 加成
    assert abs(pc.survival.effective_max_hp - 1000 * 1.30) < 1e-6


def test_base_regen_matches_client_constant():
    """英雄自带的节拍回复（2026-12-14 取代吸血，GDD §14.19）：模拟器 combat_stats.BASE_REGEN_PCT_PER_5S =
    客户端 CombatStats.BASE_REGEN_PCT_PER_5S（写死在源码里，不走数据）；吸血字段两端都删干净了。"""
    root = Path(__file__).resolve().parents[2]
    src = (root / "client/src/core/combat_stats.gd").read_text(encoding="utf-8")
    assert f"const BASE_REGEN_PCT_PER_5S := {combat_stats.BASE_REGEN_PCT_PER_5S}" in src
    assert combat_stats.BASE_REGEN_PCT_PER_5S == 0.01 and PlayerCombat().survival.regen_per_5s == 0.01
    # 2026-12-17：+24 精炼「嗜血」重新引入 lifesteal_pct（有每秒上限），默认值必须是 0（没有精炼不回血）
    assert PlayerCombat().survival.lifesteal_pct == 0.0
    assert PlayerCombat().survival.dodge_chance == 0.0
    for rel in ("src/core/combat_stats.gd", "src/core/effect_resolver.gd", "src/systems/game_manager.gd"):
        assert "lifesteal" in (root / "client" / rel).read_text(encoding="utf-8"), rel


def test_damage_reduction_capped_at_75():
    pc = PlayerCombat()
    pc.accumulate({"damage_reduction_delta": 0.90})  # 超 75% 封顶
    assert abs(pc.survival.damage_reduction - 0.75) < 1e-9


def test_accumulate_economy_keys():
    pc = PlayerCombat()
    pc.accumulate({"gold_mult": 0.15})
    assert abs(pc.economy.gold_mult - 1.15) < 1e-9


def test_all_stats_pct_delta_matches_client():
    """全属性：攻击 +5%、暴击率 +2.5%——客户端 EffectResolver 口径（不含生命）。"""
    pc = PlayerCombat()
    pc.accumulate({"all_stats_pct_delta": 0.05})
    assert abs(getattr(pc.offense, "_atk_pct_bonus", 0) - 0.05) < 1e-9
    assert abs(pc.offense.crit_rate - (CombatStats().crit_rate + 0.025)) < 1e-9
    assert abs(pc.survival._hp_pct_bonus) < 1e-9


def test_starting_skill_and_devour_resonance_keys():
    """起点技能 atk_ratio_delta（+0.5 → 1.5）与词条「吞噬共鸣」的 key 进各自字段。"""
    pc = PlayerCombat()
    pc.accumulate({"atk_ratio_delta": 0.5})
    assert abs(pc.offense.atk_ratio - 1.5) < 1e-9
    pc.accumulate({"final_dmg_per_devour": 0.04})
    assert abs(pc.special.final_dmg_per_devour - 0.04) < 1e-9
    assert pc.offense.final_dmg_mults == []   # 折算在 resolve_player 里按已吞噬境数做


def test_unknown_key_ignored():
    """未知 key 不报错（静默忽略）。"""
    pc = PlayerCombat()
    pc.accumulate({"totally_unknown_key": 999})
    # 不抛异常即通过


def test_projectile_delta_adds_projectile():
    """符文吞噬奖励 projectile_delta 必须真的加弹数（唯一的弹数键；下限 1）。

    回归（2026-12-06）：弹数键曾有两个写法（projectile_delta / projectile_count_delta），
    数据与解析器各认一个 → 选了等于没选。遗留的 projectile_count_delta 已删除，两端只认 projectile_delta。
    """
    pc = PlayerCombat()
    pc.accumulate({"projectile_delta": 1})
    assert pc.offense.projectile_count == 2
    pc.accumulate({"projectile_delta": -5})
    assert pc.offense.projectile_count == 1


def test_per_projectile_dmg_mult_diminishing_is_builtin():
    """额外弹的 ×0.85 只来自内置常量（expected_dps 的满场口径里 1 + (n-1)×0.85），单发伤害不随弹数变化。
    """
    from td_balance.combat import damage as dmg

    enemy = dmg.EnemyStats(armor=0.0)
    base = PlayerCombat()
    declared_only = PlayerCombat()
    declared_only.accumulate({"projectile_delta": 2})
    assert abs(dmg.expected_hit_dmg(declared_only.offense, enemy)
               - dmg.expected_hit_dmg(base.offense, enemy)) < 1e-9


def test_multishot_dps_matches_volley_model():
    """多重射满场 DPS 倍率 = 1 + (n-1)×0.85（客户端齐射按同模型实现）；单体 DPS 不随弹数变化（纯 AoE）。"""
    from td_balance.combat import damage as dmg

    one = dmg.CombatStats(atk=100, crit_rate=0.0, crit_dmg=1.0, projectile_count=1)
    four = dmg.CombatStats(atk=100, crit_rate=0.0, crit_dmg=1.0, projectile_count=4)
    enemy = dmg.EnemyStats(armor=0.0)
    ratio = dmg.expected_dps(four, enemy) / dmg.expected_dps(one, enemy)
    assert abs(ratio - (1.0 + 3 * dmg.MULTISHOT_PER_PROJECTILE_DMG_MULT)) < 1e-9
    assert abs(dmg.single_target_dps(four, enemy) - dmg.single_target_dps(one, enemy)) < 1e-9
