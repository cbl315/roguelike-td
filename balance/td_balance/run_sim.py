"""完整 Run 模拟 — 经济循环 + 波内战斗 + 通关率（镜像客户端实际规则）。

2026-12 对齐轮：模拟器以实际运行的客户端为准。规则层（经济/大厅/抽取/属性聚合）逐条镜像客户端；
波内战斗按客户端机制逐拍模拟（wave_sim：刷怪时刻表、齐射与集火、大招只打在场怪、Boss 召唤、
分裂 mini、超时残怪留到下一波）。只剩"英雄掉多少血"是玩家操作水平的宏观抽象（清场余量 → 承压）。

每波（客户端顺序：大厅购买 → 波内战斗获金 → 波末结算）：
  1. 大厅花金（strategy：客户端大厅流程 + 玩家画像）。开局 180 金（economy.yaml starting_gold）。
  2. 解算 PlayerCombat（羁绊池 + 已吞噬羁绊 + 境界奖励 + 装备 + 联动）。
  3. 波内战斗（wave_sim）→ 清场时刻 / 逐只击杀与奖励 / 大招次数 / 超时残怪。
  4. 承压抽象：
     - 清完：按清场余量持续承压（余量越大压力越小；受击硬直减免），不致死（最低 25%）
     - 超时：残怪留到下一波（波间 1.5s 继续打）。漏 ≤ 4 只 → 常规压力；≥ 12 只 → 怪涌核心、
       打到残血（5-15%）——主要死因
     - 回血（吸血 / 生机核心 / 圣泉）可以补回之前波次掉的血；客户端没有波间回血
     - 镜面之甲（弹道命中按最大生命 % 流失，每秒封顶）计入承压，与吸血对冲（客户端每次命中先吸血再扣）
  5. 本波收入走"收入结算"到账（逐只击杀奖励、金币挑战奖励、装备被动金币）。2026-12-12 起没有清波奖励 / 时间奖励。
  6. 记录死亡波次 / 死时血量 / DPS

可种子化、可复现。蒙特卡洛由 run_report 跑 N 局聚合。
"""
from __future__ import annotations

import functools
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import curves
from . import run_sim_flags
from .combat.damage import EnemyStats, expected_dps, expected_hit_dmg
from .combat_stats import PlayerCombat, resolve_player, resolve_pets
from .economy import EconomyParams, challenge_count, challenge_reward, challenge_unit_hp, load_economy_params
from .loader import load_wave_params
from .player import PlayerState
from .rogue_pools import RoguePools
from .rng import RNG
from .strategy import SimpleStrategy, earn, gold_per_sec_of, main_path_of, per_kill_bonus_of
from .synergy_engine import SynergyEngine, apply_synergies
from .wave_sim import healer_hp_mult, kind_share, simulate_wave, splitter_hp_lift

# ── 战斗判定参数（承压抽象）──
# 波内机制（刷怪时刻表 / 齐射与集火 / 大招 / Boss 召唤 / 分裂 mini / 超时残怪）在 wave_sim.py
# 逐拍镜像客户端。这里只剩"玩家操作水平"的抽象：英雄掉多少血。客户端里英雄移速 320 远快于
# 所有敌人（≤120），掉血几乎完全取决于走位——模拟器不模拟走位，用"清场余量 → 承压"的宏观模型代替。
CORE_BASE_HP: float = 1000.0          # 英雄基础生命（客户端 CombatStats.BASE_MAX_HP）
MAX_CORE_DAMAGE_PER_WAVE: float = 0.95  # 单波核心伤害封顶（防突死）
# 清完波的核心压力：基础 CORE_PRESSURE_BASE，余量越大压力越小（线性降到 BASE − MARGIN_RELIEF）。
# 余量 = 1 − 有效波血 / (DPS × 时长)，不含大招（靠大招才清掉的波按零余量计）。
CORE_PRESSURE_BASE: float = 0.07
CORE_PRESSURE_MARGIN_RELIEF: float = 0.06
# 计时器归零时的残怪（含仍存活的 Boss，按 BOSS_LEFTOVER_WEIGHT 只计）：
#   ≤ STRAGGLER_FREE 只 → 只算常规压力（客户端里英雄移速远快于怪，漏几只无害，残怪留到下一波照打）；
#   ≥ SWARM_AT 只 → 怪涌核心、打到残血（5–15%）——主要死因；两者之间线性过渡。
STRAGGLER_FREE: int = 4
SWARM_AT: int = 12
NEAR_MISS_TOP: float = 0.15           # "打到残血"区间的上沿；已经残血又被涌上来 → 这次收不掉
BOSS_LEFTOVER_WEIGHT: int = 4
WAVE_BREAK: float = 1.5                # 客户端 game_manager.wave_break：波间不清场，英雄继续打残怪
ENEMY_ARMOR: float = 20.0             # 客户端 enemy.gd：护甲恒定 20（不随波次增长）
ENEMY_HP_SCALE: float = 1.0           # 敌人血量全局缩放（难度再平衡旋钮）
# 远程怪吐弹（wave 5+）→ 核心压力上浮的宏观近似
ENEMY_BEHAVIOR_PRESSURE: float = 1.03
ENEMY_BEHAVIOR_FROM_WAVE: int = 5
# 受击硬直（enemy.gd）：每次受击眩晕 STAGGER_STUN（暴击 STAGGER_STUN_CRIT），同一怪 STAGGER_COOLDOWN
# 内只吃一次，Boss 免疫。宏观近似：被火力覆盖的怪推进变慢 → 清完波的核心压力按比例下降。
STAGGER_STUN: float = 0.12
STAGGER_STUN_CRIT: float = 0.22
STAGGER_COOLDOWN: float = 0.4
# 大招受击充能的抽象：风筝走位下约每 4 秒吃一次接触伤害，再乘受压程度
ULT_HIT_RATE: float = 0.25

# 金币挑战怪会朝英雄扔金币弹（enemy.gd：每 2.6s 一发，伤害 = (40 + 5×波次) × 0.8，直线、可躲）。
# 宏观近似：挑战怪在射程里每「只·秒」扣这么多个点的最大生命——和远程怪的压力同一个量级
# （整波的远程怪也只让核心压力上浮 3%）：风筝走位下大部分金币弹落空。开着的时间越长、只数越多，挨得越多。
CHALLENGE_PRESSURE_RATE: float = 0.0004

# 三伤害类型：主体系 → 弹道类型（星辰变/斗破=法术，遮天/宠魅=物理）
_PATH_DAMAGE_TYPE = {"zhutian": "physical", "chongmei": "physical",
                     "xingchenbian": "magic", "doupo": "magic"}


@dataclass
class RunResult:
    """一局模拟结果。"""
    seed: int
    won: bool                         # 是否通关（活过 30 波）
    death_wave: int                   # 死在第几波（通关=31）
    death_hp_pct: float               # 死时核心血量百分比（通关=存活血量）
    maxed_paths: int                  # 修满顶级境界体系数
    synergies_triggered: list[str]    # 触发的联动 id
    dps_per_wave: list[float]         # 每波玩家 DPS
    final_path_realm: dict            # 最终境界进度
    final_gold: float
    equip_affix_ids: list[str] = field(default_factory=list)   # 已选装备里程碑词条（含诅咒）
    equip_level: int = 0              # 最终装备等级
    bonds_drawn: int = 0              # 本局抽羁绊次数
    devoured_realms: int = 0          # 已吞噬境界总数（全体系）
    # 大招诊断（GDD §11「贡献占比」）：ult_damage / hp_removed = 大招打掉的血量占比；
    # fight_time / fight_time_no_ult = 各波战斗时间合计（后者是"同一构筑不放招"的对照，需开 DIAG_ULT_REFERENCE）
    ult_damage: float = 0.0
    hp_removed: float = 0.0
    ult_damage_by_wave: list[float] = field(default_factory=list)
    hp_removed_by_wave: list[float] = field(default_factory=list)
    fight_time: float = 0.0
    fight_time_no_ult: float = 0.0
    challenge_wins: int = 0               # 金币挑战达成次数（最多 = 开过的波数）
    challenge_tries: int = 0              # 开启挑战的波数（手动开启：没开的波不算失败）
    challenge_by_wave: list[int] = field(default_factory=list)   # 逐波：1 达成 / 0 开了没成 / -1 没开


def _enemy_armor(wave: int) -> float:
    """敌人护甲（客户端恒定 20）。"""
    return ENEMY_ARMOR


# ── Boss Debuff 建模（GDD §12，与客户端 boss_debuffs.gd 一致）──
# 17 条全部进池（与客户端同池）：ult_energy_mult 随大招系统启用（2026-12-06）；
# immune_cc（不动如山）2026-12-06 启用——客户端有受击僵直 / 击退 / 善恶花王减速，
# 模拟端表现为受击硬直带来的压力减免归零（_stagger_relief）。
_DEBUFF_UNSUPPORTED_KEYS: set[str] = set()


@functools.lru_cache(maxsize=1)
def _load_debuff_pool() -> list[dict]:
    data_dir = Path(__file__).resolve().parent.parent / "data" / "boss_debuffs.yaml"
    with open(data_dir, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return [b for b in data.get("bosses", [])
            if not set((b.get("debuff") or {}).keys()) & _DEBUFF_UNSUPPORTED_KEYS]


def _pick_boss_debuffs(rng) -> list[dict]:
    """从全池随机抽 3 个，顺序=波次(10/20/30)顺序。"""
    pool = _load_debuff_pool()
    return rng.sample(pool, k=3) if pool else []


def _apply_debuff_to_combat(pc: PlayerCombat, deb: dict) -> None:
    """属性类 debuff：直接改 PlayerCombat 进攻/生存字段（与客户端 modify_stats 一致）。
    回血类（禁疗之印 healing_mult）在 _battle_outcome 里统一乘三处回血，这里不动 lifesteal。"""
    d = deb.get("debuff", {})
    o = pc.offense
    if "crit_dmg_mult_delta" in d:
        o.crit_dmg = max(1.0, o.crit_dmg + float(d["crit_dmg_mult_delta"]))
    if "crit_rate_delta" in d:
        o.crit_rate = max(0.0, o.crit_rate + float(d["crit_rate_delta"]))
    if "armor_pen_mult_delta" in d:
        o.armor_pen = max(0.0, o.armor_pen + float(d["armor_pen_mult_delta"]))
    if "projectile_delta" in d:
        o.projectile_count = max(1, o.projectile_count + int(d["projectile_delta"]))
    # 单发之咒（2026-12-13 加强）：弹数乘以倍率，向下取整，至少保留 1 发（客户端 modify_stats 同式；先加减后乘）
    pm = float(d.get("projectile_mult", 1.0) or 1.0)
    if pm != 1.0:
        o.projectile_count = max(1, int(o.projectile_count * pm))
    be = float(d.get("bond_effect_mult_delta", 0.0) or 0.0)
    if be:
        # 羁绊压制：造成的伤害 ×(1 + be)。final_dmg_mults 每条是「+x」增量（damage.final_mult 做 Π(1+x)），原样塞进去 → 平A 与大招一起 ×0.7。
        # 回归（2026-12-13）：原先塞的是 1.0 + be（= 0.7），算出来是 ×1.7——Boss 波里反而增伤（客户端同样写法，两端一起修）。
        o.final_dmg_mults.append(be)


# ── 大招满槽时间（game_manager._ult_full_time）：30s → 80s 随波次；机制本身见 wave_sim ──


def _ult_full_time(wave: int) -> float:
    """大招满槽时间：30s → 80s 随波次（与客户端 _ult_full_time 一致；后期约 1.1-1.5 波一发）。"""
    return 30.0 + 50.0 * min(1.0, max(0.0, wave / 30.0))


def _stagger_relief(pc: PlayerCombat, wave: int, p, deb: dict | None = None) -> float:
    """受击硬直带来的压力减免：被火力覆盖的怪的时间损失比例 × 覆盖占比。
    不动如山（immune_cc）：波内全部敌人免疫控制（Enemy.cc_immune）→ 没有减免。"""
    if (deb or {}).get("debuff", {}).get("immune_cc", False):
        return 0.0
    o = pc.offense
    crit = min(1.0, max(0.0, o.crit_rate))
    mean_stun = STAGGER_STUN + (STAGGER_STUN_CRIT - STAGGER_STUN) * crit
    hit_rate = max(0.0, o.attack_speed) * max(1, o.projectile_count)
    uptime = min(1.0 / STAGGER_COOLDOWN, hit_rate) * mean_stun          # 冷却限制了上限（≈31%）
    n_alive = curves.enemy_count(wave, p) * 0.5                          # 约半数怪同时在场
    covered = min(1.0, o.projectile_count / max(1.0, n_alive))
    if curves.is_boss_wave(wave, p):
        covered *= 0.6                                                 # Boss 免疫硬直（占波血 40%）
    return uptime * covered


def _effective_wave_hp(count: int, unit_hp: float, splitter_share: float,
                       boss_hp: float, boss_regen: float, duration: float) -> float:
    """有效波血：普通怪（含分裂 mini 抬升）+ Boss（回春之核按时长折算）。"""
    n_normal = count - (1 if boss_hp > 0.0 else 0)
    hp = n_normal * unit_hp * splitter_hp_lift(splitter_share)
    if boss_hp > 0.0:
        hp += boss_hp * (1.0 + boss_regen * duration / 5.0)
    return hp


def carry_survival_hp(hp: float, prev_max: float, new_max: float) -> float:
    """最大血量变化后的当前血量（客户端 hero.refresh_stats）：差值直接加到当前血量
    （升上限补满差值、降上限同步扣掉）；降上限时下限留 1 血——属性变化不致死。
    升降对称：反复换入 / 换出同一张生命羁绊刷不出血量。已归零的血量不处理（不走这里）。"""
    if hp <= 0.0:
        return hp
    return min(new_max, max(1.0, hp + new_max - prev_max))


def _battle_outcome(pc: PlayerCombat, wave: int, p, core_hp_current: float,
                    deb: dict | None = None, use_ult: bool = False,
                    ult_carry: float = 0.0, pet_pcs: dict | None = None,
                    econ: EconomyParams | None = None, carry: Sequence = (),
                    ult_reference: dict | None = None, challenge_mode: str = "immediate") -> dict:
    """单波战斗判定 = 机制层 simulate_wave（逐拍镜像客户端）+ 承压抽象。

    返回 {cleared, core_damage, dps, clear_time, killed_ratio, ult_carry, kills, kill_gold,
    leftover, casts, boss_killed, challenge_started, challenge_killed, challenge_success, base_cleared, ult_damage, hp_removed}。core_damage 是净值，可为负
    （吸血/回血超过承压 → 跨波回血，上限由主循环夹到最大血量）。carry：上一波超时残留的怪。
    ult_reference：开了 DIAG_ULT_REFERENCE 时把"不放招对照"（time / cleared）写进这个 dict。
    """
    d = (deb.get("debuff") if deb else None) or {}
    if econ is None:
        econ = load_economy_params()
    is_boss = curves.is_boss_wave(wave, p)
    is_elite = curves.is_elite_wave(wave, p)
    count = curves.enemy_count(wave, p)
    duration = curves.wave_duration(wave, p)
    unit_hp = curves.enemy_hp(wave, p) * ENEMY_HP_SCALE * healer_hp_mult(wave)
    boss_hp = 0.0
    boss_regen = 0.0
    if is_boss:
        # 客户端 Boss 波：首只是 Boss（波总血 × share；不灭之躯只乘 Boss），其余 count−1 只照常满血
        boss_hp = curves.wave_total_hp(wave, p) * p.boss_share * ENEMY_HP_SCALE
        hp_mult = float(d.get("boss_hp_mult", 0.0) or 0.0)
        if hp_mult > 0.0:
            boss_hp *= hp_mult
        boss_regen = float(d.get("boss_regen_pct_per_5s", 0.0) or 0.0)
    # 精英 / Boss 不带行为（KIND_MIX 只分配给普通怪）
    splitter_share = 0.0 if is_elite else kind_share(wave, "splitter")

    enemy = EnemyStats(armor=_enemy_armor(wave))
    # 三伤害类型双抗：法术抗性削法术弹道，物理抗性削物理弹道（真伤不受影响）
    resist = float(d.get("magic_dmg_taken_mult", 0.0)) if pc.offense.damage_type == "magic" \
        else float(d.get("physical_dmg_taken_mult", 0.0))
    if resist > 0.0:
        pc.offense.type_resist_mult = resist
    # 单发期望（含最终乘区：羁绊压制同样压大招）与齐射 DPS
    hit = expected_hit_dmg(pc.offense, enemy)
    dps = expected_dps(pc.offense, enemy)
    # 宠魅宠物独立输出（不吃本体特殊效果与大招；双抗跟随本体——宠魅宠物为物理弹道）
    if pet_pcs:
        dps += sum(expected_dps(pp.offense, enemy) for pp in pet_pcs.values()) * pc.offense.type_resist_mult
    # 连锁弹射（只乘平A，不乘大招；客户端 hero.gd 命中后弹射，每弹 ×decay）
    dps *= pc.special.chain_mult()

    # 清场余量（不含大招）：承压抽象的自变量
    eff_hp = _effective_wave_hp(count, unit_hp, splitter_share, boss_hp, boss_regen, duration)
    eff_hp += sum(u.hp for u in carry)
    margin0 = 1.0 - min(1.0, eff_hp / (dps * duration)) if dps > 0.0 else 0.0

    # 镜面之甲 / 大招禁制（机制层逐拍结算）；"in d" 判断而非 or 兜底：倍率填 0 是有效取值
    mirror_per_hit = float(d["reflect_hp_pct_per_hit"]) if "reflect_hp_pct_per_hit" in d else 0.0
    mirror_cap = float(d["reflect_hp_pct_per_sec"]) if "reflect_hp_pct_per_sec" in d else 0.0
    ult_mult = float(d["ult_energy_mult"]) if "ult_energy_mult" in d else 1.0

    wave_kwargs = dict(
        dps=dps, hit=hit, attack_speed=pc.offense.attack_speed,
        projectiles=max(1, int(pc.offense.projectile_count)),
        boss_hp=boss_hp, boss_reward=econ.per_kill_boss, splitter_share=splitter_share,
        boss_regen_pct_per_5s=boss_regen, energy=ult_carry, ult_full_time=_ult_full_time(wave),
        hero_hit_rate=ULT_HIT_RATE * (1.0 - margin0), use_ult=use_ult, carry=carry,
        mirror_per_hit=mirror_per_hit, mirror_cap_per_sec=mirror_cap, ult_energy_mult=ult_mult)
    # 金币挑战：玩家手动开启。challenge_mode = 什么时候按（strategy.challenge_mode；取值见 wave_sim 顶部常量）
    challenge = dict(challenge_count=challenge_count(wave, econ), challenge_hp=challenge_unit_hp(wave, econ, p),
                     challenge_mode=challenge_mode)
    outcome = simulate_wave(count, unit_hp, econ.per_kill_elite if is_elite else econ.per_kill,
                            duration, **wave_kwargs, **challenge)
    if run_sim_flags.DIAG_ULT_REFERENCE and use_ult:
        # 诊断：同一构筑、同一开局能量，这一波不放招要打多久（超时 = 整波时长）
        ref = simulate_wave(count, unit_hp, econ.per_kill_elite if is_elite else econ.per_kill,
                            duration, **{**wave_kwargs, "use_ult": False, **challenge})
        if ult_reference is not None:
            ult_reference["time"] = ref.clear_time if ref.cleared else duration
            ult_reference["cleared"] = ref.cleared
    if not outcome.cleared and outcome.leftover and WAVE_BREAK > 0.0:
        # 波间 1.5s：不刷怪、大招不充能不放，英雄继续打残怪（击杀照常给钱；Boss Debuff 已随波结束停用）
        br = simulate_wave(
            0, unit_hp, 0.0, WAVE_BREAK, dps=dps, hit=hit, attack_speed=pc.offense.attack_speed,
            projectiles=max(1, int(pc.offense.projectile_count)), energy=outcome.ult_carry,
            use_ult=False, charge=False, carry=outcome.leftover)
        outcome.kills += br.kills
        outcome.kill_gold += br.kill_gold
        outcome.projectile_damage += br.projectile_damage
        outcome.boss_killed = outcome.boss_killed or br.boss_killed
        outcome.leftover = br.leftover
        outcome.ult_damage += br.ult_damage       # 波间不放招，恒为 0；写在这里是为了两本账口径完整
        outcome.hp_removed += br.hp_removed

    # ── 承压抽象：英雄掉多少血 ──
    # 清场只看定额的怪：挑战怪没杀完到超时会逃跑，不算残怪；它在场的时间里扔的金币弹单独记一笔
    base_cleared = outcome.base_cleared
    sv = pc.survival
    max_hp = sv.effective_max_hp
    fight_time = min(outcome.clear_time, duration)
    pressure_mult = ENEMY_BEHAVIOR_PRESSURE if wave >= ENEMY_BEHAVIOR_FROM_WAVE else 1.0
    speed_mult = float(d.get("enemy_speed_mult", 0.0) or 0.0)
    if speed_mult > 1.0:
        pressure_mult *= speed_mult        # 急行之令：怪更快贴身（计时器不变）
    margin = margin0 if base_cleared else 0.0
    base_pct = max(0.0, CORE_PRESSURE_BASE - CORE_PRESSURE_MARGIN_RELIEF * margin)
    base_pct *= pressure_mult * (1.0 - _stagger_relief(pc, wave, p, deb))   # 受击硬直：被压着的怪推进更慢
    raw = base_pct * max_hp * (1.0 - sv.damage_reduction) * (1.0 + sv.dmg_taken_mult)
    # 诅咒「焚天」：每 5s 流失（无视减伤——客户端走 apply_raw_damage）
    raw += max_hp * sv.core_hp_loss_per_5s * (fight_time / 5.0)
    # 镜面之甲：每次弹道命中扣的最大生命 %（机制层逐拍算出的合计），必须和吸血放在同一笔账里对冲——
    # 客户端每次命中是"先吸血、再扣镜面"，单发伤害远大于单次扣除，有吸血的构筑每一下都回满。
    # 曾把它放在吸血结算之后单独扣，结果满血进场的英雄在 Boss 波被扣掉九成血量（与数值大小无关地致命）。
    raw += max_hp * outcome.mirror_drain_pct
    # 金币挑战怪的金币弹：按「在射程里的只·秒」计（见 CHALLENGE_PRESSURE_RATE）
    raw += max_hp * CHALLENGE_PRESSURE_RATE * outcome.challenge_unit_time
    # 回血：吸血（按弹道命中伤害，大招不算）/ 生机核心 / 圣泉（按击杀）——客户端 heal 上限 = 最大血量
    heal = outcome.projectile_damage * sv.lifesteal_pct
    heal += max_hp * sv.regen_per_5s * (fight_time / 5.0)
    heal += max_hp * sv.heal_on_kill_pct * outcome.kills
    # 禁疗之印：客户端所有走 Hero.heal 的回血都乘（弹道吸血 / 生机核心节拍 / 圣泉击杀回血）
    heal *= float(d.get("healing_mult", 1.0) or 1.0)
    net = raw - heal
    if base_cleared:
        # 保护：清完波不会把核心打到 25% 以下（留余地，让未清完波来终结）
        hp_after = core_hp_current - net
        floor_hp = 0.25 * max_hp
        if hp_after < floor_hp:
            hp_after = min(core_hp_current, floor_hp)
        core_damage = core_hp_current - hp_after
    else:
        swarm = sum(BOSS_LEFTOVER_WEIGHT if u.is_boss else 1 for u in outcome.leftover)
        overwhelmed = min(1.0, max(0.0, (swarm - STRAGGLER_FREE) / (SWARM_AT - STRAGGLER_FREE)))
        # 已经残血又被涌上来 → 这次收不掉；残怪越多越残（5–15%）
        near_miss_pct = max(0.05, NEAR_MISS_TOP - 0.10 * (1.0 - outcome.killed_ratio))
        target_hp = near_miss_pct * max_hp
        # 已经残血（≤ NEAR_MISS_TOP）又被涌上来 → 这次收不掉；否则残怪越多越残（5–15%）。
        # 没有这条，连续几波清不完的英雄会一直贴着下限残血熬到最后（2026-12 校准时暴露）。
        critical = core_hp_current <= NEAR_MISS_TOP * max_hp
        near_miss = core_hp_current - target_hp if (core_hp_current > target_hp and not critical) else core_hp_current
        core_damage = max(0.0, net) * (1.0 - overwhelmed) + near_miss * overwhelmed
    core_damage = min(core_damage, MAX_CORE_DAMAGE_PER_WAVE * max_hp)
    return {"cleared": outcome.cleared, "core_damage": core_damage, "dps": dps,
            "clear_time": outcome.clear_time, "killed_ratio": outcome.killed_ratio,
            "ult_carry": outcome.ult_carry, "kills": outcome.kills, "kill_gold": outcome.kill_gold,
            "leftover": outcome.leftover, "casts": outcome.casts, "boss_killed": outcome.boss_killed,
            "challenge_started": outcome.challenge_started, "challenge_unit_time": outcome.challenge_unit_time,
            "challenge_killed": outcome.challenge_killed, "challenge_success": outcome.challenge_success,
            "base_cleared": base_cleared, "base_clear_time": outcome.base_clear_time,
            "mirror_drain": outcome.mirror_drain_pct * max_hp,   # 毛扣除（诊断用），已计入 core_damage
            "ult_damage": outcome.ult_damage, "hp_removed": outcome.hp_removed}


def _wave_income(state: PlayerState, wave: int, outcome: dict, p, econ: EconomyParams,
                 deb: dict | None) -> float:
    """本波战斗收入（客户端口径，全部走收入结算）——击杀即得：
    击杀奖励（逐只结算：普通/精英/Boss/分裂 mini/Boss 召唤物 + 每击杀词条；贪婪之噬削这一项）
    + 装备被动金币 × 实际战斗时长 + 金币挑战怪全部击杀时的挑战奖励（吃贪婪之噬：Boss 波里靠击杀拿的金币一起减）。
    2026-12-12 起没有清波奖励 / 时间奖励（原清波奖励摊进了击杀金币，见 economy.yaml）；
    漏掉的怪带进下一波补杀照常给钱。"""
    duration = curves.wave_duration(wave, p)
    fight_time = min(outcome["clear_time"], duration)
    # 每击杀词条只算本波定额的怪：挑战怪自己不掉金币，也不触发每击杀金币
    kill_gold = outcome["kill_gold"] + per_kill_bonus_of(state) * (outcome["kills"] - outcome["challenge_killed"])
    gold_delta = float(((deb or {}).get("debuff") or {}).get("gold_gain_mult_delta", 0.0) or 0.0)
    if gold_delta:
        kill_gold *= 1.0 + gold_delta
    earn(state, kill_gold, econ)
    earn(state, gold_per_sec_of(state) * fight_time, econ)
    if outcome["challenge_success"]:
        bounty = challenge_reward(wave, econ)
        if gold_delta:
            bounty *= 1.0 + gold_delta
        earn(state, bounty, econ)
    return state.gold


def simulate_run(seed: int, strategy=None, n_waves: int | None = None,
                  wave_params=None) -> RunResult:
    """模拟一局完整 run（经济 + 战斗）。返回 RunResult。
    wave_params: 参数扫描注入（None=读 yaml 默认）。"""
    econ = load_economy_params()
    if wave_params is None:
        wave_params = load_wave_params()
    if n_waves is None:
        n_waves = wave_params.main_quest_waves

    state = PlayerState(gold=econ.starting_gold)
    state.survival_hp = CORE_BASE_HP   # 动态挂在 state 上（英雄当前血量）
    pools = RoguePools(RNG(seed=seed))
    strat = strategy or SimpleStrategy()
    engine = SynergyEngine()

    # Boss Debuff：每局抽 3 个绑波次（10/20/30），与客户端一致
    boss_waves = [10, 20, 30]
    debuffs = _pick_boss_debuffs(pools.rng) if run_sim_flags.ENABLE_DEBUFF else []

    dps_per_wave: list[float] = []
    death_wave = n_waves + 1           # 默认通关
    synergies_final: list[str] = []
    death_max_hp = CORE_BASE_HP        # 死亡波的有效 max_hp（用于 death_hp_pct 归一化）
    ult_carry: float = 0.0             # 大招能量（满槽比例）跨波累积，与客户端一致不清零
    ult_damage_total = 0.0             # 大招诊断账本（见 RunResult）
    hp_removed_total = 0.0
    ult_damage_by_wave: list[float] = []
    hp_removed_by_wave: list[float] = []
    fight_time = 0.0
    fight_time_no_ult = 0.0
    challenge_wins = 0
    challenge_tries = 0
    challenge_by_wave: list[int] = []
    challenge_mode = getattr(strategy, "challenge_mode", "immediate")   # 画像：什么时候按开启挑战
    ult_reference: dict = {}
    lobby_reroll_delta = 0             # 封印之手：Boss 波后那次大厅的刷新次数增减
    leftover: list = []                # 上一波计时器归零时没清掉的怪（客户端不清场，留到下一波）
    prev_max_hp = CORE_BASE_HP

    for wave in range(1, n_waves + 1):
        # 本波 Boss Debuff（若有）
        deb = None
        if debuffs and wave in boss_waves:
            deb = debuffs[boss_waves.index(wave)]

        # 1) 大厅：用手头金币购买（客户端可随时暂停购买；波内到账的金币按波末结算，滞后 ≤1 波）
        state.begin_wave()
        strat.spend_lobby(state, pools, econ, wave=wave, wave_params=wave_params,
                           reroll_delta=lobby_reroll_delta)
        lobby_reroll_delta = 0

        # 2) 解算 PlayerCombat（羁绊池 + 已吞噬 + 境界奖励 + 装备 + 联动）
        pc = resolve_player(state, pools)
        synergies_final = apply_synergies(pc, state, pools, engine)
        # 三伤害类型：主体系决定弹道类型（物伤卡只乘物理，法伤卡只乘法术）
        pc.offense.damage_type = _PATH_DAMAGE_TYPE.get(main_path_of(state), "physical")
        # 属性类 Boss Debuff（暴伤/暴率/穿甲/弹数/羁绊压制/禁疗）——与客户端 modify_stats 一致
        if deb is not None:
            _apply_debuff_to_combat(pc, deb)

        # 3) 波内战斗（传当前英雄血量，用于残血判定）
        death_max_hp = pc.survival.effective_max_hp   # 记录本波 max_hp（死亡时用）
        state.survival_hp = carry_survival_hp(state.survival_hp, prev_max_hp, death_max_hp)
        prev_max_hp = death_max_hp
        pet_pcs = resolve_pets(state, pools)
        ult_reference.clear()
        outcome = _battle_outcome(pc, wave, wave_params, core_hp_current=state.survival_hp,
                                  deb=deb, use_ult=run_sim_flags.ENABLE_ULT,
                                  ult_carry=ult_carry, pet_pcs=pet_pcs, econ=econ, carry=leftover,
                                  ult_reference=ult_reference, challenge_mode=challenge_mode)
        ult_carry = float(outcome["ult_carry"])
        # 大招诊断账本
        ult_damage_total += outcome["ult_damage"]
        hp_removed_total += outcome["hp_removed"]
        ult_damage_by_wave.append(outcome["ult_damage"])
        hp_removed_by_wave.append(outcome["hp_removed"])
        wave_dur = curves.wave_duration(wave, wave_params)
        fight_time += min(outcome["clear_time"], wave_dur)
        fight_time_no_ult += ult_reference.get("time", min(outcome["clear_time"], wave_dur))
        leftover = outcome["leftover"]
        dps_per_wave.append(round(outcome["dps"], 1))
        # 反噬之力：受击额外掉核心血（怪接触频率≈1/s，上限 10 次）
        if deb is not None:
            per_hit = float((deb.get("debuff") or {}).get("core_hp_loss_per_hit", 0.0))
            if per_hit > 0.0:
                hits = min(10.0, outcome["base_clear_time"])     # 定额清完后只剩挑战怪（只扔弹、不接触），不再挨接触
                state.survival_hp -= pc.survival.effective_max_hp * per_hit * hits
        state.survival_hp = min(death_max_hp, state.survival_hp - outcome["core_damage"])

        tried = int(outcome["challenge_started"])
        challenge_tries += tried
        challenge_wins += int(outcome["challenge_success"])
        challenge_by_wave.append(1 if outcome["challenge_success"] else (0 if tried else -1))
        # 4) 本波收入到账（客户端：击杀金波内逐步到账、挑战奖励达成即发；模拟按波末一次结算）
        _wave_income(state, wave, outcome, wave_params, econ, deb)

        # 超时不清场：残怪留到下一波，run 继续；只有英雄血量归零才算失败
        if state.survival_hp <= 0:
            death_wave = wave
            break
        # 封印之手：只作用于 Boss 波之后的那一次大厅
        if deb is not None:
            lobby_reroll_delta = int((deb.get("debuff") or {}).get("draw_reroll_delta", 0))

    won = death_wave > n_waves
    # 修满顶级境界体系数
    maxed = 0
    for p in pools.paths:
        if state.path_realm.get(p.id, 0) >= len(p.realms) - 1:
            maxed += 1

    death_hp_pct = max(0.0, getattr(state, "survival_hp", 0.0)) / death_max_hp

    return RunResult(
        seed=seed,
        won=won,
        death_wave=death_wave,
        death_hp_pct=round(death_hp_pct, 3),
        maxed_paths=maxed,
        synergies_triggered=synergies_final,
        dps_per_wave=dps_per_wave,
        final_path_realm=dict(state.path_realm),
        final_gold=round(state.gold, 1),
        equip_affix_ids=list(state.equip_affix_ids),
        equip_level=state.equip_level,
        bonds_drawn=state.bonds_drawn,
        devoured_realms=state.devoured_realm_count(),
        ult_damage=ult_damage_total,
        hp_removed=hp_removed_total,
        ult_damage_by_wave=ult_damage_by_wave,
        hp_removed_by_wave=hp_removed_by_wave,
        fight_time=round(fight_time, 1),
        fight_time_no_ult=round(fight_time_no_ult, 1),
        challenge_wins=challenge_wins,
        challenge_tries=challenge_tries,
        challenge_by_wave=challenge_by_wave,
    )
