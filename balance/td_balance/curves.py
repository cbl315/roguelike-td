"""敌人曲线 (GDD §3.3) — 波次血量/数量/时长/所需 DPS。

公式：
    enemy_hp    = base × growth^(wave-1) × late_hp_mult(wave)
    late_hp_mult：w ≤ late_from_wave → 1；之后逐波放大 accel^(m(m+1)/2)（m = min(波次, peak) − from）；
                  peak 之后每波再乘 late_growth_table[波次] / growth（后 10 波逐波表，2026-12-06）
    enemy_count = round(base + per_wave × wave)
    wave_total_hp = enemy_hp × enemy_count   (Boss 波已含 Boss 本体，见 boss_share)
    wave_duration = base_sec + per_wave_sec × wave
    required_dps  = wave_total_hp / wave_duration

Boss 波定义（A3 已澄清）：Boss 波总血量已包含 Boss 本体；
boss_share 是 Boss 在总血量中的占比（仅影响 UI 血条分配，不影响所需 DPS 计算）。

纯逻辑、无副作用。所有参数从 data/waves.yaml 读取（loader 注入）。
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class WaveParams:
    """波次曲线参数（来自 data/waves.yaml）。"""
    hp_base: float = 100.0
    hp_growth: float = 1.090      # 与 data/waves.yaml 对齐（2026-12-15 校准）
    count_base: int = 8
    count_per_wave: float = 1.50  # 与 data/waves.yaml 对齐（流派微调轮）
    duration_base: int = 25
    duration_per_wave: int = 1
    boss_every_n: int = 10
    boss_share: float = 0.4          # Boss 占总血量比例（UI 用，不影响 required_dps）
    elite_every_n: int = 5
    main_quest_waves: int = 30
    # 后段（2026-12-06 重做后 10 波）：玩家 w10 起滚雪球，纯指数曲线在 w15 之后形同虚设。
    # late_from_wave 之后每波系数再乘 late_accel^(波次 − late_from_wave)（逐波放大）；到 late_peak_wave
    # 为止，之后的波次改查逐波表 late_growth_table（相邻两波的单怪血量系数，必须覆盖 peak+1..主线波数）
    # ——满配战力几乎同档，尾段难度要能逐波手调。
    # 表里缺的波按 growth 兜底；late_from_wave 大于总波数 = 关闭。
    late_from_wave: int = 16
    late_accel: float = 1.3     # 2026-12-06 五：1.44 → 1.3（抽卡每波节流后慢构筑的战力到位更晚，GDD §14.8）
    late_peak_wave: int = 20
    # 第 21–30 波逐波系数（与 data/waves.yaml 对齐；2026-12-14 四条 EX 改固定搭配后重定档：
    # w21–24 按慢构筑排、w25–27 追滚雪球、终局三波按「无词条满配刚能过」，见 waves.yaml 第五版）
    late_growth_table: dict[int, float] = field(default_factory=lambda: dict(_LATE_GROWTH_TABLE))
    # 前 20 波接触伤害倍率（waves.yaml 的 enemy_damage.early，2026-12-15 校准：新手前中期存活护栏）
    early_damage_mult: float = 0.35
    early_damage_until_wave: int = 20
    # 后段敌人伤害倍率（waves.yaml 的 enemy_damage.late.mult_table，2026-12-14 重新校准）：这一波的贴身伤害
    # 在 30 + 5×波次 上再乘的数；远程吐弹 / Boss 弹幕 / 召唤物都按贴身伤害折算，所以乘一处全乘。表里没有的波 = 1.0
    late_damage_mult_table: dict[int, float] | None = field(default_factory=lambda: dict(_LATE_DAMAGE_MULT_TABLE))


_LATE_GROWTH_TABLE = {21: 5.742456641, 22: 4.984093319, 23: 5.981762918, 24: 9.744318182,
                      25: 45.54865424, 26: 285.2279635, 27: 34.94281046, 28: 2.795604396,
                      29: 1.077648766, 30: 1.099231307}
_LATE_DAMAGE_MULT_TABLE = {21: 0.225, 22: 0.28, 23: 0.349, 24: 0.434, 25: 0.54, 26: 0.672, 27: 0.836,
                           28: 7.773, 29: 9.673, 30: 12.04}


# ── 单项曲线 ──

def late_hp_mult(wave: int, p: WaveParams = WaveParams()) -> float:
    """后段对 base × growth^(wave-1) 的额外倍率。

    相邻两波的血量系数：
      wave ≤ late_from_wave            → growth
      late_from_wave < wave ≤ peak     → growth × late_accel^(wave − late_from_wave)   逐波放大
      wave > peak                      → late_growth_table[wave]                      逐波表
    表里没有的波按 growth 兜底。
    """
    a = p.late_from_wave
    if wave <= a:
        return 1.0
    has_peak = p.late_peak_wave > a
    k = min(wave, p.late_peak_wave) if has_peak else wave
    m = k - a
    mult = p.late_accel ** (m * (m + 1) // 2) if m > 0 else 1.0
    if has_peak and wave > p.late_peak_wave:
        table = p.late_growth_table or {}
        for w in range(p.late_peak_wave + 1, wave + 1):
            mult *= table.get(w, p.hp_growth) / p.hp_growth
    return mult


def hp_growth_factor(wave: int, p: WaveParams = WaveParams()) -> float:
    """第 wave 波相对第 wave−1 波的单怪血量系数（wave=1 时无意义，返回 1）。"""
    if wave <= 1:
        return 1.0
    return enemy_hp(wave, p) / enemy_hp(wave - 1, p)


def enemy_hp(wave: int, p: WaveParams = WaveParams()) -> float:
    """单怪血量 = base × growth^(wave-1) × 后段倍率（逐波放大 + 逐波表）。"""
    if wave < 1:
        raise ValueError("wave 必须 ≥ 1")
    return p.hp_base * (p.hp_growth ** (wave - 1)) * late_hp_mult(wave, p)


def enemy_count(wave: int, p: WaveParams = WaveParams()) -> int:
    """怪物数量 = round(base + per_wave × wave)。"""
    if wave < 1:
        raise ValueError("wave 必须 ≥ 1")
    return round(p.count_base + p.count_per_wave * wave)


def wave_total_hp(wave: int, p: WaveParams = WaveParams()) -> float:
    """该波总血量 = 单怪血量 × 怪物数（Boss 波已含 Boss 本体）。"""
    return enemy_hp(wave, p) * enemy_count(wave, p)


def wave_duration(wave: int, p: WaveParams = WaveParams()) -> float:
    """该波时长（秒）= base + per_wave × wave。"""
    return p.duration_base + p.duration_per_wave * wave


def required_dps(wave: int, p: WaveParams = WaveParams()) -> float:
    """该波所需 DPS = 总血量 / 时长。"""
    return wave_total_hp(wave, p) / wave_duration(wave, p)


def enemy_damage_mult(wave: int, p: WaveParams = WaveParams()) -> float:
    """这一波敌人伤害的额外倍率：前段（≤ early_damage_until_wave）用 early.mult；
    其后用 enemy_damage.late.mult_table；表里没有的波 = 1.0。"""
    if wave <= p.early_damage_until_wave:
        return p.early_damage_mult
    return float((p.late_damage_mult_table or {}).get(wave, 1.0))


def is_boss_wave(wave: int, p: WaveParams = WaveParams()) -> bool:
    return wave % p.boss_every_n == 0


def is_elite_wave(wave: int, p: WaveParams = WaveParams()) -> bool:
    """精英波（每 elite_every_n 波，但不算 Boss 波）。"""
    return (wave % p.elite_every_n == 0) and not is_boss_wave(wave, p)


def boss_hp(wave: int, p: WaveParams = WaveParams()) -> float:
    """Boss 波中 Boss 本体的血量（= 总血量 × share）。仅在 Boss 波有意义。"""
    if not is_boss_wave(wave, p):
        return 0.0
    return wave_total_hp(wave, p) * p.boss_share


def wave_row(wave: int, p: WaveParams = WaveParams()) -> dict[str, float | int | bool]:
    """一行波次数据（供报告表格）。"""
    return {
        "wave": wave,
        "enemy_hp": round(enemy_hp(wave, p), 1),
        "enemy_count": enemy_count(wave, p),
        "total_hp": round(wave_total_hp(wave, p)),
        "duration": wave_duration(wave, p),
        "required_dps": round(required_dps(wave, p)),
        "boss": is_boss_wave(wave, p),
        "elite": is_elite_wave(wave, p),
    }


def curve_table(waves: range | list[int], p: WaveParams = WaveParams()) -> list[dict]:
    """整张曲线表（供 reports 输出 + 对照 GDD §3.3）。"""
    return [wave_row(w, p) for w in waves]
