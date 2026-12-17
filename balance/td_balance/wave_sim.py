"""波内战斗时间步进 — 镜像客户端实际运行的战斗机制（2026-12 对齐轮；2026-12-14 走位与承压按实机规则重写）。

这一层回答机制问题：这一波什么时候清场、击杀了谁（击杀奖励）、大招放了几次、超时还剩谁。
英雄怎么掉血也在这里按实机规则逐拍结算——传入 hero 才模拟，不传只看机制。纯逻辑、确定性、可单测。

场地上每只怪都有平面坐标（房间 2840×1840，GameConst.ROOM_RECT）：出生点、多重射的邻居、奶妈的光环、
敌方弹道打不打得到，都按客户端的空间规则算。英雄默认站桩（kite=False）；kite=True 时按「会躲的玩家」走位
（见 _kite_step）。

客户端对应实现：
  wave_spawner.gd   刷怪时刻表：首只 1.0s，间隔 max(0.3, (时长 − 1 − 2) / 数量)；
                    出生点在房间边缘随机（内缩 60px，见 spawn_point）；
                    Boss 波首只是 Boss（波总血 × boss_share，其余 count−1 只普通怪各 enemy_hp）；
                    行为配比 KIND_MIX 依次判定（前一种没抽中才轮到下一种）；精英波（5/15/25）全是精英、不带行为；
                    分裂怪（血 ×1.15）死后原地裂 2 只 mini（各 30% 基础血、一半奖励、移速 ×1.35、不再分裂）；
                    金币挑战怪：飘在英雄射程 0.7 倍处，每 2.6s 朝英雄扔一枚金币弹
  enemy.gd          移速 普通 120 / 精英 90 / Boss 60，贴身距离 28 / 32 / 36，贴上后各自冷却 1.0s 再打一次；
                    接触伤害 (30 + 5×波次) / 精英 (40 + 5×波次) / Boss (60 + 10×波次)，再乘这一波的 enemy_damage_mult
                    （前 20 波 enemy_damage.early.mult=0.35；第 21 波起 enemy_damage.late.mult_table 逐波放大），Boss 血 <50% 狂暴（移速 ×1.4、伤害 ×1.5）；
                    受击硬直：每 0.4s 最多一次，僵直 0.12s（暴击 0.22s）+ 击退约 10px（暴击 21px、精英 ×0.7），
                    僵直里不移动、不攻击、接触冷却也不走；Boss / 挑战怪 / 不动如山免疫；
                    远程怪停在 330px 外（近于 220px 后撤），每 2.8s 吐弹（接触伤害 ×0.8、480px/s、瞄准发射瞬间英雄的位置）；
                    奶妈停在 70px 外、不攻击，每 3s 给半径 220px 内的其它怪回 8% 最大生命（Boss 也吃）；
                    Boss 出生 6s 后开始召唤，之后每 8s 召 2 只（血 = Boss 最大血 × 2%、伤害 = Boss 的 25%）；
                    每 5s 一轮 8 向弹幕（接触伤害 ×0.35、260px/s）：方向固定每 45° 一发，不瞄准
  projectile.gd     敌方弹道：直线飞行，离英雄中心 40px 内命中，3s 超时消失
  game_manager.gd   大招：充能 dt/满槽时间 + 击杀 +1.5% + 受击 +3%（满槽即停、不溢出）；
                    释放打"当时在场"的所有敌人，每怪 clamp(期望单发 × 8, 血×12%, 血×36%)，Boss 上限 12%；
                    多重射的额外弹打主目标 320px 内的其它普通怪、离主目标近者优先；
                    镜面之甲：每次弹道命中扣最大生命 %，滑动 1 秒窗口内合计封顶；
                    反噬之力：每次接触事件（不管无敌帧）额外扣最大生命 %
  hero.gd           齐射：每 1/攻速 秒一轮，1 发主弹（全额）+ 每根额外弹打一个**别的**敌人（各 ×0.85，
                    一只怪最多吃一根；其它敌人不足时不补主目标——多重射是纯 AoE，单体伤害不随弹数增加）；
                    没有目标时不攒计时
  Hero（本文件）    受伤走全局 0.3s 无敌帧 × (1 − 减伤) × (1 + 受伤倍率)；
                    回血两处都夹在最大生命：击杀回血（圣泉）、每 5s 节拍回复（英雄自带 1% 基线 + 生机核心 +
                    原先给吸血的联动 / 吞噬奖励；2026-12-14 起弹道命中不回血）；
                    诅咒「焚天」和 Boss Debuff 的直接扣血绕过无敌帧与减伤。血量归零 = 这一局结束。
                    kite=True：每 0.1s 在 16 个方向里挑一个——看 0.5s 后离最近的怪有多远（400px 内越远越好，
                    够远就不再跑，留在射程边缘照打），离墙 250px 内扣分，偏向接着走当前方向；周围 700px 内没怪就回到房间中间。
                    这是「会躲的玩家」的替身，不是规则：真人比它更会边躲边打。

近似的几处（都写在这里，别当成规则）：
  受击硬直       僵直时长和击退距离取暴击率上的期望（伤害本身也是期望值）。
  英雄的弹道     客户端飞 1200px/s、到达才结算；这里开火即命中（最多差 0.4s）。
  出生点         客户端随机取边、随机取点（离英雄 <300px 重抽）；这里四条边轮转、边上取确定性的均匀序列。
  节拍回复       客户端每 5s 结算一次，这里按时间摊匀（只在计时上差不到 5 秒）。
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

# ── 场地与走位（game_const.gd / main.tscn / wave_spawner.gd / enemy.gd / hero.gd / projectile.gd）──
ROOM: tuple[float, float, float, float] = (80.0, 80.0, 2920.0, 1920.0)   # GameConst.ROOM_RECT：x0, y0, x1, y1
SPAWN_MARGIN: float = 60.0            # 出生点离房间边缘的内缩
HERO_START: tuple[float, float] = (1500.0, 1000.0)                      # 英雄开局站位（main.tscn，房间正中）
HERO_SPEED: float = 320.0             # 英雄移速（快过所有怪：走位躲得开贴身）
HERO_RANGE: float = 450.0             # 英雄射程
HERO_HIT_DIST: float = 40.0           # 敌方弹道的命中判定：弹心离英雄中心（projectile.HERO_HIT_DIST）
DMG_INTERVAL: float = 0.3             # hero.DMG_INTERVAL：全局无敌帧
SCATTER_RADIUS: float = 320.0         # 多重射额外弹的选靶半径（game_manager.SCATTER_RADIUS）
SPEED_NORMAL: float = 120.0
SPEED_ELITE: float = 90.0
SPEED_BOSS: float = 60.0
SPEED_RANGED: float = 95.0 * 0.8      # 远程怪移速 95，走近时 ×0.8（后撤 ×0.7）
SPEED_HEALER: float = 78.0 * 0.65     # 奶妈移速 78，慢随 ×0.65
SPEED_CHALLENGE: float = 110.0
MINI_SPEED_MULT: float = 1.35
CONTACT_NORMAL: float = 28.0
CONTACT_ELITE: float = 32.0
CONTACT_BOSS: float = 36.0
CONTACT_COOLDOWN: float = 1.0
RANGED_KEEP_MIN: float = 220.0        # 远程怪的风筝区间 [220, 330]
RANGED_KEEP_MAX: float = 330.0
RANGED_FIRE_CD: float = 2.8
RANGED_FIRE_FIRST: float = 1.2
RANGED_PROJ_SPEED: float = 480.0
RANGED_PROJ_DMG_MULT: float = 0.8
HEALER_KEEP: float = CONTACT_NORMAL * 2.5      # 奶妈停在 70px 外
HEAL_RADIUS: float = 220.0
HEAL_CD: float = 3.0
HEAL_FIRST: float = 1.5
HEAL_PCT: float = 0.08                        # 每次给半径内的怪回 8% 最大生命
CHALLENGE_KEEP: float = HERO_RANGE * 0.7      # 315
CHALLENGE_SPAWN_DIST: float = 650.0           # 出生点离英雄 500–800px
CHALLENGE_FIRE_CD: float = 2.6
CHALLENGE_PROJ_SPEED: float = 420.0
CHALLENGE_PROJ_DMG_MULT: float = 0.8
ENEMY_PROJ_LIFE: float = 3.0                  # 敌方弹道超时消失
KNOCKBACK_DECAY: float = 600.0                # px/s²，线性衰减 → 位移 = 初速² / 2a
KNOCKBACK_BASE: float = 110.0                 # ≈10px
KNOCKBACK_CRIT: float = 160.0                 # ≈21px
STUN_BASE: float = 0.12
STUN_CRIT: float = 0.22
STAGGER_CD: float = 0.4                       # 同一只怪两次硬直的最小间隔
# 会躲的玩家（见文件顶部 Hero）
KITE_LOOK: float = 0.5               # 往前看多久
KITE_COMFORT: float = 400.0          # 和最近的怪保持这个距离就不再跑（射程 450 以内）
KITE_THREAT_R: float = 700.0         # 只看这个范围内的怪，至多最近的 24 只
KITE_MAX_THREATS: int = 24
KITE_WALL: float = 250.0             # 离墙这么近开始扣分（每 px 3 分）
_KITE_DIRS: tuple[tuple[float, float], ...] = tuple(
    (math.cos(math.tau * i / 16), math.sin(math.tau * i / 16)) for i in range(16))

# ── 金币挑战怪（wave_spawner.gd）：玩家手动开启，不是每波自动登场 ──
# simulate_wave 的 challenge_mode 是「玩家什么时候按」：
#   immediate  开波就能按的那一拍就按（新手：看到按钮就按）
#   smart      会玩的：开了能打完才开（怎么判断见 simulate_wave）
#   其它值     这一波不按（隔离别的机制时用 "none"）
CHALLENGE_TELEGRAPH: float = 0.7       # 按下到登场的预告（客户端 CHALLENGE_TELEGRAPH）

# ── 行为配比 KIND_MIX：按声明顺序依次判定 ──
#   RANGED w5 起 15%；SPLITTER w8 起 12%（远程没抽中才轮到 → 实际 0.85×12%）；
#   HEALER w12 起 7%（前两种都没抽中 → 实际 0.85×0.88×7%）
KIND_MIX: tuple[tuple[str, int, float], ...] = (
    ("ranged", 5, 0.15),
    ("splitter", 8, 0.12),
    ("healer", 12, 0.07),
)

SPLITTER_HP_MULT: float = 1.15
SPLITTER_MINI_COUNT: int = 2
SPLITTER_MINI_HP_SHARE: float = 0.30
SPLITTER_MINI_REWARD_MULT: float = 0.5

# ── Boss 召唤 / 弹幕 / 狂暴（enemy.gd）──
BOSS_SUMMON_FIRST: float = 6.0
BOSS_SUMMON_INTERVAL: float = 8.0
BOSS_SUMMON_COUNT: int = 2
BOSS_MINION_HP_SHARE: float = 0.02
BOSS_MINION_REWARD: float = 3.0
BOSS_MINION_LEAK_SHARE: float = 0.25
BOSS_BARRAGE_FIRST: float = 4.0
BOSS_BARRAGE_INTERVAL: float = 5.0
BOSS_BARRAGE_COUNT: int = 8
BOSS_BARRAGE_SPEED: float = 260.0
BOSS_BARRAGE_DMG_MULT: float = 0.35
BOSS_PHASE2_HP: float = 0.5               # 血 <50% 狂暴
BOSS_PHASE2_SPEED: float = 1.4
BOSS_PHASE2_LEAK: float = 1.5
BOSS_PHASE2_BARRAGE: float = 0.7          # 弹幕间隔 ×0.7

# ── 大招（game_manager.gd）──
ULT_DMG_MULT: float = 8.0
ULT_PER_ENEMY_FLOOR: float = 0.12     # 普通怪：clamp(单发×8, 血×12%, 血×45%)——2026-12-06 由 18% 下调，见 GDD §11/§14
ULT_PER_ENEMY_CAP: float = 0.36
ULT_BOSS_CAP: float = 0.12            # Boss：固定扣血×12%（2026-12-15 校准：压低大招占比；不吃普通怪保底）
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

HIT_KINDS: tuple[str, ...] = ("contact", "spit", "barrage", "coin")   # 接触 / 远程吐弹 / Boss 弹幕 / 金币弹
_HIT_CONTACT, _HIT_SPIT, _HIT_BARRAGE, _HIT_COIN = range(4)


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


def leak_damage(wave: int, boss: bool = False, elite: bool = False) -> float:
    """接触伤害（enemy.setup）：Boss 60 + 10×波次，精英 40 + 5×波次，其余 30 + 5×波次。"""
    if boss:
        return 60.0 + 10.0 * wave
    return (40.0 if elite else 30.0) + 5.0 * wave


def _van_der_corput(n: int) -> float:
    """底 2 的 van der Corput 序列：1/2, 1/4, 3/4, 1/8, 5/8 …（0 到 1 之间铺得匀）。"""
    v, p = 0.0, 0.5
    while n:
        v += p * (n & 1)
        n >>= 1
        p *= 0.5
    return v


def spawn_point(i: int) -> tuple[float, float]:
    """第 i 只怪的出生点：房间边缘内缩 SPAWN_MARGIN。客户端是随机取一条边、在边上随机取点
    （离英雄 <300px 的重抽）；这里上 / 右 / 下 / 左四条边轮转，边上的位置取 van der Corput 序列。"""
    x0, y0, x1, y1 = ROOM
    u = _van_der_corput(i // 4 + 1)
    return ((x0 + SPAWN_MARGIN + u * (x1 - x0 - 2 * SPAWN_MARGIN), y0 + SPAWN_MARGIN),
            (x1 - SPAWN_MARGIN, y0 + SPAWN_MARGIN + u * (y1 - y0 - 2 * SPAWN_MARGIN)),
            (x0 + SPAWN_MARGIN + u * (x1 - x0 - 2 * SPAWN_MARGIN), y1 - SPAWN_MARGIN),
            (x0 + SPAWN_MARGIN, y0 + SPAWN_MARGIN + u * (y1 - y0 - 2 * SPAWN_MARGIN)))[i % 4]


def wave_killed_ratio(killed_hp: float, leftover: Sequence[Unit]) -> float:
    """本波已击杀血量占「已击杀 + 计时器归零时场上剩余血量」的比例，清场 = 1。
    只给差距诊断用（这波打掉了几成）。2026-12-12 起没有清波奖励，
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


def _bresenham(n: int, share: float) -> list[bool]:
    """n 个位置里均匀铺 round-ish(n × share) 个 True（Bresenham；期望占比、确定性）。"""
    return [math.floor((j + 1) * share) > math.floor(j * share) for j in range(n)]


def _mover(kind: str, elite: bool, speed_mult: float) -> tuple[float, float]:
    """一种怪的 (移速, 停下的距离)。急行之令先于行为特化生效——远程 / 奶妈的移速随后被行为覆盖，吃不到。"""
    if kind == "ranged":
        return SPEED_RANGED, RANGED_KEEP_MAX
    if kind == "healer":
        return SPEED_HEALER, HEALER_KEEP
    if elite:
        return SPEED_ELITE * speed_mult, CONTACT_ELITE
    return SPEED_NORMAL * speed_mult, CONTACT_NORMAL


def _segment_hits(x0: float, y0: float, x1: float, y1: float, hx: float, hy: float, r: float) -> bool:
    """这一拍弹道走过的线段有没有穿进以 (hx, hy) 为圆心、半径 r 的圆（客户端逐帧判「离英雄 ≤40px」）。"""
    dx, dy = x1 - x0, y1 - y0
    seg2 = dx * dx + dy * dy
    t = 0.0 if seg2 <= 0.0 else min(1.0, max(0.0, ((hx - x0) * dx + (hy - y0) * dy) / seg2))
    px, py = x0 + t * dx - hx, y0 + t * dy - hy
    return px * px + py * py <= r * r


class Unit:
    """场上的一只敌人。(x, y) = 房间坐标；d = 到英雄的距离（每拍重算）；speed / stop = 移速和停下的距离
    （贴身距离，或远程 / 奶妈 / 挑战怪的保持距离）。"""

    __slots__ = ("hp", "max_hp", "reward", "is_boss", "splitter", "base_hp", "challenge",
                 "kind", "x", "y", "d", "speed", "stop", "elite", "leak", "phase2",
                 "stun_left", "stagger_left", "contact_left", "fire_left", "summon_left", "regen_left",
                 "aura_left", "fire_seq")

    def __init__(self, hp: float, reward: float, is_boss: bool = False, splitter: bool = False,
                 base_hp: float = 0.0, challenge: bool = False, *,
                 kind: str = "chaser", x: float = HERO_START[0] + HERO_RANGE, y: float = HERO_START[1],
                 speed: float = SPEED_NORMAL, stop: float = CONTACT_NORMAL, elite: bool = False, leak: float = 0.0,
                 d: float | None = None):
        self.hp = hp
        self.max_hp = hp
        self.reward = reward
        self.is_boss = is_boss
        self.splitter = splitter
        self.base_hp = base_hp
        self.challenge = challenge      # 金币挑战怪：不掉金币；超时没杀完会逃跑
        self.kind = kind                # "chaser" / "ranged" / "healer"（分裂怪、mini、精英、Boss 召唤物都是 chaser）
        self.x = x
        self.y = y
        self.d = HERO_RANGE if d is None else d   # 到英雄的距离（进模拟后每拍重算；手搓的怪默认刚进射程）
        self.speed = speed
        self.stop = stop
        self.elite = elite
        self.leak = leak                # 接触伤害（远程 / 挑战怪不贴身，这个数是它们弹道伤害的基数）
        self.phase2 = False
        self.stun_left = 0.0            # 僵直剩余：不移动、不攻击、接触冷却不走
        self.stagger_left = 0.0         # 硬直内置冷却剩余
        self.contact_left = 0.0         # 接触冷却剩余（0 = 贴上就打）
        self.fire_left = RANGED_FIRE_FIRST
        self.summon_left = BOSS_SUMMON_FIRST
        self.regen_left = 5.0
        self.aura_left = HEAL_FIRST     # 奶妈光环：首次 1.5s 后，之后每 3s
        self.fire_seq = 0

    @property
    def can_touch(self) -> bool:
        """会不会贴身打英雄（奶妈和挑战怪只做自己的事）。"""
        return self.kind == "chaser" and not self.challenge

    def copy(self) -> "Unit":
        """一份同样的怪（逐拍模拟会直接改 Unit 的血量和走位状态：跨波残怪每次都拿副本）。"""
        u = Unit.__new__(Unit)
        for name in Unit.__slots__:
            setattr(u, name, getattr(self, name))
        return u


@dataclass
class Hero:
    """英雄（规则见文件顶部）。不传给 simulate_wave = 这一波不模拟英雄，只看机制。
    kite=False 站桩不躲（掉血上限）；kite=True 按「会躲的玩家」走位。"""
    hp: float
    max_hp: float
    damage_reduction: float = 0.0
    dmg_taken_mult: float = 0.0
    healing_mult: float = 1.0           # 禁疗之印：所有回血 ×it
    regen_per_5s: float = 0.0           # 节拍回复（run_sim 传进来的已含英雄自带的基线；这里手搓的 Hero 默认没有）
    heal_on_kill_pct: float = 0.0       # 圣泉
    lifesteal_pct: float = 0.0          # 精炼「嗜血」：造成伤害转生命
    lifesteal_cap_pct_per_sec: float = 0.0   # 精炼：每秒吸血上限（占 max_hp 比例）
    dodge_chance: float = 0.0           # 精炼「幻步」：闪避占比（模拟按期望减伤）
    hp_loss_per_5s: float = 0.0         # 诅咒「焚天」
    contact_loss_pct: float = 0.0       # Boss Debuff「反噬之力」：每次接触事件扣最大生命 %
    kite: bool = False


class _HeroTrack:
    """一波里英雄血量的账本。"""

    __slots__ = ("hp", "max_hp", "mitigation", "regen", "heal_on_kill",
                 "hp_loss", "contact_loss", "vulnerable_until", "min_hp", "damage", "healed", "hits",
                 "lifesteal_pct", "lifesteal_cap", "healing_mult", "ls_window")

    def __init__(self, hero: Hero):
        self.hp = hero.hp
        self.max_hp = hero.max_hp
        dodge_mult = max(0.0, 1.0 - min(0.75, hero.dodge_chance))
        self.mitigation = (1.0 - hero.damage_reduction) * (1.0 + hero.dmg_taken_mult) * dodge_mult
        self.regen = hero.max_hp * hero.regen_per_5s * hero.healing_mult / 5.0
        self.heal_on_kill = hero.max_hp * hero.heal_on_kill_pct * hero.healing_mult
        self.lifesteal_pct = hero.lifesteal_pct
        self.lifesteal_cap = hero.max_hp * hero.lifesteal_cap_pct_per_sec
        self.healing_mult = hero.healing_mult
        self.ls_window = []
        self.hp_loss = hero.max_hp * hero.hp_loss_per_5s / 5.0
        self.contact_loss = hero.max_hp * hero.contact_loss_pct
        self.vulnerable_until = 0.0
        self.min_hp = hero.hp
        self.damage = 0.0
        self.healed = 0.0
        self.hits = [0, 0, 0, 0]

    def hit(self, dmg: float, kind: int, t: float) -> bool:
        """Hero.take_damage：无敌帧内不受伤；受伤后进 0.3s 无敌。返回这一下有没有落到英雄身上。"""
        if t < self.vulnerable_until - _EPS:
            return False
        lost = dmg * self.mitigation
        self.hp -= lost
        self.damage += lost
        self.hits[kind] += 1
        self.vulnerable_until = t + DMG_INTERVAL
        return True

    def raw(self, amount: float) -> None:
        """Hero.apply_raw_damage：绕过无敌帧与减伤（反噬之力 / 镜面之甲 / 焚天）。"""
        self.hp -= amount

    def heal(self, amount: float) -> None:
        """Hero.heal：上限 = 最大生命。"""
        if amount <= 0.0:
            return
        added = min(amount, self.max_hp - self.hp)
        if added > 0.0:
            self.hp += added
            self.healed += added

    def lifesteal(self, damage: float, t: float) -> None:
        """精炼「嗜血」：按实际打掉的血回血；1 秒滑动窗口不超过最大生命×cap。"""
        if self.lifesteal_pct <= 0.0 or damage <= 0.0 or self.lifesteal_cap <= 0.0:
            return
        while self.ls_window and t - self.ls_window[0][0] >= 1.0:
            self.ls_window.pop(0)
        spent = sum(x[1] for x in self.ls_window)
        budget = max(0.0, self.lifesteal_cap - spent)
        if budget <= 0.0:
            return
        raw = min(damage * self.lifesteal_pct, budget)
        if raw > 0.0:
            self.ls_window.append([t, raw])
            self.heal(raw * self.healing_mult)

    def track(self) -> None:
        if self.hp < self.min_hp:
            self.min_hp = self.hp

    @property
    def dead(self) -> bool:
        return self.hp <= 0.0


@dataclass
class WaveOutcome:
    """一波的机制结果。kill_gold 是额度（不含每击杀词条、不乘收入结算）。
    hero_* 是英雄这一波的血量账（没模拟英雄 = None / 0）。"""
    cleared: bool
    clear_time: float              # 清完的时刻；超时 = 时长
    kills: int
    kill_gold: float
    boss_killed: bool
    killed_ratio: float            # 已击杀血量 /（已击杀 + 这一波结束时场上剩余血量）；清场 = 1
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
    challenge_unit_time: float = 0.0    # 挑战怪在射程里的「只·秒」合计
    base_cleared: bool = True      # 本波定额的怪清完（挑战怪不算；没杀完的到超时会逃跑，不算残怪）
    base_clear_time: float = 0.0   # 定额清完的时刻（没清完 = 整波时长）
    hero_hp: float | None = None          # 波末英雄血量
    hero_min_hp: float | None = None      # 这一波的英雄最低血量
    hero_dead: bool = False               # 英雄在这一波血量归零
    hero_dead_at: float | None = None     # 归零的时刻
    hero_damage: float = 0.0              # 无敌帧放行、减伤之后实际扣掉的血（不含直接扣血）
    hero_heal: float = 0.0                # 回血实际加上的血（夹过上限）
    hero_hits: tuple[int, ...] = (0, 0, 0, 0)   # 按 HIT_KINDS：接触 / 远程吐弹 / Boss 弹幕 / 金币弹 落到英雄身上的次数
    contact_events: int = 0               # 怪贴上来打的次数（不管无敌帧；反噬之力按它扣）
    contact_peak: int = 0                 # 同时贴在接触距离里的怪数峰值


def simulate_wave(count: int, unit_hp: float, reward: float, duration: float, **kw) -> WaveOutcome:
    """一波的机制结果，参数见 _simulate_wave。challenge_mode="smart" 在这里分流：

    会玩的 = 开了能打完才开。挑战怪排在所有定额怪后面挨打，开不开不影响定额怪的节奏，
    所以「开波就开」试跑一遍的结果就是真开的结果：打完了 = 这波开了（直接用试跑结果）；
    打不完 = 这波不开，不白挨金币弹，按没有挑战重跑。等价于对「这波来不来得及」判断零失误，
    是会玩的画像的上界（真人会看走眼，实际落在它和「开波就按」之间）。
    """
    if kw.get("challenge_mode") == "smart" and kw.get("challenge_count"):
        fresh = lambda: [u.copy() for u in kw.get("carry", ())]      # 调用方手里的原件不动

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
                   boss_hp: float = 0.0, boss_reward: float = 8.0,
                   splitter_share: float = 0.0, ranged_share: float = 0.0, healer_share: float = 0.0,
                   boss_regen_pct_per_5s: float = 0.0,
                   wave: int = 0, elite: bool = False, crit: float = 0.0,
                   energy: float = 0.0, ult_full_time: float = 30.0,
                   use_ult: bool = True, charge: bool = True,
                   mirror_per_hit: float = 0.0, mirror_cap_per_sec: float = 0.0,
                   ult_energy_mult: float = 1.0,
                   speed_mult: float = 1.0, immune_cc: bool = False, damage_mult: float = 1.0,
                   hero: Hero | None = None, boss_kill_ends_wave: bool = False,
                   carry: Sequence[Unit] = (), dt: float = WAVE_DT, intermission: bool = False,
                   challenge_count: int = 0, challenge_hp: float = 0.0,
                   challenge_mode: str = "immediate", trace: list | None = None) -> WaveOutcome:
    """按时间步进跑完一波（count=0 且不充能不放招 = 波间 1.5s 间歇：英雄继续打残怪、残怪继续打英雄）。

    dps/hit/attack_speed/projectiles：英雄齐射。hit = expected_hit_dmg（大招基数、每发伤害的基准）；
    dps 是含宠物与各种乘区的名义总输出（满场：每根额外弹都有别的目标可打），按比例缩放每发。
    齐射总伤害按"主弹全额 + 额外弹 ×0.85"分摊；敌人比弹数少时只发得出那么几根，实际输出低于 dps。
    crit：英雄暴击率——只用来取受击硬直（僵直时长、击退距离）的期望。
    wave / elite：接触伤害的基数（leak_damage）；精英波的普通怪全是精英（移速 90、贴身 32）。
    speed_mult / immune_cc：Boss Debuff 急行之令 / 不动如山。
    damage_mult：这一波敌人伤害的额外倍率（curves.enemy_damage_mult，第 21 波起逐波放大）——贴身、远程吐弹、
    Boss 弹幕、召唤物、金币弹都按各自的接触伤害折算，所以乘在 leak_damage 上。
    mirror_per_hit / mirror_cap_per_sec：镜面之甲——每次弹道命中扣最大生命 per_hit，滑动
    MIRROR_WINDOW 秒内合计不超过 cap（cap ≤ 0 = 不设上限）；大招不算命中。
    ult_energy_mult：大招能量获取倍率（被动 / 受击 / 击杀充能一并乘）。
    hero：英雄（见 Hero）；不传 = 不模拟英雄。boss_kill_ends_wave：主线最后一波——杀掉 Boss 这一波立刻结束，
    剩下的怪散场（不给奖励），见 GDD §14.18。intermission：波间间歇——没有大招被动充能，也没有每 5s 的节拍回复。
    challenge_count / challenge_hp / challenge_mode：金币挑战怪（客户端 wave_spawner / enemy.gd 同口径，2026-12-12）——
    玩家手动开启后才登场（CHALLENGE_TELEGRAPH 秒预告），自己不掉金币，会朝英雄扔金币弹；
    计时结束前全部击杀 = 挑战达成，超时没杀完的逃跑（不留在场上、不带进下一波）。它是「补刀型」：
    普通怪优先，只有射程内没有普通怪时才挨打，所以正常清波的结果和不加挑战怪时一样。
    challenge_mode 是「玩家什么时候按」（见文件顶部常量；"smart" 由 simulate_wave 分流，这里只会收到
    immediate / 不按）：没开 = 挑战怪不在场上，普通怪清完波次照常结束（既不达成也不失败）。
    base_cleared：定额的怪清完（挑战怪可能还在）。
    trace：传一个 list 进来，每一拍追加 (时刻, 英雄血量, 射程内怪数, 贴身怪数, 还没进射程的怪数, 累计开火轮数)——校准对数用。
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
    # 行为按 Bresenham 均匀铺在普通怪里（各自的期望只数，确定性）；同一只怪撞上几种时按客户端的判定顺序：
    # 远程 > 分裂 > 奶妈。精英波不带行为。
    n_normal = count - (1 if has_boss else 0)
    ranged_flags = _bresenham(n_normal, ranged_share)
    split_flags = _bresenham(n_normal, splitter_share)
    healer_flags = _bresenham(n_normal, healer_share)
    kind_flags = ["chaser" if elite else
                  "ranged" if ranged_flags[j] else "splitter" if split_flags[j] else
                  "healer" if healer_flags[j] else "chaser" for j in range(n_normal)]
    # 受击硬直取暴击率上的期望
    crit_rate = min(1.0, max(0.0, crit))
    stun_hit = STUN_BASE + (STUN_CRIT - STUN_BASE) * crit_rate
    kb_hit = (KNOCKBACK_BASE ** 2 + (KNOCKBACK_CRIT ** 2 - KNOCKBACK_BASE ** 2) * crit_rate) / (2.0 * KNOCKBACK_DECAY)

    alive: list[Unit] = []      # 已入射程的怪，按到英雄的距离由近到远（= 最近优先），挑战怪垫底
    pending: list[Unit] = []    # 已出生、还没进射程（大招打得到，平A打不到）
    hx, hy = HERO_START         # 英雄站位：每波从房间正中开始
    for u in carry:             # 上一波超时残留：开局就在场上（走近了一半的照自己的位置接着走）
        u.d = math.hypot(hx - u.x, hy - u.y)
        (alive if u.d <= HERO_RANGE else pending).append(u)

    kills = 0
    kill_gold = 0.0
    projectile_damage = 0.0
    challenge_killed = 0
    challenge_started = False   # 玩家按下之前，这一波的挑战怪不在场上
    challenge_unit_time = 0.0
    casts = 0
    boss_killed = False
    boss_win = False            # 主线最后一波杀掉了 Boss：这一波立刻结束
    killed_hp = 0.0             # 定额的怪打掉的血量（击杀比例 = 已打掉 /（已打掉 + 还剩））
    peak = len(alive) + len(pending)
    mirror_total = 0.0
    ult_damage = 0.0                   # 大招实际打掉的血量（见 WaveOutcome）
    hp_removed = 0.0
    contact_events = 0
    contact_peak = 0
    volleys = 0                     # 开过多少轮齐射（trace 用）
    mirror_window: list[list[float]] = []    # [[命中时刻, 已扣], …]：最近 MIRROR_WINDOW 秒内的镜面扣除
    shots: list[list] = []                   # 敌方在途弹道：[x, y, vx, vy, 伤害, HIT_KINDS 下标, 剩余寿命]
    kite_dir = (0.0, 0.0)
    hr = _HeroTrack(hero) if hero is not None else None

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
            if hr is not None:
                hr.raw(hr.max_hp * applied)

    def kill(u: Unit) -> None:
        nonlocal kills, kill_gold, killed_hp, energy, boss_killed, boss_win, challenge_killed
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
        if hr is not None and hr.heal_on_kill > 0.0:
            hr.heal(hr.heal_on_kill)     # 圣泉：击杀回血
        if u.is_boss:
            boss_killed = True
            boss_win = boss_kill_ends_wave
        elif u.splitter:
            mini_hp = u.base_hp * SPLITTER_MINI_HP_SHARE
            for i in range(SPLITTER_MINI_COUNT):      # 原地出生（左右错开 28px），更快（移速 ×1.35）
                m = Unit(mini_hp, u.reward * SPLITTER_MINI_REWARD_MULT, base_hp=u.base_hp,
                         x=u.x + (28.0 if i == 0 else -28.0), y=u.y + 12.0, d=u.d,
                         speed=u.speed * MINI_SPEED_MULT, stop=u.stop, leak=u.leak)
                alive.insert(0, m)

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
            if hr is not None and hr.lifesteal_pct > 0.0:
                hr.lifesteal(removed, t)   # 精炼「嗜血」：按实际打掉的血回血（有每秒上限）
            mirror_hit()               # 旧吸血 2026-12-14 删除；现在只有精炼「嗜血」能回血
        if u.is_boss and not u.phase2 and u.hp < u.max_hp * BOSS_PHASE2_HP:
            u.phase2 = True            # 狂暴：移速 ×1.4、接触伤害 ×1.5（弹幕间隔在下一发时收短）
            u.speed *= BOSS_PHASE2_SPEED
            u.leak *= BOSS_PHASE2_LEAK
        if u.hp <= 0.0:
            kill(u)                    # 死了的怪不吃硬直
            return
        if (from_projectile and not u.is_boss and not u.challenge and not immune_cc
                and u.stagger_left <= 0.0):
            # 受击硬直 + 击退（enemy.take_damage_from）：从发射点（英雄）方向往外推，僵直里不走、不打
            u.stagger_left = STAGGER_CD
            u.stun_left = stun_hit
            kb = kb_hit * (0.7 if u.elite else 1.0)
            if u.d > 1e-6:
                u.x += (u.x - hx) / u.d * kb
                u.y += (u.y - hy) / u.d * kb
            u.d += kb

    def volley() -> None:
        nonlocal volleys
        main = alive[0]
        # 多重射是纯 AoE（2026-12-13）：主弹打主目标，每根额外弹打一个**别的**普通怪，一只怪最多吃一根；
        # 没有别的敌人就不多发——单体伤害不随弹数增加（此前邻居不够时叠回主目标，满配 19 根弹全打一只怪）。
        # 邻居（客户端 Projectile.pick_scatter_targets）：主目标 SCATTER_RADIUS 内的其它普通怪，离主目标近者优先。
        # 挑战怪只在射程内没有普通怪时才当主目标挨打（见 simulate_wave 注释）。
        others = []
        for u in alive[1:]:
            if not u.challenge:
                dx, dy = u.x - main.x, u.y - main.y
                dd = dx * dx + dy * dy
                if dd <= SCATTER_RADIUS * SCATTER_RADIUS:
                    others.append((dd, u))
        others.sort(key=lambda o: o[0])
        volleys += 1
        strike(main, per_proj, True)
        for _, u in others[:n_proj - 1]:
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

    def spit(x: float, y: float, speed: float, dmg: float, kind: int, angle: float | None = None) -> None:
        """敌方直线弹道：朝英雄现在的位置（angle 给定 = 固定方向，Boss 弹幕用）。没模拟英雄就不记在途弹。"""
        if hr is None:
            return
        if angle is None:
            angle = math.atan2(hy - y, hx - x)
        shots.append([x, y, math.cos(angle) * speed, math.sin(angle) * speed, dmg, kind, ENEMY_PROJ_LIFE])

    def advance(u: Unit, step: float) -> None:
        """enemy._process 的一拍：硬直冷却 → 僵直（不走、不打、接触冷却不走）→ 移动 / 行为 → 接触。"""
        nonlocal contact_events
        if u.stagger_left > 0.0:
            u.stagger_left -= step
        if u.stun_left > 0.0:
            u.stun_left -= step
            return
        d = u.d
        if d <= 1e-6:                  # 和英雄重叠：任意方向挪开一个身位再算
            u.x += 1.0
            d = u.d = 1.0

        def walk(closer: bool, speed: float) -> None:
            """沿着到英雄的直线走一步。靠近时最多走到停下的距离；走一步距离正好变 ± 那么多。"""
            adv = speed * step
            if closer:
                adv = min(adv, d - u.stop)
            else:
                adv = min(adv, 500.0)
            if adv <= 0.0:
                return
            s = adv if closer else -adv
            u.x -= (u.x - hx) / d * s
            u.y -= (u.y - hy) / d * s
            u.d = d - s

        if u.is_boss:
            if d > u.stop:
                walk(True, u.speed)
            u.summon_left -= step
            while u.summon_left <= _EPS:
                u.summon_left += BOSS_SUMMON_INTERVAL
                for i in range(BOSS_SUMMON_COUNT):      # 出生在 Boss 身边 ±60px
                    pending.append(Unit(u.max_hp * BOSS_MINION_HP_SHARE, BOSS_MINION_REWARD,
                                        x=u.x + (60.0 if i == 0 else -60.0), y=u.y, d=u.d,
                                        stop=CONTACT_NORMAL, leak=u.leak * BOSS_MINION_LEAK_SHARE))
            if boss_regen_pct_per_5s > 0.0:
                u.regen_left -= step
                if u.regen_left <= _EPS:
                    u.regen_left += 5.0
                    u.hp += min(u.max_hp - u.hp, u.max_hp * boss_regen_pct_per_5s)
            u.fire_left -= step
            while u.fire_left <= _EPS:
                u.fire_left += BOSS_BARRAGE_INTERVAL * (BOSS_PHASE2_BARRAGE if u.phase2 else 1.0)
                for i in range(BOSS_BARRAGE_COUNT):     # 8 条固定方向（每 45°），不瞄准
                    spit(u.x, u.y, BOSS_BARRAGE_SPEED, u.leak * BOSS_BARRAGE_DMG_MULT, _HIT_BARRAGE,
                         math.tau * i / BOSS_BARRAGE_COUNT)
        elif u.kind == "ranged":
            if d > RANGED_KEEP_MAX:
                walk(True, u.speed)
            elif d < RANGED_KEEP_MIN:
                walk(False, 95.0 * 0.7)
            u.fire_left -= step
            if u.fire_left <= 0.0 and u.d <= RANGED_KEEP_MAX + 60.0:
                u.fire_left = RANGED_FIRE_CD
                spit(u.x, u.y, RANGED_PROJ_SPEED, u.leak * RANGED_PROJ_DMG_MULT, _HIT_SPIT)
        elif u.kind == "healer":
            if d > u.stop:
                walk(True, u.speed)
            u.aura_left -= step
            if u.aura_left <= _EPS:
                u.aura_left += HEAL_CD
                for o in alive + pending:      # 半径内的其它怪回 8% 最大生命（挑战怪不吃）
                    if o is u or o.challenge:
                        continue
                    dx, dy = o.x - u.x, o.y - u.y
                    if dx * dx + dy * dy <= HEAL_RADIUS * HEAL_RADIUS:
                        o.hp = min(o.max_hp, o.hp + o.max_hp * HEAL_PCT)
        elif u.challenge:
            if d > CHALLENGE_KEEP:
                walk(True, u.speed)
            elif d < CHALLENGE_KEEP * 0.75:
                walk(False, u.speed * 0.6)
            u.fire_left -= step
            if u.fire_left <= 0.0 and u.d <= CHALLENGE_KEEP * 1.3:
                u.fire_left = CHALLENGE_FIRE_CD
                spit(u.x, u.y, CHALLENGE_PROJ_SPEED, u.leak * CHALLENGE_PROJ_DMG_MULT, _HIT_COIN)
        elif d > u.stop:
            walk(True, u.speed)
        # 接触英雄：造成伤害 + 进冷却（HEALER 不近身输出；挑战怪只扔弹）
        if u.contact_left > 0.0:
            u.contact_left -= step
        if u.can_touch and u.d <= u.stop and u.contact_left <= 0.0:
            u.contact_left = CONTACT_COOLDOWN
            contact_events += 1
            if hr is not None:
                # game_manager._on_enemy_reached_hero：受击（无敌帧 + 减伤）+3% 大招充能，反噬之力绕过无敌帧
                if hr.hit(u.leak, _HIT_CONTACT, t):
                    energy_gained(ULT_HIT_CHARGE)
                hr.raw(hr.contact_loss)

    def kite_step(step: float) -> None:
        """会躲的玩家走一拍（规则见文件顶部 Hero）：非局部变量 hx / hy / kite_dir。"""
        nonlocal hx, hy, kite_dir
        threats = []
        for u in alive + pending:
            dist = u.d
            if dist > KITE_THREAT_R:
                continue
            dd = max(dist, 1.0)
            adv = min(u.speed * KITE_LOOK, dist)       # 0.5s 后这只怪大概走到哪（照它自己的移速朝英雄走）
            threats.append((dist, u.x + (hx - u.x) / dd * adv, u.y + (hy - u.y) / dd * adv))
        x0, y0, x1, y1 = ROOM
        if not threats:                                # 周围没怪：回到房间中间
            cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
            dist = math.hypot(cx - hx, cy - hy)
            kite_dir = ((cx - hx) / dist, (cy - hy) / dist) if dist > 300.0 else (0.0, 0.0)
        else:
            threats.sort()
            del threats[KITE_MAX_THREATS:]
            best, best_score = (0.0, 0.0), -1.0e9
            for cx, cy in _KITE_DIRS:
                px, py = hx + cx * HERO_SPEED * KITE_LOOK, hy + cy * HERO_SPEED * KITE_LOOK
                wall_d = min(px - x0, x1 - px, py - y0, y1 - py)
                danger = KITE_COMFORT
                for _, tx, ty in threats:
                    dd = math.hypot(px - tx, py - ty)
                    if dd < danger:
                        danger = dd
                score = danger - max(0.0, KITE_WALL - wall_d) * 3.0
                if cx * kite_dir[0] + cy * kite_dir[1] > 0.9:
                    score += 30.0                       # 偏向接着走当前方向
                if score > best_score:
                    best_score, best = score, (cx, cy)
            kite_dir = best
        if kite_dir != (0.0, 0.0):
            hx = min(max(hx + kite_dir[0] * HERO_SPEED * step, x0), x1)
            hy = min(max(hy + kite_dir[1] * HERO_SPEED * step, y0), y1)

    ult_gain = ult_energy_mult          # 大招禁制：被动 / 受击 / 击杀充能一并乘

    def energy_gained(amount: float) -> None:
        nonlocal energy
        energy = min(1.0, energy + amount * ult_gain)

    t = 0.0
    spawn_idx = 0
    fire_frames = 0
    cleared = False
    clear_time = duration
    base_clear_time = 0.0          # 定额清完的时刻；之后场上只剩挑战怪
    hero_dead = False
    challenge_at: float | None = None     # 预告结束、挑战怪登场的时刻（None = 没有在预告的挑战）

    def challenge_go() -> bool:
        """玩家什么时候按下「开启挑战」（见 simulate_wave 的 challenge_mode）。"""
        return challenge_mode == "immediate" and t + _EPS >= FIRST_SPAWN_DELAY

    def field_empty() -> bool:
        # 预告还没结束时不算清场（客户端 _challenge_pending：否则压着清场瞬间开的挑战会落到下一波）
        return spawn_idx >= count and not pending and not alive and challenge_at is None

    def base_empty() -> bool:
        return spawn_idx >= count and all(u.challenge for u in alive + pending)

    while True:
        # 到点刷怪（计时器逐次重启 → 落在首个 ≥ 出生时刻的步首）
        while spawn_idx < count and t + _EPS >= FIRST_SPAWN_DELAY + spawn_idx * interval:
            x, y = spawn_point(spawn_idx)
            if has_boss and spawn_idx == 0:
                boss = Unit(boss_hp, boss_reward, is_boss=True, x=x, y=y, speed=SPEED_BOSS * speed_mult,
                            stop=CONTACT_BOSS, leak=leak_damage(wave, boss=True) * damage_mult)
                boss.fire_left = BOSS_BARRAGE_FIRST
                pending.append(boss)
            else:
                kind = kind_flags[spawn_idx - (1 if has_boss else 0)]
                speed, stop = _mover(kind, elite, speed_mult)
                pending.append(Unit(unit_hp * (SPLITTER_HP_MULT if kind == "splitter" else 1.0), reward,
                                    splitter=(kind == "splitter"), base_hp=unit_hp, kind=kind, x=x, y=y,
                                    speed=speed, stop=stop, elite=elite,
                                    leak=leak_damage(wave, elite=elite) * damage_mult))
            spawn_idx += 1
        step_end = min(t + dt, duration)
        step = step_end - t
        # 英雄先走（会躲才走），再按到英雄的距离分射程内外、由近到远排（最近优先），挑战怪垫底
        if hr is not None and hero.kite:
            kite_step(step)
        units = alive + pending
        for u in units:
            u.d = math.hypot(hx - u.x, hy - u.y)
        alive = [u for u in units if u.d <= HERO_RANGE + _EPS]
        pending = [u for u in units if u.d > HERO_RANGE + _EPS]
        alive.sort(key=lambda u: (u.challenge, u.d))
        peak = max(peak, len(units))

        # 玩家按下挑战：先亮 CHALLENGE_TELEGRAPH 秒预告，挑战怪再入场，排在所有普通怪后面挨打
        if challenge_count and not challenge_started and challenge_go():
            challenge_started = True
            challenge_at = t + CHALLENGE_TELEGRAPH
        if challenge_at is not None and t + _EPS >= challenge_at:
            challenge_at = None
            for _ in range(challenge_count):
                # 出生在英雄周围 500–800px（这里取中值，方向朝右），飘到射程 0.7 倍处
                pending.append(Unit(challenge_hp, 0.0, challenge=True, x=hx + CHALLENGE_SPAWN_DIST, y=hy,
                                    d=CHALLENGE_SPAWN_DIST, speed=SPEED_CHALLENGE, stop=CHALLENGE_KEEP,
                                    leak=leak_damage(wave, elite=True) * damage_mult))

        if field_empty():
            cleared, clear_time = True, t
            break
        if t + _EPS >= duration:
            break                    # 计时器归零：残怪留给下一波

        # 大招充能（只在波内、满槽即停）→ 满了按策略放
        if charge and energy < 1.0:
            energy_gained(step / ult_full_time)
        if use_ult and energy >= 1.0 - _EPS:
            # 场上普通怪够数才放：定额清完后只剩挑战怪时先攒着留给下一波，
            # 到最后 ULT_ENDGAME 秒才砸到挑战怪上（保奖励）。没有挑战怪时与原先的规则完全一样。
            n_regular = sum(1 for u in alive + pending if not u.challenge)
            n_any = len(alive) + len(pending)
            if (any(u.is_boss for u in alive + pending) or n_regular >= ULT_CAST_MIN_UNITS
                    or (n_any > 0 and duration - t <= ULT_ENDGAME)):
                cast_ult()
        # 平A：有目标才攒计时；发完归零（帧网格）
        if alive:
            fire_frames += frames_per_step
            while alive and fire_frames * FRAME >= period - FRAME * 0.5:
                fire_frames = 0
                volley()
        # 怪走一拍：走近、吐弹、贴身打英雄（僵直里的跳过）
        for u in alive:
            advance(u, step)
        for u in pending:
            advance(u, step)
        touching = sum(1 for u in alive if u.can_touch and u.d <= u.stop)
        contact_peak = max(contact_peak, touching)
        # 在途的敌方弹道飞一拍：擦到英雄就 take_damage（无敌帧 + 减伤），不给大招充能、不触发反噬之力
        if shots:
            still_flying = []
            for s in shots:
                nx, ny = s[0] + s[2] * step, s[1] + s[3] * step
                s[6] -= step
                if _segment_hits(s[0], s[1], nx, ny, hx, hy, HERO_HIT_DIST):
                    hr.hit(s[4], int(s[5]), t)
                elif s[6] > 0.0:
                    s[0], s[1] = nx, ny
                    still_flying.append(s)
            shots = still_flying
        # 每 5s 的节拍回复 / 流失按时间摊匀（只在波内）
        if hr is not None and step > 0.0 and not intermission:
            hr.heal(hr.regen * step)
            hr.raw(hr.hp_loss * step)

        if hr is not None:
            hr.track()
            if hr.dead:             # 血量归零：这一局结束
                hero_dead, clear_time = True, t
                break
        if boss_win:                # 主线最后一波杀掉了 Boss：剩下的怪散场，这一波立刻结束
            cleared, clear_time = True, t
            break
        if field_empty():
            cleared, clear_time = True, step_end
            break
        if challenge_count and base_clear_time == 0.0 and base_empty():
            base_clear_time = step_end
        challenge_unit_time += step * sum(1 for u in alive if u.challenge)
        t = step_end
        if trace is not None:
            trace.append((t, hr.hp if hr is not None else None, len(alive), touching, len(pending), volleys))

    remaining = alive + pending
    # 超时没杀完的挑战怪逃跑：不留在场上、不带进下一波、不计入残怪
    leftover = [] if cleared else [u for u in remaining if not u.challenge]
    # 诊断用的击杀血量比例按「这一波结束时场上还剩多少」算：终局 Boss 倒了之后散场的怪没被打掉，不能算成清场
    ratio_leftover = [u for u in remaining if not u.challenge]
    base_cleared = cleared or (spawn_idx >= count and all(u.challenge for u in remaining))
    if cleared or not base_cleared:
        base_clear_time = clear_time
    return WaveOutcome(
        cleared=cleared,
        clear_time=clear_time,
        kills=kills,
        kill_gold=kill_gold,
        boss_killed=boss_killed,
        killed_ratio=wave_killed_ratio(killed_hp, ratio_leftover),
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
        hero_hp=hr.hp if hr is not None else None,
        hero_min_hp=hr.min_hp if hr is not None else None,
        hero_dead=hero_dead,
        hero_dead_at=clear_time if hero_dead else None,
        hero_damage=hr.damage if hr is not None else 0.0,
        hero_heal=hr.healed if hr is not None else 0.0,
        hero_hits=tuple(hr.hits) if hr is not None else (0, 0, 0, 0),
        contact_events=contact_events,
        contact_peak=contact_peak,
    )
