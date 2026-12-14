"""设计意图评估 — 把 targets.yaml 的「意图 → 指标 → 目标带」对照实测 JSON，判达标 / 偏离 / 挂起。

数据流：
  data/targets.yaml（人写的预期）
    + reports/out/{run,curves,walkthrough,tests}.json（构建时实测）
    → reports/out/intents.json（每条意图的当前读数 / 状态 / 汇总）
    → site/intents.html（「设计意图」页）、CI 的 GITHUB_STEP_SUMMARY、history.jsonl

状态：
  ok         在目标带内
  edge       贴线（超出带但仍在 edge 容差内）
  off        偏离目标带
  info       没有目标带，只展示读数（观察指标）
  no_data    指标还没有读数（例如模拟器还没建模的验收）
  suspended  已知出带、验收挂起（不计入 CI 门禁；原因写在 targets.yaml 的 note）

门禁：level=must 且状态不是 ok / suspended → gate_failures() 非空，CI 失败。
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import yaml

BALANCE = Path(__file__).resolve().parent.parent
DATA_DIR = BALANCE / "data"
REPORTS_DIR = Path(__file__).resolve().parent / "out"
TARGETS_PATH = DATA_DIR / "targets.yaml"

LEVELS = ("must", "want", "info")
FORMATS = ("pct", "pp", "wave", "num")

# 所有可用的指标名（collect_metrics 一定会给出这些键；没有读数时值为 None）。
# 新增指标时两边一起改：collect_metrics() 里算，这里登记。
METRIC_KEYS = (
    "win_rate.greedy", "win_rate.novice",
    "ult.share_median", "ult.share_max",
    "buy_done_median.greedy", "buy_done_median.novice",
    "pool_full_replace.greedy", "pool_full_replace.novice",
    "challenge_gold_share.greedy", "challenge_gold_share.novice",
    "synergy_trigger_rate.greedy", "synergy_trigger_rate.novice",
    "start.spread.greedy", "start.spread.novice",
    "debuff.reroll_use_rate", "debuff.remove_use_rate", "debuff.winrate_gap",
)


# ── 百分数（十进制四舍五入；与 run_report.pct / build_site._pct 同口径）──


def pct(x: float, digits: int = 1) -> str:
    q = Decimal(str(float(x))) * 100
    return f"{q.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP):.{digits}f}%"


def _pp(x: float, digits: int = 1) -> str:
    q = Decimal(str(float(x))) * 100
    return f"{q.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP):.{digits}f}"


def format_value(value, fmt: str = "pct") -> str:
    """把指标值渲染成人话；没有读数给「—」（不能漏出 None）。"""
    if value is None:
        return "—"
    if fmt == "pct":
        return pct(value, 1)
    if fmt == "pp":
        return f"{_pp(value, 1)} 个点"
    if fmt == "wave":
        return "没买完" if value == 99 else f"w{value:g}"
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def format_band(band, fmt: str = "pct") -> str:
    if not band:
        return "—"
    lo, hi = band
    if fmt == "pct":
        if lo == 0 and hi == 0:
            return "0%"
        return f"≤{pct(hi, 0)}" if lo == 0 else f"{pct(lo, 0).replace('%', '')}–{pct(hi, 0)}"
    if fmt == "pp":
        return f"≤{_pp(hi, 0)} 个点" if lo == 0 else f"{_pp(lo, 0)}–{_pp(hi, 0)} 个点"
    if fmt == "wave":
        return f"w{lo:g}–w{hi:g}"
    return f"≤{hi:g}" if lo == 0 else f"{lo:g}–{hi:g}"


# ── 读取 / 校验 targets.yaml ──


def load_targets(path: Path | str = TARGETS_PATH) -> list[dict]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    intents = raw.get("intents") or []
    if not isinstance(intents, list) or not intents:
        raise ValueError("targets.yaml 里没有 intents 列表")
    seen = set()
    for i, t in enumerate(intents):
        for key in ("id", "title", "intent", "metric", "level", "gdd"):
            if not t.get(key):
                raise ValueError(f"targets[{i}] 缺少 {key}")
        tid = t["id"]
        if tid in seen:
            raise ValueError(f"targets[{i}] id 重复：{tid}")
        seen.add(tid)
        if t["metric"] not in METRIC_KEYS:
            raise ValueError(f"targets[{tid}] 未知指标 {t['metric']}（可用：{', '.join(METRIC_KEYS)}）")
        if t["level"] not in LEVELS:
            raise ValueError(f"targets[{tid}] 未知 level {t['level']}（可用：{LEVELS}）")
        if t.get("format", "pct") not in FORMATS:
            raise ValueError(f"targets[{tid}] 未知 format {t.get('format')}（可用：{FORMATS}）")
        band = t.get("band")
        if band is not None:
            if not isinstance(band, (list, tuple)) or len(band) != 2 or band[0] > band[1]:
                raise ValueError(f"targets[{tid}] band 必须是 [下沿, 上沿] 且下沿 ≤ 上沿：{band}")
        if t["level"] == "must" and band is None:
            raise ValueError(f"targets[{tid}] level=must 必须给出 band")
        if t.get("edge", 0) < 0:
            raise ValueError(f"targets[{tid}] edge 不能为负")
    return intents


# ── 读数 ──


def _load_report(reports_dir: Path, name: str):
    path = Path(reports_dir) / f"{name}.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _dig(data, path: str):
    cur = data
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
    return cur


def collect_metrics(reports_dir: Path | str = REPORTS_DIR) -> dict[str, float | None]:
    """从 reports/out/*.json 收集所有指标读数。缺报告 / 缺字段 = None（不瞎补）。"""
    reports_dir = Path(reports_dir)
    run = _load_report(reports_dir, "run")
    out: dict[str, float | None] = {k: None for k in METRIC_KEYS}
    if not run:
        return out
    profiles = run.get("profiles") or {}
    for prof in ("greedy", "novice"):
        p = profiles.get(prof) or {}
        out[f"win_rate.{prof}"] = p.get("win_rate")
        out[f"buy_done_median.{prof}"] = _dig(p, "buy_done_wave.median")
        out[f"pool_full_replace.{prof}"] = _dig(p, "lobby.pool_full_replace_per_run.runs_with_any")
        out[f"challenge_gold_share.{prof}"] = _dig(p, "challenge.gold_share_median")
        out[f"synergy_trigger_rate.{prof}"] = p.get("synergy_trigger_rate")

    greedy = profiles.get("greedy") or {}
    # 大招验收口径（GDD §11）：标准种子 60 局的伤害占比中位 / 单局最高。
    # run_report 在 profiles.greedy.ult_share_60 写这组读数；没有时退回整组画像的 ult_share（如果有）。
    ult = greedy.get("ult_share_60") or greedy.get("ult_share") or {}
    out["ult.share_median"] = ult.get("median")
    out["ult.share_max"] = ult.get("max")

    per_start = run.get("per_start") or {}
    for prof in ("greedy", "novice"):
        vals = [_dig(cell, f"{prof}.win_rate") for cell in per_start.values()]
        vals = [v for v in vals if isinstance(v, (int, float))]
        if vals:
            out[f"start.spread.{prof}"] = round(max(vals) - min(vals), 4)

    # Boss Debuff 应对道具（GDD §13）：模拟器还没有建模「换 / 删」决策时没有这块数据 → None。
    # 约定由 run_report 将来写在 run.json 顶层 debuff 段（reroll_use_rate / remove_use_rate / winrate_gap）。
    debuff = run.get("debuff") or {}
    out["debuff.reroll_use_rate"] = debuff.get("reroll_use_rate")
    out["debuff.remove_use_rate"] = debuff.get("remove_use_rate")
    out["debuff.winrate_gap"] = debuff.get("winrate_gap")
    return out


def _base_status(value, band, edge: float) -> str:
    if value is None:
        return "no_data"
    if band is None:
        return "info"
    lo, hi = band
    if lo <= value <= hi:
        return "ok"
    return "edge" if lo - edge <= value <= hi + edge else "off"


def evaluate(targets: list[dict], metrics: dict) -> list[dict]:
    """逐条判状态。返回的每条带 raw_status（挂起前的判定），页面可以据此说明「挂起但已回到带内」。"""
    results = []
    for t in targets:
        value = metrics.get(t["metric"])
        raw = _base_status(value, t.get("band"), float(t.get("edge", 0.0)))
        status = raw
        if t.get("suspended") and raw in ("off", "edge"):
            status = "suspended"          # 挂起：仍然显示偏离，但不挡门禁
        results.append({
            **t,
            "format": t.get("format", "pct"),
            "edge": float(t.get("edge", 0.0)),
            "suspended": bool(t.get("suspended", False)),
            "value": value,
            "raw_status": raw,
            "status": status,
        })
    return results


def summarize(results: list[dict]) -> dict:
    counts = {k: 0 for k in ("ok", "edge", "off", "info", "no_data", "suspended")}
    for r in results:
        counts[r["status"]] += 1
    must = [r for r in results if r["level"] == "must"]
    failures = [r["id"] for r in must if r["status"] not in ("ok", "suspended")]
    return {
        **counts,
        "total": len(results),
        "must_total": len(must),
        "must_ok": sum(1 for r in must if r["status"] == "ok"),
        "must_suspended": sum(1 for r in must if r["status"] == "suspended"),
        "gate_ok": not failures,
        "gate_failures": failures,
        "headline": (
            f"必须项 {sum(1 for r in must if r['status'] == 'ok')}/{len(must)} 达标"
            + (f"，{sum(1 for r in must if r['status'] == 'suspended')} 项挂起" if any(r["status"] == "suspended" for r in must) else "")
            + (f"；偏离：{', '.join(failures)}" if failures else "")
        ),
    }


def evaluate_reports(reports_dir: Path | str = REPORTS_DIR,
                     targets_path: Path | str = TARGETS_PATH) -> dict:
    targets = load_targets(targets_path)
    metrics = collect_metrics(reports_dir)
    results = evaluate(targets, metrics)
    return {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "summary": summarize(results),
        "intents": results,
        "metrics": metrics,
    }


def write_json(data: dict | None = None, out_dir: Path | str = REPORTS_DIR) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "intents.json"
    if data is None:
        data = evaluate_reports(out_dir)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


# ── 给 CI 的 Markdown 摘要（GITHUB_STEP_SUMMARY）──

_STATUS_MARK = {"ok": "✅", "edge": "≈", "off": "❌", "info": "·", "no_data": "❓", "suspended": "⏸"}
_STATUS_LABEL = {"ok": "达标", "edge": "贴线", "off": "偏离", "info": "观察", "no_data": "无读数", "suspended": "挂起"}


def markdown_summary(data: dict) -> str:
    s = data["summary"]
    lines = [
        "## 设计意图门禁",
        "",
        f"**{s['headline']}**",
        "",
        "| 状态 | 分组 | 意图 | 当前读数 | 目标带 | 出处 |",
        "|---|---|---|---:|---:|---|",
    ]
    for r in data["intents"]:
        lines.append(
            f"| {_STATUS_MARK[r['status']]} {_STATUS_LABEL[r['status']]} | {r.get('group', '')} | "
            f"{r['title']} | {format_value(r['value'], r['format'])} | "
            f"{format_band(r.get('band'), r['format'])} | {r['gdd']} |")
    return "\n".join(lines) + "\n"


def gate_failures(data: dict) -> list[str]:
    return list(data["summary"]["gate_failures"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="评估设计意图（targets.yaml × reports/out/*.json）")
    ap.add_argument("--targets", default=str(TARGETS_PATH))
    ap.add_argument("--reports-dir", default=str(REPORTS_DIR))
    ap.add_argument("--gate", action="store_true", help="must 项出带则退出码 1")
    ap.add_argument("--step-summary", action="store_true", help="输出 Markdown 摘要（写 GITHUB_STEP_SUMMARY）")
    args = ap.parse_args(argv)

    data = evaluate_reports(args.reports_dir, args.targets)
    path = write_json(data, args.reports_dir)
    s = data["summary"]
    print(f"\n═══ 设计意图（{args.targets} × {args.reports_dir}）═══\n")
    for r in data["intents"]:
        mark = _STATUS_MARK[r["status"]]
        print(f"  {mark} {r['status']:9s} {r['title']:<22s} {format_value(r['value'], r['format']):>8s}"
              f"  目标带 {format_band(r.get('band'), r['format']):<12s} {r['gdd']}")
    print(f"\n  {s['headline']}")
    print(f"  JSON: {path}\n")

    md = markdown_summary(data)
    if args.step_summary:
        dest = os.environ.get("GITHUB_STEP_SUMMARY")
        if dest:
            with open(dest, "a", encoding="utf-8") as f:
                f.write(md)
        else:
            print(md)

    failures = gate_failures(data)
    if args.gate and failures:
        print(f"❌ 必须守住的设计意图偏离：{', '.join(failures)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
