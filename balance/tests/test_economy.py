"""经济模型单测 — 锁定"模拟器镜像客户端"口径（2026-12 对齐轮）。

客户端对应实现：enemy.gd（击杀奖励）/ wave_spawner.gd + game_manager.gd（手动开启的金币挑战怪、挑战奖励；
2026-12-12 起没有清波奖励、时间奖励）/ build_state.gd（抽卡成本、装备升级、收入 ×1.03）/ lobby.gd（免费刷新）。
"""
from __future__ import annotations

import re
from pathlib import Path

from td_balance import curves
from td_balance.economy import (
    bond_draw_cost,
    bond_wave_allowance,
    equip_upgrade_cost,
    load_economy_params,
    challenge_count,
    challenge_hp_share,
    challenge_reward,
    challenge_unit_hp,
    reroll_cap,
    wave_income,
    wave_kill_summary,
)
from td_balance.loader import load_wave_params
from td_balance.run_sim import simulate_run
from td_balance.strategy import NoviceStrategy


def test_load_params_mirror_client():
    """economy.yaml = 客户端实际数值。"""
    e = load_economy_params()
    assert e.base_passive == 0            # 客户端无基础被动收入
    assert e.starting_gold == 180         # 开局 180 金（2026-12-06 六：升境改回「集齐全部」后第一次升境要 3–5 张卡）
    assert e.per_kill == 5.70             # 普通怪（2026-12-12：清波奖励摊进击杀金币，2.25 → 5.70）
    assert e.per_kill_elite == 7.45       # 精英波整波精英
    assert e.per_kill_boss == 11.45       # Boss 本体
    # 2026-12-12 起没有清波奖励 / 时间奖励：出生点远、末只怪在计时结束前 2 秒才出生，击杀比例永远拿不满
    for gone in ("per_wave_clear", "clear_per_wave", "time_bonus_per_sec"):
        assert not hasattr(e, gone), gone
    # 金币挑战怪：挑战等级 = 波次，只数 / 血量占比 / 奖励都逐级上涨；只到第 20 波（2026-12-13）
    assert e.challenge_count_tiers == ((1, 1), (6, 2), (13, 3))
    assert e.challenge_max_wave == 20
    assert e.challenge_hp_share_base == 0.08 and e.challenge_hp_share_per_level == 0.006
    assert e.challenge_reward_base == 8 and e.challenge_reward_per_level == 3
    assert e.econ_mult == 1.03            # 所有到账金币 ×1.03
    assert e.draw_bond == 30              # 30 + 10×本局已抽，封顶 60
    assert e.bond_draw_cap == 60
    assert e.bond_wave_allowance == 6      # 每波前 6 张按原价（2026-12-06 后半局购买决策）
    assert e.bond_wave_overage == 100      # 超出后每张 +100
    assert e.bond_wave_allowance_growth_from == 18   # w18 起每波原价额度 +1
    assert e.equipment_upgrade_base == 22  # 装备升级 22 + 8×等级（2026-12-15）
    assert e.equipment_upgrade_per_level == 8
    assert e.devour == 0                  # 吞噬免费
    assert e.reroll_cap_per_draw == 1     # 每次付费抽卡 1 次免费刷新


def test_kill_income_by_enemy_type():
    """击杀奖励按怪物类型：普通 5.70 / 精英波 7.45 / Boss 波 1×11.45 + 其余 5.70。
    w8 起普通怪里有分裂怪（Boss 波的普通怪也算），mini 各一半奖励 → 期望口径按占比折算。"""
    e = load_economy_params()
    assert e.per_kill == 5.70                                  # 2026-12-12：2.25 → 5.70
    assert wave_kill_summary(1, e)["gold"] == 10 * 5.70        # 10 只普通怪
    assert wave_kill_summary(5, e)["gold"] == 16 * 7.45        # 精英波 16 只全精英（精英不带行为）
    base10 = wave_kill_summary(10, e, cleared=True, fight_time=0.0)
    assert abs(base10["gold"] - (11.45 + 22 * 5.70 + 0.102 * 22 * 5.70)) < 1e-9   # wave10 = 23 只：1 Boss + 22 普通


def test_boss_summon_minions_add_kills():
    """Boss 出生 6s 后开始召唤、之后每 8s 召 2 只小怪（各 3 金）；清完波按 Boss 存活半波估计。"""
    e = load_economy_params()
    ks = wave_kill_summary(10, e, cleared=True, fight_time=20.0)   # 存活 10s → 6s 那一批，共 1 批
    assert abs(ks["gold"] - (11.45 + 22 * 5.70 + 0.102 * 22 * 5.70 + 2 * 3)) < 1e-9
    assert ks["kills"] == 23 + 2 * 0.102 * 22 + 2
    ks = wave_kill_summary(10, e, cleared=True, fight_time=40.0)   # 存活 20s → 6s、14s 两批
    assert ks["kills"] == 23 + 2 * 0.102 * 22 + 4


def test_splitter_minis_from_wave_8():
    """w8 起普通怪里的分裂怪，死后裂 2 只 mini（各一半奖励）→ 多一份普通怪奖励。
    占比按客户端 KIND_MIX 依次判定：远程 15% 没抽中才轮到分裂 → 实际 0.85×12% = 10.2%。"""
    e = load_economy_params()
    n = curves.enemy_count(8)
    ks = wave_kill_summary(8, e)
    assert abs(ks["gold"] - (n * 5.70 + 0.102 * n * 5.70)) < 1e-9
    assert abs(ks["kills"] - (n + 2 * 0.102 * n)) < 1e-9
    assert wave_kill_summary(7, e)["kills"] == curves.enemy_count(7)   # w7 还没有分裂怪


def test_kill_summary_scales_with_ratio_when_not_cleared():
    """解析估算（报告用）：没清完的那一波按已击杀比例估击杀数与击杀金币。
    逐局模拟里漏掉的怪带进下一波补杀照常给钱（run_sim），击杀金币不再按比例打折。"""
    e = load_economy_params()
    full = wave_kill_summary(9, e)["gold"]
    half = wave_kill_summary(9, e, cleared=False, killed_ratio=0.5)["gold"]
    assert abs(half - full * 0.5) < 1e-9


def test_challenge_scales_with_level():
    """金币挑战怪（挑战等级 = 波次）：只数 1/2/3 分档，奖励 8 + 3×等级，单只血量随等级上涨；第 20 波之后没有。"""
    e = load_economy_params()
    p = load_wave_params()
    assert [challenge_count(w, e) for w in (1, 5, 6, 12, 13, 20, 21, 30)] == [1, 1, 2, 2, 3, 3, 0, 0]
    assert [challenge_reward(w, e) for w in (1, 10, 20)] == [11, 38, 68]
    assert abs(challenge_hp_share(1, e) - 0.086) < 1e-12 and abs(challenge_hp_share(30, e) - 0.26) < 1e-12
    total_hp = [challenge_unit_hp(w, e) * challenge_count(w, e) for w in range(1, e.challenge_max_wave + 1)]
    assert all(b > a for a, b in zip(total_hp, total_hp[1:]))        # 只数分档翻倍时总血量也只增不减
    # 总血量 = 本波曲线总血量 × 占比（单只 = 总血量 ÷ 只数）
    assert abs(challenge_unit_hp(13, e) * 3 - curves.wave_total_hp(13, p) * challenge_hp_share(13, e)) < 1e-6
    # 单只相对普通怪：开波不到 1 只普通怪的量；最后一个挑战波（w20）是 3 只、每只约 2.5 只普通怪
    assert 0.8 < challenge_unit_hp(1, e) / curves.enemy_hp(1, p) < 0.9
    assert 2.5 < challenge_unit_hp(20, e) / curves.enemy_hp(20, p) < 2.6


def test_challenge_stops_after_max_wave():
    """金币挑战的波数上限（2026-12-13）：过了第 20 波不再有挑战——只数 / 单只血量 / 报告口径的奖励都归零，
    逐局模拟里那些波一律「没开」（新手画像看到按钮就按，按钮不在就按不了）。"""
    e = load_economy_params()
    cap = e.challenge_max_wave
    assert challenge_count(cap, e) == 3 and challenge_count(cap + 1, e) == 0
    assert challenge_unit_hp(cap, e) > 0 and challenge_unit_hp(cap + 1, e) == 0.0
    last, after = wave_income(cap, e), wave_income(cap + 1, e)
    assert last["challenge_count"] == 3 and last["challenge"] == challenge_reward(cap, e) == 68
    assert after["challenge_count"] == 0 and after["challenge"] == 0 and after["total"] == after["kills"]
    for w in range(cap + 1, 31):
        assert wave_income(w, e)["challenge"] == 0, w
    # 公式本身没变（只是过了上限没有挑战可领）
    assert challenge_reward(30, e) == 98 and challenge_hp_share(30, e) > challenge_hp_share(cap, e)
    # 找一局打到上限之后的（2026-12-14 承压按实机规则重写后新手不是每局都打得过第 20 波，不能指定种子）
    r = next(r for s in range(200) if len((r := simulate_run(seed=s, strategy=NoviceStrategy())).challenge_by_wave) > cap)
    played = r.challenge_by_wave
    assert len(played) > cap and played[cap - 1] >= 0        # 打过了上限那一波，那一波照开
    assert played[cap:] == [-1] * (len(played) - cap) and r.challenge_tries <= cap


def test_kill_gold_absorbs_old_clear_reward():
    """击杀金币 5.70 = 旧击杀 2.25 + 旧清波奖励（30 + 5×波次）摊到每只怪。
    摊到每只是 3.37–3.75、几乎不随波次变，所以固定 +3.45：全杀完时逐波击杀金币与改前「击杀 + 清波」相差 5% 以内；
    挑战奖励（下面单独一项）是净增的，有挑战的那些波全赢时逐波比改前多 18% → 34%。"""
    e = load_economy_params()
    p = load_wave_params()
    for w in range(1, 31):
        n = curves.enemy_count(w, p)
        assert 3.36 <= (30 + 5 * w) / n <= 3.75, w
        old = n * 2.25 + 30 + 5 * w
        assert abs(n * e.per_kill / old - 1.0) <= 0.0501, w
        if w <= e.challenge_max_wave:
            assert 1.15 < (n * e.per_kill + challenge_reward(w, e)) / old < 1.40, w


def test_wave_income_report_keys_and_monotonic():
    """报告口径（全击杀 + 挑战达成）：有挑战的那些波里普通波收入随波次单调（击杀金币随怪物数、挑战奖励随等级涨）；
    过了波数上限只剩击杀金币，自己也单调。"""
    e = load_economy_params()
    d = wave_income(5, e)
    assert d["is_elite"] is True and d["is_boss"] is False
    assert set(d) >= {"wave", "duration", "enemy_count", "kills", "challenge", "challenge_count", "total"}
    assert d["challenge_count"] == 1 and abs(d["total"] - (d["kills"] + d["challenge"])) < 0.11
    normals = [wave_income(w, e) for w in range(1, 31) if not wave_income(w, e)["is_boss"] and not wave_income(w, e)["is_elite"]]
    with_challenge = [x["total"] for x in normals if x["wave"] <= e.challenge_max_wave]
    assert all(b > a for a, b in zip(with_challenge, with_challenge[1:]))
    kills = [x["kills"] for x in normals]
    assert all(b > a for a, b in zip(kills, kills[1:]))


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
    """升装备 = 22 + 8×level（客户端 equipment.yaml）。"""
    e = load_economy_params()
    assert equip_upgrade_cost(0, e) == 22   # +1
    assert equip_upgrade_cost(1, e) == 30   # +2
    assert equip_upgrade_cost(8, e) == 86   # +9


def test_reroll_is_free_with_one_per_draw():
    """刷新免费（不再有递增计价），每次付费抽卡 1 次。"""
    e = load_economy_params()
    assert reroll_cap(e) == 1


# ── 客户端同值（客户端不读 economy.json 的这些数，常量写死在源码里）──

CLIENT_ROOT = Path(__file__).resolve().parents[2] / "client"


def _client_src(rel: str) -> str:
    return (CLIENT_ROOT / rel).read_text(encoding="utf-8")


def test_client_kill_reward_and_challenge_match_economy_yaml():
    """击杀即得 + 金币挑战怪：enemy.gd 的击杀金币、wave_spawner.gd 的挑战常量 = economy.yaml。"""
    e = load_economy_params()
    enemy = _client_src("src/scenes/entities/enemy.gd")
    assert "kill_reward = %.2f if boss else (%.2f if elite else %.2f)" % (
        e.per_kill_boss, e.per_kill_elite, e.per_kill) in enemy
    spawner = _client_src("src/systems/wave_spawner.gd")
    assert "const CHALLENGE_HP_SHARE_BASE := %.2f" % e.challenge_hp_share_base in spawner
    assert "const CHALLENGE_HP_SHARE_PER_LEVEL := %.3f" % e.challenge_hp_share_per_level in spawner
    assert "const CHALLENGE_REWARD_BASE := %.1f" % e.challenge_reward_base in spawner
    assert "const CHALLENGE_REWARD_PER_LEVEL := %.1f" % e.challenge_reward_per_level in spawner
    tiers = re.search(r"const CHALLENGE_COUNT_TIERS := \[\[(.*?)\]\]", spawner).group(1)
    assert [tuple(map(int, m)) for m in re.findall(r"(\d+), (\d+)", tiers)] == list(e.challenge_count_tiers)
    assert "const CHALLENGE_MAX_WAVE := %d" % e.challenge_max_wave in spawner   # 波数上限（2026-12-13）
    # 交互参数（2026-12-14 搬进 economy.yaml）与客户端常量同值
    enemy_src = _client_src("src/scenes/entities/enemy.gd")
    gm_src = _client_src("src/systems/game_manager.gd")
    assert "const CHALLENGE_TELEGRAPH := %.1f" % e.challenge_telegraph_sec in spawner
    assert "const CHALLENGE_FIRE_CD := %.1f" % e.challenge_fire_cd_sec in enemy_src
    assert "const CHALLENGE_PROJ_DMG_MULT := %.1f" % e.challenge_proj_dmg_mult in enemy_src
    assert "const CHALLENGE_MIN_TIME_LEFT := %.1f" % e.challenge_min_time_left_sec in gm_src
    assert "e.leak_damage = %.1f + %.1f * wave" % (e.challenge_proj_dmg_base, e.challenge_proj_dmg_per_level) in spawner
    # 挑战怪是「补刀目标」：自己不掉金币，索敌排在所有普通怪后面（模拟端 wave_sim 同口径）
    assert "e.is_challenge = true" in spawner and "e.kill_reward = 0.0" in spawner
    assert "regulars_first" in _client_src("src/systems/target_priority.gd")
    assert (CLIENT_ROOT / "tests/test_coin_challenge.gd").exists()   # 客户端的行为用例（登场 / 达成 / 超时逃跑 / 索敌）


def test_client_has_no_clear_reward():
    """清波奖励 / 时间奖励已取消：客户端不再发那笔钱，也不再按击杀血量比例折算。
    挑战奖励走收入结算 + Boss Debuff 金币修正（贪婪之噬同削，模拟端 _wave_income 同口径）。"""
    gm = _client_src("src/systems/game_manager.gd")
    assert "(30.0 + 5.0 * current_wave)" not in gm and "time_bonus" not in gm
    assert "wave_killed_ratio" not in _client_src("src/systems/wave_spawner.gd")
    assert "_boss_debuffs.modify_gold(bounty)" in gm and "not e.is_challenge" in gm
