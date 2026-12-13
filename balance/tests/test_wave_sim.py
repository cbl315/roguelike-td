"""波内战斗时间步进单测 — 锁定"逐拍镜像客户端"的机制口径（2026-12 对齐轮）。

客户端对应实现：wave_spawner.gd（刷怪时刻表 / KIND_MIX / 分裂 mini）、enemy.gd（Boss 召唤）、
game_manager.gd（大招充能与结算）、hero.gd（齐射与开火计时）。
"""
from __future__ import annotations

from td_balance import run_sim as rs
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


def test_two_hits_per_kill_wave_one():
    """第 1 波基线：单发 64、怪血 100 → 每只两发；间隔 2.3s > 2s，逐只清完不积压。"""
    o = ws.simulate_wave(10, 100.0, 2.0, 26.0, dps=64.0, hit=64.0, attack_speed=1.0,
                         projectiles=1, use_ult=False)
    assert o.cleared and abs(o.clear_time - 25.2) < 1e-6
    assert o.kills == 10 and o.kill_gold == 20.0
    assert o.projectile_damage == 10 * 128.0                  # 第二发溢出 28 也算命中伤害（吸血基数）


def test_kill_rate_capped_by_attack_speed_times_projectiles():
    """伤害再高也快不过出手：w30 的 53 只挤在 52s 里，单弹 1.0 攻速即使一刀一只也清不完；
    5 发齐射（额外弹打到不同目标）才清得完。"""
    one = ws.simulate_wave(53, 100.0, 2.0, 55.0, dps=1.0e7, hit=1.0e7, attack_speed=1.0,
                           projectiles=1, use_ult=False)
    assert not one.cleared and one.kills == 52 and len(one.leftover) == 1
    five = ws.simulate_wave(53, 100.0, 2.0, 55.0, dps=1.0e7, hit=1.0e7, attack_speed=1.0,
                            projectiles=5, use_ult=False)
    assert five.cleared and five.kills == 53 and not five.leftover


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
    # 两只打不死的靶子（2.5s / 6.0s 入射程）、弹数 7、开火 75 轮：每轮只打 2 发，不是 7 发
    # （镜面之甲当命中计数器：每次弹道命中扣 100%、不设上限 → 扣除比例 = 命中数）
    o = ws.simulate_wave(2, 1.0e9, 2.0, 10.0, dps=1.0 * m7, hit=1.0, attack_speed=10.0, projectiles=7,
                         use_ult=False, energy=0.0, mirror_per_hit=1.0, mirror_cap_per_sec=0.0)
    assert abs(o.mirror_drain_pct - (35 * 1 + 40 * 2)) < 1e-9


def test_splitter_leaves_two_minis_with_half_reward():
    """分裂怪死后裂 2 只 mini（各 30% 血、一半奖励）：击杀 +2、奖励 +1 份。"""
    o = ws.simulate_wave(10, 100.0, 2.0, 26.0, splitter_share=0.5, use_ult=False, **STRONG)
    assert o.cleared and o.kills == 10 + 2 * 5
    assert o.kill_gold == 10 * 2.0 + 5 * 2 * 1.0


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
    每怪伤害 clamp(单发×8, 血×12%, 血×45%)——永远不是一刀秒（上限 45% 血）。"""
    o = ws.simulate_wave(17, 100.0, 2.0, 20.0, dps=0.0, hit=100.0, attack_speed=1.0,
                         projectiles=1, energy=1.0, ult_full_time=10.0)
    assert o.casts == 2                                       # t=3（在场 3 只）、t=13（在场 10 只）
    assert o.kills == 0
    dented = [u for u in o.leftover if u.hp < 100.0]
    assert len(dented) == 13 and len(o.leftover) == 17        # 没出场的 4 只没挨打
    assert sum(1 for u in o.leftover if u.hp == 10.0) == 3     # 首批 3 只挨了两招：55 → 10


def test_ult_normal_enemy_clamp_follows_godot_clampf():
    """普通怪：clamp(单发×8, 血×保底, 血×45%)——Godot clampf 语义（低于下限返回下限；此处数字为示意）。"""
    assert ws._clampf(10.0, 18.0, 45.0) == 18.0
    assert ws._clampf(30.0, 18.0, 45.0) == 30.0                # 区间内原样
    assert ws._clampf(50.0, 18.0, 45.0) == 45.0


def test_ult_boss_takes_flat_cap_regardless_of_strength():
    """Boss 每次大招固定扣 15% 最大生命——上限就是上限，不吃普通怪的保底。
    回归（2026-12-06）：原写法 clampf(单发×8, 18%, 15%) 下限高于上限，Godot clampf 先判下限 →
    单发×8 不到 Boss 血 18% 的弱构筑吃 18%，够到的强构筑反而只有 15%（越强打得越少）。"""
    def boss_hp_after_one_cast(hit: float) -> float:
        o = ws.simulate_wave(1, 100.0, 2.0, 10.0, dps=0.0, hit=hit, attack_speed=1.0, projectiles=1,
                             boss_hp=1000.0, energy=1.0, ult_full_time=1.0e9)
        return next(u for u in o.leftover if u.is_boss).hp
    assert boss_hp_after_one_cast(0.01) == 1000.0 - 150.0      # 很弱：单发×8 = 0.08 → 仍是 15%
    assert boss_hp_after_one_cast(1.25) == 1000.0 - 150.0      # 单发×8 = 10（修复前会误吃保底）
    assert boss_hp_after_one_cast(10.0) == 1000.0 - 150.0      # 单发×8 = 100（修复前会误吃保底）
    assert boss_hp_after_one_cast(62.5) == 1000.0 - 150.0      # 单发×8 = 500（不变）
    assert boss_hp_after_one_cast(5000.0) == 1000.0 - 150.0    # 很强：也只扣 15%，不会一刀秒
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
    assert o.casts == 1 and o.kills == 0                        # 挨一招：100 → 55（上限 45%）
    assert is_equal(o.ult_damage, 45.0) and is_equal(o.hp_removed, 45.0)
    o = ws.simulate_wave(3, 100.0, 2.0, 40.0, dps=0.0, hit=100.0, attack_speed=1.0, projectiles=1,
                         energy=1.0, ult_full_time=1.0e9)
    assert o.casts == 1 and o.kills == 0                        # 满 3 只才放：3 只各挨一招
    assert is_equal(o.ult_damage, 135.0) and is_equal(o.hp_removed, 135.0)
    o = ws.simulate_wave(1, 100.0, 2.0, 10.0, dps=1.0e10, hit=1.0e9, attack_speed=10.0, projectiles=1,
                         use_ult=False)
    assert o.cleared and is_equal(o.ult_damage, 0.0)
    assert is_equal(o.hp_removed, 100.0) and o.hp_removed < o.projectile_damage   # 溢出不计


# ── 超时残怪：留到下一波 / 波间继续打 ──


def test_leftover_carries_into_break_and_next_wave():
    left = ws.simulate_wave(10, 100.0, 2.0, 26.0, dps=0.0, hit=0.0, attack_speed=1.0,
                            projectiles=1, use_ult=False).leftover
    assert len(left) == 10
    br = ws.simulate_wave(0, 100.0, 0.0, 1.5, use_ult=False, charge=False, carry=left,
                          dps=1.0e6, hit=1.0e6, attack_speed=5.0, projectiles=5)
    assert br.cleared and br.kills == 10 and br.kill_gold == 20.0 and not br.leftover
    assert br.casts == 0                                     # 波间不放招
    assert abs(br.ult_carry - 10 * ws.ULT_KILL_CHARGE) < 1e-9  # 时间充能停了，击杀充能照常（客户端同）


# ── run_sim._battle_outcome：机制层 + 承压抽象 ──


def _strong_pc() -> PlayerCombat:
    pc = PlayerCombat()
    pc.offense.atk = 1.0e12
    pc.offense.attack_speed = 20.0
    pc.offense.projectile_count = 7
    return pc


def test_boss_wave_structure_matches_client():
    """客户端 Boss 波：首只是 Boss（波总血 × 40%），其余 count−1 只普通怪照常满血。
    w10 一刀一只：22 普通（含 2 只分裂怪）+ 4 mini + Boss = 27 杀、148.25 金
    （20×5.70 + 2×5.70 + 4×2.85 + 11.45）。另有 2 只金币挑战怪：杀掉不掉金币，全部击杀 = 挑战达成。"""
    o = rs._battle_outcome(_strong_pc(), 10, P, 1000.0, econ=ECON)
    assert o["cleared"] and o["base_cleared"] and o["boss_killed"] and not o["leftover"]
    assert o["kills"] == 29 and o["kill_gold"] == 148.25          # 27 + 2 只挑战怪（0 金）
    assert o["challenge_killed"] == 2 and o["challenge_success"]


def test_timeout_with_swarm_is_near_miss():
    """清不完且残怪成群（≥ 12 只）→ 怪涌核心、打到残血；残怪（含 Boss）留到下一波。
    没杀完的挑战怪超时逃跑：不算残怪；挑战失败；定额没清完 → 没有清场保护。"""
    o = rs._battle_outcome(PlayerCombat(), 10, P, 1000.0, econ=ECON)
    assert not o["cleared"] and not o["base_cleared"] and o["kills"] == 0
    assert len(o["leftover"]) >= rs.SWARM_AT and any(u.is_boss for u in o["leftover"])
    assert o["core_damage"] == 950.0                          # 缺口最大 → 剩 5%
    assert o["challenge_killed"] == 0 and not o["challenge_success"]
    assert all(not u.challenge for u in o["leftover"])


def test_critical_hero_dies_when_swarmed_again():
    """已经残血（≤ NEAR_MISS_TOP）又被涌上来 → 这次收不掉。
    回归：原先只是再压到新的下限（永远留 5%），连续几波清不完的英雄能贴着残血熬到终局。"""
    weak = PlayerCombat()
    first = rs._battle_outcome(weak, 10, P, 1000.0, econ=ECON)
    assert first["core_damage"] == 950.0                         # 第一次被涌：打到 5%
    again = rs._battle_outcome(weak, 10, P, 1000.0 - first["core_damage"], econ=ECON)
    assert again["core_damage"] == 50.0                          # 残血再被涌：收不掉
    # 血量高于残血线（16%）时仍按缺口压到下限，不会直接收不掉
    high = rs._battle_outcome(weak, 10, P, 160.0, econ=ECON)
    assert 0.0 < high["core_damage"] < 160.0


def test_timeout_with_stragglers_is_regular_pressure():
    """只漏 1 只（两发一只、出手速率跟不上刷怪）：按常规压力算，不是 near-miss。
    （关掉金币挑战：开波就开的话，整波在场的挑战怪会另算一笔金币弹压力，见 test_challenge_manual_trigger。）"""
    pc = PlayerCombat()
    pc.offense.atk = 84.3                                    # 单发 72 → 每只两发
    o = rs._battle_outcome(pc, 4, P, 1000.0, econ=ECON, challenge_mode="none")
    assert not o["cleared"] and len(o["leftover"]) == 1 and o["kills"] == 13
    assert 0.0 < o["core_damage"] < 100.0


def test_healing_recovers_hp_lost_in_earlier_waves():
    """客户端 heal() 能回满：吸血超过本波承压时 core_damage 为负（跨波回血）。"""
    pc = _strong_pc()
    pc.survival.lifesteal_pct = 0.01
    o = rs._battle_outcome(pc, 3, P, 400.0, econ=ECON)
    assert o["core_damage"] < 0.0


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


def test_effective_wave_hp_counts_splitter_lift():
    """有效波血：分裂怪占比 10.2% → 普通怪波血 ×(1 + 0.102×0.75)。"""
    hp = rs._effective_wave_hp(20, 100.0, 0.102, 0.0, 0.0, 30.0)
    assert abs(hp - 20 * 100.0 * (1.0 + 0.102 * 0.75)) < 1e-9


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


def _tank_wave(**kw) -> ws.WaveOutcome:
    """打不死的靶子阵：英雄从 2.5s 起匀速开火到计时器归零，用来数命中次数。"""
    args = dict(dps=30.0, hit=1.0, attack_speed=10.0, projectiles=3, use_ult=False, energy=0.0)
    args.update(kw)
    return ws.simulate_wave(5, 1.0e9, 2.0, 10.0, **args)


def test_mirror_drain_counts_hits_and_caps_per_rolling_second():
    """每次 0.5%、每秒上限 2%：开火 7.4s 共 183 发（前 5.3s 场上怪不足 3 只，多重射只打得出那么几根），
    不设上限是 0.915；实际只扣"上限 × 开火秒数"（首个窗口立即给满额度）。"""
    o = _tank_wave(mirror_per_hit=0.005, mirror_cap_per_sec=0.02)
    assert o.mirror_drain_pct > 0.0
    # 窗口边界的浮点累加会让"整秒那一笔何时滚出"差一步，所以按开火时长给上下各 1 秒的余量
    assert 0.02 * 6.4 <= o.mirror_drain_pct <= 0.02 * 8.4
    assert o.mirror_drain_pct < 183 * 0.005 / 5.0


def test_mirror_drain_low_frequency_pays_per_hit():
    """每秒 1 发（低于上限）：每发都扣——镜面之甲只跟命中次数有关，克制的是高频 / 多重射。"""
    o = _tank_wave(attack_speed=1.0, projectiles=1, mirror_per_hit=0.005, mirror_cap_per_sec=0.02)
    assert abs(o.mirror_drain_pct - 7 * 0.005) < 1e-9       # 首只 2.5s 入射程，3.5s 起每秒 1 发，到 9.5s 共 7 发


def test_mirror_drain_without_cap_and_ult_hits_dont_count():
    """cap ≤ 0 = 不设上限：每发都扣（183 发 × 0.5%）；大招不是弹道命中，不触发镜面。
    命中数 = Σ 每轮 min(弹数, 当时在射程内的怪数)：5 只靶子每 1.4s 入射程一只，开火 75 轮
    → 14×1 + 14×2 + (14 + 14 + 19)×3 = 183（2026-12-13 前是 225：邻居不够时叠回主目标）。"""
    o = _tank_wave(mirror_per_hit=0.005, mirror_cap_per_sec=0.0)
    assert abs(o.mirror_drain_pct - 183 * 0.005) < 1e-9
    with_ult = _tank_wave(mirror_per_hit=0.005, mirror_cap_per_sec=0.0, use_ult=True, energy=1.0)
    assert abs(with_ult.mirror_drain_pct - o.mirror_drain_pct) < 1e-9 and with_ult.casts == 1


def test_ult_seal_multiplies_every_ult_charge():
    """大招禁制：被动 / 受击充能（左）与击杀充能（右）一并乘获取倍率。"""
    base = dict(dps=30.0, hit=1.0, attack_speed=1.0, projectiles=1, use_ult=False)
    slow = _tank_wave(ult_full_time=100.0, hero_hit_rate=0.1, **base)
    sealed = _tank_wave(ult_full_time=100.0, hero_hit_rate=0.1, ult_energy_mult=0.2, **base)
    assert 0.0 < sealed.ult_carry < slow.ult_carry < 1.0
    assert abs(sealed.ult_carry - slow.ult_carry * 0.2) < 1e-9
    kills = dict(dps=1.0e6, hit=1.0e6, attack_speed=5.0, projectiles=3, use_ult=False, charge=False)
    k0 = ws.simulate_wave(10, 100.0, 2.0, 10.0, **kills)
    k1 = ws.simulate_wave(10, 100.0, 2.0, 10.0, ult_energy_mult=0.2, **kills)
    assert k0.kills == k1.kills == 10
    assert abs(k0.ult_carry - 10 * ws.ULT_KILL_CHARGE) < 1e-9
    assert abs(k1.ult_carry - 10 * ws.ULT_KILL_CHARGE * 0.2) < 1e-9


def test_battle_outcome_nets_mirror_drain_against_lifesteal():
    """镜面之甲计入承压、与吸血对冲（客户端每次命中先吸血、再扣镜面）。
    回归：曾把它放在吸血结算之后单独扣——满血进场的英雄在 Boss 波被扣掉九成血量，与数值大小无关地致命。"""
    deb = {"id": "mirror_armor", "debuff": {"reflect_hp_pct_per_hit": 0.005, "reflect_hp_pct_per_sec": 0.02}}
    pc = _strong_pc()
    o = rs._battle_outcome(pc, 10, P, 1000.0, deb=deb, econ=ECON)
    assert o["cleared"] and o["mirror_drain"] > 0.0
    # 秒怪的英雄每轮齐射只有 1 发真的命中（其余弹道因目标已死作废）→ 命中数 ≈ 击杀数
    assert o["mirror_drain"] <= (o["kills"] + 1) * 0.005 * 1000.0
    assert o["mirror_drain"] <= o["core_damage"] <= 0.95 * 1000.0     # 没吸血：实打实扣掉
    pc.survival.lifesteal_pct = 0.09                               # 贪心构筑常见的吸血：一下回满
    healed = rs._battle_outcome(pc, 10, P, 1000.0, deb=deb, econ=ECON)
    assert healed["core_damage"] < 0.0 and is_equal(healed["mirror_drain"], o["mirror_drain"])
    assert rs._battle_outcome(pc, 10, P, 1000.0, econ=ECON)["mirror_drain"] == 0.0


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
    默认 challenge_mode="immediate"：开波就能按的那一拍就按（1s + 预告 0.7s + 进射程 1.5s = 3.2s 到位）。"""
    # 一刀一只：普通怪清完后挑战怪也死 → 挑战达成，金币只来自 10 只普通怪
    o = ws.simulate_wave(10, 100.0, 2.0, 26.0, dps=1.0e6, hit=1.0e6, attack_speed=1.0, projectiles=1,
                         use_ult=False, challenge_count=2, challenge_hp=300.0)
    assert o.cleared and o.kills == 12 and o.kill_gold == 20.0 and o.challenge_success
    assert o.challenge_total == 2 and o.challenge_killed == 2 and abs(o.killed_ratio - 1.0) < 1e-12
    # 打得慢、挑战怪打不动：10 只普通怪照常全部清掉（和没有挑战怪时一样），挑战怪到超时也没死
    weak = dict(dps=60.0, hit=60.0, attack_speed=2.0, projectiles=1, use_ult=False)
    with_c = ws.simulate_wave(10, 100.0, 2.0, 26.0, challenge_count=1, challenge_hp=1.0e9, **weak)
    without = ws.simulate_wave(10, 100.0, 2.0, 26.0, **weak)
    assert without.cleared
    assert not with_c.cleared and with_c.base_cleared and with_c.leftover == []
    assert with_c.kills == without.kills and with_c.kill_gold == without.kill_gold
    assert with_c.challenge_total == 1 and with_c.challenge_killed == 0 and not with_c.challenge_success
    assert abs(with_c.killed_ratio - 1.0) < 1e-12 and with_c.clear_time == 26.0    # 挑战怪还活着 → 这一波打到计时结束
    assert with_c.challenge_started
    assert abs(with_c.challenge_unit_time - (26.0 - ws.FIRST_SPAWN_DELAY - ws.CHALLENGE_TELEGRAPH - ws.ENGAGE_DELAY)) < 1e-6
    assert o.challenge_started and o.challenge_unit_time > 0.0


def test_challenge_manual_trigger():
    """金币挑战是玩家手动开的（2026-12-12）：
    smart（会玩的）= 开了能打完才开——试跑打得完就开在开波第一拍，打不完就不开、不挨金币弹；
    immediate（新手）= 开波就按，挑战怪整波在场扔金币弹 → 承压抽象多扣一笔（按「只·秒」计）。"""
    strong = dict(dps=1.0e6, hit=1.0e6, attack_speed=1.0, projectiles=1, use_ult=False)
    # 打得完：开在开波第一拍，和开波就按一模一样（3.2s 到位）
    smart = ws.simulate_wave(10, 100.0, 2.0, 26.0, challenge_count=2, challenge_hp=300.0, challenge_mode="smart", **strong)
    always = ws.simulate_wave(10, 100.0, 2.0, 26.0, challenge_count=2, challenge_hp=300.0, **strong)
    assert smart == always and smart.challenge_started and smart.challenge_success
    # 挑战怪打不动 → 会玩的不开：除了「这波有挑战」的登记，和没有挑战完全一样
    skip = ws.simulate_wave(10, 100.0, 2.0, 26.0, challenge_count=1, challenge_hp=1.0e12, challenge_mode="smart", **strong)
    without = ws.simulate_wave(10, 100.0, 2.0, 26.0, **strong)
    assert skip.challenge_total == 1 and not skip.challenge_started and skip.challenge_killed == 0 \
        and skip.challenge_unit_time == 0.0
    skip.challenge_total = 0
    assert skip == without
    # 普通怪清得慢的弱构筑、挑战怪又打不动：开波就按只会白挨金币弹 → 不开
    weak = dict(dps=60.0, hit=60.0, attack_speed=2.0, projectiles=1, use_ult=False)
    never = ws.simulate_wave(10, 100.0, 2.0, 26.0, challenge_count=1, challenge_hp=1.0e9, challenge_mode="smart", **weak)
    assert not never.challenge_started and never.challenge_unit_time == 0.0 and never.base_cleared
    # 上一波的残怪：试跑会打它们的血，重跑必须拿到完好的一份；调用方手里的原件也不能被动过
    leftover = [ws.Unit(100.0, 2.0)]
    stuck = ws.simulate_wave(10, 100.0, 2.0, 26.0, challenge_count=1, challenge_hp=1.0e12, challenge_mode="smart",
                             carry=leftover, **strong)
    fresh = ws.simulate_wave(10, 100.0, 2.0, 26.0, carry=[ws.Unit(100.0, 2.0)], **strong)
    stuck.challenge_total = 0
    assert stuck.kills == fresh.kills == 11 and stuck.kill_gold == fresh.kill_gold == 22.0 and stuck.cleared
    assert leftover[0].hp == 100.0
    # 画像：会玩的 = smart，新手 = immediate
    assert SimpleStrategy().challenge_mode == "smart" and NoviceStrategy().challenge_mode == "immediate"
    # 承压：同一个弱构筑、只漏 1 只的波，开波就开比不开多扣 = 只·秒 × 每秒比例 × 最大生命；
    # 这一波开了也打不完 → 会玩的不开，和不开的承压相同
    pc = PlayerCombat()
    pc.offense.atk = 84.3
    imm = rs._battle_outcome(pc, 4, P, 1000.0, econ=ECON, challenge_mode="immediate")
    off = rs._battle_outcome(pc, 4, P, 1000.0, econ=ECON, challenge_mode="none")
    smt = rs._battle_outcome(pc, 4, P, 1000.0, econ=ECON, challenge_mode="smart")
    assert imm["challenge_started"] and imm["challenge_killed"] == 0 and not off["challenge_started"]
    assert abs((imm["core_damage"] - off["core_damage"])
               - rs.CHALLENGE_PRESSURE_RATE * 1000.0 * imm["challenge_unit_time"]) < 1e-6
    assert imm["challenge_unit_time"] > 20.0 and imm["core_damage"] > off["core_damage"] > 0.0
    assert not smt["challenge_started"] and smt["challenge_unit_time"] == 0.0
    assert abs(smt["core_damage"] - off["core_damage"]) < 1e-9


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
