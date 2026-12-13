"""波内战斗时间步进 — 镜像客户端实际运行的战斗机制（2026-12 对齐轮）。

这一层只回答"机制问题"：这一波什么时候清场、击杀了谁（击杀奖励）、大招放了几次、
超时还剩谁。英雄掉多少血是玩家操作水平的抽象，留在 run_sim._battle_outcome。

客户端对应实现：
  wave_spawner.gd   刷怪时刻表：首只 1.0s，间隔 max(0.3, (时长 − 1 − 2) / 数量)；
                    Boss 波首只是 Boss（波总血 × boss_share，其余 count−1 只普通怪各 enemy_hp）；
                    行为配比 KIND_MIX 依次判定（前一种没抽中才轮到下一种）；
                    分裂怪（血 ×1.15）死后裂 2 只 mini（各 30% 基础血、一半奖励、不再分裂）
  enemy.gd          Boss 出生 6s 后开始召唤，之后每 8s 召 2 只（血 = Boss 最大血 × 2%）
  game_manager.gd   大招：充能 dt/满槽时间 + 击杀 +1.5% + 受击 +3%（满槽即停、不溢出）；
                    释放打"当时在场"的所有敌人，每怪 clamp(期望单发 × 8, 血×18%, 血×45%)，
                    Boss 上限 15%；镜面之甲：每次弹道命中扣最大生命 %，滑动 1 秒窗口内合计封顶
  hero.gd           齐射：每 1/攻速 秒一轮，1 发主弹（全额）+ 每根额外弹打一个**别的**敌人（各 ×0.85，
                    一只怪最多吃一根；其它敌人不足时不补主目标——多重射是纯 AoE，单体伤害不随弹数增加）；
                    没有目标时不攒计时

抽象（客户端里取决于玩家走位，模拟器取名义值）：
  ENGAGE_DELAY  出生 → 进入英雄射程的延迟（出生点离英雄 ≥300px，射程 450px）
  hero_hit_rate 英雄受击频率（只影响大招受击充能）

纯逻辑、确定性、可单测。
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from .combat.damage import MULTISHOT_PER_PROJECTILE_DMG_MULT

# ── 刷怪（wave_spawner.gd）──
FIRST_SPAWN_DELAY: float = 1.0
LAST_SPAWN_MARGIN: float = 2.0
MIN_SPAWN_INTERVAL: float = 0.3
ENGAGE_DELAY: float = 1.5

# ── 金币挑战怪（wave_spawner.gd）：玩家手动开启，不是每波自动登场 ──
# simulate_wave 的 challenge_mode 是「玩家什么时候按」：
#   immediate  开波就能按的那一拍就按（新手：看到按钮就按）
#   smart      会玩的：开了能打完才开（怎么判断见 simulate_wave）
#   其它值     这一波不按（隔离别的机制时用 "none"）
CHALLENGE_TELEGRAPH: float = 0.7       # 按下到登场的预告（客户端 CHALLENGE_TELEGRAPH）

# ── 行为配比 KIND_MIX：按声明顺序依次判定 ──
#   RANGED w5 起 15%；SPLITTER w8 起 12%（远程没抽中才轮到 → 实际 0.85×12%）；
#   HEALER w12 起 7%（前两种都没抽中 → 实际 0.85×0.88×7%）
#   奶妈的治疗光环取决于怪群空间分布，这里不逐拍模拟，按波血宏观抬升（HEALER_HP_MULT）。
KIND_MIX: tuple[tuple[str, int, float], ...] = (
    ("ranged", 5, 0.15),
    ("splitter", 8, 0.12),
    ("healer", 12, 0.07),
)
HEALER_HP_MULT: float = 1.03

SPLITTER_HP_MULT: float = 1.15
SPLITTER_MINI_COUNT: int = 2
SPLITTER_MINI_HP_SHARE: float = 0.30
SPLITTER_MINI_REWARD_MULT: float = 0.5

# ── Boss 召唤（enemy.gd）──
BOSS_SUMMON_FIRST: float = 6.0
BOSS_SUMMON_INTERVAL: float = 8.0
BOSS_SUMMON_COUNT: int = 2
BOSS_MINION_HP_SHARE: float = 0.02
BOSS_MINION_REWARD: float = 3.0

# ── 大招（game_manager.gd）──
ULT_DMG_MULT: float = 8.0
ULT_PER_ENEMY_FLOOR: float = 0.12     # 普通怪：clamp(单发×8, 血×12%, 血×45%)——2026-12-06 由 18% 下调，见 GDD §11/§14
ULT_PER_ENEMY_CAP: float = 0.45
ULT_BOSS_CAP: float = 0.15            # Boss：固定扣血×15%（不吃 18% 保底）
ULT_KILL_CHARGE: float = 0.015
ULT_HIT_CHARGE: float = 0.03
# 释放时机（玩家操作抽象）：满槽即放是下界——空场放掉等于白放。这里按常见打法"攒到值得放"：
# Boss 在场 / 在场敌数 ≥ ULT_CAST_MIN_UNITS / 距计时器归零不足 ULT_ENDGAME 秒（保清场）。
ULT_CAST_MIN_UNITS: int = 3
ULT_ENDGAME: float = 10.0

# ── 镜面之甲（game_manager._apply_mirror_drain / BossDebuffs.mirror_drain）──
# 每次弹道命中扣英雄最大生命的 reflect_hp_pct_per_hit（与伤害量脱钩——按伤害比例反弹时，
# 中后期单发就超过英雄血量的 5 倍，越强死得越快）；任意 MIRROR_WINDOW 秒内合计不超过每秒上限。
MIRROR_WINDOW: float = 1.0

WAVE_DT: float = 0.1
FRAME: float = 1.0 / 60.0        # 客户端按帧累积开火计时、开火后归零 → 实际攻速落在帧网格上
_EPS = 1e-9


def spawn_interval(duration: float, count: int) -> float:
    """刷怪间隔（客户端 wave_spawner.start_wave）。"""
    if count <= 0:
        return 0.0
    return max(MIN_SPAWN_INTERVAL, (duration - FIRST_SPAWN_DELAY - LAST_SPAWN_MARGIN) / count)


def fire_period(attack_speed: float) -> float:
    """开火周期（hero._process：_fire_timer 每帧 +delta，≥ 1/攻速 时开火并归零）。
    击杀速率因此有硬上限：攻速 × min(在场敌数, 弹数)——伤害再高也快不过出手。"""
    interval = 1.0 / max(attack_speed, 0.1)
    return max(1, math.ceil(interval / FRAME - 0.5)) * FRAME


def kind_share(wave: int, kind: str) -> float:
    """某种行为在普通怪中的实际占比（KIND_MIX 依次判定：前面的没抽中才轮到它）。"""
    share = 1.0
    for k, from_wave, ratio in KIND_MIX:
        if from_wave > wave:
            continue
        if k == kind:
            return share * ratio
        share *= 1.0 - ratio
    return 0.0


def healer_hp_mult(wave: int) -> float:
    return HEALER_HP_MULT if wave >= KIND_MIX[2][1] else 1.0


def splitter_hp_lift(share: float) -> float:
    """分裂怪占比 share 时，普通怪波血的整体倍率（本体 ×1.15 + 2 只 mini ×30%）。"""
    per_unit = SPLITTER_HP_MULT + SPLITTER_MINI_COUNT * SPLITTER_MINI_HP_SHARE
    return 1.0 + share * (per_unit - 1.0)


def wave_killed_ratio(killed_hp: float, leftover: Sequence[Unit]) -> float:
    """本波已击杀血量占「已击杀 + 计时器归零时场上剩余血量」的比例，清场 = 1。
    只给差距诊断用（run_sim 的 near-miss：差一点清完和差很远分开说）。2026-12-12 起没有清波奖励，
    不再按它发钱（客户端 WaveSpawner.wave_killed_ratio 已随清波奖励一起删掉）。"""
    remaining = sum(u.hp for u in leftover)
    total = killed_hp + remaining
    if total <= 0.0:
        return 1.0          # 没有怪要打（清场 / 空波）
    return min(1.0, max(0.0, killed_hp / total))


def _clampf(value: float, lo: float, hi: float) -> float:
    """Godot clampf 语义：value < lo → lo；否则 value > hi → hi。（普通怪用：lo=18% 血 ≤ hi=45% 血）"""
    if value < lo:
        return lo
    return hi if value > hi else value


class Unit:
    """场上的一只敌人。"""

    __slots__ = ("hp", "max_hp", "reward", "ready_at", "is_boss", "splitter", "base_hp", "challenge")

    def __init__(self, hp: float, reward: float, ready_at: float = 0.0,
                 is_boss: bool = False, splitter: bool = False, base_hp: float = 0.0,
                 challenge: bool = False):
        self.hp = hp
        self.max_hp = hp
        self.reward = reward
        self.ready_at = ready_at
        self.is_boss = is_boss
        self.splitter = splitter
        self.base_hp = base_hp
        self.challenge = challenge      # 金币挑战怪：不掉金币；超时没杀完会逃跑


@dataclass
class WaveOutcome:
    """一波的机制结果。kill_gold 是额度（不含每击杀词条、不乘收入结算）。"""
    cleared: bool
    clear_time: float              # 清完的时刻；超时 = 时长
    kills: int
    kill_gold: float
    boss_killed: bool
    killed_ratio: float            # 已击杀血量 /（已击杀 + 计时器归零时场上剩余血量）；清场 = 1
    projectile_damage: float       # 弹道命中总伤害（吸血基数，含溢出；大招不算）
    ult_carry: float               # 波末大招能量（跨波累积）
    casts: int
    peak_alive: int
    leftover: list[Unit]           # 超时没清掉的怪（跨波残留，下一波开局就在场上）
    mirror_drain_pct: float = 0.0  # 镜面之甲：本波弹道命中累计扣掉的最大生命比例
    ult_damage: float = 0.0        # 大招实际打掉的血量（截掉溢出；GDD §11「贡献占比」的分子）
    hp_removed: float = 0.0        # 定额的怪实际打掉的血量（弹道 + 大招，截掉溢出；大招占比的分母；挑战怪不算）
    challenge_total: int = 0       # 本波金币挑战怪只数（0 = 没有挑战：波间间歇 / 不传参的旧调用；有挑战没开 = 只数照记）
    challenge_started: bool = False     # 玩家开了挑战（False = 这一波没开：既不达成也不失败）
    challenge_killed: int = 0      # 击杀的挑战怪
    challenge_success: bool = False     # 计时结束前全部击杀 = 挑战达成
    challenge_unit_time: float = 0.0    # 挑战怪在射程里的「只·秒」合计（会朝英雄扔金币弹 → 承压抽象的输入）
    base_cleared: bool = True      # 本波定额的怪清完（挑战怪不算；没杀完的到超时会逃跑，不算残怪）
    base_clear_time: float = 0.0   # 定额清完的时刻（没清完 = 整波时长）


def simulate_wave(count: int, unit_hp: float, reward: float, duration: float, **kw) -> WaveOutcome:
    """一波的机制结果，参数见 _simulate_wave。challenge_mode="smart" 在这里分流：

    会玩的 = 开了能打完才开。挑战怪排在所有定额怪后面挨打，开不开不影响定额怪的节奏，
    所以「开波就开」试跑一遍的结果就是真开的结果：打完了 = 这波开了（直接用试跑结果）；
    打不完 = 这波不开，不白挨金币弹，按没有挑战重跑。等价于对「这波来不来得及」判断零失误，
    是会玩的画像的上界（真人会看走眼，实际落在它和「开波就按」之间）。
    """
    if kw.get("challenge_mode") == "smart" and kw.get("challenge_count"):
        def fresh() -> list[Unit]:
            # 逐拍模拟会直接扣 Unit.hp：每次调用都用上一波残怪的副本，调用方手里的原件不动
            return [Unit(u.hp, u.reward, u.ready_at, u.is_boss, u.splitter, u.base_hp, u.challenge) for u in kw.get("carry", ())]

        peek = _simulate_wave(count, unit_hp, reward, duration, **{**kw, "carry": fresh(), "challenge_mode": "immediate"})
        if peek.challenge_success:
            return peek
        out = _simulate_wave(count, unit_hp, reward, duration,
                             **{**kw, "carry": fresh(), "challenge_count": 0, "challenge_hp": 0.0, "challenge_mode": "none"})
        out.challenge_total = kw["challenge_count"]       # 这一波有挑战，只是没开
        return out
    return _simulate_wave(count, unit_hp, reward, duration, **kw)


def _simulate_wave(count: int, unit_hp: float, reward: float, duration: float, *,
                  dps: float, hit: float, attack_speed: float, projectiles: int,
                  boss_hp: float = 0.0, boss_reward: float = 8.0, splitter_share: float = 0.0,
                  boss_regen_pct_per_5s: float = 0.0,
                  energy: float = 0.0, ult_full_time: float = 30.0, hero_hit_rate: float = 0.0,
                  use_ult: bool = True, charge: bool = True,
                  mirror_per_hit: float = 0.0, mirror_cap_per_sec: float = 0.0,
                  ult_energy_mult: float = 1.0,
                  carry: Sequence[Unit] = (), dt: float = WAVE_DT,
                  challenge_count: int = 0, challenge_hp: float = 0.0,
                  challenge_mode: str = "immediate") -> WaveOutcome:
    """按时间步进跑完一波（count=0 且不充能不放招 = 波间 1.5s 间歇：英雄继续打残怪）。

    dps/hit/attack_speed/projectiles：英雄齐射。hit = expected_hit_dmg（大招基数、每发伤害的基准）；
    dps 是含宠物与各种乘区的名义总输出（满场：每根额外弹都有别的目标可打），按比例缩放每发。
    齐射总伤害按"主弹全额 + 额外弹 ×0.85"分摊；敌人比弹数少时只发得出那么几根，实际输出低于 dps。
    mirror_per_hit / mirror_cap_per_sec：镜面之甲——每次弹道命中扣最大生命 per_hit，滑动
    MIRROR_WINDOW 秒内合计不超过 cap（cap ≤ 0 = 不设上限）；大招不算命中。
    ult_energy_mult：大招能量获取倍率（被动 / 受击 / 击杀充能一并乘）。
    challenge_count / challenge_hp / challenge_mode：金币挑战怪（客户端 wave_spawner / enemy.gd 同口径，2026-12-12）——
    玩家手动开启后才登场（CHALLENGE_TELEGRAPH 秒预告 + 进射程），自己不掉金币，会朝英雄扔金币弹；
    计时结束前全部击杀 = 挑战达成，超时没杀完的逃跑（不留在场上、不带进下一波）。它是「补刀型」：
    普通怪优先，只有射程内没有普通怪时才挨打，所以正常清波的结果和不加挑战怪时一样。
    challenge_mode 是「玩家什么时候按」（见文件顶部常量；"smart" 由 simulate_wave 分流，这里只会收到
    immediate / 不按）：没开 = 挑战怪不在场上，普通怪清完波次照常结束（既不达成也不失败）。
    base_cleared：定额的怪清完（挑战怪可能还在）——承压抽象据此给清场保护。
    """
    n_proj = max(1, int(projectiles))
    volley_mult = 1.0 + (n_proj - 1) * MULTISHOT_PER_PROJECTILE_DMG_MULT
    period = fire_period(attack_speed)
    frames_per_step = max(1, round(dt / FRAME))
    nominal = hit * max(attack_speed, 0.1) * volley_mult
    per_proj = hit * (dps / nominal) if nominal > 0.0 else 0.0
    extra_dmg = per_proj * MULTISHOT_PER_PROJECTILE_DMG_MULT   # 每根额外弹（满场总伤害 = 主弹 + 额外弹）
    ult_hit = hit * ULT_DMG_MULT

    interval = spawn_interval(duration, count)
    has_boss = boss_hp > 0.0
    # 分裂怪按 Bresenham 均匀铺在普通怪里（期望占比、确定性）
    n_normal = count - (1 if has_boss else 0)
    split_flags = [math.floor((j + 1) * splitter_share) > math.floor(j * splitter_share)
                   for j in range(n_normal)]

    alive: list[Unit] = []      # 已入射程：普通怪按入场先后（≈最近优先），Boss 垫底
    pending: list[Unit] = []    # 已出生、还没进射程（大招打得到，平A打不到）
    boss: Unit | None = None
    for u in carry:             # 上一波超时残留：开局就在场上
        if u.is_boss:
            boss = u
        else:
            alive.append(u)

    kills = 0
    kill_gold = 0.0
    projectile_damage = 0.0
    challenge_killed = 0
    challenge_started = False   # 玩家按下之前，这一波的挑战怪不在场上
    challenge_unit_time = 0.0
    casts = 0
    boss_killed = False
    killed_hp = 0.0             # 定额的怪打掉的血量（承压抽象的击杀比例 = 已打掉 /（已打掉 + 还剩））
    peak = len(alive) + (1 if boss else 0)
    summon_cd = BOSS_SUMMON_FIRST
    regen_acc = 0.0
    mirror_total = 0.0
    ult_damage = 0.0                   # 大招实际打掉的血量（见 WaveOutcome）
    hp_removed = 0.0
    mirror_window: list[list[float]] = []    # [[命中时刻, 已扣], …]：最近 MIRROR_WINDOW 秒内的镜面扣除

    def mirror_hit() -> None:
        """镜面之甲：每次弹道命中扣 per_hit（% 最大生命），滑动窗口内合计不超过每秒上限。"""
        nonlocal mirror_total
        if mirror_per_hit <= 0.0:
            return
        while mirror_window and t - mirror_window[0][0] >= MIRROR_WINDOW:
            mirror_window.pop(0)
        applied = mirror_per_hit
        if mirror_cap_per_sec > 0.0:
            applied = min(mirror_per_hit, max(0.0, mirror_cap_per_sec - sum(w[1] for w in mirror_window)))
        if applied > 0.0:
            mirror_window.append([t, applied])
            mirror_total += applied

    def kill(u: Unit) -> None:
        nonlocal kills, kill_gold, killed_hp, energy, boss, boss_killed, challenge_killed
        kills += 1
        kill_gold += u.reward
        if u.challenge:
            challenge_killed += 1        # 挑战怪不计入击杀血量比例
        else:
            killed_hp += u.max_hp
        energy = min(1.0, energy + ULT_KILL_CHARGE * ult_energy_mult)   # 大招标杀也充能（先清槽再结算）
        if u in alive:
            alive.remove(u)
        elif u in pending:
            pending.remove(u)
        if u.is_boss:
            boss = None
            boss_killed = True
        elif u.splitter:
            mini_hp = u.base_hp * SPLITTER_MINI_HP_SHARE
            for _ in range(SPLITTER_MINI_COUNT):
                m = Unit(mini_hp, u.reward * SPLITTER_MINI_REWARD_MULT, base_hp=u.base_hp)
                alive.insert(0, m)      # 在分裂怪倒下的位置出生 → 离英雄最近

    def strike(u: Unit, dmg: float, from_projectile: bool) -> None:
        nonlocal projectile_damage, ult_damage, hp_removed
        if u.hp <= 0.0:
            return                     # 目标已死：已经出手的弹道作废（客户端弹道自毁）
        removed = min(u.hp, dmg)       # 实际打掉的血（溢出不算贡献）
        if not u.challenge:            # 大招占比的诊断账本只记定额的怪：挑战怪是奖励目标，不算进分母
            hp_removed += removed
            if not from_projectile:    # 非弹道命中 = 大招
                ult_damage += removed
        u.hp -= dmg
        if from_projectile:
            projectile_damage += dmg
            mirror_hit()                # 弹道真正命中才算（目标已死的弹道不触发镜面）
        if u.hp <= 0.0:
            kill(u)

    def volley() -> None:
        main = alive[0]
        # 多重射是纯 AoE（2026-12-13）：主弹打主目标，每根额外弹打一个**别的**普通怪，一只怪最多吃一根；
        # 没有别的敌人就不多发——单体伤害不随弹数增加（此前邻居不够时叠回主目标，满配 19 根弹全打一只怪）。
        # 客户端 Projectile.plan_volley：主目标 320px 内的其它普通怪、离主目标近者优先；这里没有空间模型，
        # 按入射程顺序取排在主目标后面的怪当邻居，是空间关系的近似。
        # 挑战怪只在射程内没有普通怪时才当主目标挨打（见 simulate_wave 注释）。
        others = [u for u in alive[1:] if not u.challenge][:n_proj - 1]
        strike(main, per_proj, True)
        for u in others:
            strike(u, extra_dmg, True)

    def cast_ult() -> None:
        nonlocal casts, energy
        energy = 0.0
        casts += 1
        for u in alive + pending:      # 只打"当时在场"的敌人
            if u.is_boss:
                # Boss 固定扣最大生命的 ULT_BOSS_CAP：上限就是上限，不吃普通怪的 18% 保底。
                # 2026-12-06 修正：原写法 clampf(单发×8, 18%, 15%) 下限高于上限——Godot clampf 先判下限，
                # 单发×8 不到 18% 的弱构筑反而吃 18%，够到的强构筑只有 15%（越强打得越少）。
                strike(u, u.max_hp * ULT_BOSS_CAP, False)
            else:
                strike(u, _clampf(ult_hit, u.max_hp * ULT_PER_ENEMY_FLOOR, u.max_hp * ULT_PER_ENEMY_CAP), False)

    t = 0.0
    spawn_idx = 0
    fire_frames = 0
    cleared = False
    clear_time = duration
    base_clear_time = 0.0          # 定额清完的时刻；之后场上只剩挑战怪

    def challenge_go() -> bool:
        """玩家什么时候按下「开启挑战」（见 simulate_wave 的 challenge_mode）。"""
        return challenge_mode == "immediate" and t + _EPS >= FIRST_SPAWN_DELAY

    def field_empty() -> bool:
        return spawn_idx >= count and not pending and not alive and boss is None

    def base_empty() -> bool:
        return spawn_idx >= count and boss is None and all(u.challenge for u in alive + pending)

    while True:
        # 到点刷怪（计时器逐次重启 → 落在首个 ≥ 出生时刻的步首）
        while spawn_idx < count and t + _EPS >= FIRST_SPAWN_DELAY + spawn_idx * interval:
            ready = FIRST_SPAWN_DELAY + spawn_idx * interval + ENGAGE_DELAY
            if has_boss and spawn_idx == 0:
                boss = Unit(boss_hp, boss_reward, ready, is_boss=True)
                pending.append(boss)
            else:
                j = spawn_idx - (1 if has_boss else 0)
                is_split = split_flags[j]
                hp = unit_hp * (SPLITTER_HP_MULT if is_split else 1.0)
                pending.append(Unit(hp, reward, ready, splitter=is_split, base_hp=unit_hp))
            spawn_idx += 1
        # 进射程：普通怪按入场先后，Boss 垫底（最慢，总是最后被最近优先选中）
        due = [u for u in pending if u.ready_at <= t + _EPS]
        if due:
            pending = [u for u in pending if u.ready_at > t + _EPS]
            alive.extend(sorted(due, key=lambda u: (u.challenge, u.is_boss, u.ready_at)))
            if challenge_count:
                alive.sort(key=lambda u: u.challenge)     # 稳定排序：后到的普通怪照样排在挑战怪前面
        peak = max(peak, len(alive) + len(pending) + (1 if boss else 0))

        # 玩家按下挑战：预告之后挑战怪入场，排在所有普通怪后面挨打
        if challenge_count and not challenge_started and challenge_go():
            challenge_started = True
            for _ in range(challenge_count):
                pending.append(Unit(challenge_hp, 0.0, t + CHALLENGE_TELEGRAPH + ENGAGE_DELAY, challenge=True))

        if field_empty():
            cleared, clear_time = True, t
            break
        if t + _EPS >= duration:
            break                    # 计时器归零：残怪留给下一波
        step_end = min(t + dt, duration)

        # 大招充能（只在波内、满槽即停）→ 满了按策略放；大招禁制：获取倍率一并乘被动与受击充能
        if charge and energy < 1.0:
            energy = min(1.0, energy + ult_energy_mult
                         * (dt / ult_full_time + dt * hero_hit_rate * ULT_HIT_CHARGE))
        if use_ult and energy >= 1.0 - _EPS:
            # 场上普通怪够数才放：定额清完后只剩挑战怪时先攒着留给下一波，
            # 到最后 ULT_ENDGAME 秒才砸到挑战怪上（保奖励）。没有挑战怪时与原先的规则完全一样。
            n_regular = sum(1 for u in alive + pending if not u.challenge)
            n_any = len(alive) + len(pending)
            if (boss is not None or n_regular >= ULT_CAST_MIN_UNITS
                    or (n_any > 0 and duration - t <= ULT_ENDGAME)):
                cast_ult()
        # 平A：有目标才攒计时；发完归零（帧网格）
        if alive:
            fire_frames += frames_per_step
            while alive and fire_frames * FRAME >= period - FRAME * 0.5:
                fire_frames = 0
                volley()
        # Boss 召唤 / 回春之核
        if boss is not None:
            summon_cd -= dt
            while summon_cd <= _EPS:
                summon_cd += BOSS_SUMMON_INTERVAL
                for _ in range(BOSS_SUMMON_COUNT):
                    m = Unit(boss.max_hp * BOSS_MINION_HP_SHARE, BOSS_MINION_REWARD, t + ENGAGE_DELAY)
                    pending.append(m)
            if boss_regen_pct_per_5s > 0.0:
                regen_acc += dt
                if regen_acc >= 5.0 - _EPS:
                    regen_acc -= 5.0
                    gained = min(boss.max_hp - boss.hp, boss.max_hp * boss_regen_pct_per_5s)
                    boss.hp += gained

        if field_empty():
            cleared, clear_time = True, step_end
            break
        if challenge_count and base_clear_time == 0.0 and base_empty():
            base_clear_time = step_end
        challenge_unit_time += (step_end - t) * sum(1 for u in alive if u.challenge)
        t = step_end

    remaining = alive + pending + ([boss] if boss else [])
    # 超时没杀完的挑战怪逃跑：不留在场上、不带进下一波、不计入残怪
    leftover = [] if cleared else [u for u in remaining if not u.challenge]
    base_cleared = cleared or (spawn_idx >= count and boss is None and all(u.challenge for u in remaining))
    if cleared or not base_cleared:
        base_clear_time = clear_time
    return WaveOutcome(
        cleared=cleared,
        clear_time=clear_time,
        kills=kills,
        kill_gold=kill_gold,
        boss_killed=boss_killed,
        killed_ratio=wave_killed_ratio(killed_hp, leftover),
        projectile_damage=projectile_damage,
        ult_carry=energy,
        casts=casts,
        peak_alive=peak,
        leftover=leftover,
        mirror_drain_pct=mirror_total,
        ult_damage=ult_damage,
        hp_removed=hp_removed,
        challenge_total=challenge_count,
        challenge_started=challenge_started,
        challenge_killed=challenge_killed,
        challenge_success=challenge_started and challenge_killed == challenge_count,
        challenge_unit_time=challenge_unit_time,
        base_cleared=base_cleared,
        base_clear_time=base_clear_time,
    )
