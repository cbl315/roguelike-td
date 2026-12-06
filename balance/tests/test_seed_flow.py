"""种子流开局 + 升境规则「集齐当前境界的全部羁绊才吞噬」— 模拟端口径，与 client/tests/test_seed_flow.gd 成对。

2026-12-06 确认：开局不选体系、直接开第 1 波，抽到种子才解锁体系（返 30 金、不加属性）。
此前模拟器按「开局免费选体系 + 起点技能 +50% 攻击」校准——那是 GDD 的写法，客户端从未实现。
"""
from __future__ import annotations

from pathlib import Path

from td_balance.combat_stats import resolve_player
from td_balance.economy import load_economy_params
from td_balance.player import ActionType, PlayerState
from td_balance.rogue_pools import KIND_BOND, Offer, RoguePools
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


# ── 升境规则：集齐当前境界的全部羁绊才吞噬（2026-12-06 五从「满 3 张」改回原设计）──
# 「满 3 张」的规则下 4 个体系同时在修也只占 8 格，羁绊池（10 格）永远不满，玩家没有「池子不够、
# 先修哪个 / 哪张让位」的决策。


def test_devour_needs_every_bond_of_the_realm():
    """当前境界的羁绊全部在池中才可吞噬，吞噬消耗整个境界。"""
    econ, state, pools, strat = _ctx()
    dg = pools.current_realm_bonds("zhutian", 1)             # 道宫 6 张
    assert len(dg) == 6
    assert pools.find_devourable(dg[:5], {"zhutian": 1}) is None      # 差一张不行
    assert pools.find_devourable(dg, {"zhutian": 1}) == ("zhutian", 1, dg)
    x0 = pools.current_realm_bonds("xingchenbian", 0)        # 3 张的境界也是全要
    assert pools.find_devourable(x0[:2], {"xingchenbian": 0}) is None
    assert pools.find_devourable(x0, {"xingchenbian": 0}) == ("xingchenbian", 0, list(x0))


def test_systems_differ_in_size_and_fit_the_pool():
    """各体系修满所需张数不同（遮天 43 / 斗破 33 / 宠魅 30 / 星辰变 27），单个境界 3–6 张：
    同时修几个体系时 10 格的池子会满——「先修满哪个境界」因此是决策。再小的境界也装得进断舍离压到 8 的池子。"""
    econ, state, pools, strat = _ctx()
    cost = {p.id: sum(len(r.bonds) for r in p.realms) for p in pools.paths if p.id in SYSTEMS}
    assert cost == {"zhutian": 43, "doupo": 33, "chongmei": 30, "xingchenbian": 27}
    sizes = [len(r.bonds) for p in pools.paths if p.id in SYSTEMS for r in p.realms]
    assert (min(sizes), max(sizes)) == (3, 6) and max(sizes) < state.bond_pool_capacity - 2


def test_after_devour_the_realm_cards_leave_the_draw_pool():
    econ, state, pools, strat = _ctx(seed=5, gold=2000.0)
    state.path_realm = {"zhutian": 0}
    r0 = pools.current_realm_bonds("zhutian", 0)             # 轮海 5 张
    state.bond_pool += r0
    strat._auto_devour(state, pools, lambda _a: None)
    assert state.path_realm["zhutian"] == 1 and state.bond_pool == []
    assert sorted(state.devoured_bonds) == sorted(r0)        # 整个境界一起吞噬，没有留下的卡
    seen = _seen(pools, state)
    assert not (set(r0) & seen)                              # 已吞噬的不再出
    assert set(pools.current_realm_bonds("zhutian", 1)) <= seen   # 下一境界的卡可抽


def test_full_pool_takes_only_what_completes_a_realm():
    """池满且全是当前境界要用的卡：只有「拿下就能凑满一个境界」的卡才替换进来（丢进度最少的体系的一张，
    吞噬后腾出格数）；不凑满境界的卡不如关面板等下一波的新候选。"""
    econ, state, pools, strat = _ctx(seed=5, gold=5000.0)
    strat._state = state
    state.path_realm = {"zhutian": 1, "doupo": 0, "chongmei": 0}
    dg = pools.current_realm_bonds("zhutian", 1)             # 6 张
    d0 = pools.current_realm_bonds("doupo", 0)               # 4 张
    c0 = pools.current_realm_bonds("chongmei", 0)            # 4 张
    state.bond_pool = dg[:4] + d0[:3] + c0[:3]               # 4/6、3/4、3/4 = 10 → 满，没有不心疼的卡
    partial = Offer(KIND_BOND, dg[4], "遮天第 5 张", "SR")
    completing = Offer(KIND_BOND, d0[3], "斗破第 4 张", "SR")
    assert partial.id in strat.wanted_needed(state, pools)    # 是需要的卡……
    assert not strat._worth_replacing(partial, state, pools)  # ……但拿了也不升境，不值得为它丢一张要用的卡
    assert strat._worth_replacing(completing, state, pools)
    acts: list = []
    strat._take(state, pools, completing, econ, acts.append)
    assert state.path_realm["doupo"] == 1                    # 进来就凑满斗破第 1 境
    assert len(state.bond_pool) == 6                         # 10 − 1（替换丢掉）+ 1 − 4（吞噬）
    assert set(state.bond_pool) <= set(dg) | set(c0)
    assert sum(1 for b in state.bond_pool if b in dg) == 3    # 丢的是进度最少的遮天（4/6 < 宠魅 3/4）
    assert [a.type for a in acts] == [ActionType.DISCARD_BOND, ActionType.DEVOUR]
    assert not (set(d0) & set(state.bond_pool)) and set(d0) <= set(state.devoured_bonds)


def test_full_pool_discards_a_rune_first():
    """池满但池里有符文：符文先让位，不凑满境界的卡也可以进来。"""
    econ, state, pools, strat = _ctx(seed=5, gold=5000.0)
    state.path_realm = {"zhutian": 1, "doupo": 0, "chongmei": 0}
    dg = pools.current_realm_bonds("zhutian", 1)
    d0 = pools.current_realm_bonds("doupo", 0)
    c0 = pools.current_realm_bonds("chongmei", 0)
    rune = next(b.id for b in pools.bonds if b.set == "generic")
    state.bond_pool = dg[:4] + d0[:3] + c0[:2] + [rune]      # 4/6、3/4、2/4 + 1 张符文 = 10 → 满
    assert strat._worth_replacing(Offer(KIND_BOND, dg[4], "遮天第 5 张", "SR"), state, pools)
    strat._take(state, pools, Offer(KIND_BOND, dg[4], "遮天第 5 张", "SR"), econ, lambda _a: None)
    assert rune not in state.bond_pool and len(state.bond_pool) == 10
    assert sum(1 for b in state.bond_pool if b in dg) == 5 and state.path_realm["zhutian"] == 1


def test_strategy_follows_the_rule_in_a_full_run():
    """跑完整局：每个被吞噬的境界消耗的正是整个境界；羁绊池任何时候不超过上限。"""
    pools = RoguePools(RNG(seed=21))
    strat = SimpleStrategy()
    from td_balance import run_sim
    r = run_sim.simulate_run(seed=21, strategy=strat)
    state = strat._state
    assert r.death_wave >= 2 and strat.starting_path in STARTING_PATHS
    assert len(state.bond_pool) <= state.bond_pool_capacity
    for p in pools.paths:
        cleared = [b for i, r in enumerate(p.realms) if i < state.path_realm.get(p.id, 0) for b in r.bonds]
        assert set(cleared) <= set(state.devoured_bonds)      # 升过的境界没有残卡留在池里


def test_client_and_simulator_share_the_realm_rule():
    """两端都是「集齐当前境界的全部羁绊才吞噬」：客户端里不再有「满 3 张」的门槛和补票卡。"""
    src = (CLIENT_ROOT / "src/core/rogue_pools.gd").read_text(encoding="utf-8")
    assert "REALM_REQUIRED" not in src and "is_cleared_realm_bond" not in src
    assert not hasattr(RoguePools, "realm_requirement") and not hasattr(RoguePools, "cleared_realm_of")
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


def test_client_starting_gold_matches_economy_yaml():
    """开局金币：客户端 build_state.gd 的常量 = economy.yaml（客户端不读 economy.json 的 income.starting_gold），
    而且新开一局的金币就是从这个常量起的。"""
    src = (CLIENT_ROOT / "src/systems/build_state.gd").read_text(encoding="utf-8")
    e = load_economy_params()
    assert e.starting_gold == 180
    assert "const STARTING_GOLD := %.1f" % e.starting_gold in src
    assert "var gold: float = STARTING_GOLD" in src
