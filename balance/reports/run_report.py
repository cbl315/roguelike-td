"""完整 Run 蒙特卡洛报告 — 标准种子 × 两个画像的通关率 / 死亡分布 / 购买节奏 → JSON。

数据与展示分离：simulate() 返回结构化 dict，write_json() 落盘；build_site / charts 只读 JSON。
GDD 的校准表用的是同一组种子（0..N-1）：站点上的数字应当与 GDD §14.9 一致——
对不上，说明有人改了数值没更新文档（或反之）。

画像（td_balance.strategy）：
  greedy  SimpleStrategy  会玩的：追最优卡，词条估值只算金币
  novice  NoviceStrategy  新手：买得散、不追最优
目标带（GDD §10）：贪心 40–55%（现档锚 42%）、新手 30–40%。
四起点矩阵：固定第一个种子 = 指定体系（fixed_path），每格 PER_START_RUNS 局。
"""
from __future__ import annotations

import json
import os
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import mean, median
from typing import NamedTuple

from td_balance import curves
from td_balance.economy import load_economy_params
from td_balance.loader import load_wave_params
from td_balance.player import ActionType
from td_balance.run_sim import simulate_run
from td_balance.strategy import NoviceStrategy, SimpleStrategy

OUT_DIR = Path(__file__).resolve().parent / "out"
N_RUNS = 400              # 每个画像的局数 = 标准种子 0..N-1（与 GDD 校准表同口径）
PER_START_RUNS = 300      # 四起点矩阵每格局数
PATHS = ("zhutian", "xingchenbian", "chongmei", "doupo")
PROFILES = {"greedy": SimpleStrategy, "novice": NoviceStrategy}
LABELS = {"greedy": "贪心（会玩的）", "novice": "新手"}
TARGETS = {"greedy": (0.40, 0.55), "novice": (0.30, 0.40)}
EDGE = 0.015              # 离目标带这么近算「贴线」（400 局的抽样误差约 ±2 个点）
DEATH_BANDS = (("early", "w12 及以前", 1, 12), ("mid", "w13–20", 13, 20),
               ("late", "w21–27", 21, 27), ("final", "w28–30", 28, 30))
NEVER = 99                # 这局没买完全部内容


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

    def spend(state, pools, econ, wave=1, wave_params=None, reroll_delta=0):
        gold_in = state.gold
        full_on_entry = state.bond_pool_full      # 进这间大厅时池子已经满了（满着跨过了上一波）
        acts = base(state, pools, econ, wave, wave_params, reroll_delta)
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
    return {
        "won": r.won,
        "death_wave": r.death_wave,
        "death_hp_pct": r.death_hp_pct,
        "dps_per_wave": r.dps_per_wave,
        "final_gold": r.final_gold,
        "bonds_drawn": r.bonds_drawn,
        "devoured_realms": r.devoured_realms,
        "synergies": r.synergies_triggered,
        "starting_path": strat.starting_path,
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


def _lobby_stats(records: list[dict], starting_gold: float) -> dict:
    """大厅逐波统计（真实对局里记的）：每波收入 / 操作数 / 抽卡 / 刷新 / 波末剩金 + 池满抉择的两种口径。"""
    reached = lambda x, w: len(x["lobby"]) >= w       # 打到过第 w 波 = 进过它前面那间大厅
    col = lambda w, name: [getattr(x["lobby"][w - 1], name) for x in records if reached(x, w)]
    med = lambda xs: median(xs) if xs else 0.0        # 没有局打到这一波时记 0
    rate = lambda xs: round(sum(1 for r in xs if r > 0) / len(xs), 3) if xs else 0.0
    # 第 w 项 = 进第 w 波前那间大厅里的新增收入（= 上一波战斗的收入；第 1 项是开局，恒为 0）
    income = []
    for x in records:
        run, prev = [], starting_gold
        for row in x["lobby"]:
            run.append(row.gold_in - prev)
            prev = row.gold_out
        income.append(run)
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


def _aggregate(records: list[dict]) -> dict:
    """一组同画像的局 → 聚合统计。"""
    n = len(records)
    wins = [x for x in records if x["won"]]
    losses = [x for x in records if not x["won"]]
    death_counter = Counter(x["death_wave"] for x in losses)
    med_death = median(x["death_wave"] for x in losses) if losses else 31

    hp_buckets = {"0-5%": 0, "5-20%": 0, "20-50%": 0, "50-100%": 0}
    for x in losses:
        hp = x["death_hp_pct"]
        key = "0-5%" if hp < 0.05 else "5-20%" if hp < 0.20 else "20-50%" if hp < 0.50 else "50-100%"
        hp_buckets[key] += 1

    dps_median = []
    for w in range(1, 31):
        vals = [x["dps_per_wave"][w - 1] for x in records if len(x["dps_per_wave"]) >= w]
        dps_median.append(round(median(vals), 1) if vals else 0.0)

    done = [x["done_wave"] for x in records]
    trig = [x for x in records if x["synergies"]]
    notrig = [x for x in records if not x["synergies"]]
    gold = [x["final_gold"] for x in records if x["won"] or x["death_wave"] > 20]
    return {
        "n_runs": n,
        "wins": len(wins),
        "win_rate": round(len(wins) / n, 4),
        "median_death_wave": med_death,
        "death_wave_distribution": dict(sorted(death_counter.items())),
        "death_bands": {
            key: {"label": label, "deaths": sum(c for w, c in death_counter.items() if lo <= w <= hi)}
            for key, label, lo, hi in DEATH_BANDS},
        "death_hp_buckets": hp_buckets,
        "dps_median_per_wave": dps_median,
        "buy_done_wave": {"p10": _pct(done, .1), "median": _pct(done, .5), "p90": _pct(done, .9),
                          "never": sum(1 for d in done if d == NEVER)},
        "devoured_realms_median": median(x["devoured_realms"] for x in records),
        "bonds_drawn_median": median(x["bonds_drawn"] for x in records),
        "final_gold_median": round(median(gold), 1) if gold else 0.0,
        "synergy_trigger_rate": round(len(trig) / n, 3),
        "win_rate_with_synergy": round(sum(x["won"] for x in trig) / len(trig), 3) if trig else None,
        "win_rate_without_synergy": round(sum(x["won"] for x in notrig) / len(notrig), 3) if notrig else None,
        "lobby": _lobby_stats(records, load_economy_params().starting_gold),
    }


def simulate(n_runs: int = N_RUNS, per_start_runs: int = PER_START_RUNS, parallel: bool = True) -> dict:
    """跑全部局并聚合。固定种子，结果可复现。"""
    jobs = [(prof, None, s) for prof in PROFILES for s in range(n_runs)]
    jobs += [(prof, path, s) for path in PATHS for prof in PROFILES for s in range(per_start_runs)]
    records = _run_jobs(jobs, parallel)
    k = 0
    profiles = {}
    for prof in PROFILES:
        profiles[prof] = _aggregate(records[k:k + n_runs])
        k += n_runs
    per_start = {}
    for path in PATHS:
        per_start[path] = {}
        for prof in PROFILES:
            cell = records[k:k + per_start_runs]
            k += per_start_runs
            per_start[path][prof] = {"n_runs": per_start_runs, "win_rate": round(sum(x["won"] for x in cell) / per_start_runs, 4)}
    p = load_wave_params()
    return {
        "n_runs": n_runs,
        "per_start_runs": per_start_runs,
        "profiles": profiles,
        "per_start": per_start,
        "required_dps_per_wave": [round(curves.required_dps(w, p), 1) for w in range(1, p.main_quest_waves + 1)],
        "targets": {k: list(v) for k, v in TARGETS.items()},
        "target_status": {prof: band_status(profiles[prof]["win_rate"], TARGETS[prof]) for prof in PROFILES},
        "verdict": "；".join(
            f"{LABELS[prof]} {profiles[prof]['win_rate']*100:.1f}%（目标带 {TARGETS[prof][0]*100:.0f}–{TARGETS[prof][1]*100:.0f}%）"
            for prof in PROFILES),
    }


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
        print(f"  {prof:7s} 通关 {a['win_rate']*100:5.1f}% {band}（目标 {lo*100:.0f}–{hi*100:.0f}%）"
              f"  买完全部内容：p10/中位/p90 = w{d['p10']}/w{d['median']}/w{d['p90']}"
              f"（{d['never']} 局没买完）  中位死波 w{a['median_death_wave']}")
        # 占比打精确值（400 局里每局 0.25%，两位小数够）；日志里不取整，免得和站点的取整方式对不上
        share_pct = lambda share: f"{share * 100:.2f}".rstrip("0").rstrip(".")
        bands = "  ".join(f"{v['label']} {share_pct(v['deaths'] / a['n_runs'])}%" for v in a["death_bands"].values())
        print(f"          死亡分布：{bands}")
        rep, entry = a["lobby"]["pool_full_replace_per_run"], a["lobby"]["pool_full_at_lobby_entry"]
        first = entry["median_first_wave"]
        print(f"          池满抉择：{share_pct(rep['runs_with_any'])}% 的局替换过（每局中位 {rep['median']:g} 次）；"
              f"{share_pct(entry['runs_with_any'])}% 的局进大厅时池已满"
              + (f"（首次中位 w{first:g}）" if first is not None else "") + "\n")
    print("  四起点（固定第一个种子）：")
    for path, cells in data["per_start"].items():
        print("   ", f"{path:13s}", "  ".join(f"{prof} {c['win_rate']*100:5.1f}%" for prof, c in cells.items()))
    path = write_json(data)
    print(f"\n  JSON: {path}")
    return data


if __name__ == "__main__":
    main()
