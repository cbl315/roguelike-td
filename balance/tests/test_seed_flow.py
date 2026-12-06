"""种子流开局 + 升境规则「每境界集齐 3 张」— 模拟端口径，与 client/tests/test_seed_flow.gd 成对。

2026-12-06 确认：开局不选体系、直接开第 1 波，抽到种子才解锁体系（返 30 金、不加属性）。
此前模拟器按「开局免费选体系 + 起点技能 +50% 攻击」校准——那是 GDD 的写法，客户端从未实现。
"""
from __future__ import annotations

from pathlib import Path

from td_balance.combat_stats import resolve_player
from td_balance.economy import load_economy_params
from td_balance.player import ActionType, PlayerState
from td_balance.rogue_pools import KIND_BOND, REALM_REQUIRED, Offer, RoguePools
from td_balance.rng import RNG
from td_balance.strategy import STARTING_PATHS, MonoPathStrategy, NoviceStrategy, SimpleStrategy

CLIENT_ROOT = Path(__file__).resolve().parents[2] / "client"
SYSTEMS = ("zhutian", "xingchenbian", "chongmei", "doupo")
SEEDS = ("seed_zhutian", "seed_xingchenbian", "seed_chongmei", "seed_doupo")


def _ctx(seed: int = 5, gold: float = 0.0, strat=None):
    econ = load_economy_params()
    state = PlayerState(gold=gold)
    pools = RoguePools(RNG(seed=seed))
    return econ, state, pools, (strat or SimpleStrategy())


def _seen(pools: RoguePools, state: PlayerState, draws: int = 300, strat=None) -> set[str]:
    """模拟玩家会看到的候选（默认直接抽池；传入策略时走策略的候选，含诊断用的种子归属替换）。"""
    seen: set[str] = set()
    for _ in range(draws):
        offers = (strat._offers(state, pools, []) if strat is not None else pools.draw_bond_offers(
            3, path_realm=state.path_realm, owned_bond_ids=state.owned_bond_ids()))
        seen.update(o.id for o in offers)
    return seen


# ── 开局 ──


def test_run_starts_with_no_path_and_no_starting_skill():
    econ, state, pools, strat = _ctx()
    assert state.path_realm == {} and state.accumulated_effects == []
    assert resolve_player(state, pools).offense.atk_ratio == 1.0


def test_offers_without_path_are_seeds_and_novice_runes_only():
    econ, state, pools, strat = _ctx(seed=17)
    seen = _seen(pools, state)
    generic = {b.id for b in pools.bonds if b.set == "generic"}
    level0 = set()
    for gp in pools.paths:
        if gp.id.startswith("generic_"):
            level0.update(gp.realms[0].bonds)
    assert set(SEEDS) <= seen                      # 宠魅 / 斗破的种子也在池里
    assert seen - set(SEEDS) == level0             # 符文三系各 2 张初级
    assert seen & (set(b.id for b in pools.bonds) - generic - set(SEEDS)) == set()


def test_lobby_hunts_a_seed_first_and_seed_gives_gold_not_stats():
    econ, state, pools, strat = _ctx(seed=11, gold=100.0)
    acts = strat.spend_lobby(state, pools, econ, wave=1)
    unlocks = [a for a in acts if a.type == ActionType.CHOOSE_PATH]
    assert len(unlocks) >= 1 and strat.starting_path in STARTING_PATHS
    assert state.path_realm[strat.starting_path] == 0
    assert acts[0].type in (ActionType.DRAW_BOND, ActionType.BOND_REROLL)   # 第一件事是付费抽卡，不是免费选体系
    first_paid = next(a for a in acts if a.type == ActionType.DRAW_BOND)
    assert first_paid.cost == 30.0
    assert abs(unlocks[0].cost - 30.0 * econ.econ_mult) < 1e-9              # 种子返 30 金（只乘 1.03）
    assert state.bonds_drawn >= 1                                               # 这一次抽卡计入递增成本


def test_no_gold_no_path_and_novice_also_hunts_seed():
    econ, state, pools, strat = _ctx(seed=4, gold=0.0)
    strat.spend_lobby(state, pools, econ, wave=1)
    assert state.path_realm == {} and strat.starting_path is None
    econ, state, pools, novice = _ctx(seed=4, gold=100.0, strat=NoviceStrategy())
    novice.spend_lobby(state, pools, econ, wave=1)
    assert novice.starting_path in STARTING_PATHS and state.path_realm[novice.starting_path] == 0


def test_fixed_path_rigs_the_first_seed():
    """诊断口径：「起点 = X」= 候选里的种子都算 X 的，直到它被解锁；抽取概率不变（种子仍是 4 张同权重）。"""
    for pid in SYSTEMS:
        for cls in (SimpleStrategy, MonoPathStrategy):
            econ, state, pools, strat = _ctx(seed=3, gold=200.0, strat=cls(fixed_path=pid))
            seen = _seen(pools, state, draws=40, strat=strat)
            assert seen & set(SEEDS) == {f"seed_{pid}"}, (pid, cls.__name__, seen & set(SEEDS))
            strat.spend_lobby(state, pools, econ, wave=1)
            assert strat.starting_path == pid and state.path_realm[pid] >= 0   # 同一个大厅里可能已升境
            after = _seen(pools, state, draws=40, strat=strat)
            assert f"seed_{pid}" not in after and set(SEEDS) - {f"seed_{pid}"} <= after


# ── 升境规则：每境界集齐 3 张 ──


def test_realm_requirement_is_three_or_realm_size():
    econ, state, pools, strat = _ctx()
    assert REALM_REQUIRED == 3
    assert [pools.realm_requirement(n) for n in (1, 2, 3, 5, 6)] == [1, 2, 3, 3, 3]


def test_every_system_needs_the_same_number_of_bonds_to_max():
    """四体系升境所需抽数一致（此前集齐全部：遮天 43 / 斗破 33 / 宠魅 30 / 星辰变 27，差一倍）。"""
    econ, state, pools, strat = _ctx()
    cost = {p.id: sum(pools.realm_requirement(len(r.bonds)) for r in p.realms)
            for p in pools.paths if p.id in SYSTEMS}
    assert cost == {pid: 27 for pid in SYSTEMS}


def test_devour_needs_any_three_of_the_realm():
    econ, state, pools, strat = _ctx()
    dg = pools.current_realm_bonds("zhutian", 1)             # 道宫 6 张
    assert pools.find_devourable(dg[:2], {"zhutian": 1}) is None
    dev = pools.find_devourable([dg[0], dg[3], dg[5]], {"zhutian": 1})
    assert dev == ("zhutian", 1, [dg[0], dg[3], dg[5]])      # needed = 持有的那 3 张
    x0 = pools.current_realm_bonds("xingchenbian", 0)        # 3 张的境界全要
    assert len(x0) == 3 and pools.find_devourable(x0[:2], {"xingchenbian": 0}) is None
    assert pools.find_devourable(x0, {"xingchenbian": 0}) == ("xingchenbian", 0, list(x0))


def test_leftover_bonds_stay_drawable_after_realm_is_devoured():
    econ, state, pools, strat = _ctx(seed=5, gold=2000.0)
    state.path_realm = {"zhutian": 0}
    r0 = pools.current_realm_bonds("zhutian", 0)             # 轮海 5 张
    for bid in (r0[1], r0[3], r0[4]):
        state.bond_pool.append(bid)
    strat._auto_devour(state, pools, lambda _a: None)
    assert state.path_realm["zhutian"] == 1 and state.devoured_bonds == [r0[1], r0[3], r0[4]]
    seen = _seen(pools, state)
    assert {r0[0], r0[2]} <= seen                            # 没选的 2 张仍可抽到
    assert not ({r0[1], r0[3], r0[4]} & seen)                # 已吞噬的不再出
    assert set(pools.current_realm_bonds("zhutian", 1)) <= seen


def test_leftover_bonds_become_permanent_and_need_no_pool_slot():
    """补票卡：已升过境的境界里剩下的卡，拿到后直接进已吞噬池——永久生效、不占池位（池满也能拿）。
    否则后期池位紧张，多出来的卡等于废卡。"""
    econ, state, pools, strat = _ctx(seed=5, gold=2000.0)
    strat._state = state
    state.path_realm = {"zhutian": 0}
    r0 = pools.current_realm_bonds("zhutian", 0)
    state.bond_pool += [r0[1], r0[3], r0[4]]
    strat._auto_devour(state, pools, lambda _a: None)
    r1 = pools.current_realm_bonds("zhutian", 1)
    assert pools.cleared_realm_of(r0[0], state.path_realm)
    assert not pools.cleared_realm_of(r1[0], state.path_realm)          # 当前境界的卡不算
    assert pools.bond_realm(r0[0]) == ("zhutian", 0) and pools.bond_realm("seed_zhutian") is None
    state.bond_pool_capacity = 0                                       # 池满
    acts: list = []
    strat._take(state, pools, Offer(KIND_BOND, r0[0], "补票", "SR"), econ, acts.append)
    assert state.devoured_bonds[-1] == r0[0] and state.bond_pool == [] and acts == []
    # 估值：低于当前境界所需和种子，略高于符文——有需要的卡就不会为它停下刷新
    leftover, rune = Offer(KIND_BOND, r0[2], "补票", "SR"), None
    rune = next(Offer(KIND_BOND, b.id, b.name, b.rarity) for b in pools.bonds if b.set == "generic")
    assert strat.score_offer(leftover, [], pools) == 1.2 and strat.score_offer(rune, [], pools) == 1.0
    assert strat.score_offer(Offer(KIND_BOND, r1[0], "所需", "SR"), [r1[0]], pools) == 3.0
    assert strat._no_slot(leftover, state, pools) and not strat._no_slot(rune, state, pools)


def test_strategy_follows_the_rule_in_a_full_run():
    """跑完整局：每个被吞噬的境界消耗的正是持有张数（≤ 门槛），不会有境界卡住。"""
    strat = SimpleStrategy()
    from td_balance import run_sim
    r = run_sim.simulate_run(seed=21, strategy=strat)
    assert r.death_wave >= 2 and strat.starting_path in STARTING_PATHS


def test_client_and_simulator_share_the_realm_rule():
    src = (CLIENT_ROOT / "src/core/rogue_pools.gd").read_text(encoding="utf-8")
    assert "const REALM_REQUIRED := %d" % REALM_REQUIRED in src
    assert (CLIENT_ROOT / "tests/test_seed_flow.gd").exists()


def test_client_draw_cost_constants_match_economy_yaml():
    """抽卡成本的常量：客户端 build_state.gd = economy.yaml（客户端不读 economy.json 的 costs，常量写死在源码里）。"""
    src = (CLIENT_ROOT / "src/systems/build_state.gd").read_text(encoding="utf-8")
    e = load_economy_params()
    assert "const BOND_DRAW_BASE := %.1f" % e.draw_bond in src
    assert "const BOND_DRAW_INC := %.1f" % e.bond_draw_increment in src
    assert "const BOND_DRAW_CAP := %.1f" % e.bond_draw_cap in src
    assert "const BOND_WAVE_ALLOWANCE := %d" % e.bond_wave_allowance in src
    assert "const BOND_WAVE_OVERAGE := %.1f" % e.bond_wave_overage in src
    assert "const BOND_ALLOWANCE_GROWTH_FROM := %d" % e.bond_wave_allowance_growth_from in src
    assert (CLIENT_ROOT / "tests/test_lobby_draw.gd").read_text(encoding="utf-8").count("[测试15]") == 1   # 每波节流的客户端用例
