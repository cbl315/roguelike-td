"""波内战斗时间步进单测 — 锁定"逐拍镜像客户端"的机制口径（2026-12 对齐轮；2026-12-14 走位与承压按实机规则重写）。

客户端对应实现：wave_spawner.gd（刷怪时刻表 / 出生点 / KIND_MIX / 分裂 mini）、enemy.gd（走位 / 贴身 / 硬直 / Boss）、
game_manager.gd（大招充能与结算 / 多重射选靶 / 镜面之甲 / 反噬之力）、hero.gd（无敌帧 / 齐射与开火计时）。

2026-12-14 起英雄的血量按实机规则逐拍结算（站桩：离英雄近的先挨打、贴身各按 1 秒冷却、全局 0.3 秒无敌帧、
节拍回复 / 击杀回血夹上限；同日吸血删除，英雄自带每 5 秒回 1% 最大生命）。
原先的承压抽象（清场余量 → 掉血、残血 5–15%、清场保底 25%）整段删除，对应的那几条测试一并改写。
英雄走位（run_sim_flags.HERO_KITE）另有专门的测试；这里涉及 _battle_outcome 的一律站桩，读数不随默认打法变。
"""
from __future__ import annotations

import json
import math
from dataclasses import replace
from pathlib import Path

import pytest

from td_balance import combat_stats
from td_balance import run_sim as rs
from td_balance import run_sim_flags
from td_balance import wave_sim as ws
from td_balance import curves
from td_balance.combat_stats import PlayerCombat
from td_balance.economy import challenge_count, challenge_reward, load_economy_params
from td_balance.loader import load_wave_params
from td_balance.player import PlayerState
from td_balance.strategy import NoviceStrategy, SimpleStrategy

P = load_wave_params()
ECON = load_economy_params()
STRONG = dict(dps=1.0e6, hit=1.0e6, attack_speed=1.0, projectiles=5)
HERO = ws.HERO_START
CLIENT_DATA = Path(__file__).resolve().parents[2] / "client" / "data"


@pytest.fixture(autouse=True)
def _standing_hero(monkeypatch):
    """这一组测试里的英雄站桩不躲（纯规则，读数不随默认打法变）。"""
    monkeypatch.setattr(run_sim_flags, "HERO_KITE", False)


def _touching(n: int, leak: float = 35.0) -> list[ws.Unit]:
    """n 只一开始就贴在英雄身上的怪（手搓的怪默认刚进射程，这里直接放到贴身距离上）。"""
    return [ws.Unit(1.0e9, 2.0, x=HERO[0] + ws.CONTACT_NORMAL, y=HERO[1], leak=leak) for _ in range(n)]


def _sig(o) -> tuple:
    """WaveOutcome 里可以跨两次模拟比较的部分（leftover 里是 Unit 对象，不能直接比）。"""
    return (o.cleared, round(o.clear_time, 6), o.kills, o.kill_gold, o.boss_killed, o.killed_ratio, o.projectile_damage,
            o.ult_carry, o.casts, o.peak_alive, len(o.leftover), o.mirror_drain_pct, o.ult_damage, o.hp_removed,
            o.challenge_started, o.challenge_killed, o.challenge_success, o.challenge_unit_time,
            o.base_cleared, round(o.base_clear_time, 6), o.hero_hp, o.hero_min_hp, o.hero_dead, o.hero_hits,
            o.contact_events, o.contact_peak)


P = load_wave_params()
ECON = load_economy_params()
STRONG = dict(dps=1.0e6, hit=1.0e6, attack_speed=1.0, projectiles=5)


# ── 刷怪 / 行为配比 / 开火周期 ──


def test_spawn_interval_mirrors_client_schedule():
    """间隔 = max(0.3, (时长 − 首只 1s − 末只余量 2s) / 数量)；无刷怪（波间间歇）为 0。"""
    assert abs(ws.spawn_interval(26.0, 10) - 2.3) < 1e-9
    assert abs(ws.spawn_interval(55.0, 53) - 52.0 / 53) < 1e-9
    assert ws.spawn_interval(10.0, 100) == 0.3
    assert ws.spawn_interval(1.5, 0) == 0.0


def test_kind_mix_is_checked_in_order():
    """KIND_MIX 依次判定：远程没抽中才轮到分裂（0.85×12%），前两种都没中才轮到奶妈。"""
    assert ws.kind_share(4, "ranged") == 0.0 and ws.kind_share(7, "splitter") == 0.0
    assert abs(ws.kind_share(5, "ranged") - 0.15) < 1e-12
    assert abs(ws.kind_share(8, "splitter") - 0.102) < 1e-12
    assert ws.kind_share(11, "healer") == 0.0
    assert abs(ws.kind_share(12, "healer") - 0.85 * 0.88 * 0.07) < 1e-12


def test_fire_period_lands_on_frame_grid():
    """开火计时每帧累加、发完归零（客户端 hero._process）→ 周期落在 1/60s 网格上。"""
    assert abs(ws.fire_period(1.0) - 1.0) < 1e-9
    assert abs(ws.fire_period(1.3) - 46.0 / 60.0) < 1e-9     # 0.769s → 46 帧
    assert abs(ws.fire_period(3.3) - 18.0 / 60.0) < 1e-9     # 0.303s → 18 帧


# ── 齐射：两发一只、击杀速率上限 ──


def test_wave_one_kills_on_arrival_and_ends_on_the_timer():
    """第 1 波基线：单发 64、怪血 100 → 每只两发。怪从房间边缘走进射程要 4.4–8.3 秒，末只 23.7 秒才出生、
    到计时结束也走不进射程（客户端最后一只怪永远在计时结束前 2 秒出生，至少还要走 3.4 秒）——
    所以波是计时结束的：杀 7 只、路上还有 3 只，15 发命中（第 8 只打到一半：还剩 36 血）。"""
    o = ws.simulate_wave(10, 100.0, 2.0, 26.0, dps=64.0, hit=64.0, attack_speed=1.0,
                         projectiles=1, use_ult=False)
    assert not o.cleared and o.clear_time == 26.0
    assert o.kills == 7 and len(o.leftover) == 3 and o.kill_gold == 14.0
    assert o.projectile_damage == 15 * 64.0                    # 最后一发只打掉 32 也算命中伤害（吸血基数）
    assert abs(o.killed_ratio - 700.0 / (700.0 + 100.0 + 100.0 + 36.0)) < 1e-12


def test_enemies_walk_in_from_the_room_edge():
    """出生点在房间边缘、按到英雄的距离走近（120px/s）：英雄不还手时，计时结束前有 7 只走到贴身、3 只还在路上。"""
    left = ws.simulate_wave(10, 100.0, 2.0, 26.0, dps=0.0, hit=0.0, attack_speed=1.0,
                            projectiles=1, use_ult=False).leftover
    assert len(left) == 10
    assert sum(1 for u in left if u.d <= ws.CONTACT_NORMAL + 1e-6) == 7
    assert [round(u.d) for u in left if u.d > ws.CONTACT_NORMAL + 1e-6] == [304, 358, 910]
    assert all(u.stop == ws.CONTACT_NORMAL for u in left)
    # 出生点：四条边轮转（上 / 右 / 下 / 左），首只是各边的中点；前 40 个点到英雄的平均距离约 1300px
    assert [ws.spawn_point(i) for i in range(4)] == [(1500.0, 140.0), (2860.0, 1000.0), (1500.0, 1860.0), (140.0, 1000.0)]
    d = [math.hypot(HERO[0] - x, HERO[1] - y) for x, y in (ws.spawn_point(i) for i in range(40))]
    assert 1200.0 < sum(d) / len(d) < 1350.0


def test_kill_rate_capped_by_attack_speed_times_projectiles():
    """伤害再高也快不过出手：每秒最多 攻速 × min(弹数, 目标数) 发。10 只已经在射程里的靶子、一刀一只：
    单弹 1.0 攻速 3 秒只杀 3 只；5 发齐射（额外弹打到不同目标）2 秒清完。"""
    one = ws.simulate_wave(0, 100.0, 2.0, 3.0, dps=1.0e7, hit=1.0e7, attack_speed=1.0,
                           projectiles=1, use_ult=False, carry=_targets(10))
    assert not one.cleared and one.kills == 3 and len(one.leftover) == 7
    five = ws.simulate_wave(0, 100.0, 2.0, 3.0, dps=1.0e7, hit=1.0e7, attack_speed=1.0,
                            projectiles=5, use_ult=False, carry=_targets(10))
    assert five.cleared and abs(five.clear_time - 2.0) < 1e-9 and five.kills == 10 and not five.leftover


def _targets(n: int) -> list[ws.Unit]:
    """n 只叠在英雄右侧 100px 处的靶子（互相都在 320px 内：多重射的邻居管够）。"""
    return [ws.Unit(100.0, 2.0, x=HERO[0] + 100.0, y=HERO[1]) for _ in range(n)]


def test_multishot_is_pure_aoe():
    """多重射 = 纯 AoE：每根额外弹打一个**别的**敌人，一只怪最多吃一根；没有别的敌人就不多发。
    回归（2026-12-13）：此前邻居不够时叠回主目标——满配 19 根弹全打在一只怪身上，单体伤害 ×16。
    客户端 Projectile.plan_volley 同规则。"""
    m7 = 1.0 + 6 * ws.MULTISHOT_PER_PROJECTILE_DMG_MULT          # 弹数 7 的满场倍率
    # 一只怪：弹数 7 和弹数 1 清得一样快、命中伤害一样（只发得出主弹）
    single = ws.simulate_wave(1, 1000.0, 2.0, 20.0, dps=100.0, hit=100.0, attack_speed=1.0,
                              projectiles=1, use_ult=False)
    seven = ws.simulate_wave(1, 1000.0, 2.0, 20.0, dps=100.0 * m7, hit=100.0, attack_speed=1.0,
                             projectiles=7, use_ult=False)
    assert single.cleared and seven.cleared
    assert abs(seven.clear_time - single.clear_time) < 1e-9
    assert abs(seven.projectile_damage - single.projectile_damage) < 1e-9
    assert abs(single.projectile_damage - 1000.0) < 1e-9            # 10 发 × 100，刚好打死
    # 两只打不死的靶子（一开始就在射程里、叠在一起）、弹数 7、开火 100 轮：每轮打 2 发，不是 7 发
    # （镜面之甲当命中计数器：每次弹道命中扣 100%、不设上限 → 扣除比例 = 命中数）
    o = _tank([(HERO[0] + 100.0, HERO[1]), (HERO[0] + 110.0, HERO[1])], attack_speed=10.0, projectiles=7,
              mirror_per_hit=1.0, mirror_cap_per_sec=0.0)
    assert abs(o.mirror_drain_pct - 100 * 2) < 1e-9
    # 两只靶子分在英雄两侧、各停在自己的保持距离上（远程怪停在 330px）：相距 660px，不在彼此的 320px 内
    # → 每轮只有主弹，另一根都发不出去（客户端 pick_scatter_targets 的 320px 半径）
    apart = _tank([(HERO[0] + 330.0, HERO[1]), (HERO[0] - 330.0, HERO[1])], kinds=("ranged", "ranged"),
                  attack_speed=10.0, projectiles=7, mirror_per_hit=1.0, mirror_cap_per_sec=0.0)
    assert abs(apart.mirror_drain_pct - 100 * 1) < 1e-9


def test_splitter_leaves_two_minis_with_half_reward():
    """分裂怪死后原地裂 2 只 mini（各 30% 血、一半奖励）：击杀 +2、奖励 +1 份。"""
    o = ws.simulate_wave(0, 100.0, 2.0, 10.0, carry=_targets(0) + [
        ws.Unit(115.0, 2.0, splitter=True, base_hp=100.0, x=HERO[0] + 60.0 + 60.0 * i, y=HERO[1]) for i in range(5)],
        use_ult=False, **STRONG)
    assert o.cleared and o.kills == 5 + 2 * 5
    assert o.kill_gold == 5 * 2.0 + 10 * 1.0
    assert not o.leftover


# ── Boss 召唤 ──


def test_boss_summons_two_minions_every_eight_seconds():
    """Boss 出生 6s 后首召、之后每 8s 召 2 只（血 = Boss 最大血 × 2%、各 3 金）。"""
    o = ws.simulate_wave(5, 100.0, 2.0, 20.0, dps=0.0, hit=0.0, attack_speed=1.0,
                         projectiles=1, boss_hp=1000.0, use_ult=False)
    minions = [u for u in o.leftover if u.max_hp == 20.0]
    assert len(minions) == 4                                  # t≈7、t≈15 两批
    assert all(u.reward == 3.0 for u in minions)
    assert any(u.is_boss for u in o.leftover)


# ── 大招 ──


def test_ult_hits_only_enemies_on_field():
    """满槽不空放；放的时候只打"当时在场"的怪。
    每怪伤害 clamp(单发×8, 血×12%, 血×36%)——永远不是一刀秒（上限 36% 血，2026-12-15 由 45% 下调）。"""
    o = ws.simulate_wave(17, 100.0, 2.0, 20.0, dps=0.0, hit=100.0, attack_speed=1.0,
                         projectiles=1, energy=1.0, ult_full_time=10.0)
    assert o.casts == 2                                       # t=3（在场 3 只）、t=13（在场 10 只）
    assert o.kills == 0
    dented = [u for u in o.leftover if u.hp < 100.0]
    assert len(dented) == 13 and len(o.leftover) == 17        # 没出场的 4 只没挨打
    assert sum(1 for u in o.leftover if u.hp == 28.0) == 3     # 首批 3 只挨了两招：100 → 64 → 28


def test_ult_normal_enemy_clamp_follows_godot_clampf():
    """普通怪：clamp(单发×8, 血×保底, 血×45%)——Godot clampf 语义（低于下限返回下限；此处数字为示意）。"""
    assert ws._clampf(10.0, 18.0, 45.0) == 18.0
    assert ws._clampf(30.0, 18.0, 45.0) == 30.0                # 区间内原样
    assert ws._clampf(50.0, 18.0, 45.0) == 45.0


def test_ult_boss_takes_flat_cap_regardless_of_strength():
    """Boss 每次大招固定扣 12% 最大生命——上限就是上限，不吃普通怪的保底（2026-12-15 由 15% 下调）。
    回归（2026-12-06）：原写法 clampf(单发×8, 18%, 15%) 下限高于上限，Godot clampf 先判下限 →
    单发×8 不到 Boss 血 18% 的弱构筑吃 18%，够到的强构筑反而只有 15%（越强打得越少）。"""
    def boss_hp_after_one_cast(hit: float) -> float:
        o = ws.simulate_wave(1, 100.0, 2.0, 10.0, dps=0.0, hit=hit, attack_speed=1.0, projectiles=1,
                             boss_hp=1000.0, energy=1.0, ult_full_time=1.0e9)
        return next(u for u in o.leftover if u.is_boss).hp
    assert boss_hp_after_one_cast(0.01) == 1000.0 - 120.0      # 很弱：单发×8 = 0.08 → 仍是 12%
    assert boss_hp_after_one_cast(1.25) == 1000.0 - 120.0      # 单发×8 = 10（修复前会误吃保底）
    assert boss_hp_after_one_cast(10.0) == 1000.0 - 120.0      # 单发×8 = 100（修复前会误吃保底）
    assert boss_hp_after_one_cast(62.5) == 1000.0 - 120.0      # 单发×8 = 500（不变）
    assert boss_hp_after_one_cast(5000.0) == 1000.0 - 120.0    # 很强：也只扣 12%，不会一刀秒
    # 同一招里普通怪照旧吃保底（单发×8 = 10 < 12 → 12）
    o = ws.simulate_wave(1, 100.0, 2.0, 10.0, dps=0.0, hit=1.25, attack_speed=1.0, projectiles=1,
                         energy=1.0, ult_full_time=1.0e9)
    assert [u.hp for u in o.leftover] == [88.0] and o.casts == 1


def test_ult_floor_is_twelve_percent():
    """普通怪保底 12%（2026-12-06 由 18% 下调，客户端 game_manager.ULT_PER_ENEMY_FLOOR 同值）。
    18% 是道悬崖：保底 ≥15% 时贪心 61% / 新手 46%，≤12.5% 时 38% / 29%——大招替卡在最后一波的
    构筑收尾，通关率对大招的依赖（关大招的胜率差）贪心 46% → 13%，回到 GDD §11 目标带下沿。
    中间没有过渡：保底 12% / 10% / 6% / 0% 的通关率完全相同。"""
    assert ws.ULT_PER_ENEMY_FLOOR == 0.12
    o = ws.simulate_wave(1, 100.0, 2.0, 10.0, dps=0.0, hit=1.0, attack_speed=1.0, projectiles=1,
                         energy=1.0, ult_full_time=1.0e9)
    assert [u.hp for u in o.leftover] == [88.0]                # 单发×8 = 8 < 12 → 保底 12
    o = ws.simulate_wave(1, 100.0, 2.0, 10.0, dps=0.0, hit=2.0, attack_speed=1.0, projectiles=1,
                         energy=1.0, ult_full_time=1.0e9)
    assert [u.hp for u in o.leftover] == [84.0]                # 单发×8 = 16 ≥ 12 → 不吃保底


def test_ult_damage_bookkeeping_counts_only_hp_actually_removed():
    """大招诊断账本（GDD §11 贡献占比的分子 / 分母）：ult_damage 只记大招实际打掉的血
    （截掉溢出），hp_removed 记全部（弹道 + 大招）。"""
    o = ws.simulate_wave(1, 100.0, 2.0, 10.0, dps=0.0, hit=100.0, attack_speed=1.0, projectiles=1,
                         energy=1.0, ult_full_time=1.0e9)
    assert o.casts == 1 and o.kills == 0                        # 挨一招：100 → 64（上限 36%）
    assert is_equal(o.ult_damage, 36.0) and is_equal(o.hp_removed, 36.0)
    o = ws.simulate_wave(3, 100.0, 2.0, 40.0, dps=0.0, hit=100.0, attack_speed=1.0, projectiles=1,
                         energy=1.0, ult_full_time=1.0e9)
    assert o.casts == 1 and o.kills == 0                        # 满 3 只才放：3 只各挨一招
    assert is_equal(o.ult_damage, 108.0) and is_equal(o.hp_removed, 108.0)
    o = ws.simulate_wave(1, 100.0, 2.0, 10.0, dps=1.0e10, hit=1.0e9, attack_speed=10.0, projectiles=1,
                         use_ult=False)
    assert o.cleared and is_equal(o.ult_damage, 0.0)
    assert is_equal(o.hp_removed, 100.0) and o.hp_removed < o.projectile_damage   # 溢出不计


# ── 超时残怪：留到下一波 / 波间继续打 ──


def test_leftover_carries_into_break_and_next_wave():
    """计时器归零不清场：残怪带进波间 1.5s，英雄接着打（击杀照常给钱、照常给大招充能）。"""
    br = ws.simulate_wave(0, 100.0, 0.0, 1.5, use_ult=False, charge=False, carry=_targets(10),
                          dps=1.0e6, hit=1.0e6, attack_speed=5.0, projectiles=5)
    assert br.cleared and br.kills == 10 and br.kill_gold == 20.0 and not br.leftover
    assert br.casts == 0                                     # 波间不放招
    assert abs(br.ult_carry - 10 * ws.ULT_KILL_CHARGE) < 1e-9  # 时间充能停了，击杀充能照常（客户端同）


# ── run_sim._battle_outcome：机制层 + 站桩英雄的血量账 ──


def _strong_pc() -> PlayerCombat:
    pc = PlayerCombat()
    pc.offense.atk = 1.0e12
    pc.offense.attack_speed = 20.0
    pc.offense.projectile_count = 7
    return pc


def test_boss_wave_structure_matches_client():
    """客户端 Boss 波：首只是 Boss（波总血 × 40%），其余 count−1 只普通怪照常满血。
    w10 一刀一只：22 普通（含 2 只分裂怪）+ 4 mini + Boss = 27，另有 2 只金币挑战怪（不掉金币，全部击杀 = 挑战达成）。
    计时结束还有 1 只普通怪在路上 → 这一波连波间结算 26 + 2 = 28 杀、142.85 金（= 27 杀的 148.25 少一只普通怪的 5.70）。"""
    o = rs._battle_outcome(_strong_pc(), 10, P, 1000.0, econ=ECON)
    assert not o["cleared"] and o["boss_killed"] and len(o["leftover"]) == 1
    assert o["kills"] == 28 and abs(o["kill_gold"] - 142.85) < 1e-6   # 26 + 2 只挑战怪（0 金）
    assert o["challenge_killed"] == 2 and o["challenge_success"]
    # 英雄满血：只吃到 Boss 弹幕一下（(60 + 10×10) × 0.35 × 0.35 = 19.6）——秒怪的构筑贴不上身。
    # 挨打后节拍回复（英雄自带每 5 秒 1% = 每秒 2）把血补回上限 1000
    assert o["hero_hits"] == {"contact": 0, "spit": 0, "barrage": 1, "coin": 0} and abs(o["hero_hp"] - 1000.0) < 1e-6
    # 波内最低点 = 挨打那一拍之后：带波间结算的超时波也保留着（波间那本账从波末血量起算，不能盖掉它）
    assert abs(o["hero_min_hp"] - 980.6) < 0.05 and not o["cleared"]


def test_stationary_hero_dies_when_swarmed_at_wave_ten():
    """站桩英雄的血量按实机规则结算，血量归零才死——没有 25% 保底，也没有「漏得多就打到残血」。
    什么都不买的英雄（基础 50 攻）站到第 10 波：第一只怪 4.4 秒进射程、约 7.9 秒贴身，之后被围住，
    每秒最多挨 3.33 下（全局 0.3 秒无敌帧），24.1 秒阵亡：一共吃到 30 下接触和 2 下 Boss 弹幕，
    合计 1047.2（前 20 波接触伤害 ×0.35，2026-12-17）。"""
    o = rs._battle_outcome(PlayerCombat(), 10, P, 1000.0, econ=ECON, challenge_mode="none")
    assert not o["cleared"] and o["hero_dead"] and o["hero_hp"] <= 0.0
    assert abs(o["hero_dead_at"] - 24.1) < 1e-6
    assert o["hero_hits"] == {"contact": 30, "spit": 0, "barrage": 2, "coin": 0}
    assert abs(o["hero_damage"] - 1047.2) < 1e-6                  # > 1000：最后一下打穿
    assert o["contact_peak"] == 12 and o["kills"] == 2
    assert not o["boss_killed"] and len(o["leftover"]) == 21


def _b1_pc() -> PlayerCombat:
    """实机校准用的弱构筑 B1：130 攻、1.1 攻速、单弹、1000 血，没有减伤、没有回复来源（只有英雄自带的节拍回复）。"""
    pc = PlayerCombat()
    pc.offense.atk = 130.0
    pc.offense.attack_speed = 1.1
    return pc


def _play_build(pc: PlayerCombat, first: int, waves: int) -> list[dict]:
    """从 first 波起连着打 waves 波（不放招、不开挑战），血量和残怪往下带，打到阵亡为止。"""
    hp, carry, out = 1000.0, [], []
    for w in range(first, first + waves):
        o = rs._battle_outcome(pc, w, P, hp, econ=ECON, use_ult=False, carry=carry, challenge_mode="none")
        out.append(o)
        if o["hero_dead"]:
            break
        hp, carry = o["hero_hp"], o["leftover"]
    return out


def test_kiting_hero_outlasts_standing_still(monkeypatch):
    """会躲的英雄（run_sim_flags.HERO_KITE）：每 0.1 秒在 16 个方向里挑一个，让 0.5 秒后离最近的怪最远
    （400px 之内才算威胁、贴墙扣分），周围没怪就回到房间中央。同一个弱构筑 B1 从第 6 波起：
    站桩第 8 波 31.0 秒被残怪围死；会躲的第 6–10 波打完血量 1000 / 989.2 / 992.8 / 837.5 / 710.1
    （前 20 波接触伤害 ×0.35 后，2026-12-17 重测；英雄自带每 5 秒回 1%）。"""
    stand = _play_build(_b1_pc(), 6, 3)
    assert stand[-1]["hero_dead"] and abs(stand[-1]["hero_dead_at"] - 31.0) < 1e-6 and len(stand) == 3

    monkeypatch.setattr(run_sim_flags, "HERO_KITE", True)
    kite = _play_build(_b1_pc(), 6, 5)
    assert len(kite) == 5 and not any(o["hero_dead"] for o in kite)
    assert [round(o["hero_hp"], 1) for o in kite] == [1000.0, 989.2, 992.8, 837.5, 710.1]
    # 会躲的代价：怪积得多（第 10 波打完场上 50 只，站桩的第 6 波打完才 5 只）
    assert [len(o["leftover"]) for o in kite] == [8, 13, 20, 29, 50]
    assert all(o["contact_peak"] <= 18 for o in kite)


# ── 主线最后一波：杀掉 Boss 当场通关（参考土豆兄弟，GDD §14.18）──


def _boss_killer() -> PlayerCombat:
    pc = PlayerCombat()
    pc.offense.atk = 1.0e15
    pc.offense.attack_speed = 20.0
    pc.offense.projectile_count = 7
    return pc


# 只测「杀掉 Boss 当场通关」这一条规则：把后段敌人伤害表拿掉，英雄不会被第 30 波的弹幕先打死（伤害表另有测试）
NO_RAMP = replace(P, late_damage_mult_table=None)


def test_killing_the_boss_on_the_final_wave_ends_the_wave_at_once():
    """终局只看 Boss：Boss 进射程被打死的那一拍这一波就结束，剩下的怪散场——不算击杀、不给钱、不带进波间。
    w30 秒怪的构筑：7.9 秒结束、只结算 4 杀 23.15 金；等计时器归零才结束的话是 57 杀 308.15 金、还剩 4 只在路上。"""
    final = rs._battle_outcome(_boss_killer(), 30, NO_RAMP, 1000.0, econ=ECON, final=True, challenge_mode="none")
    assert final["cleared"] and final["boss_killed"] and not final["leftover"]
    assert abs(final["clear_time"] - 7.9) < 1e-6
    assert final["kills"] == 4 and abs(final["kill_gold"] - 23.15) < 1e-6
    assert 0.7 < final["killed_ratio"] < 0.9            # 诊断用的比例也照实说：Boss 占了四成血，散场的没打

    timed_out = rs._battle_outcome(_boss_killer(), 30, NO_RAMP, 1000.0, econ=ECON, challenge_mode="none")
    assert not timed_out["cleared"] and timed_out["boss_killed"] and len(timed_out["leftover"]) == 4
    assert timed_out["kills"] == 57 and abs(timed_out["kill_gold"] - 308.15) < 1e-6
    assert timed_out["killed_ratio"] < 1.0


def test_boss_kill_rule_applies_only_to_the_final_wave():
    """同一面旗给到别的 Boss 波不生效：w29 照常打到计时器归零。"""
    o = rs._battle_outcome(_boss_killer(), 29, NO_RAMP, 1000.0, econ=ECON, final=True, challenge_mode="none")
    assert not o["cleared"] and abs(o["clear_time"] - 54.0) < 1e-6 and len(o["leftover"]) == 4


def test_boss_death_decides_before_the_swarm_lands():
    """判定发生在 Boss 倒下的那一拍：之后才走到英雄身上的怪不算数。
    英雄 2000 血，10 只怪 16 秒后陆续走到贴身；不结束的话磨到 45.6 秒倒下（吃到 57 下贴身）。
    Boss 第 8.3 秒就倒了——当场通关，英雄血量停在 1979。"""
    def run(ends: bool) -> ws.WaveOutcome:
        # 离英雄 1000px 起、每只再远 60px（移速 60：16 秒后陆续走到，每只晚 1 秒），手搓的怪要自己给接触伤害
        late = [ws.Unit(1.0e9, 2.0, x=HERO[0] + 1000.0 + i * 60.0, y=HERO[1], speed=60.0, leak=35.0) for i in range(10)]
        return ws.simulate_wave(1, 100.0, 5.0, 60.0, dps=1.0e6, hit=1.0e6, attack_speed=1.0, projectiles=5,
                                use_ult=False, boss_hp=1000.0, hero=ws.Hero(hp=2000.0, max_hp=2000.0),
                                carry=late, boss_kill_ends_wave=ends)

    won = run(True)
    assert won.cleared and won.boss_killed and abs(won.clear_time - 8.3) < 1e-6
    # 结算的只有 Boss 和它 6 秒时召出来的 2 只召唤物；英雄只吃到 Boss 的第一轮弹幕（4 秒那一下）
    assert won.kills == 3 and won.kill_gold == 14.0 and not won.leftover
    assert won.hero_hp == 1979.0 and won.hero_hits == (0, 0, 1, 0)

    goes_on = run(False)                             # 残怪对象会被上一次模拟挪动，每一局现搓
    assert goes_on.boss_killed and goes_on.hero_dead and not goes_on.cleared
    assert abs(goes_on.hero_dead_at - 45.6) < 1e-6 and goes_on.hero_hits == (57, 0, 1, 0)
    assert len(goes_on.leftover) == 10


def test_iframes_cap_incoming_hits_at_one_per_point_three_seconds():
    """全局无敌帧：10 只怪贴身、各按自己的 1 秒冷却出手，3 秒里出手 30 次，英雄只吃到 3 下。
    怪再多，每秒最多挨 3.33 下——这是实机上「被围也不致命」的第一层原因（第二层是减伤和最大生命：
    后段的敌人伤害倍率表就是从「每一下挨多痛」这里把难度加回来的，见 test_late_enemy_damage_*）。"""
    o = ws.simulate_wave(0, 1.0e9, 2.0, 3.0, dps=0.0, hit=0.0, attack_speed=1.0, projectiles=1,
                         use_ult=False, carry=_touching(10), hero=ws.Hero(hp=1.0e6, max_hp=1.0e6))
    assert o.contact_events == 10 * 3 and o.contact_peak == 10
    assert o.hero_hits == (3, 0, 0, 0) and o.hero_damage == 3 * 35.0 and not o.hero_dead


def test_hero_takes_damage_only_after_enemies_reach_it():
    """只漏最后出生、还在路上的几只：怪没走到就不掉血（原先「漏 1 只 = 常规压力」的抽象删掉了）。
    第 4 波单发 72、每只两发：杀 11 只，3 只还在路上（离英雄 346 / 470 / 869px），英雄只挨了一下贴身
    （(30 + 5×4) × 0.35 = 17.5）。"""
    pc = PlayerCombat()
    pc.offense.atk = 84.3
    o = rs._battle_outcome(pc, 4, P, 1000.0, econ=ECON, challenge_mode="none")
    assert not o["cleared"] and o["kills"] == 11 and len(o["leftover"]) == 3
    assert all(u.d > u.stop for u in o["leftover"])
    assert o["hero_hp"] == 982.5 and o["hero_hits"] == {"contact": 1, "spit": 0, "barrage": 0, "coin": 0}


def test_regen_recovers_hp_lost_in_earlier_waves():
    """节拍回复按最大生命的比例、按时间摊匀，只在波内（波间不回血），夹在最大生命（客户端 heal() 同口径）。
    英雄自带每 5 秒 1%（combat_stats.BASE_REGEN_PCT_PER_5S，与客户端常量对齐）：秒怪的构筑带着 400 血进第 3 波，
    28 秒回 56。叠到 5% 回 280；回复全关就一点不回；快满血时只补到上限。"""
    assert combat_stats.BASE_REGEN_PCT_PER_5S == 0.01 and PlayerCombat().survival.regen_per_5s == 0.01
    o = rs._battle_outcome(_strong_pc(), 3, P, 400.0, econ=ECON)
    assert abs(o["hero_hp"] - 456.0) < 1e-6 and abs(o["hero_heal"] - 56.0) < 1e-6 and o["hero_damage"] == 0.0
    pc = _strong_pc()
    pc.survival.regen_per_5s = 0.05
    o = rs._battle_outcome(pc, 3, P, 400.0, econ=ECON)
    assert abs(o["hero_hp"] - 680.0) < 1e-6 and abs(o["hero_heal"] - 280.0) < 1e-6
    near_full = rs._battle_outcome(pc, 3, P, 990.0, econ=ECON)
    assert near_full["hero_hp"] == 1000.0 and abs(near_full["hero_heal"] - 10.0) < 1e-6
    off = _strong_pc()
    off.survival.regen_per_5s = 0.0
    o = rs._battle_outcome(off, 3, P, 400.0, econ=ECON)
    assert o["hero_hp"] == 400.0 and o["hero_heal"] == 0.0
    # 诅咒「焚天」每 5 秒流失 1%，正好抵掉英雄自带的基线：拿焚天 = 没有节拍回复（回复照记、流失照扣）
    cursed = _strong_pc()
    cursed.survival.core_hp_loss_per_5s = 0.01
    o = rs._battle_outcome(cursed, 3, P, 400.0, econ=ECON)
    assert abs(o["hero_hp"] - 400.0) < 1e-6 and abs(o["hero_heal"] - 56.0) < 1e-6
    # 波间 1.5 秒不走节拍：超时的那一波残怪留给波间打，波间里血量不动
    br = ws.simulate_wave(0, 1.0e9, 0.0, 1.5, dps=1.0, hit=1.0, attack_speed=1.0, projectiles=1, use_ult=False,
                          carry=[ws.Unit(1.0e9, 2.0)], intermission=True,
                          hero=ws.Hero(hp=100.0, max_hp=1000.0, regen_per_5s=0.02))
    assert br.hero_hp == 100.0 and br.hero_heal == 0.0


def test_run_continues_after_a_timed_out_wave():
    """计时器归零不清场：run 继续，只有英雄血量归零才结束。
    什么都不买的玩家：第 1 波就清不完，残怪越积越多，几波后被涌死。"""
    cleared: list[bool] = []
    orig = rs._battle_outcome

    def traced(*args, **kwargs):
        o = orig(*args, **kwargs)
        cleared.append(o["cleared"])
        return o

    class NoBuy(SimpleStrategy):
        def spend_lobby(self, state, pools, econ, wave=1, wave_params=None, reroll_delta=0):
            return False

    rs._battle_outcome = traced
    try:
        r = rs.simulate_run(seed=1, strategy=NoBuy())
    finally:
        rs._battle_outcome = orig
    assert not r.won and r.death_wave == len(cleared)
    assert len(cleared) >= 2 and not all(cleared[:-1])        # 之前就有没清完的波，但没当场判死


# ── 最大血量变化时的当前血量（客户端 hero.refresh_stats）──


def test_max_hp_increase_fills_the_difference():
    """升上限补差值；已超过新上限（不会发生）则夹住。"""
    assert rs.carry_survival_hp(1000.0, 1000.0, 1300.0) == 1300.0
    assert abs(rs.carry_survival_hp(650.0, 1300.0, 1500.0) - 850.0) < 1e-9


def test_max_hp_decrease_is_symmetric_and_never_kills():
    """降上限同步扣差值（换入补 / 换出扣 → 循环净零）；残血时下限 1 血，不被属性变化扣死。
    回归：MCP 实测 100/1500 丢弃 +50% 生命的羁绊 → 0/1000。"""
    assert abs(rs.carry_survival_hp(550.0, 1350.0, 1000.0) - 200.0) < 1e-9
    assert rs.carry_survival_hp(100.0, 1500.0, 1000.0) == 1.0
    # 换入 / 换出 ×3：200/1000 → 550/1350 → 200/1000 …
    hp, peak = 200.0, 0.0
    for _ in range(3):
        hp = rs.carry_survival_hp(hp, 1000.0, 1350.0)
        peak = max(peak, hp)
        hp = rs.carry_survival_hp(hp, 1350.0, 1000.0)
    assert abs(hp - 200.0) < 1e-9 and abs(peak - 550.0) < 1e-9
    assert rs.carry_survival_hp(0.0, 1500.0, 1000.0) == 0.0      # 已归零不复活


# ── 镜面之甲 / 大招禁制 / 超时清波奖励（2026-12-06）──
# 镜面之甲与伤害量脱钩：每次弹道命中扣最大生命 %，任意 1 秒滑动窗口内合计封顶。
# 旧实现"命中伤害 × 20%"且无视无敌帧——中后期构筑在 Boss 波开打几秒内被自己打死。


def _tank(targets, kinds=None, **kw) -> ws.WaveOutcome:
    """打不死的靶子阵：一开始就在射程里，按参数匀速开火到计时器归零，用来数命中次数。
    targets：(x, y) 列表；kinds：每只的行为（默认 chaser；ranged 停在 330px 不动）。"""
    args = dict(dps=30.0, hit=1.0, attack_speed=10.0, projectiles=3, use_ult=False, energy=0.0)
    args.update(kw)
    kinds = kinds or ["chaser"] * len(targets)
    return ws.simulate_wave(0, 1.0e9, 2.0, 10.0, **args, carry=[
        ws.Unit(1.0e9, 2.0, x=x, y=y, kind=kinds[i], speed=ws.SPEED_RANGED, stop=ws.RANGED_KEEP_MAX)
        for i, (x, y) in enumerate(targets)])


_THREE = [(HERO[0] + 100.0, HERO[1]), (HERO[0] + 110.0, HERO[1]), (HERO[0] + 120.0, HERO[1])]   # 叠在一起：邻居管够


def test_mirror_drain_counts_hits_and_caps_per_rolling_second():
    """每次 0.5%、每秒上限 2%：攻速 10、3 发齐射对 3 只叠在一起的靶子，10 秒 100 轮 × 3 = 300 发，
    不设上限是 1.5；实际只扣「上限 × 开火秒数」（首个窗口立即给满额度）。"""
    o = _tank(_THREE, mirror_per_hit=0.005, mirror_cap_per_sec=0.02)
    assert abs(o.mirror_drain_pct - 0.02 * 10.0) < 1e-9
    assert o.mirror_drain_pct < 300 * 0.005


def test_mirror_drain_low_frequency_pays_per_hit():
    """每秒 1 发（低于上限）：每发都扣——镜面之甲只跟命中次数有关，克制的是高频 / 多重射。"""
    o = _tank(_THREE[:1], attack_speed=1.0, projectiles=1, mirror_per_hit=0.005, mirror_cap_per_sec=0.02)
    assert abs(o.mirror_drain_pct - 10 * 0.005) < 1e-9          # 10 秒开火 10 轮（0.9s、1.9s … 9.9s）


def test_mirror_drain_without_cap_and_ult_hits_dont_count():
    """cap ≤ 0 = 不设上限：每发都扣（300 发 × 0.5%）；大招不是弹道命中，不触发镜面。
    命中数 = 100 轮 × 每轮 min(弹数, 邻居够得着的靶子数) = 300（2026-12-13 起邻居不够时不叠回主目标）。"""
    o = _tank(_THREE, mirror_per_hit=0.005, mirror_cap_per_sec=0.0)
    assert abs(o.mirror_drain_pct - 300 * 0.005) < 1e-9
    with_ult = _tank(_THREE, mirror_per_hit=0.005, mirror_cap_per_sec=0.0, use_ult=True, energy=1.0)
    assert with_ult.casts == 1                                  # 在场 3 只 → 满 3 只就放
    assert abs(with_ult.mirror_drain_pct - o.mirror_drain_pct) < 1e-9


def test_ult_seal_multiplies_every_ult_charge():
    """大招禁制：被动（左）与受击充能（右）一并乘获取倍率。受击充能按实机规则来：英雄真被打掉血的接触，
    一下 +3%（5 秒里 10 只贴身的怪出手 50 次，无敌帧只放进来 5 下）。"""
    base = dict(dps=0.0, hit=0.0, attack_speed=1.0, projectiles=1, use_ult=False, ult_full_time=100.0,
                hero=ws.Hero(hp=1.0e6, max_hp=1.0e6))
    slow = ws.simulate_wave(0, 1.0e9, 2.0, 5.0, carry=_touching(10), **base)
    sealed = ws.simulate_wave(0, 1.0e9, 2.0, 5.0, carry=_touching(10), ult_energy_mult=0.2, **base)
    assert slow.hero_hits == (5, 0, 0, 0)
    assert abs(slow.ult_carry - (5.0 / 100.0 + 5 * ws.ULT_HIT_CHARGE)) < 1e-9
    assert 0.0 < sealed.ult_carry < slow.ult_carry < 1.0
    assert abs(sealed.ult_carry - slow.ult_carry * 0.2) < 1e-9
    kills = dict(dps=1.0e6, hit=1.0e6, attack_speed=5.0, projectiles=3, use_ult=False, charge=False)
    k0 = ws.simulate_wave(0, 100.0, 0.0, 3.0, carry=_targets(10), **kills)
    k1 = ws.simulate_wave(0, 100.0, 0.0, 3.0, carry=_targets(10), ult_energy_mult=0.2, **kills)
    assert k0.kills == k1.kills == 10
    assert abs(k0.ult_carry - 10 * ws.ULT_KILL_CHARGE) < 1e-9
    assert abs(k1.ult_carry - 10 * ws.ULT_KILL_CHARGE * 0.2) < 1e-9


def test_mirror_drain_bypasses_mitigation_and_stays_in_the_hp_ledger():
    """镜面之甲每次命中直接扣血：绕过无敌帧和减伤（Hero.apply_raw_damage），节拍回复照常往回补，两本账分开记、血量账对得上。
    回归：曾经把它放在吸血结算之后单独扣——满血进场的英雄在 Boss 波被扣掉九成血量，与数值大小无关地致命。"""
    deb = {"id": "mirror_armor", "debuff": {"reflect_hp_pct_per_hit": 0.005, "reflect_hp_pct_per_sec": 0.02}}
    o = rs._battle_outcome(_strong_pc(), 10, P, 1000.0, deb=deb, econ=ECON)
    assert not o["cleared"] and o["boss_killed"] and abs(o["mirror_drain"] - 125.0) < 1e-6
    # 秒怪的英雄每轮齐射只有几发真的命中（其余弹道因目标已死作废）：命中数 ≤ 击杀数 + 每轮浪费的那几发
    assert o["mirror_drain"] <= (o["kills"] + 1) * 0.005 * 1000.0
    # 掉的血 = 镜面 + 挨打 − 回血（英雄自带的节拍回复）
    assert abs((1000.0 - o["hero_hp"]) - (o["mirror_drain"] + o["hero_damage"] - o["hero_heal"])) < 1e-6
    assert o["hero_heal"] > 0.0
    # 回复关掉：镜面 125 + Boss 弹幕一下 19.6（160 × 0.35 × 0.35），实打实扣掉
    pc = _strong_pc()
    pc.survival.regen_per_5s = 0.0
    plain = rs._battle_outcome(pc, 10, P, 1000.0, deb=deb, econ=ECON)
    assert abs(plain["hero_hp"] - (1000.0 - 125.0 - 19.6)) < 1e-6 and plain["hero_heal"] == 0.0
    assert rs._battle_outcome(pc, 10, P, 1000.0, econ=ECON)["mirror_drain"] == 0.0


# ── 后段敌人伤害倍率（waves.yaml 的 enemy_damage.late.mult_table，2026-12-14 重新校准）──


def test_late_enemy_damage_mult_follows_the_table():
    """第 1–20 波敌人伤害统一 ×0.35（2026-12-17 校准：新手前中期存活护栏）；第 21–27 波 ×0.15 缓冲、28–30 波保留终局压力
    （大跳变后 28→30 仍相邻 ×1.2446）。yaml、WaveParams 默认值、客户端 JSON 同源。"""
    mult = curves.enemy_damage_mult
    assert [mult(w) for w in (1, 10, 19, 20)] == [0.35] * 4
    assert mult(21) == 0.225 and mult(27) == 0.836 and mult(28) == 7.773 and mult(30) == 12.04
    assert all(mult(w) < mult(w + 1) for w in range(21, 30))
    assert all(math.isclose(mult(w + 1) / mult(w), 1.2446, abs_tol=2e-3) for w in range(21, 27))
    assert all(math.isclose(mult(w + 1) / mult(w), 1.2446, abs_tol=2e-3) for w in range(28, 30))
    waves_json = json.loads((CLIENT_DATA / "waves.json").read_text(encoding="utf-8"))["enemy_damage"]
    exported = {int(k): v for k, v in waves_json["late"]["mult_table"].items()}
    assert exported == P.late_damage_mult_table == curves.WaveParams().late_damage_mult_table
    assert sorted(exported) == list(range(P.late_peak_wave + 1, P.main_quest_waves + 1))
    assert waves_json["early"] == {"mult": 0.35, "until_wave": 20}
    assert P.early_damage_mult == curves.WaveParams().early_damage_mult == 0.35
    assert P.early_damage_until_wave == curves.WaveParams().early_damage_until_wave == 20
    assert curves.enemy_damage_mult(21, replace(P, late_damage_mult_table=None)) == 1.0   # 整张表拿掉 = 关闭


def test_contact_damage_is_scaled_by_the_wave_table():
    """simulate_wave 的 damage_mult 乘在新刷出来的怪的接触伤害上（第 21 波普通怪 30 + 5×21 = 135）。
    1 只怪、15 秒：10.4 秒贴上，之后每秒一下共 5 下；倍率 0.225 → 每下 30.375、合计 151.875，不乘是 675。
    （残怪不带 damage_mult：它们的接触伤害在出生那一刻就已经乘过了。）"""
    def spawn(mult: float) -> ws.WaveOutcome:
        return ws.simulate_wave(1, 1.0e9, 0.0, 15.0, wave=21, dps=0.0, hit=0.0, attack_speed=1.0, projectiles=1,
                                use_ult=False, damage_mult=mult, hero=ws.Hero(hp=1.0e6, max_hp=1.0e6))

    plain, ramped = spawn(1.0), spawn(curves.enemy_damage_mult(21))
    assert plain.hero_hits == ramped.hero_hits == (5, 0, 0, 0)
    assert plain.hero_damage == 675.0 and abs(ramped.hero_damage - 151.875) < 1e-9


def test_battle_outcome_applies_the_wave_damage_table(monkeypatch):
    """run_sim 把这一波的倍率传进 simulate_wave：第 20 波 0.35、第 21 波 0.225、第 29 波 9.673、第 30 波 12.04。
    实感：第 30 波 Boss 弹幕的单发 = (60 + 10×30) × 0.35 × 12.04 = 1517.04——1000 血、没有减伤的英雄一下就倒；
    拿掉这张表是 126，掉一瓶药的事。"""
    seen: dict[int, float] = {}
    real = rs.simulate_wave

    def spy(count, unit_hp, reward, duration, **kw):
        if count > 0:                       # 只看主波（波间那次没有倍率：残怪的伤害出生时就乘过了）
            seen.setdefault(kw["wave"], kw.get("damage_mult"))
        return real(count, unit_hp, reward, duration, **kw)

    monkeypatch.setattr(rs, "simulate_wave", spy)
    for wave in (20, 21, 29, 30):
        rs._battle_outcome(_boss_killer(), wave, P, 1.0e9, econ=ECON, challenge_mode="none")
    assert seen == {20: 0.35, 21: 0.225, 29: 9.673, 30: 12.04}

    o = rs._battle_outcome(_boss_killer(), 30, P, 1000.0, econ=ECON, final=True, challenge_mode="none")
    assert o["hero_dead"] and not o["boss_killed"] and o["hero_hits"]["barrage"] == 1
    assert abs(o["hero_damage"] - 1517.04) < 1e-6
    assert abs(o["hero_hp"] - (1000.0 + o["hero_heal"] - 1517.04)) < 1e-6   # 挨打前的那两拍节拍回复照记


def is_equal(a: float, b: float) -> bool:
    return abs(a - b) < 1e-6 * max(1.0, abs(a), abs(b))


def test_debuff_pool_has_ult_seal_and_the_new_mirror_keys():
    """大招禁制随大招系统进池（此前被当成"依赖未上线的系统"过滤，是死内容）；镜面之甲不再按伤害比例反弹。
    不动如山 2026-12-06 进池：客户端早有受击僵直 / 击退 / 减速，"无控制技能"的过滤理由已过期。"""
    by_id = {b["id"]: b for b in rs._load_debuff_pool()}
    assert "ult_seal" in by_id and "immovable" in by_id
    assert len(by_id) == 17 and len(rs._load_debuff_pool()) == 17   # 与客户端同池：17 条全部可抽
    mirror = by_id["mirror_armor"]["debuff"]
    assert "reflect_pct" not in mirror
    assert mirror["reflect_hp_pct_per_hit"] > 0.0 and mirror["reflect_hp_pct_per_sec"] > 0.0


def test_every_boss_debuff_has_a_player_facing_desc():
    """每条 Boss Debuff 都带玩家可见的效果说明（2026-12-06：此前预告只有名字和图标）。
    文案按客户端实际生效口径写：数值要对得上 debuff 字段。"""
    import yaml
    from pathlib import Path
    data = yaml.safe_load((Path(__file__).resolve().parents[1] / "data" / "boss_debuffs.yaml").read_text(encoding="utf-8"))
    for b in data["bosses"]:
        assert str(b.get("desc", "")).strip(), f"{b['id']} 缺 desc"
    by_id = {b["id"]: b for b in data["bosses"]}
    assert "-20%" in by_id["greed_devour"]["desc"]                       # gold_gain_mult_delta: -0.2（2026-12-12：-0.5 → -0.2）
    assert "-30%" in by_id["bond_suppress"]["desc"]                      # bond_effect_mult_delta: -0.3
    assert "0.5%" in by_id["mirror_armor"]["desc"] and "1%" in by_id["mirror_armor"]["desc"]
    assert "-80%" in by_id["ult_seal"]["desc"]                           # ult_energy_mult: 0.2
    assert "-70%" in by_id["heal_seal"]["desc"]                          # healing_mult: 0.3
    assert "+50%" in by_id["immortal_body"]["desc"] and "+50%" in by_id["swift_order"]["desc"]
    assert "减半" in by_id["single_shot_curse"]["desc"]                     # projectile_mult: 0.5（2026-12-13：弹数 -2 → 减半）


def test_bond_suppress_actually_lowers_damage():
    """羁绊压制 = 造成的伤害 ×0.7（平A 与大招一起吃）——模拟端 _apply_debuff_to_combat 与客户端 modify_stats 同式。
    回归（2026-12-13）：原先往 final_dmg_mults 里塞的是 1.0 + x（= 0.7），而那个列表每条是「+x」增量
    （伤害 = 基础 × Π(1+x)），算出来是 ×1.7——一条「造成的伤害 -30%」的 Debuff 成了 Boss 波里 +70% 增伤。"""
    from pathlib import Path
    from td_balance.combat.damage import expected_hit_dmg, final_mult
    enemy = rs.EnemyStats(armor=20.0)
    base, sup = PlayerCombat(), PlayerCombat()
    base.offense.final_dmg_mults.append(0.25)          # 构筑自带一条 +25%
    sup.offense = base.offense
    hit_before = expected_hit_dmg(sup.offense, enemy)
    rs._apply_debuff_to_combat(sup, {"id": "bond_suppress", "debuff": {"bond_effect_mult_delta": -0.3}})
    assert sup.offense.final_dmg_mults == [0.25, -0.3]
    assert is_equal(final_mult(sup.offense.final_dmg_mults), 1.25 * 0.7)
    assert is_equal(expected_hit_dmg(sup.offense, enemy) / hit_before, 0.7)
    # 客户端同一处：塞的是 −0.3 本身，不是 1.0 + x
    client = (Path(__file__).resolve().parents[2] / "client" / "src" / "systems" / "boss_debuffs.gd").read_text(encoding="utf-8")
    assert "stats.final_dmg_mults.append(be)" in client and "append(1.0 + be)" not in client


def test_single_shot_curse_halves_projectiles():
    """单发之咒（2026-12-13 加强）：弹数乘以 projectile_mult、向下取整、至少保留 1 发。
    多重射是纯 AoE——只削清场，不碰单体伤害（单发期望不变）。先 projectile_delta 加减、后乘。"""
    from pathlib import Path
    from td_balance.combat.damage import expected_hit_dmg
    by_id = {b["id"]: b for b in rs._load_debuff_pool()}
    curse = by_id["single_shot_curse"]["debuff"]
    assert curse == {"projectile_mult": 0.5}            # 不再是 projectile_delta: -2
    enemy = rs.EnemyStats(armor=20.0)

    def hit_and_n(n: int, deb: dict) -> tuple[float, int]:
        pc = PlayerCombat()
        pc.offense.projectile_count = n
        before = expected_hit_dmg(pc.offense, enemy)
        rs._apply_debuff_to_combat(pc, deb)
        return before / expected_hit_dmg(pc.offense, enemy), pc.offense.projectile_count

    assert [hit_and_n(n, by_id["single_shot_curse"])[1] for n in (1, 2, 3, 4, 7, 9, 19)] == [1, 1, 1, 2, 3, 4, 9]
    for n in (1, 2, 4, 9, 19):
        assert is_equal(hit_and_n(n, by_id["single_shot_curse"])[0], 1.0), n      # 单体伤害不变
    assert hit_and_n(19, {"debuff": {"projectile_delta": -2, "projectile_mult": 0.5}})[1] == 8   # 先加减后乘：17 → 8
    client = (Path(__file__).resolve().parents[2] / "client" / "src" / "systems" / "boss_debuffs.gd").read_text(encoding="utf-8")
    assert "stats.projectile_count = maxi(1, floori(stats.projectile_count * pm))" in client   # 客户端同式：向下取整、至少 1 发


def test_kill_gold_paid_per_kill_and_bounty_only_when_all_challenge_killed():
    """击杀即得（2026-12-12）：没有清波奖励、时间奖励——清场本身不发钱，杀一只给一只的钱，
    超时没清完也不打折。金币挑战怪全部击杀才发挑战奖励；杀了一部分 = 没有。"""
    duration = curves.wave_duration(1, P)

    def income(kill_gold: float = 0.0, kills: int = 0, cleared: bool = True, ratio: float = 1.0,
               challenge_killed: int = 0) -> float:
        state = PlayerState(gold=0.0)
        rs._wave_income(state, 1, {"cleared": cleared, "clear_time": duration, "killed_ratio": ratio,
                                   "kill_gold": kill_gold, "kills": kills,
                                   "challenge_killed": challenge_killed,
                                   "challenge_success": challenge_killed >= challenge_count(1, ECON)}, P, ECON, None)
        return state.gold

    assert income(cleared=True) == 0.0                         # 清场不发钱
    one_kill = 10.0 * ECON.econ_mult
    assert abs(income(kill_gold=10.0, kills=2) - one_kill) < 1e-9
    assert abs(income(kill_gold=10.0, kills=2, cleared=False, ratio=0.3) - one_kill) < 1e-9   # 超时不打折
    bounty = challenge_reward(1, ECON) * ECON.econ_mult
    assert abs(income(kill_gold=10.0, kills=1, challenge_killed=1) - one_kill - bounty) < 1e-9
    # w6 起每波 2–4 只：只杀一部分不算达成
    assert rs.ECON is ECON if hasattr(rs, "ECON") else True
    state = PlayerState(gold=0.0)
    rs._wave_income(state, 8, {"cleared": False, "clear_time": duration, "killed_ratio": 0.5, "kill_gold": 0.0,
                               "kills": 1, "challenge_killed": 1, "challenge_success": False}, P, ECON, None)
    assert state.gold == 0.0


def test_challenge_bounty_eats_greed_devour():
    """Boss Debuff 贪婪之噬（击杀金币 −50% → 改 −20%）也削挑战奖励：Boss 波之后那几波靠击杀拿的钱一起减。"""
    debuff = {"debuff": {"gold_gain_mult_delta": -0.2}}
    state = PlayerState(gold=0.0)
    rs._wave_income(state, 11, {"cleared": True, "clear_time": 10.0, "killed_ratio": 1.0, "kill_gold": 100.0,
                                "kills": 20, "challenge_killed": 3, "challenge_success": True}, P, ECON, debuff)
    assert abs(state.gold - (100.0 + challenge_reward(11, ECON)) * 0.8 * ECON.econ_mult) < 1e-9


def test_challenge_monsters_in_wave_sim():
    """波内模拟：挑战怪是「补刀型」——排在所有普通怪后面挨打，只有射程内没有普通怪时才被打；
    自己不掉金币、不计入击杀血量比例；超时没杀完的逃跑（不进残怪、不带进下一波）。
    默认 challenge_mode="immediate"：开波就能按的那一拍就按；1.0s 按下 + 0.7s 预告 + 走 1.8s 进射程 = 3.6s 到位。"""
    in_range = 26.0 - 3.6     # 走 200px 要 1.82s，按拍取整到 1.9s：3.6s 起算在射程里
    # 一刀一只：第一只普通怪 4.4s 到、两下清掉之后轮到挑战怪（5.6s、6.6s）→ 挑战达成，金币只来自 8 只普通怪
    o = ws.simulate_wave(10, 100.0, 2.0, 26.0, dps=1.0e6, hit=1.0e6, attack_speed=1.0, projectiles=1,
                         use_ult=False, challenge_count=2, challenge_hp=300.0)
    assert not o.cleared and o.kills == 10 and o.kill_gold == 16.0 and o.challenge_success
    assert o.challenge_total == 2 and o.challenge_killed == 2 and len(o.leftover) == 2
    assert abs(o.killed_ratio - 0.8) < 1e-9                        # 8 /（8 + 路上 2）
    assert abs(o.challenge_unit_time - 4.8) < 1e-6                 # 在射程里 2 只 × 1.9s + 1 只 × 1.0s
    # 打得慢、挑战怪打不动：普通怪的击杀和没有挑战怪时一模一样，挑战怪到超时也没死
    weak = dict(dps=60.0, hit=60.0, attack_speed=2.0, projectiles=1, use_ult=False)
    with_c = ws.simulate_wave(10, 100.0, 2.0, 26.0, challenge_count=1, challenge_hp=1.0e9, **weak)
    without = ws.simulate_wave(10, 100.0, 2.0, 26.0, **weak)
    assert not with_c.cleared and not without.cleared
    assert (with_c.kills, with_c.kill_gold, with_c.killed_ratio) == (without.kills, without.kill_gold, without.killed_ratio)
    assert with_c.challenge_total == 1 and with_c.challenge_killed == 0 and not with_c.challenge_success
    assert with_c.challenge_started and abs(with_c.challenge_unit_time - in_range) < 1e-6   # 整波都在射程里
    assert all(not u.challenge for u in with_c.leftover)           # 没杀完的挑战怪逃跑，不进残怪


def test_challenge_manual_trigger():
    """金币挑战是玩家手动开的（2026-12-12）：
    smart（会玩的）= 开了能打完才开——试跑打得完就开在开波第一拍，打不完就不开、不白挨金币弹；
    immediate（新手）= 开波就按，挑战怪整波在场扔金币弹 → 英雄多挨金币弹（每 2.6s 一发、(40 + 5×波次) × 0.8）。"""
    strong = dict(dps=1.0e6, hit=1.0e6, attack_speed=1.0, projectiles=1, use_ult=False)
    # 打得完：开在开波第一拍，和开波就按一模一样
    smart = ws.simulate_wave(10, 100.0, 2.0, 26.0, challenge_count=2, challenge_hp=300.0, challenge_mode="smart", **strong)
    always = ws.simulate_wave(10, 100.0, 2.0, 26.0, challenge_count=2, challenge_hp=300.0, **strong)
    assert _sig(smart) == _sig(always) and smart.challenge_started and smart.challenge_success
    # 挑战怪打不动 → 会玩的不开：除了「这波有挑战」的登记，和没有挑战完全一样
    skip = ws.simulate_wave(10, 100.0, 2.0, 26.0, challenge_count=1, challenge_hp=1.0e12, challenge_mode="smart", **strong)
    without = ws.simulate_wave(10, 100.0, 2.0, 26.0, **strong)
    assert skip.challenge_total == 1 and not skip.challenge_started and skip.challenge_killed == 0 \
        and skip.challenge_unit_time == 0.0
    assert _sig(skip) == _sig(without)
    # 普通怪清得慢的弱构筑、挑战怪又打不动：开波就按只会白挨金币弹 → 不开
    weak = dict(dps=60.0, hit=60.0, attack_speed=2.0, projectiles=1, use_ult=False)
    never = ws.simulate_wave(10, 100.0, 2.0, 26.0, challenge_count=1, challenge_hp=1.0e9, challenge_mode="smart", **weak)
    assert not never.challenge_started and never.challenge_unit_time == 0.0
    # 上一波的残怪：试跑会打它们的血，重跑必须拿到完好的一份；调用方手里的原件也不能被动过
    leftover = [ws.Unit(100.0, 2.0)]
    stuck = ws.simulate_wave(10, 100.0, 2.0, 26.0, challenge_count=1, challenge_hp=1.0e12, challenge_mode="smart",
                             carry=[ws.Unit(100.0, 2.0)], **strong)
    fresh = ws.simulate_wave(10, 100.0, 2.0, 26.0, carry=[ws.Unit(100.0, 2.0)], **strong)
    stuck.challenge_total = 0
    assert _sig(stuck) == _sig(fresh) and stuck.kills == 9 and stuck.kill_gold == 18.0
    assert leftover[0].hp == 100.0
    # 画像：会玩的 = smart，新手 = immediate
    assert SimpleStrategy().challenge_mode == "smart" and NoviceStrategy().challenge_mode == "immediate"
    # 承压：同一个弱构筑的波，开波就按比不开多挨四枚金币弹（各 (40 + 5×4) × 0.8 × 0.35 = 16.8）；
    # 贴身那一下两边一样（50 × 0.35 = 17.5）。开了挑战掉 84.7，节拍回血补回 48.8 → 964.1；
    # 不开只挨最后那一下贴身（17.5）→ 982.5。这一波开了也打不完 → 会玩的不开，和不开的账一模一样
    pc = PlayerCombat()
    pc.offense.atk = 84.3
    imm = rs._battle_outcome(pc, 4, P, 1000.0, econ=ECON, challenge_mode="immediate")
    off = rs._battle_outcome(pc, 4, P, 1000.0, econ=ECON, challenge_mode="none")
    smt = rs._battle_outcome(pc, 4, P, 1000.0, econ=ECON, challenge_mode="smart")
    assert imm["challenge_started"] and imm["challenge_killed"] == 1 and imm["challenge_success"]
    assert not off["challenge_started"]
    assert imm["hero_hits"]["coin"] == 4 and off["hero_hits"]["coin"] == 0
    assert abs(imm["hero_damage"] - (off["hero_damage"] + 4 * 16.8)) < 1e-6
    assert abs(imm["hero_hp"] - 964.1) < 1e-6 and off["hero_hp"] == 982.5
    assert smt["challenge_started"] and _sig_out(smt) == _sig_out(imm)


def _sig_out(o: dict) -> tuple:
    """_battle_outcome 的返回里可以跨两次比较的部分。"""
    return tuple((k, v) for k, v in o.items() if k != "leftover")


def test_wave_killed_ratio():
    """已击杀血量比例 = 已击杀 /（已击杀 + 场上剩余）；清场（或空波）= 1。
    2026-12-12 起客户端不再有清波奖励，这个比例只是模拟器承压抽象的「这波打掉了几成」。"""
    u = ws.Unit(300.0, 2.0)
    u.hp = 100.0
    assert abs(ws.wave_killed_ratio(900.0, [u]) - 900.0 / 1000.0) < 1e-12
    assert ws.wave_killed_ratio(900.0, []) == 1.0
    assert ws.wave_killed_ratio(0.0, [ws.Unit(300.0, 2.0)]) == 0.0
    assert ws.wave_killed_ratio(0.0, []) == 1.0
    # 超时那一瞬的比例：波间 1.5s 补刀不改它（主结果里的 killed_ratio 在间歇模拟之前就定了）
    pc = PlayerCombat()
    pc.offense.atk = 84.3                                    # 第 4 波单发 72 → 每只两发，漏 1 只
    o = rs._battle_outcome(pc, 4, P, 1000.0, econ=ECON)
    assert not o["cleared"] and len(o["leftover"]) >= 1 and 0.0 < o["killed_ratio"] < 1.0
