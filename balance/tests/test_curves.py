"""敌人曲线单测 — 对照 GDD §3.3 的数值表，锁定回归基线。

关键点（默认 WaveParams = data/waves.yaml：base=100, growth=1.110 + 后段超指数 late，2026-12-04）：
  count = round(8 + 1.5×wave)   [公式为 SSOT；Python banker's rounding]
  wave 1  hp=100.0,     count=10   (round(9.5)=10)
  wave 5  hp≈151.8,     count=16   (round(15.5)=16)
  wave 10 hp≈255.8,     count=23
  wave 16 hp≈478.5      count=30   前 16 波纯指数，不变
  wave 20 hp≈1.00e4    超指数段：w17 起每波系数 ×1.11×1.3^(w-16)
  wave 26 hp≈3.69e5    逐波表（w21–27 按慢构筑排：×0.99 / 2.55 / 1.27 / 1.81 / 2.06 / 3.09 / 6.46）
  wave 30 hp≈1.56e12    w28 最后一步 ×4.0e5，w29–30 ×1.25–1.3（2026-12-06 六，升境改回集齐全部后重排）
"""
from __future__ import annotations

import math
from dataclasses import replace

from td_balance import curves
from td_balance.loader import load_wave_params


def test_default_params_from_yaml():
    p = load_wave_params()
    assert p.hp_base == 100.0
    assert p.hp_growth == 1.110    # …→1.094→1.098→1.110（词条池统一轮：装备词条池两端统一后回调）
    assert p.count_base == 8
    assert p.count_per_wave == 1.50   # …→1.45→1.50（2026-11 符文阶梯轮）
    assert p.boss_every_n == 10
    assert p.boss_share == 0.4
    # 后段（2026-12-06 重做后 10 波）：w17–20 逐波放大到第 20 波，w21–30 逐波表，必须覆盖到主线最后一波
    assert (p.late_from_wave, p.late_accel, p.late_peak_wave) == (16, 1.3, 20)   # 2026-12-06 五：accel 1.44 → 1.3
    assert sorted(p.late_growth_table) == list(range(p.late_peak_wave + 1, p.main_quest_waves + 1))
    assert p == curves.WaveParams()      # dataclass 默认值与 yaml 同步


def test_enemy_hp_curve():
    p = curves.WaveParams()
    assert curves.enemy_hp(1, p) == 100.0
    assert math.isclose(curves.enemy_hp(5, p), 151.8, rel_tol=0.01)
    assert math.isclose(curves.enemy_hp(10, p), 255.8, rel_tol=0.01)
    assert math.isclose(curves.enemy_hp(15, p), 431.0, rel_tol=0.01)
    assert math.isclose(curves.enemy_hp(16, p), 478.5, rel_tol=0.01)
    assert math.isclose(curves.enemy_hp(20, p), 1.00131e4, rel_tol=0.001)
    assert math.isclose(curves.enemy_hp(26, p), 3.68938e5, rel_tol=0.001)
    assert math.isclose(curves.enemy_hp(30, p), 1.08935e12, rel_tol=0.001)   # 后 10 波逐波表（2026-12-06 六；
    #                                                                            2026-12-13 终局三波整体 ×0.7）


# ── 后段：逐波放大（2026-12-04）+ 逐波表（2026-12-06）──


def test_late_curve_leaves_first_sixteen_waves_unchanged():
    """后段从第 16 波之后才开始：w1–16 与纯指数完全一致（前期难度不受影响）。"""
    p = curves.WaveParams()
    off = replace(p, late_from_wave=10 ** 9)
    for w in range(1, 17):
        assert curves.enemy_hp(w, p) == curves.enemy_hp(w, off)
        assert curves.late_hp_mult(w, p) == 1.0


def test_late_ramp_accelerates_each_wave_until_peak():
    """w17–20 相邻两波的血量系数逐波放大：growth × accel^(wave − from_wave)。"""
    p = curves.WaveParams()
    for w in range(17, p.late_peak_wave + 1):
        expected = p.hp_growth * p.late_accel ** (w - p.late_from_wave)
        assert math.isclose(curves.hp_growth_factor(w, p), expected, rel_tol=1e-12)
    factors = [curves.hp_growth_factor(w, p) for w in range(17, p.late_peak_wave + 1)]
    assert factors == sorted(factors) and factors[-1] > 3.0      # ×1.44 一路涨到 w20 的 ×3.17


def test_growth_table_drives_the_last_ten_waves():
    """w21–30 每一波的单怪血量系数就是表里那一行（后 10 波逐波手调，不再有公式尾段）。"""
    p = curves.WaveParams()
    for w, factor in p.late_growth_table.items():
        assert math.isclose(curves.hp_growth_factor(w, p), factor, rel_tol=1e-12)
    factors = [curves.hp_growth_factor(w, p) for w in range(21, 31)]
    # w21 与 w20 持平（×0.99）、w22 ×2.55、w23–27 逐波放大到 ×6.46（按升境改回「集齐全部」后慢构筑最弱的
    # 10% 排）、w28 最后一步 ×2.8e5（2026-12-13 多重射改纯 AoE 后终局三波整体 ×0.7，只动这一行）、
    # w29–30 放缓（×1.25–1.3，不变）
    assert 0.95 < factors[0] < 1.05                                                            # w21
    assert factors[2:7] == sorted(factors[2:7]) and all(1.2 < f < 7.0 for f in factors[2:7])   # w23–27
    assert 2.80e5 < factors[7] < 2.81e5                                                        # w28 最后一步
    assert all(1.2 < f < 1.4 for f in factors[8:])                                             # w29–30
    assert max(factors) == factors[7]
    # 所需 DPS 逐波收紧到 Boss 波：w27 是 w30 的 2.1e-6、w28 是 60%（三波等比下调，比例不变）
    required = [curves.required_dps(w, p) for w in range(21, 31)]
    assert required == sorted(required)
    assert math.isclose(required[6] / required[9], 2.096e-6, rel_tol=0.01)
    assert math.isclose(required[7] / required[9], 0.600, rel_tol=0.01)
    # w21–27 的所需 DPS：8.6e3 → 2.2e6（留约 2.5 倍余量的那条线）
    assert [float("%.2g" % r) for r in required[:7]] == [8.6e3, 2.2e4, 2.8e4, 5.2e4, 1.1e5, 3.4e5, 2.2e6]


def test_growth_table_missing_wave_falls_back_to_growth():
    """表里缺的波按纯指数兜底；没有表 = 峰点后沿用 growth。"""
    p = replace(curves.WaveParams(), late_growth_table={21: 0.987703, 22: 2.55})
    assert math.isclose(curves.hp_growth_factor(23, p), p.hp_growth, rel_tol=1e-12)
    assert math.isclose(curves.hp_growth_factor(30, p), p.hp_growth, rel_tol=1e-12)
    bare = replace(curves.WaveParams(), late_growth_table=None)
    assert all(math.isclose(curves.hp_growth_factor(w, bare), p.hp_growth, rel_tol=1e-12) for w in range(21, 31))


def test_late_multiplier_closed_form():
    """累计倍率闭式：峰点前 accel^(m(m+1)/2)，峰点后再乘 Π(表[波]/growth)。"""
    p = curves.WaveParams()
    m = p.late_peak_wave - p.late_from_wave
    at_peak = p.late_accel ** (m * (m + 1) // 2)
    assert math.isclose(curves.late_hp_mult(20, p), at_peak, rel_tol=1e-12)
    table = math.prod(p.late_growth_table[w] / p.hp_growth for w in range(21, 31))
    assert math.isclose(curves.late_hp_mult(30, p), at_peak * table, rel_tol=1e-12)
    # 曲线连续：每一步都是有限正数（w21 略低于 1，w28 是最后一步 ×4.0e5）
    for w in range(16, 31):
        assert 0.95 < curves.hp_growth_factor(w, p) < 4.1e5


def test_late_curve_can_be_disabled():
    """late_from_wave 大于总波数 = 关闭（纯指数，w30 回到 2062.4）。"""
    p = replace(curves.WaveParams(), late_from_wave=10 ** 9)
    assert curves.late_hp_mult(30, p) == 1.0
    assert math.isclose(curves.enemy_hp(30, p), 2062.4, rel_tol=0.001)


def test_enemy_count_curve():
    """round 为 Python 的"半数取偶"：per_wave=1.5 时奇数波恰为 .5——客户端
    WaveCurves.enemy_count 必须同款取整（曾用 roundi 半数进位，w3/7/…/27 各多刷 1 只）。"""
    p = curves.WaveParams()
    assert curves.enemy_count(1, p) == 10        # round(9.5) = 10
    assert curves.enemy_count(3, p) == 12        # round(12.5) = 12（取偶，不进位）
    assert curves.enemy_count(5, p) == 16        # round(15.5) = 16
    assert curves.enemy_count(7, p) == 18        # round(18.5) = 18
    assert curves.enemy_count(10, p) == 23       # round(23.0) = 23
    assert curves.enemy_count(15, p) == 30       # round(30.5) = 30（取偶）
    assert curves.enemy_count(27, p) == 48       # round(48.5) = 48
    assert curves.enemy_count(30, p) == 53       # round(53.0) = 53


def test_required_dps_monotonic_increase():
    """所需 DPS 随波次严格递增（指数曲线）。"""
    p = curves.WaveParams()
    prev = 0.0
    for w in range(1, 31):
        d = curves.required_dps(w, p)
        assert d > prev
        prev = d


def test_required_dps_anchor_values():
    """对照公式 SSOT 的所需 DPS 锚点（允许 ±1% 容差）。
    实际值（脚本算出，作为回归基线；growth=1.110 + count 1.50/波 + 后段逐波放大/逐波表，2026-12-06 六）：
      wave 1:  100.0×10/26      = 38.5
      wave 5:  151.8×16/30      = 81.0
      wave 10: 255.8×23/35      = 168.1
      wave 15: 431.0×30/40      = 323.3      （前 16 波纯指数）
      wave 20: 1.00e4×38/45     = 8.46e3     逐波放大段（到 w20 为止）
      wave 26: 3.69e5×47/51     = 3.40e5     逐波表（2026-12-06 六：升境改回集齐全部后 w21–27 重排）
      wave 30: 1.09e12×53/55    = 1.05e12    逐波表，Boss 波（2026-12-13 多重射改纯 AoE 后终局三波整体 ×0.7）
    """
    p = curves.WaveParams()
    anchors = {1: 38.5, 5: 81.0, 10: 168.1, 15: 323.3, 20: 8455.54, 26: 3.40001e5, 30: 1.04973e12}
    for w, expected in anchors.items():
        actual = curves.required_dps(w, p)
        assert math.isclose(actual, expected, rel_tol=0.01), \
            f"wave {w}: 期望 {expected}, 实际 {actual:.1f}"


def test_boss_and_elite_detection():
    p = curves.WaveParams()
    assert curves.is_boss_wave(10, p)
    assert curves.is_boss_wave(20, p)
    assert curves.is_boss_wave(30, p)
    assert not curves.is_boss_wave(15, p)
    # 精英波：5,15,25（非 Boss）
    assert curves.is_elite_wave(5, p)
    assert curves.is_elite_wave(15, p)
    assert curves.is_elite_wave(25, p)
    # 10/20/30 是 Boss 不是精英
    assert not curves.is_elite_wave(10, p)


def test_curve_table_length():
    p = curves.WaveParams()
    table = curves.curve_table(range(1, 31), p)
    assert len(table) == 30
    assert table[0]["wave"] == 1
    assert table[-1]["wave"] == 30
