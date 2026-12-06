"""经济系统 — 收入模型与成本（镜像客户端实际规则，数值见 data/economy.yaml）。

2026-12 对齐轮：模拟器以实际运行的客户端为准，不再自带一套规则。
  - 收入全部走"收入结算"（strategy.earn）：× 金币乘区 × (1 + 双倍金币概率) × econ_mult；花费不乘。
  - 击杀奖励按怪物类型：普通 2 / 精英波整波精英 4 / Boss 8；分裂 mini、Boss 召唤物有额外击杀。
  - 清波奖励 30 + 5×波次（计时器归零也发）；提前清完再加 ceil(剩余秒)×2。
  - 抽羁绊 30 + 10×本局已抽（整局累计），封顶 60；每波前 bond_wave_allowance 张按这个价，
    超出后每张 + bond_wave_overage（下一波重置；该额度从 bond_wave_allowance_growth_from 波起每波 +1）；
    装备升级 20 + 8×等级；吞噬免费；每次付费抽卡 reroll_cap_per_draw 次免费刷新。

纯逻辑、可单测。
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from . import curves
from .curves import WaveParams
from .loader import load_costs, load_income, load_wave_params
from .wave_sim import (BOSS_MINION_REWARD, BOSS_SUMMON_COUNT, BOSS_SUMMON_FIRST,
                         BOSS_SUMMON_INTERVAL, SPLITTER_MINI_COUNT, kind_share)


@dataclass(frozen=True)
class EconomyParams:
    """经济参数（来自 economy.yaml，与客户端实际实现同口径）。"""
    # 收入
    base_passive: float                 # 金/秒（客户端无基础被动收入，=0）
    per_kill: float                     # 普通怪击杀奖励
    per_kill_elite: float               # 精英
    per_kill_boss: float                # Boss
    per_wave_clear: float               # 清波奖励基数
    clear_per_wave: float               # 清波奖励每波增量
    time_bonus_per_sec: float           # 提前清完：剩余秒 × 此值
    econ_mult: float                    # 所有到账金币 ×此值（客户端 add_gold）
    starting_gold: float
    # 支出
    draw_bond: float
    bond_draw_increment: float
    bond_draw_cap: float                # 抽取成本上限
    bond_wave_allowance: int            # 每波按原价的抽卡次数
    bond_wave_overage: float            # 超出原价额度后，每张加价
    bond_wave_allowance_growth_from: int  # 从这一波起，每波的原价额度 +1
    equipment_upgrade_base: float
    equipment_upgrade_per_level: float
    devour: float                       # 吞噬消耗（客户端免费）
    # 刷新
    reroll_cap_per_draw: int            # 每次付费抽卡的免费刷新次数


def load_economy_params() -> EconomyParams:
    """从 economy.yaml 构造 EconomyParams。"""
    income = load_income().__dict__
    costs = load_costs().__dict__
    return EconomyParams(**income, **costs, reroll_cap_per_draw=int(_load_shop()["reroll_cap_per_draw"]))


def _load_shop() -> dict:
    """读 economy.yaml 的 shop_reroll 段。"""
    from .loader import _load
    return _load("economy")["shop_reroll"]


# ── 收入计算（均为"额度"，未乘收入结算）──


def wave_kill_summary(wave: int, econ: EconomyParams | None = None, p: WaveParams | None = None,
                      cleared: bool = True, fight_time: float | None = None,
                      killed_ratio: float = 1.0) -> dict:
    """该波的击杀数与击杀奖励额度的解析估算（供报告；逐局模拟走 run_sim → wave_sim 逐拍结算）。

    口径与客户端一致：击杀奖励按怪物类型（普通 / 精英波整波精英 / Boss）；
    分裂怪（w8 起，实际占比见 wave_sim.kind_share）死后裂 2 只 mini（各一半奖励）；
    Boss 出生 6s 后开始、每 8s 召 2 只小怪（各 3 金）——Boss 存活时长按半波估计。

    cleared: 是否在计时器归零前清完；fight_time: 本波实际战斗时长；killed_ratio: 未清完时已击杀比例。
    """
    if econ is None:
        econ = load_economy_params()
    if p is None:
        p = load_wave_params()
    n = curves.enemy_count(wave, p)
    is_boss = curves.is_boss_wave(wave, p)
    is_elite = curves.is_elite_wave(wave, p)
    ratio = 1.0 if cleared else min(1.0, max(0.0, killed_ratio))

    n_normal = n - 1 if is_boss else n
    kills = float(n)
    gold = (econ.per_kill_boss if is_boss else 0.0) + n_normal * (
        econ.per_kill_elite if is_elite else econ.per_kill)
    if not is_elite:
        split = kind_share(wave, "splitter") * n_normal   # 精英 / Boss 不带行为
        kills += SPLITTER_MINI_COUNT * split
        gold += split * econ.per_kill                    # 2 只 mini 各一半奖励
    gold *= ratio
    kills *= ratio

    if is_boss:
        t = fight_time if fight_time is not None else curves.wave_duration(wave, p)
        alive = 0.5 * t if cleared else t                # Boss 存活时长估计
        if alive >= BOSS_SUMMON_FIRST:
            minions = BOSS_SUMMON_COUNT * (1 + int((alive - BOSS_SUMMON_FIRST) // BOSS_SUMMON_INTERVAL))
            if not cleared:
                minions *= ratio
            kills += minions
            gold += minions * BOSS_MINION_REWARD

    return {"wave": wave, "kills": kills, "gold": gold}


def wave_clear_bonus(wave: int, econ: EconomyParams | None = None, remaining_sec: float = 0.0) -> float:
    """清波奖励额度：30 + 5×波次；提前清完再加 ceil(剩余秒)×2。
    这是"全清"的额度。计时器归零没清完时，调用方按本波已击杀血量比例折算
    （2026-12-06 起；此前超时也发全款，拖时间没有代价）。"""
    if econ is None:
        econ = load_economy_params()
    bonus = econ.per_wave_clear + econ.clear_per_wave * wave
    if remaining_sec > 0.0:
        bonus += econ.time_bonus_per_sec * math.ceil(remaining_sec)
    return bonus


def wave_income(wave: int, econ: EconomyParams | None = None, p: WaveParams | None = None) -> dict:
    """某波的基础收入明细（刚好在计时器归零前清完的口径：全击杀 + 清波奖励，无时间奖励）。
    供报告展示；逐局模拟走 run_sim（含提前清完的时间奖励与收入结算）。"""
    if econ is None:
        econ = load_economy_params()
    if p is None:
        p = load_wave_params()
    ks = wave_kill_summary(wave, econ, p)
    clear = wave_clear_bonus(wave, econ)
    return {
        "wave": wave,
        "duration": curves.wave_duration(wave, p),
        "enemy_count": curves.enemy_count(wave, p),
        "is_boss": curves.is_boss_wave(wave, p),
        "is_elite": curves.is_elite_wave(wave, p),
        "kills": round(ks["gold"], 1),
        "clear": clear,
        "total": round(ks["gold"] + clear, 1),
    }


# ── 支出成本 ──

def bond_wave_allowance(wave: int, econ: EconomyParams) -> int:
    """这一波按原价卖的抽卡次数：allowance，从 growth_from 波起每波 +1。
    涨价只节流开局就滚起来的快购买；启动慢的玩家到后期每波能原价买的更多，有追上来的通道。"""
    return econ.bond_wave_allowance + max(0, wave - econ.bond_wave_allowance_growth_from)


def bond_draw_cost(times_drawn: int, econ: EconomyParams, wave: int = 1, wave_draws: int = 0) -> float:
    """抽羁绊成本：base + increment×本局已抽次数，封顶 cap（整局累计，不清零）；
    再加 overage × max(0, 这是本波第几张 − 本波原价额度)。wave_draws = 本波已拿卡的张数（退款回退），
    所以「前 6 张原价」= 第 7 张起加价。"""
    base = min(econ.draw_bond + econ.bond_draw_increment * times_drawn, econ.bond_draw_cap)
    return base + econ.bond_wave_overage * max(0, wave_draws + 1 - bond_wave_allowance(wave, econ))


def equip_upgrade_cost(current_level: int, econ: EconomyParams) -> float:
    """升装备：cost = base + per_level × current_level。"""
    return econ.equipment_upgrade_base + econ.equipment_upgrade_per_level * current_level


def devour_cost(econ: EconomyParams) -> float:
    """吞噬羁绊组合消耗（客户端自动吞噬、免费）。"""
    return econ.devour


def reroll_cap(econ: EconomyParams) -> int:
    """每次付费抽卡的免费刷新次数。"""
    return econ.reroll_cap_per_draw
