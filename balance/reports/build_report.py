"""构筑统计 — 把每局的构筑快照 + 事件聚合成站点「构筑」页的数据（写进 run.json 的 builds 段）。

为什么不能只看终局：这游戏会玩的玩家买完全部内容后，7 个体系全修满、11 条联动全触发；
终局快照几乎是同一个「全满」状态。构筑的差别在**轨迹**里：
  - 起始体系（4 个体系，决定伤害类型与开局节奏）
  - 装备里程碑词条（4 次三选一：输出 / 经济 / 生存 / 诅咒；重复可选）
  - 成型节奏（首条联动 / 首条 EX 在哪一波亮）
  - 失败局的半成品状态（新手早死时修到哪、有没有拿到词条）

所以按这几层输出：summary（终局收敛度）/ by_start / affixes / by_role / by_curse /
by_tendency / affix_combos / timing（成型节奏桶）/ synergies（各联动首次触发）/
timelines（代表种子时间线，按起始体系各挑一局）。
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from statistics import median

import yaml

BALANCE = Path(__file__).resolve().parent.parent
DATA_DIR = BALANCE / "data"

MAIN_PATHS = ("zhutian", "xingchenbian", "chongmei", "doupo")
RUNES = ("generic_phys", "generic_magic", "generic_summon")

# 装备里程碑词条的角色（按机制归一个主角色：输出 / 经济 / 生存；诅咒另用 is_curse 标）
AFFIX_ROLE = {
    # 输出（伤害 / 暴击 / 最终伤害 / 攻速 / 联动 / 羁绊效果）
    "atk_from_gold": "output", "crit_from_gold": "output", "devour_resonance": "output",
    "synergy_amp": "output", "burn_heaven": "output", "time_blade": "output",
    "glass_cannon": "output", "fragility": "output", "minimalism": "output",
    # 经济（金币 / 抽卡 / 刷新 / 里程碑机会）
    "gold_per_sec_plus": "economy", "gold_per_sec_plus_2": "economy",
    "kill_gold_plus": "economy", "kill_gold_plus_2": "economy",
    "gold_lump": "economy", "gold_lump_2": "economy",
    "gold_multiplier": "economy", "gold_multiplier_2": "economy",
    "double_gold_chance": "economy", "double_gold_chance_2": "economy",
    "bond_draw_discount": "economy", "extra_reroll": "economy",
    "equip_upgrade_discount": "economy", "misers_curse": "economy",
    "doom_pact": "economy", "blood_pact": "economy",
    # 生存（回血 / 生命上限）
    "holy_spring": "survival", "vitality_core": "survival",
}

TENDENCY_LABELS = {
    "output": "输出流",
    "economy": "经济流",
    "mixed": "混合流",
    "none": "无词条",
}

# 成型节奏（首条联动触发波次；None = 到死/结束都没触发联动）
TIMING_BUCKETS = (
    ("≤w10", 1, 10),
    ("w11–12", 11, 12),
    ("w13–15", 13, 15),
    ("w16–19", 16, 19),
    ("≥w20", 20, 30),
    ("未成型", None, None),
)


# ── 元数据 ──


def _role_from_effect(a: dict) -> str:
    eff = dict(a.get("effect") or {})
    for part in ("cost", "benefit"):
        eff.update(a.get(part) or {})
    keys = set(eff)
    if keys & {"gold_per_sec_delta", "per_kill_gold_delta", "gold_lump", "gold_mult", "gold_gain_mult",
               "double_gold_chance", "bond_draw_cost_delta", "equip_upgrade_cost_delta",
               "reroll_cap_delta", "draw_cost_mult", "legendary_draw_chance_mult"}:
        return "economy"
    if keys & {"hp_pct_delta", "hp_regen_pct_per_5s", "heal_on_kill_pct"}:
        return "survival"
    return "output"


def load_meta(data_dir: Path | str = DATA_DIR) -> dict:
    data_dir = Path(data_dir)
    bonds = yaml.safe_load((data_dir / "bonds.yaml").read_text(encoding="utf-8")) or {}
    paths = {
        p["id"]: {"name": p["name"], "realms": [r["name"] for r in p.get("realms", [])],
                  "n_realms": len(p.get("realms", []))}
        for p in bonds.get("paths", [])
    }
    syn_raw = yaml.safe_load((data_dir / "synergies.yaml").read_text(encoding="utf-8")) or {}
    synergies = {}
    for s in syn_raw.get("synergies", []):
        rarity = s.get("rarity") or "N"
        synergies[s["id"]] = {"name": s["name"], "rarity": rarity, "is_ex": rarity == "EX"}
    eq = yaml.safe_load((data_dir / "equipment.yaml").read_text(encoding="utf-8")) or {}
    affixes = {}
    for a in eq.get("affixes", []):
        polarity = a.get("polarity", "positive")
        affixes[a["id"]] = {
            "name": a["name"],
            "polarity": polarity,
            "is_curse": polarity == "curse",
            "role": AFFIX_ROLE.get(a["id"]) or _role_from_effect(a),
        }
    return {"paths": paths, "synergies": synergies, "affixes": affixes,
            "main_paths": list(MAIN_PATHS), "runes": list(RUNES)}


# ── 单局派生量 ──


def start_path_of(rec: dict, meta: dict) -> str:
    sp = rec.get("starting_path")
    if sp in meta["paths"]:
        return sp
    final = rec.get("final_path_realm") or {}
    for pid in final:
        if pid in meta["paths"] and pid in meta["main_paths"]:
            return pid
    return "none"


def first_synergy_wave(rec: dict) -> int | None:
    waves = list((rec.get("synergy_first_wave") or {}).values())
    return min(waves) if waves else None


def first_ex(rec: dict, meta: dict) -> tuple[int | None, str | None]:
    """首个 EX 联动：(波次, 联动 id)。同波多条按 synergies.yaml 的定义顺序取第一条。"""
    order = list(meta["synergies"])
    cands = []
    for sid, wave in (rec.get("synergy_first_wave") or {}).items():
        if meta["synergies"].get(sid, {}).get("is_ex"):
            cands.append((int(wave), order.index(sid) if sid in order else 999, sid))
    if not cands:
        return None, None
    wave, _, sid = min(cands)
    return wave, sid


def maxed_count(rec: dict, meta: dict) -> int:
    final = rec.get("final_path_realm") or {}
    return sum(1 for pid, info in meta["paths"].items() if final.get(pid, 0) >= info["n_realms"])


def affix_tendency(rec: dict, meta: dict) -> str:
    ids = rec.get("equip_affix_ids") or []
    if not ids:
        return "none"
    roles = [meta["affixes"].get(a, {}).get("role", "output") for a in ids]
    out_n, econ_n = roles.count("output"), roles.count("economy")
    if out_n >= 2 or (out_n == 1 and econ_n == 0):
        return "output"
    if econ_n >= 2 or (econ_n >= 1 and out_n == 0):
        return "economy"
    return "mixed"


def _headroom(rec: dict, required_dps: list[float], wave: int) -> float | None:
    dps = rec.get("dps_per_wave") or []
    if len(dps) >= wave and wave >= 1 and dps[wave - 1] > 0 and required_dps[wave - 1] > 0:
        return dps[wave - 1] / required_dps[wave - 1]
    return None


def _share(num: int, den: int) -> float:
    return round(num / den, 4) if den else 0.0


def _median(xs):
    xs = [x for x in xs if x is not None]
    return median(xs) if xs else None


def _round_opt(x, digits: int = 4):
    return None if x is None else round(x, digits)


# ── 分组统计 ──


def _group_stats(group: list[dict], required_dps: list[float], meta: dict) -> dict:
    n = len(group)
    wins = sum(1 for r in group if r.get("won"))
    losses = [r for r in group if not r.get("won")]
    syn_waves = [first_synergy_wave(r) for r in group]
    syn_formed = [w for w in syn_waves if w is not None]
    ex_waves = [first_ex(r, meta)[0] for r in group]
    ex_formed = [w for w in ex_waves if w is not None]
    headroom = {}
    for wave in (20, 25, 28):
        vals = [_headroom(r, required_dps, wave) for r in group]
        vals = [v for v in vals if v is not None]
        headroom[f"w{wave}"] = {"median": round(median(vals), 2) if vals else None, "n": len(vals)}
    return {
        "n_runs": n,
        "wins": wins,
        "win_rate": _share(wins, n) if n else None,
        "median_death_wave": round(median(r["death_wave"] for r in losses), 1) if losses else None,
        "first_synergy_rate": _share(len(syn_formed), n),
        "median_first_synergy_wave": _round_opt(median(syn_formed), 1) if syn_formed else None,
        "formed_by_w20_share": _share(sum(1 for w in syn_formed if w <= 20), n),
        "median_first_ex_wave": _round_opt(median(ex_formed), 1) if ex_formed else None,
        "headroom": headroom,
    }


def _bucket_rows(records: list[dict], required_dps: list[float], meta: dict,
                 labels_and_lo_hi, key_fn) -> list[dict]:
    rows = []
    n = len(records)
    for label, lo, hi in labels_and_lo_hi:
        if lo is None:
            group = [r for r in records if key_fn(r) is None]
        else:
            group = [r for r in records if key_fn(r) is not None and lo <= key_fn(r) <= hi]
        stats = _group_stats(group, required_dps, meta) if group else {}
        rows.append({
            "label": label,
            "n_runs": len(group),
            "share": _share(len(group), n),
            "win_rate": stats.get("win_rate"),
            "median_death_wave": stats.get("median_death_wave"),
            "headroom_w20": (stats.get("headroom") or {}).get("w20", {}).get("median"),
        })
    return rows


# ── 代表种子时间线 ──


def _pick_representative(group: list[dict], required_dps: list[float], meta: dict) -> dict | None:
    """同一组里挑一局代表：胜率 ≥ 50% 选通关局（首条联动波次最接近组中位）；
    胜率 < 50% 选失败局（死波最接近失败组中位）——新手组里多展示早死的半成品状态，而不是只挑赢家。"""
    if not group:
        return None
    n = len(group)
    wins = [r for r in group if r.get("won")]
    losses = [r for r in group if not r.get("won")]
    if n and len(wins) / n >= 0.5 and wins:
        pool = wins
        syn = [first_synergy_wave(r) for r in pool]
        formed = [w for w in syn if w is not None]
        if formed:
            target = median(formed)
            return min(pool, key=lambda r: (
                abs((first_synergy_wave(r) if first_synergy_wave(r) is not None else target + 10) - target),
                r["seed"]))
        target_wave = median(r["death_wave"] for r in pool)
        return min(pool, key=lambda r: (abs(r["death_wave"] - target_wave), r["seed"]))
    pool = losses or wins or group
    target_wave = median(r["death_wave"] for r in pool)
    return min(pool, key=lambda r: (abs(r["death_wave"] - target_wave), r["seed"]))


def _timeline(rec: dict, profile: str, meta: dict) -> dict:
    order = list(meta["synergies"])
    syn_events = sorted(
        ([int(w), sid] for sid, w in (rec.get("synergy_first_wave") or {}).items()),
        key=lambda x: (x[0], order.index(x[1]) if x[1] in order else 999))
    return {
        "seed": rec.get("seed"),
        "profile": profile,
        "starting_path": start_path_of(rec, meta),
        "start_name": meta["paths"].get(start_path_of(rec, meta), {}).get("name", ""),
        "won": bool(rec.get("won")),
        "death_wave": rec.get("death_wave"),
        "done_wave": rec.get("done_wave"),
        "first_synergy_wave": first_synergy_wave(rec),
        "first_ex_wave": first_ex(rec, meta)[0],
        "equip_level": rec.get("equip_level"),
        "affix_ids": list(rec.get("equip_affix_ids") or []),
        "dps_per_wave": list(rec.get("dps_per_wave") or []),
        "hp_per_wave": list(rec.get("hp_per_wave") or []),
        "realm_events": [list(x) for x in (rec.get("realm_events") or [])],
        "affix_events": [list(x) for x in (rec.get("affix_events") or [])],
        "synergy_events": syn_events,
    }


# ── 主入口 ──


def aggregate_builds(records: list[dict], required_dps: list[float], meta: dict | None = None,
                     profile: str = "") -> dict:
    meta = meta or load_meta()
    n = len(records)
    affix_all = [list(r.get("equip_affix_ids") or []) for r in records]
    affix_sets = [set(ids) for ids in affix_all]
    syn_waves = [first_synergy_wave(r) for r in records]
    ex_waves = [first_ex(r, meta)[0] for r in records]
    syn_counts = [len(r.get("synergies") or []) for r in records]
    done_waves = [r.get("done_wave") for r in records if r.get("done_wave") != 99]

    combos = Counter(tuple(sorted(s)) for s in affix_sets if s)
    start_counts = Counter(start_path_of(r, meta) for r in records)
    curse_runs = sum(1 for ids in affix_all
                     if any(meta["affixes"].get(a, {}).get("is_curse") for a in ids))

    summary = {
        "n_runs": n,
        "starting_path_share": {pid: _share(start_counts.get(pid, 0), n) for pid in meta["main_paths"]},
        "all_paths_maxed_share": _share(sum(1 for r in records if maxed_count(r, meta) == len(meta["paths"])), n),
        "all_synergies_share": _share(sum(1 for c in syn_counts if c == len(meta["synergies"])), n),
        "median_synergies": round(median(syn_counts), 1) if syn_counts else None,
        "median_affixes": round(median(len(ids) for ids in affix_all), 1) if n else None,
        "curse_run_share": _share(curse_runs, n),
        "distinct_affix_combos": len(combos),
        "top_affix_combo_share": _share(combos.most_common(1)[0][1], n) if combos else 0.0,
        "first_synergy_formed_share": _share(sum(1 for w in syn_waves if w is not None), n),
        "median_first_synergy_wave": _round_opt(_median([w for w in syn_waves if w is not None]), 1),
        "median_first_ex_wave": _round_opt(_median([w for w in ex_waves if w is not None]), 1),
        "median_done_wave": _round_opt(_median(done_waves), 1),
    }

    # 起始体系
    by_start = []
    for pid in list(meta["main_paths"]) + (["none"] if start_counts.get("none") else []):
        group = [r for r in records if start_path_of(r, meta) == pid]
        if not group:
            continue
        stats = _group_stats(group, required_dps, meta)
        by_start.append({
            "id": pid,
            "name": meta["paths"].get(pid, {}).get("name", "未解锁体系"),
            "share": _share(len(group), n),
            **stats,
        })

    # 词条影响
    affixes = []
    for aid, info in meta["affixes"].items():
        picked = [i for i, s in enumerate(affix_sets) if aid in s]
        others = [i for i, s in enumerate(affix_sets) if aid not in s]
        n_runs = len(picked)
        wins_with = sum(1 for i in picked if records[i].get("won"))
        wins_without = sum(1 for i in others if records[i].get("won"))
        win_with = _share(wins_with, len(picked)) if picked else None
        win_without = _share(wins_without, len(others)) if others else None
        pick_waves = []
        for r in records:
            for w, a in (r.get("affix_events") or []):
                if a == aid:
                    pick_waves.append(w)
                    break
        hr20 = [_headroom(records[i], required_dps, 20) for i in picked]
        hr20 = [v for v in hr20 if v is not None]
        affixes.append({
            "id": aid,
            "name": info["name"],
            "role": info["role"],
            "is_curse": info["is_curse"],
            "n_runs": n_runs,
            "n_picks": sum(ids.count(aid) for ids in affix_all),
            "pick_rate": _share(n_runs, n),
            "win_rate_with": win_with,
            "win_rate_without": win_without,
            "lift": round(win_with - win_without, 4) if win_with is not None and win_without is not None else None,
            "median_pick_wave": _round_opt(median(pick_waves), 1) if pick_waves else None,
            "headroom_w20_with": round(median(hr20), 2) if hr20 else None,
        })

    # 按角色数量 / 诅咒数量 / 倾向
    def _role_count(ids: list[str], role: str) -> int:
        return sum(1 for a in ids if meta["affixes"].get(a, {}).get("role") == role)

    def _role_bucket_rows(role: str | None, labels: tuple[str, ...], fn) -> list[dict]:
        rows = []
        for label, lo, hi in labels:
            group = [r for r in records if lo <= fn(r) <= hi]
            stats = _group_stats(group, required_dps, meta) if group else {}
            rows.append({"label": label, "n_runs": len(group), "share": _share(len(group), n),
                         "win_rate": stats.get("win_rate"),
                         "median_death_wave": stats.get("median_death_wave")})
        return rows

    count_buckets = (("0", 0, 0), ("1", 1, 1), ("2", 2, 2), ("3+", 3, 99))
    by_role = {
        role: _role_bucket_rows(role, count_buckets, lambda r, role=role: _role_count(r.get("equip_affix_ids") or [], role))
        for role in ("output", "economy", "survival")
    }
    curse_count = lambda r: sum(1 for a in (r.get("equip_affix_ids") or [])
                                if meta["affixes"].get(a, {}).get("is_curse"))
    by_curse = _role_bucket_rows(None, (("0", 0, 0), ("1", 1, 1), ("2+", 2, 99)), curse_count)

    by_tendency = []
    for key in ("output", "economy", "mixed", "none"):
        group = [r for r in records if affix_tendency(r, meta) == key]
        if not group:
            continue
        stats = _group_stats(group, required_dps, meta)
        by_tendency.append({"id": key, "label": TENDENCY_LABELS[key], "share": _share(len(group), n), **stats})

    affix_combos = []
    for combo, count in combos.most_common(12):
        group = [records[i] for i, s in enumerate(affix_sets) if tuple(sorted(s)) == combo]
        stats = _group_stats(group, required_dps, meta)
        affix_combos.append({
            "ids": list(combo),
            "names": [meta["affixes"].get(a, {}).get("name", a) for a in combo],
            "n_runs": count,
            "share": _share(count, n),
            "win_rate": stats["win_rate"],
            "median_death_wave": stats["median_death_wave"],
            "curse_count": sum(1 for a in combo if meta["affixes"].get(a, {}).get("is_curse")),
        })

    # 成型节奏
    timing_buckets = _bucket_rows(records, required_dps, meta, TIMING_BUCKETS, first_synergy_wave)

    # 各联动首次触发波次
    synergy_rows = []
    for sid, info in meta["synergies"].items():
        group = [r for r in records if sid in (r.get("synergy_first_wave") or {})]
        waves = [int(r["synergy_first_wave"][sid]) for r in group]
        wins = sum(1 for r in group if r.get("won"))
        synergy_rows.append({
            "id": sid,
            "name": info["name"],
            "rarity": info["rarity"],
            "is_ex": info["is_ex"],
            "n_runs": len(group),
            "trigger_rate": _share(len(group), n),
            "median_wave": _round_opt(median(waves), 1) if waves else None,
            "p25_wave": _round_opt(_quantile(waves, 0.25), 1) if waves else None,
            "p75_wave": _round_opt(_quantile(waves, 0.75), 1) if waves else None,
            "win_rate_with": _share(wins, len(group)) if group else None,
        })

    # 起始体系 × 词条倾向（小矩阵）
    start_tendency = []
    for pid in meta["main_paths"]:
        row = {"id": pid, "name": meta["paths"].get(pid, {}).get("name", pid), "cells": {}}
        for key in ("output", "economy", "mixed", "none"):
            group = [r for r in records if start_path_of(r, meta) == pid and affix_tendency(r, meta) == key]
            if group:
                wins = sum(1 for r in group if r.get("won"))
                row["cells"][key] = {"n_runs": len(group), "win_rate": _share(wins, len(group))}
        if row["cells"]:
            start_tendency.append(row)

    # 代表种子时间线：每个起始体系一条
    timelines = []
    for pid in meta["main_paths"]:
        group = [r for r in records if start_path_of(r, meta) == pid]
        rep = _pick_representative(group, required_dps, meta)
        if rep is not None:
            timelines.append(_timeline(rep, profile, meta))

    return {
        "summary": summary,
        "by_start": by_start,
        "affixes": affixes,
        "by_role": by_role,
        "by_curse": by_curse,
        "by_tendency": by_tendency,
        "start_tendency": start_tendency,
        "affix_combos": affix_combos,
        "timing": {"buckets": timing_buckets},
        "synergies": synergy_rows,
        "timelines": timelines,
    }


def _quantile(xs: list[float], f: float):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(f * len(xs)))] if xs else None
