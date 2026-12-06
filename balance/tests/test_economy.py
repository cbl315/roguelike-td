"""经济模型单测 — 锁定"模拟器镜像客户端"口径（2026-12 对齐轮）。

客户端对应实现：enemy.gd（击杀奖励）/ game_manager.gd（清波奖励、时间奖励）/
build_state.gd（抽卡成本、装备升级、收入 ×1.03）/ lobby.gd（免费刷新）。
"""
from __future__ import annotations

from td_balance import curves
from td_balance.economy import (
    bond_draw_cost,
    bond_wave_allowance,
    equip_upgrade_cost,
    load_economy_params,
    reroll_cap,
    wave_clear_bonus,
    wave_income,
    wave_kill_summary,
)


def test_load_params_mirror_client():
    """economy.yaml = 客户端实际数值。"""
    e = load_economy_params()
    assert e.base_passive == 0            # 客户端无基础被动收入
    assert e.starting_gold == 180         # 开局 180 金（2026-12-06 六：升境改回「集齐全部」后第一次升境要 3–5 张卡）
    assert e.per_kill == 2.25             # 普通怪（2026-12-06：2 → 2.5 补清不完波的弱构筑；四起点再校准 → 2.25）
    assert e.per_kill_elite == 4          # 精英波整波精英
    assert e.per_kill_boss == 8           # Boss 本体
    assert e.per_wave_clear == 30         # 清波奖励 30 + 5×波次
    assert e.clear_per_wave == 5
    assert e.time_bonus_per_sec == 2      # 提前清完：剩余秒 × 2
    assert e.econ_mult == 1.03            # 所有到账金币 ×1.03
    assert e.draw_bond == 30              # 30 + 10×本局已抽，封顶 60
    assert e.bond_draw_cap == 60
    assert e.bond_wave_allowance == 6      # 每波前 6 张按原价（2026-12-06 后半局购买决策）
    assert e.bond_wave_overage == 100      # 超出后每张 +100
    assert e.bond_wave_allowance_growth_from == 18   # w18 起每波原价额度 +1
    assert e.equipment_upgrade_base == 20  # 装备升级 20 + 8×等级
    assert e.equipment_upgrade_per_level == 8
    assert e.devour == 0                  # 吞噬免费
    assert e.reroll_cap_per_draw == 1     # 每次付费抽卡 1 次免费刷新


def test_kill_income_by_enemy_type():
    """击杀奖励按怪物类型：普通 2.25 / 精英波 4 / Boss 波 1×8 + 其余 2.25。
    w8 起普通怪里有分裂怪（Boss 波的普通怪也算），mini 各一半奖励 → 期望口径按占比折算。"""
    e = load_economy_params()
    assert e.per_kill == 2.25                                  # 2026-12-06：2 → 2.5 → 2.25
    assert wave_kill_summary(1, e)["gold"] == 10 * 2.25        # 10 只普通怪
    assert wave_kill_summary(5, e)["gold"] == 16 * 4           # 精英波 16 只全精英（精英不带行为）
    base10 = wave_kill_summary(10, e, cleared=True, fight_time=0.0)
    assert abs(base10["gold"] - (8 + 22 * 2.25 + 0.102 * 22 * 2.25)) < 1e-9   # wave10 = 23 只：1 Boss + 22 普通


def test_boss_summon_minions_add_kills():
    """Boss 出生 6s 后开始召唤、之后每 8s 召 2 只小怪（各 3 金）；清完波按 Boss 存活半波估计。"""
    e = load_economy_params()
    ks = wave_kill_summary(10, e, cleared=True, fight_time=20.0)   # 存活 10s → 6s 那一批，共 1 批
    assert abs(ks["gold"] - (8 + 22 * 2.25 + 0.102 * 22 * 2.25 + 2 * 3)) < 1e-9
    assert ks["kills"] == 23 + 2 * 0.102 * 22 + 2
    ks = wave_kill_summary(10, e, cleared=True, fight_time=40.0)   # 存活 20s → 6s、14s 两批
    assert ks["kills"] == 23 + 2 * 0.102 * 22 + 4


def test_splitter_minis_from_wave_8():
    """w8 起普通怪里的分裂怪，死后裂 2 只 mini（各一半奖励）→ 多一份普通怪奖励。
    占比按客户端 KIND_MIX 依次判定：远程 15% 没抽中才轮到分裂 → 实际 0.85×12% = 10.2%。"""
    e = load_economy_params()
    n = curves.enemy_count(8)
    ks = wave_kill_summary(8, e)
    assert abs(ks["gold"] - (n * 2.25 + 0.102 * n * 2.25)) < 1e-9
    assert abs(ks["kills"] - (n + 2 * 0.102 * n)) < 1e-9
    assert wave_kill_summary(7, e)["kills"] == curves.enemy_count(7)   # w7 还没有分裂怪


def test_not_cleared_kills_scale_with_ratio():
    """计时器归零没清完：只按已击杀比例计击杀收入。"""
    e = load_economy_params()
    full = wave_kill_summary(9, e)["gold"]
    half = wave_kill_summary(9, e, cleared=False, killed_ratio=0.5)["gold"]
    assert abs(half - full * 0.5) < 1e-9


def test_clear_bonus_and_time_bonus():
    """清波奖励 30 + 5×波次（计时器归零也发）；提前清完再加 ceil(剩余秒)×2。"""
    e = load_economy_params()
    assert wave_clear_bonus(1, e) == 35
    assert wave_clear_bonus(10, e) == 80
    assert wave_clear_bonus(1, e, remaining_sec=10.0) == 35 + 20
    assert wave_clear_bonus(1, e, remaining_sec=10.2) == 35 + 22   # ceil(10.2)=11


def test_wave_income_report_keys_and_monotonic():
    """报告口径：普通波收入随波次单调（击杀数 + 清波奖励都随波次涨）。"""
    e = load_economy_params()
    d = wave_income(5, e)
    assert d["is_elite"] is True and d["is_boss"] is False
    assert set(d) >= {"wave", "duration", "enemy_count", "kills", "clear", "total"}
    normals = [wave_income(w, e)["total"] for w in range(1, 31)
               if not wave_income(w, e)["is_boss"] and not wave_income(w, e)["is_elite"]]
    assert all(b > a for a, b in zip(normals, normals[1:]))


def test_bond_draw_cost_runs_cumulative_with_cap():
    """抽羁绊成本 = 30 + 10×本局已抽，封顶 60（整局累计，不清零）。"""
    e = load_economy_params()
    assert bond_draw_cost(0, e) == 30
    assert bond_draw_cost(3, e) == 60   # 30+10×3=60，恰好封顶
    assert bond_draw_cost(100, e) == 60


def test_bond_draw_cost_overage_is_per_wave():
    """每波前 N 张按原价（N = 6，w18 起每波 +1），第 N+1 张起每张 +100；整局累计的那部分照常封顶 60。"""
    e = load_economy_params()
    assert bond_wave_allowance(1, e) == 6 and bond_wave_allowance(18, e) == 6
    assert bond_wave_allowance(19, e) == 7 and bond_wave_allowance(30, e) == 18
    # wave_draws = 本波已拿的张数，定价的是下一张
    assert [bond_draw_cost(100, e, wave=10, wave_draws=k) for k in (0, 4, 5)] == [60, 60, 60]   # 第 1–6 张不加价
    assert [bond_draw_cost(100, e, wave=10, wave_draws=k) for k in (6, 7, 8)] == [160, 260, 360]  # 第 7 张起
    assert bond_draw_cost(0, e, wave=10, wave_draws=6) == 130    # 加价叠在还没封顶的原价上
    assert bond_draw_cost(100, e, wave=24, wave_draws=11) == 60  # w24 的额度是 6 + 6：第 12 张仍原价
    assert bond_draw_cost(100, e, wave=24, wave_draws=12) == 160
    assert bond_draw_cost(100, e) == 60                          # 不给波次 / 本波张数 = 只有原价曲线


def test_equip_upgrade_cost_formula():
    """升装备 = 20 + 8×level（客户端 equipment.yaml）。"""
    e = load_economy_params()
    assert equip_upgrade_cost(0, e) == 20   # +1
    assert equip_upgrade_cost(1, e) == 28   # +2
    assert equip_upgrade_cost(8, e) == 84   # +9


def test_reroll_is_free_with_one_per_draw():
    """刷新免费（不再有递增计价），每次付费抽卡 1 次。"""
    e = load_economy_params()
    assert reroll_cap(e) == 1
