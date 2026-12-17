"""完整 Run 蒙特卡洛报告 — 标准种子 × 两个画像的通关率 / 死亡分布 / 购买节奏 → JSON。

数据与展示分离：simulate() 返回结构化 dict，write_json() 落盘；build_site / charts 只读 JSON。
GDD 的校准表用的是同一组种子（0..N-1）：站点上的数字应当与 GDD §14.19 一致——
对不上，说明有人改了数值没更新文档（或反之）。

画像（td_balance.strategy）：
  greedy  SimpleStrategy  会玩的：追最优卡；里程碑词条只看输出（在「这一局打到满配」的构筑上按真实伤害公式实算提升多少，
                        有输出词条一定拿，一张净正的都没有才按金币估值）——2026-12-13 起认战斗词条（GDD §14.16）
  novice  NoviceStrategy  新手：买得散、不追最优；词条只按金币估值
目标带（GDD §10）：会玩的 50–65%（2026-12-14 由 40–55% 改定）、新手 30–40%。
英雄打法（run_sim_flags.HERO_KITE，GDD §14.18）：这里的每一局英雄都「会躲」——2026-12-14 承压按实机规则重写之后的默认，
也是重新校准的口径（GDD §14.19）。二维场地上按客户端规则逐拍结算（贴身冷却、0.3 秒全局无敌帧、怪的被击退、
节拍回复 / 击杀回血夹上限；+24 精炼后的吸血有每秒上限）。同一套数值站桩不躲是另一个读数（把 HERO_KITE 关掉重跑）。
前 20 波接触伤害按 enemy_damage.early ×0.35；后段按 waves.yaml 的 enemy_damage.late.mult_table 逐波放大（第 21 波 0.225 倍 → 第 30 波 12.04 倍，GDD §14.21）。
重校准之前的两版读数（81.3% / 10.8% 承压重写后、93.5% / 37.3% 旧抽象）不再可比。
低血量分桶（low_hp_buckets）记的是每一局打完 / 倒下之前的全程最低血量：血量归零才死，所以「死时血量」恒为 0，
能说明难度手感的是「有多少局曾经濒死」。
四起点矩阵：固定第一个种子 = 指定体系（fixed_path），每格 PER_START_RUNS 局。
"""
from __future__ import annotations

import json
import os
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from statistics import mean, median
from typing import NamedTuple

from td_balance import curves, run_sim_flags
from td_balance.economy import challenge_count, challenge_reward, load_economy_params
from td_balance.loader import load_wave_params
from td_balance.player import ActionType
from td_balance.run_sim import simulate_run
from td_balance.strategy import NoviceStrategy, SimpleStrategy

import sys
_BALANCE_ROOT = Path(__file__).resolve().parent.parent
if str(_BALANCE_ROOT) not in sys.path:   # 直接运行 reports/run_report.py 时能 import reports.build_report
    sys.path.insert(0, str(_BALANCE_ROOT))
try:
    from . import build_report
except ImportError:   # 直接运行 reports/run_report.py
    from reports import build_report

OUT_DIR = Path(__file__).resolve().parent / "out"
N_RUNS = 400              # 每个画像的局数 = 标准种子 0..N-1（与 GDD 校准表同口径）
PER_START_RUNS = 300      # 四起点矩阵每格局数
PATHS = ("zhutian", "xingchenbian", "chongmei", "doupo")
PROFILES = {"greedy": SimpleStrategy, "novice": NoviceStrategy}
LABELS = {"greedy": "贪心（会玩的）", "novice": "新手"}
TARGETS = {"greedy": (0.50, 0.65), "novice": (0.30, 0.40)}   # 会玩的 2026-12-14 由 40–55% 改定（GDD §10 Q8）
EDGE = 0.015              # 离目标带这么近算「贴线」（400 局的抽样误差约 ±2 个点）
DEATH_BANDS = (("early", "w12 及以前", 1, 12), ("mid", "w13–20", 13, 20),
               ("late", "w21–27", 21, 27), ("final", "w28–30", 28, 30))
NEVER = 99                # 这局没买完全部内容
CHALLENGE_MAX_WAVE = max(w for w in range(1, 31) if challenge_count(w))   # 金币挑战只到第几波（economy.yaml）


class Lobby(NamedTuple):
    """进第 wave 波之前那间大厅的记录。用字段名而不是下标：2026-12-07 汇总时「操作数」读成了抽卡列、
    「抽卡」读成了刷新列，站点的「大厅购买」页错了一版。"""
    wave: int
    ops: int              # 这间大厅记下来的操作数：抽卡 / 刷新 / 退款 / 升装备 / 升境 / 换卡 / 选体系
    draws: int            # 付费抽卡并拿到卡的次数（= 本间大厅里 bonds_drawn 的增量）
    rerolls: int          # 免费刷新次数
    gold_in: float        # 进大厅时的金币
    gold_out: float       # 花完剩下的金币
    replaces: int         # 池满替换次数
    full_on_entry: bool   # 进大厅时池子已经满了（满着跨过了上一波）


def _run_one(job):
    """跑一局：(profile, fixed_path | None, seed) → 一局的原始记录（可 pickle）。"""
    profile, fixed, seed = job
    strat = PROFILES[profile](fixed_path=fixed)
    base = strat.spend_lobby
    done = [NEVER]
    total = [None]
    lobby: list[Lobby] = []       # 每次大厅一条
    realm_events: list[tuple[int, str, int]] = []   # (wave, path, new_level)：0 = 种子解锁，1.. = 完成境界
    affix_events: list[tuple[int, str]] = []        # (wave, affix_id)：里程碑词条选择的波次（按取得顺序）

    def spend(state, pools, econ, wave=1, wave_params=None, reroll_delta=0):
        gold_in = state.gold
        full_on_entry = state.bond_pool_full      # 进这间大厅时池子已经满了（满着跨过了上一波）
        before_realm = dict(state.path_realm)
        before_affixes = len(state.equip_affix_ids)
        acts = base(state, pools, econ, wave, wave_params, reroll_delta)
        for pid, lvl in state.path_realm.items():
            old_lvl = before_realm.get(pid)
            if old_lvl is None:
                realm_events.append((wave, pid, 0))     # 种子解锁该体系
                old_lvl = 0
            for new_lvl in range(old_lvl + 1, lvl + 1):
                realm_events.append((wave, pid, new_lvl))
        for aid in state.equip_affix_ids[before_affixes:]:
            affix_events.append((wave, aid))
        if total[0] is None:
            total[0] = sum(len(r.bonds) for p in pools.paths for r in p.realms)
        if done[0] == NEVER and len(state.devoured_bonds) >= total[0]:
            done[0] = wave
        wave_actions = state.history[-1]
        counts = Counter(a.type for a in wave_actions)
        lobby.append(Lobby(wave, len(wave_actions), counts[ActionType.DRAW_BOND], counts[ActionType.BOND_REROLL],
                           gold_in, state.gold,
                           sum(1 for a in wave_actions if a.type == ActionType.DISCARD_BOND and "池满替换" in (a.detail or "")),
                           full_on_entry))
        return acts

    strat.spend_lobby = spend
    r = simulate_run(seed=seed, strategy=strat)
    removed = sum(r.hp_removed_by_wave)
    final_realm = r.final_path_realm
    starting_path = strat.starting_path or next((p for p in final_realm if not p.startswith("generic_")), None)
    return {
        "seed": seed,
        "won": r.won,
        "death_wave": r.death_wave,
        "min_hp_pct": min(r.hp_per_wave) if r.hp_per_wave else 0.0,     # 全程最低血量（每波波末记一次）
        "hp_per_wave": r.hp_per_wave,
        "ult_share": (sum(r.ult_damage_by_wave) / removed) if removed > 0 else 0.0,
        "dps_per_wave": r.dps_per_wave,
        "final_gold": r.final_gold,
        "bonds_drawn": r.bonds_drawn,
        "devoured_realms": r.devoured_realms,
        "maxed_paths": r.maxed_paths,
        "final_path_realm": final_realm,
        "synergies": r.synergies_triggered,
        "synergy_first_wave": r.synergy_first_wave,
        "equip_affix_ids": list(r.equip_affix_ids),
        "equip_level": r.equip_level,
        "realm_events": realm_events,
        "affix_events": affix_events,
        "challenge_by_wave": r.challenge_by_wave,
        "starting_path": starting_path,
        "done_wave": done[0],
        "lobby": lobby,
    }


def _run_jobs(jobs, parallel: bool = True) -> list[dict]:
    """多进程跑（每局独立；进程池起不来就串行）。"""
    workers = min(8, os.cpu_count() or 1)
    if parallel and len(jobs) > 1 and workers > 1:
        try:
            with ProcessPoolExecutor(max_workers=workers) as ex:
                return list(ex.map(_run_one, jobs, chunksize=16))
        except (OSError, PermissionError, ImportError):
            pass
    return [_run_one(j) for j in jobs]


def _pct(xs: list, f: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(f * len(xs)))] if xs else float("nan")


def band_status(win_rate: float, band) -> str:
    """通关率相对目标带：ok = 在带内；edge = 贴线（差一个抽样误差）；off = 明显偏离。"""
    lo, hi = band
    if lo <= win_rate <= hi:
        return "ok"
    return "edge" if lo - EDGE <= win_rate <= hi + EDGE else "off"


def pct(x: float, digits: int = 1) -> str:
    """百分比，按十进制四舍五入。日志和站点（build_site._pct）共用它，文档里的读数以它为准。
    不能直接写 f"{x * 100:.1f}"：393/400 = 98.25% 会显示成 98.2%（浮点乘法 + 银行家舍入），这里是 98.3%。"""
    q = Decimal(str(float(x))) * 100
    return f"{q.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP):.{digits}f}%"


def _lobby_stats(records: list[dict], starting_gold: float) -> dict:
    """大厅逐波统计（真实对局里记的）：每波收入 / 操作数 / 抽卡 / 刷新 / 波末剩金 + 池满抉择的两种口径。"""
    reached = lambda x, w: len(x["lobby"]) >= w       # 打到过第 w 波 = 进过它前面那间大厅
    col = lambda w, name: [getattr(x["lobby"][w - 1], name) for x in records if reached(x, w)]
    med = lambda xs: median(xs) if xs else 0.0        # 没有局打到这一波时记 0
    rate = lambda xs: round(sum(1 for r in xs if r > 0) / len(xs), 3) if xs else 0.0
    income = _incomes(records, starting_gold)
    full = [sum(run) for run, x in zip(income, records) if reached(x, 30)]
    replaces = [sum(row.replaces for row in x["lobby"]) for x in records]
    full_entries = [sum(1 for row in x["lobby"] if row.full_on_entry) for x in records]
    firsts = [next(row.wave for row in x["lobby"] if row.full_on_entry)
              for x in records if any(row.full_on_entry for row in x["lobby"])]
    return {
        "income_median_per_wave": [round(med([run[w - 1] for run, x in zip(income, records) if reached(x, w)]), 1)
                                   for w in range(1, 31)],
        "ops_median_per_wave": [med(col(w, "ops")) for w in range(1, 31)],
        "draws_median_per_wave": [med(col(w, "draws")) for w in range(1, 31)],
        "reroll_rate_per_wave": [rate(col(w, "rerolls")) for w in range(1, 31)],
        "gold_left_median_per_wave": [round(med(col(w, "gold_out")), 1) for w in range(1, 31)],
        "total_income_median": round(med(full), 1),
        # 「有过的局」占比保留 4 位小数：400 局里每局 0.25%，3 位会被二次舍入（197/400 → 0.492）
        "pool_full_replace_per_run": {
            "median": median(replaces), "mean": round(mean(replaces), 2),
            "runs_with_any": round(sum(1 for r in replaces if r > 0) / len(replaces), 4)},
        # 两个口径的数不一样：池子多半是在大厅里抽着抽着才满的（当场替换），满着跨波的局更少
        "pool_full_at_lobby_entry": {
            "mean_waves": round(mean(full_entries), 2),
            "runs_with_any": round(sum(1 for f in full_entries if f) / len(full_entries), 4),
            "median_first_wave": median(firsts) if firsts else None},
    }


def _incomes(records: list[dict], starting_gold: float) -> list[list[float]]:
    """每局一条收入序列。第 w 项 = 进第 w 波前那间大厅里的新增收入（= 上一波战斗的收入；第 1 项是开局，恒为 0）。"""
    out = []
    for x in records:
        run, prev = [], starting_gold
        for row in x["lobby"]:
            run.append(row.gold_in - prev)
            prev = row.gold_out
        out.append(run)
    return out


def _challenge_stats(records: list[dict], starting_gold: float) -> dict:
    """金币挑战怪（有挑战的波可以手动开一次，全部击杀才算达成；GDD §14.10；只到第 20 波，GDD §14.14）：
    逐波开启率 / 达成率 + 奖励占整局收入的比例。challenge_by_wave 每波记 1 达成 / 0 开了没成 / -1 没开
    （过了波数上限的波恒为 -1，那三种率都是 0）。三种率都只算打到过那一波的局；
    收入占比只算打满 30 波的局（整局收入才完整），奖励按标准额度计。"""
    def at(w: int) -> list[int]:
        return [x["challenge_by_wave"][w - 1] for x in records if len(x["challenge_by_wave"]) >= w]
    def share(w: int, ok) -> float:
        got = at(w)
        return round(sum(1 for v in got if ok(v)) / len(got), 3) if got else 0.0
    def win_when_tried(w: int) -> float:
        tried = [v for v in at(w) if v >= 0]
        return round(tried.count(1) / len(tried), 3) if tried else 0.0
    incomes = _incomes(records, starting_gold)
    econ = load_economy_params()        # 只读一次：challenge_reward 每次不传 econ 会重新读 yaml（400 局 × 30 波很慢）
    gold, shares = [], []
    for run, x in zip(incomes, records):
        if len(x["challenge_by_wave"]) < 30:
            continue
        earned = sum(challenge_reward(w, econ) for w, ok in enumerate(x["challenge_by_wave"], start=1) if ok == 1)
        gold.append(earned)
        shares.append(earned / sum(run) if sum(run) > 0 else 0.0)
    return {
        "wins_median": median(x["challenge_by_wave"].count(1) for x in records),
        "tries_median": median(sum(1 for v in x["challenge_by_wave"] if v >= 0) for x in records),
        "try_rate_per_wave": [share(w, lambda v: v >= 0) for w in range(1, 31)],
        "win_rate_per_wave": [share(w, lambda v: v == 1) for w in range(1, 31)],
        "win_rate_when_tried_per_wave": [win_when_tried(w) for w in range(1, 31)],
        "gold_median": round(median(gold), 1) if gold else 0.0,
        "gold_share_median": round(median(shares), 4) if shares else 0.0,
    }


def _aggregate(records: list[dict]) -> dict:
    """一组同画像的局 → 聚合统计。"""
    n = len(records)
    wins = [x for x in records if x["won"]]
    losses = [x for x in records if not x["won"]]
    death_counter = Counter(x["death_wave"] for x in losses)
    med_death = median(x["death_wave"] for x in losses) if losses else 31

    # 全程最低血量（波末口径）：阵亡的单独一桶，活下来的按「这一局最险的时候剩几成血」分
    low = {"died": len(losses), "under_20": 0, "20_to_50": 0, "50_plus": 0}
    for x in wins:
        hp = x["min_hp_pct"]
        low["under_20" if hp < 0.20 else "20_to_50" if hp < 0.50 else "50_plus"] += 1

    dps_median = []
    for w in range(1, 31):
        vals = [x["dps_per_wave"][w - 1] for x in records if len(x["dps_per_wave"]) >= w]
        dps_median.append(round(median(vals), 1) if vals else 0.0)

    done = [x["done_wave"] for x in records]
    trig = [x for x in records if x["synergies"]]
    notrig = [x for x in records if not x["synergies"]]
    gold = [x["final_gold"] for x in records if x["won"] or x["death_wave"] > 20]
    start_gold = load_economy_params().starting_gold
    ult = [x["ult_share"] for x in records if x.get("ult_share") is not None]
    return {
        "n_runs": n,
        "wins": len(wins),
        "win_rate": round(len(wins) / n, 4),
        "median_death_wave": med_death,
        "death_wave_distribution": dict(sorted(death_counter.items())),
        "death_bands": {
            key: {"label": label, "deaths": sum(c for w, c in death_counter.items() if lo <= w <= hi)}
            for key, label, lo, hi in DEATH_BANDS},
        "low_hp_buckets": low,
        "survivor_min_hp_median": round(median(x["min_hp_pct"] for x in wins), 4) if wins else None,
        "dps_median_per_wave": dps_median,
        "buy_done_wave": {"p10": _pct(done, .1), "median": _pct(done, .5), "p90": _pct(done, .9),
                          "never": sum(1 for d in done if d == NEVER)},
        "devoured_realms_median": median(x["devoured_realms"] for x in records),
        "bonds_drawn_median": median(x["bonds_drawn"] for x in records),
        "final_gold_median": round(median(gold), 1) if gold else 0.0,
        "synergy_trigger_rate": round(len(trig) / n, 3),
        "win_rate_with_synergy": round(sum(x["won"] for x in trig) / len(trig), 3) if trig else None,
        "win_rate_without_synergy": round(sum(x["won"] for x in notrig) / len(notrig), 3) if notrig else None,
        "lobby": _lobby_stats(records, start_gold),
        "challenge": _challenge_stats(records, start_gold),
        # 大招伤害占比（整组画像的分布；GDD §11 的验收口径取 greedy 前 60 个标准种子，在 simulate() 里另写 ult_share_60）
        "ult_share": ({"n": len(ult), "median": round(median(ult), 4), "max": round(max(ult), 4),
                       "p10": round(_pct(ult, .1), 4), "p90": round(_pct(ult, .9), 4)} if ult else None),
    }


def aggregate_records(records: list[dict], n_runs: int = N_RUNS,
                      per_start_runs: int = PER_START_RUNS) -> dict:
    """把一批标准顺序的原始记录聚合成 run.json 的内容（simulate() 的纯函数部分；
    开发时可直接拿缓存的 records 重算，不用重跑 3200 局模拟）。"""
    k = 0
    profiles = {}
    slices = {}
    for prof in PROFILES:
        slices[prof] = records[k:k + n_runs]
        profiles[prof] = _aggregate(slices[prof])
        k += n_runs
    # 大招验收（GDD §11）：标准种子 60 局（greedy, seed 0..59）的伤害占比中位 / 单局最高 / p10 / p90。
    # 与 tests/test_ult_share.py 同一批种子与口径。
    ult60 = [x["ult_share"] for x in slices["greedy"][:60] if x.get("ult_share") is not None]
    if ult60:
        profiles["greedy"]["ult_share_60"] = {
            "n": len(ult60), "median": round(median(ult60), 4), "max": round(max(ult60), 4),
            "p10": round(_pct(ult60, .1), 4), "p90": round(_pct(ult60, .9), 4),
        }
    per_start = {}
    for path in PATHS:
        per_start[path] = {}
        for prof in PROFILES:
            cell = records[k:k + per_start_runs]
            k += per_start_runs
            per_start[path][prof] = {"n_runs": per_start_runs, "win_rate": round(sum(x["won"] for x in cell) / per_start_runs, 4)}
    p = load_wave_params()
    required_dps = [round(curves.required_dps(w, p), 1) for w in range(1, p.main_quest_waves + 1)]
    # 构筑统计（站点「构筑」页的数据源）：按起始体系 / 词条 / 成型节奏 / 代表种子时间线
    meta = build_report.load_meta()
    builds = {"meta": meta}
    for prof in PROFILES:
        builds[prof] = build_report.aggregate_builds(slices[prof], required_dps, meta, profile=prof)
    return {
        "n_runs": n_runs,
        "per_start_runs": per_start_runs,
        "profiles": profiles,
        "per_start": per_start,
        "required_dps_per_wave": required_dps,
        "builds": builds,
        "targets": {k: list(v) for k, v in TARGETS.items()},
        "hero_kite": bool(run_sim_flags.HERO_KITE),        # 英雄打法：true = 会躲（默认），false = 站桩
        "target_status": {prof: band_status(profiles[prof]["win_rate"], TARGETS[prof]) for prof in PROFILES},
        "verdict": "；".join(
            f"{LABELS[prof]} {pct(profiles[prof]['win_rate'])}（目标带 {TARGETS[prof][0]*100:.0f}–{TARGETS[prof][1]*100:.0f}%）"
            for prof in PROFILES),
    }


def simulate(n_runs: int = N_RUNS, per_start_runs: int = PER_START_RUNS, parallel: bool = True) -> dict:
    """跑全部局并聚合。固定种子，结果可复现。"""
    jobs = [(prof, None, s) for prof in PROFILES for s in range(n_runs)]
    jobs += [(prof, path, s) for path in PATHS for prof in PROFILES for s in range(per_start_runs)]
    records = _run_jobs(jobs, parallel)
    return aggregate_records(records, n_runs, per_start_runs)


def write_json(data: dict | None = None) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / "run.json"
    if data is None:
        data = simulate()
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return path


def main() -> dict:
    print("\n═══ 完整 Run 蒙特卡洛（标准种子 × 2 画像 + 四起点矩阵）═══\n")
    data = simulate()
    for prof, a in data["profiles"].items():
        lo, hi = data["targets"][prof]
        band = {"ok": "✅", "edge": "≈ 贴线", "off": "⚠️ 偏离"}[data["target_status"][prof]]
        d = a["buy_done_wave"]
        print(f"  {prof:7s} 通关 {pct(a['win_rate']):>6} {band}（目标 {lo*100:.0f}–{hi*100:.0f}%）"
              f"  买完全部内容：p10/中位/p90 = w{d['p10']}/w{d['median']}/w{d['p90']}"
              f"（{d['never']} 局没买完）  中位死波 w{a['median_death_wave']}")
        # 占比打精确值（400 局里每局 0.25%，两位小数够）；日志里不取整，免得和站点的取整方式对不上
        share_pct = lambda share: f"{share * 100:.2f}".rstrip("0").rstrip(".")
        bands = "  ".join(f"{v['label']} {share_pct(v['deaths'] / a['n_runs'])}%" for v in a["death_bands"].values())
        print(f"          死亡分布：{bands}")
        lo_hp = a["low_hp_buckets"]
        print(f"          全程最低血量（活下来的局）：低于 20% {lo_hp['under_20']} 局、20–50% {lo_hp['20_to_50']} 局、"
              f"50% 以上 {lo_hp['50_plus']} 局；中位 {pct(a['survivor_min_hp_median'] or 0.0)}")
        if prof == "greedy" and a.get("ult_share_60"):
            u = a["ult_share_60"]
            print(f"          大招伤害占比（标准种子 {u['n']} 局）：中位 {pct(u['median'])}"
                  f"（p10 {pct(u['p10'])}、p90 {pct(u['p90'])}），最高 {pct(u['max'])}")
        rep, entry = a["lobby"]["pool_full_replace_per_run"], a["lobby"]["pool_full_at_lobby_entry"]
        first = entry["median_first_wave"]
        print(f"          池满抉择：{share_pct(rep['runs_with_any'])}% 的局替换过（每局中位 {rep['median']:g} 次）；"
              f"{share_pct(entry['runs_with_any'])}% 的局进大厅时池已满"
              + (f"（首次中位 w{first:g}）" if first is not None else ""))
        ch = a["challenge"]
        picks = (1, 4, 7, 10, 13, 16, 19, 20)      # 只到波数上限为止（之后没有挑战，逐波恒 0）
        print(f"          金币挑战（手动开启，只到第 {CHALLENGE_MAX_WAVE} 波）：每局中位开 {ch['tries_median']:g} 次、达成 {ch['wins_median']:g} 次；"
              f"打满 30 波的局挑战奖励中位 {ch['gold_median']:g} 金（占整局收入 {share_pct(ch['gold_share_median'])}%）")
        print("          逐波达成率：" + "  ".join(f"w{w} {share_pct(ch['win_rate_per_wave'][w - 1])}%" for w in picks) + "\n")
    print("  四起点（固定第一个种子）：")
    for path, cells in data["per_start"].items():
        print("   ", f"{path:13s}", "  ".join(f"{prof} {pct(c['win_rate'])}" for prof, c in cells.items()))
    path = write_json(data)
    print(f"\n  JSON: {path}")
    return data


if __name__ == "__main__":
    main()
