"""策略 + 完整单局循环单测 — 锁定"模拟器镜像客户端大厅流程"（2026-12 对齐轮）。

客户端对应：lobby.gd（付费抽卡 + 免费刷新 + 池满替换/取消退款）/ build_state.gd
（抽卡成本整局累计、装备升级与逐级收入、自动吞噬）；种子流开局（无体系、抽到种子才解锁）
见 test_seed_flow.py。
"""
from __future__ import annotations

from math import isclose

from td_balance import run_sim
from td_balance.combat_stats import resolve_player
from td_balance.economy import load_economy_params
from td_balance.loader import load_equipment_affixes
from td_balance.player import ActionType, PlayerState
from td_balance.rogue_pools import KIND_BOND, Offer, RoguePools
from td_balance.rng import RNG
from td_balance.strategy import (
    EARLY_EQUIP_RUSH,
    STARTING_PATHS,
    MonoPathStrategy,
    NoviceStrategy,
    SimpleStrategy,
    current_bond_draw_cost,
    equip_upgrade_cost_with_affixes,
    gold_per_sec_of,
    per_kill_bonus_of,
    player_dps,
    reroll_cap_of,
    take_affix,
)

AFFIX = {a.id: a for a in load_equipment_affixes()}
LUNHAI = ["zt_lunhai_daojing", "zt_lunhai_kuhai", "zt_lunhai_mingquan", "zt_lunhai_shenqiao", "zt_jm_jie"]


def _ctx(seed: int = 5, gold: float = 0.0, strat=None):
    econ = load_economy_params()
    state = PlayerState(gold=gold)
    pools = RoguePools(RNG(seed=seed))
    return econ, state, pools, (strat or SimpleStrategy())


def _offer(bid: str, pools: RoguePools) -> Offer:
    b = next(x for x in pools.bonds if x.id == bid)
    return Offer(KIND_BOND, b.id, b.name, b.rarity)


# ── 开局 ──


def test_run_starts_with_no_path_and_no_starting_skill():
    """开局无体系、没有起点技能：技能倍率 1.0（客户端种子流从未实现 GDD 写的 +50%）。"""
    econ, state, pools, strat = _ctx(seed=11)
    assert state.path_realm == {} and state.accumulated_effects == []
    assert resolve_player(state, pools).offense.atk_ratio == 1.0
    acts = strat.spend_lobby(state, pools, econ, wave=1)     # 0 金：付不起抽卡，仍然无体系
    assert acts == [] and state.path_realm == {} and strat.starting_path is None


def test_lobby_without_path_pays_to_hunt_a_seed():
    """无体系进大厅：第一件事是付费抽卡找种子；拿到种子才解锁（返 30 金、不加属性）。"""
    econ, state, pools, strat = _ctx(seed=11, gold=100.0)
    acts = strat.spend_lobby(state, pools, econ, wave=1)
    unlocks = [a for a in acts if a.type == ActionType.CHOOSE_PATH]
    assert len(unlocks) >= 1 and strat.starting_path in STARTING_PATHS
    assert state.path_realm[strat.starting_path] == 0
    assert acts[0].type in (ActionType.DRAW_BOND, ActionType.BOND_REROLL)   # 不是免费选体系
    assert next(a for a in acts if a.type == ActionType.DRAW_BOND).cost == 30.0
    assert abs(unlocks[0].cost - 30.0 * econ.econ_mult) < 1e-9


def test_fixed_path_means_the_first_seed_is_that_path():
    """诊断口径：fixed_path = 「本局第一个种子是它」（它的种子没解锁前独占种子位）。
    宠魅 / 斗破同样能当起点（种子在池里）。"""
    for pid in ("zhutian", "xingchenbian", "chongmei", "doupo"):
        econ, state, pools, strat = _ctx(seed=3, gold=200.0, strat=SimpleStrategy(fixed_path=pid))
        strat.spend_lobby(state, pools, econ, wave=1)
        assert strat.starting_path == pid and state.path_realm[pid] == 0
    assert set(STARTING_PATHS) == {"zhutian", "xingchenbian", "chongmei", "doupo"}


def test_seed_unlocks_path_and_pays_raw_gold():
    """抽到种子：解锁体系 + 给固定金币（只乘 1.03，不吃金币乘区）。"""
    econ, state, pools, strat = _ctx(gold=50.0)
    state.accumulated_effects.append({"gold_mult": 1.0})   # 若误走收入结算会翻倍
    acts: list = []
    strat._take(state, pools, _offer("seed_doupo", pools), econ, acts.append)
    assert state.path_realm.get("doupo") == 0
    assert abs(state.gold - (50.0 + 30.0 * econ.econ_mult)) < 1e-9
    assert acts[0].type == ActionType.CHOOSE_PATH


# ── 抽卡：成本整局累计 / 免费刷新 / 池满替换与退款 ──


def test_draw_cost_is_run_cumulative_and_capped():
    """抽卡成本 30 + 10×本局已抽，封顶 60；整局累计不清零。"""
    econ, state, pools, strat = _ctx(seed=8, gold=1000.0)
    state.path_realm = {"zhutian": 0}
    strat.starting_path = "zhutian"
    acts = strat.spend_lobby(state, pools, econ, wave=30)   # 末期：DPS 不安全 → 钱都去抽羁绊
    paid = [a.cost for a in acts if a.type in (ActionType.DRAW_BOND, ActionType.REFUND_DRAW)]
    assert len(paid) >= 4
    assert paid[:4] == [30.0, 40.0, 50.0, 60.0]
    assert state.bonds_drawn == len(paid) - sum(1 for a in acts if a.type == ActionType.REFUND_DRAW)
    assert current_bond_draw_cost(state, econ) <= 60.0


def test_draw_cost_overage_counts_only_cards_kept_this_wave():
    """每波超出原价额度的部分每张 +100；下一波重新计。"""
    econ, state, pools, strat = _ctx(seed=8, gold=5000.0)
    state.path_realm = {"zhutian": 0}
    strat.starting_path = "zhutian"
    state.begin_wave()
    acts = strat.spend_lobby(state, pools, econ, wave=10)   # DPS 不安全 → 钱都去抽羁绊；本波原价额度 6
    paid = [a.cost for a in acts if a.type == ActionType.DRAW_BOND]
    assert len(paid) >= 9
    assert paid[5] == 60.0                      # 本波第 6 张：原价（已封顶）
    assert paid[6:9] == [160.0, 260.0, 360.0]   # 第 7 张起每张 +100
    assert state.wave_bonds_drawn == len(paid)
    state.begin_wave()                          # 下一波：本波张数清零，只剩整局累计的原价
    assert state.wave_bonds_drawn == 0 and current_bond_draw_cost(state, econ) == 60.0


def test_refunded_draw_does_not_use_up_the_wave_allowance():
    """没拿卡就关面板 = 原额退款，本局计数与本波张数一起回退（客户端 lobby.close → refund_bond_draw）。"""
    econ, state, _, _ = _ctx(gold=100.0)
    state.begin_wave()
    state.spend(30.0)
    state.mark_bond_draw(30.0)
    assert (state.bonds_drawn, state.wave_bonds_drawn, state.gold) == (1, 1, 70.0)
    state.refund_bond_draw()
    assert (state.bonds_drawn, state.wave_bonds_drawn, state.gold) == (0, 0, 100.0)
    assert current_bond_draw_cost(state, econ) == 30.0


def test_free_reroll_cap():
    """每次付费抽卡 1 次免费刷新；「三思后行」+1；封印之手 −1 可抵到 0。"""
    econ, state, _, _ = _ctx()
    assert reroll_cap_of(state, econ) == 1
    assert reroll_cap_of(state, econ, -1) == 0
    take_affix(state, AFFIX["extra_reroll"], econ)
    assert reroll_cap_of(state, econ) == 2
    assert reroll_cap_of(state, econ, -1) == 1


def test_reroll_used_when_no_good_card(monkeypatch):
    """首抽只有符文（不想要）→ 用掉免费刷新再选。"""
    econ, state, pools, strat = _ctx(seed=21, gold=100.0)
    state.path_realm = {"zhutian": 0}
    strat.starting_path = "zhutian"
    strat._state = state
    real = pools.draw_bond_offers
    calls = {"n": 0}

    def first_draws_are_runes_only(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] <= 2:   # 第 1 次是"有没有卡可抽"的预检，第 2 次才是付费后的首抽
            return [_offer("rw_p1", pools), _offer("rw_p2", pools), _offer("rw_s1", pools)]
        return real(*args, **kwargs)

    pools.draw_bond_offers = first_draws_are_runes_only   # type: ignore[method-assign]
    acts: list = []
    assert strat._draw_bond(state, pools, econ, acts.append) is True
    assert [a.type for a in acts] == [ActionType.BOND_REROLL, ActionType.DRAW_BOND]
    assert state.bonds_drawn == 1 and acts[-1].cost == 30.0


def test_pool_full_cancel_refunds_exact_amount(monkeypatch):
    """池满且候选只有符文 → 取消替换，原额退款，已抽次数回退（客户端 _on_replace_cancel）。"""
    econ, state, pools, strat = _ctx(seed=13, gold=100.0)
    state.path_realm = {"zhutian": 0}
    strat.starting_path = "zhutian"
    state.bond_pool = [b.id for b in pools.bonds if b.set == "zhutian"][10:20]   # 池满
    assert state.bond_pool_full
    pools.draw_bond_offers = lambda *a, **k: [_offer("rw_p1", pools), _offer("rw_m1", pools), _offer("rw_s1", pools)]
    acts: list = []
    assert strat._draw_bond(state, pools, econ, acts.append) is False
    assert [a.type for a in acts] == [ActionType.BOND_REROLL, ActionType.REFUND_DRAW]
    assert state.gold == 100.0 and state.bonds_drawn == 0
    assert len(state.bond_pool) == 10   # 没有拿符文换掉体系卡


def test_close_without_a_wanted_card_refunds(monkeypatch):
    """3 张里没有想要的卡 → 关面板退款、本次大厅不再抽（2026-12-06 起客户端没拿卡就关面板退全款）。
    此前"钱已经花了，拿相对最好的一张"会硬买——单体系画像因此被迫买进别体系的卡。"""
    econ, state, pools, strat = _ctx(seed=13, gold=100.0, strat=MonoPathStrategy(fixed_path="xingchenbian"))
    state.path_realm = {"xingchenbian": 0}
    strat.starting_path = "xingchenbian"
    strat._state = state
    pools.draw_bond_offers = lambda *a, **k: [_offer("zt_lunhai_daojing", pools)] * 3   # 全是遮天卡
    acts: list = []
    assert strat._draw_bond(state, pools, econ, acts.append) is False
    assert acts[-1].type == ActionType.REFUND_DRAW            # 先用掉免费刷新，再关面板退款；没有硬买
    assert all(a.type in (ActionType.BOND_REROLL, ActionType.REFUND_DRAW) for a in acts)
    assert state.gold == 100.0 and state.bonds_drawn == 0 and state.bond_pool == []


def test_greedy_explicitly_wants_seeds_of_any_locked_path():
    """贪心画像想要任何还没解锁的体系的种子。此前只认"主修 / 已选体系 < 2"，第 3、4 个体系的种子靠
    "钱已经花了拿相对最好的"的兜底才被拿下——客户端可以退款后兜底消失，1000 局胜率归零。"""
    econ, state, pools, strat = _ctx(seed=5)
    state.path_realm = {"zhutian": 0, "xingchenbian": 0, "chongmei": 0}
    strat._state = state
    assert strat.score_offer(_offer("seed_doupo", pools), [], pools) > 0.0
    state.path_realm["doupo"] = 0
    assert strat.score_offer(_offer("seed_doupo", pools), [], pools) == 0.0   # 已解锁的不再想要


# ── 吞噬：免费、自动、效果保留 ──


def test_auto_devour_is_free_and_keeps_effects():
    """凑齐当前境界 → 自动吞噬升境（不扣钱）；被吞噬羁绊效果保留，且不再出现在抽取里。"""
    econ, state, pools, strat = _ctx(seed=2)
    state.path_realm = {"zhutian": 0}
    strat.starting_path = "zhutian"
    state.bond_pool = LUNHAI[:4]
    acts: list = []
    g0 = state.gold
    strat._take(state, pools, _offer(LUNHAI[4], pools), econ, acts.append)
    assert acts[-1].type == ActionType.DEVOUR and acts[-1].cost == 0.0
    assert state.path_realm["zhutian"] == 1 and state.gold == g0
    assert state.bond_pool == [] and set(state.devoured_bonds) == set(LUNHAI)
    # 属性仍在：已吞噬羁绊的攻击% 全部保留（客户端 assemble_stats 同口径）+ 轮海奖励 +22%
    devoured_atk = sum(float(b.effect.get("atk_pct_delta", 0.0))
                       for b in pools.bonds if b.id in LUNHAI)
    reward_atk = float(next(p for p in pools.paths if p.id == "zhutian").realms[0].reward.get("atk_pct_delta", 0.0))
    assert devoured_atk > 0
    assert abs(resolve_player(state, pools).offense._atk_pct_bonus - (devoured_atk + reward_atk)) < 1e-9
    seen = set()
    for _ in range(200):
        seen.update(o.id for o in pools.draw_bond_offers(
            3, path_realm=state.path_realm, owned_bond_ids=state.owned_bond_ids()))
    assert not seen & set(LUNHAI)


# ── 装备：投资时机 / 逐级收入 / 里程碑守卫 ──


def test_equipment_bought_first_when_dps_safe():
    """DPS 安全（≥ 下一波所需 × 1.3）→ 先升装备；逐级收入进持续效果池。
    种子流：开局先花一抽找种子（没抽到就刷新 / 退款），之后第一笔购买必须是装备。"""
    econ, state, pools, strat = _ctx(seed=4, gold=300.0)
    acts = strat.spend_lobby(state, pools, econ, wave=2)
    assert acts[0].type in (ActionType.BOND_REROLL, ActionType.DRAW_BOND)   # 开局先花一抽找种子
    purchases = [a.type for a in acts if a.type not in
                 (ActionType.DRAW_BOND, ActionType.REFUND_DRAW, ActionType.BOND_REROLL,
                  ActionType.CHOOSE_PATH, ActionType.DEVOUR)]   # 找种子的动作不算「购买」
    assert purchases[0] == ActionType.UPGRADE_EQUIP and state.equip_level >= 2
    assert {"gold_per_sec_delta": 1.0} in state.accumulated_effects          # +1 级
    assert {"per_kill_gold_delta": 0.5} in state.accumulated_effects         # +2 级
    assert gold_per_sec_of(state) >= 1.0 and per_kill_bonus_of(state) >= 0.5
    assert equip_upgrade_cost_with_affixes(0, econ, PlayerState()) == 22.0


def test_bonds_first_when_dps_unsafe():
    """DPS 不安全（晚期）→ 先把开局回本最快的前 EARLY_EQUIP_RUSH 级升掉（+5 里程碑要过守关者考核），
    之后钱都投羁绊，装备停在半路。"""
    econ, state, pools, strat = _ctx(seed=4, gold=300.0)
    acts = strat.spend_lobby(state, pools, econ, wave=20)
    assert state.equip_level == EARLY_EQUIP_RUSH          # 升到 +5 后不再投装备（下一级 +6 是里程碑）
    assert any(a.type == ActionType.DRAW_BOND for a in acts)


def test_saves_for_equipment_when_safe_but_unaffordable():
    """DPS 安全但买不起装备 → 攒钱，不把钱花在抽卡上。"""
    econ, state, pools, strat = _ctx(seed=6, gold=10.0)
    acts = strat.spend_lobby(state, pools, econ, wave=2)
    assert state.gold == 10.0 and state.equip_level == 0
    assert all(a.type != ActionType.DRAW_BOND for a in acts)


def test_milestone_guard_and_affix():
    """+5 里程碑：DPS 过不了守关者考核就不升；过了才升并三选一拿词条。
    用新手画像考核（不看 DPS 安全边际）：裸构筑 64 DPS 过得了早期守关者、过不了 w9 的。"""
    def _try(wave: int):
        econ, state, pools, strat = _ctx(seed=9, gold=500.0, strat=NoviceStrategy())
        state.path_realm = {"zhutian": 0}
        strat.starting_path = "zhutian"
        strat._state = state
        strat._lobby_gold = state.gold
        state.accumulated_effects.append({"atk_ratio_delta": 0.5})
        state.equip_level = 5
        acts: list = []
        return strat._try_equipment(state, pools, econ, wave, None, acts.append), state, acts

    out, state, acts = _try(9)
    assert out == "skip" and state.equip_level == 5 and acts == []   # 守关者打不过 → 不升（下个里程碑 +6）

    out, state, acts = _try(2)
    assert out == "bought" and state.equip_level == 6 and acts[0].type == ActionType.UPGRADE_EQUIP
    assert len(state.equip_affix_ids) == 1 and state.equip_affix_ids[0] in AFFIX


def test_greedy_stops_equipment_at_early_rush_when_dps_unsafe():
    """会玩的玩家：DPS 不安全时哪怕买得起也不再往装备里投（先保命）——
    只保留开局那几级（总价 128、每级一两波回本），之后的钱全进羁绊。"""
    econ, state, pools, strat = _ctx(seed=9, gold=1000.0)
    state.path_realm = {"zhutian": 0}
    strat.starting_path = "zhutian"
    acts = strat.spend_lobby(state, pools, econ, wave=20)
    assert state.equip_level == EARLY_EQUIP_RUSH          # DPS 不安全：到 +5 就停手（下一级 +6 是里程碑）
    assert len([a for a in acts if a.type == ActionType.UPGRADE_EQUIP]) == EARLY_EQUIP_RUSH
    assert any(a.type == ActionType.DRAW_BOND for a in acts)


def test_player_dps_uses_constant_client_armor():
    """DPS 评估用客户端护甲恒定 20：技能倍率 1.5 的构筑 50×1.5×(1-20/120)×(1+5%×0.5)。"""
    econ, state, pools, strat = _ctx()
    state.path_realm = {"zhutian": 0}
    state.accumulated_effects.append({"atk_ratio_delta": 0.5})
    expected = 50.0 * 1.5 * (1.0 - 20.0 / 120.0) * (1.0 + 0.05 * 0.5)
    assert abs(player_dps(state, pools) - expected) < 1e-6


# ── 整局 ──


def test_simulate_run_is_reproducible():
    a = run_sim.simulate_run(seed=999, strategy=SimpleStrategy())
    b = run_sim.simulate_run(seed=999, strategy=SimpleStrategy())
    assert (a.won, a.death_wave, a.equip_level, a.bonds_drawn, a.equip_affix_ids, a.dps_per_wave) == \
           (b.won, b.death_wave, b.equip_level, b.bonds_drawn, b.equip_affix_ids, b.dps_per_wave)
    assert a.bonds_drawn > 0 and a.devoured_realms > 0


def test_all_profiles_and_fixed_paths_run():
    """三画像 × 指定体系都能跑完；本局第一个种子解锁的体系 ∈ 四体系，指定了就是它。"""
    for cls in (SimpleStrategy, NoviceStrategy, MonoPathStrategy):
        for fixed in (None, "zhutian", "xingchenbian", "chongmei", "doupo"):
            strat = cls(fixed_path=fixed)
            r = run_sim.simulate_run(seed=7, strategy=strat)
            assert 1 <= r.death_wave <= 31
            assert strat.starting_path in STARTING_PATHS
            assert fixed is None or strat.starting_path == fixed


def test_run_starts_with_starting_gold_and_earnings_after_combat():
    """开局 180 金（economy.yaml starting_gold，2026-12-06 六：0 → 180）；收入在战斗后到账。"""
    traces: list = []

    class Traced(SimpleStrategy):
        def spend_lobby(self, state, pools, econ, wave=1, wave_params=None, reroll_delta=0):
            traces.append((wave, state.gold))
            return super().spend_lobby(state, pools, econ, wave, wave_params, reroll_delta)

    econ = load_economy_params()
    run_sim.simulate_run(seed=1, strategy=Traced())
    assert econ.starting_gold == 180.0
    assert traces[0] == (1, econ.starting_gold)
    assert traces[1][1] > 0.0   # 第 1 波的收入到第 2 波前到账
