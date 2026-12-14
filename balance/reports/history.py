"""指标历史 — 每次 main 构建把关键读数 + 参数快照追加到 balance/history.jsonl。

站点「设计意图」页用它对出「这次改动把什么推动了 / 哪个指标变了多少」：
  - 指标差异：metrics（按 targets.yaml 的 id）
  - 参数差异：params（waves / economy / 装备曲线 / 羁绊池的标量叶子），逐键比对

文件入库（CI 在 main 构建后提交，提交信息带 [skip ci]，不会再触发构建）。
本地只有显式跑 `python reports/history.py --record` 或 build_all.py --record-history 才会写。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import yaml

BALANCE = Path(__file__).resolve().parent.parent
REPO = BALANCE.parent
DATA_DIR = BALANCE / "data"
HISTORY_PATH = BALANCE / "history.jsonl"


# ── git / 环境信息 ──


def _git(*args: str) -> str | None:
    try:
        proc = subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout.strip() if proc.returncode == 0 else None


def current_commit() -> str:
    env = os.environ.get("GITHUB_SHA")
    if env:
        return env
    return _git("rev-parse", "HEAD") or "unknown"


def current_branch() -> str:
    env = os.environ.get("GITHUB_REF_NAME")
    if env:
        return env
    return _git("rev-parse", "--abbrev-ref", "HEAD") or ""


def is_dirty() -> bool:
    """数值/代码相对 HEAD 是否有未提交改动（CI checkout 是干净的；本地记录会标出来）。"""
    if os.environ.get("GITHUB_ACTIONS"):
        return False
    status = _git("status", "--porcelain", "--", "balance/data", "balance/td_balance", "balance/reports")
    return bool(status)


# ── 参数快照（只取会和平衡相关的标量叶子）──

_SNAPSHOT_SOURCES = (
    "waves",
    "economy",
)
_SNAPSHOT_SECTIONS = {
    "equipment": ("upgrade_curve", "milestones"),
    "bonds": ("bond_pool",),
}


def _flatten(data, prefix: str = "") -> dict:
    out: dict = {}
    if isinstance(data, dict):
        for k, v in data.items():
            key = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, (dict, list)):
                # 空容器也记成标量，避免「删空了」在 diff 里看不出来
                if not v:
                    out[key] = "{}" if isinstance(v, dict) else "[]"
                else:
                    out.update(_flatten(v, key))
            else:
                out[key] = v
    elif isinstance(data, list):
        for i, v in enumerate(data):
            key = f"{prefix}[{i}]"
            if isinstance(v, (dict, list)):
                out.update(_flatten(v, key))
            else:
                out[key] = v
    else:
        out[prefix] = data
    return out


def snapshot_params(data_dir: Path | str = DATA_DIR) -> dict:
    data_dir = Path(data_dir)
    out: dict = {}
    for name in _SNAPSHOT_SOURCES:
        raw = yaml.safe_load((data_dir / f"{name}.yaml").read_text(encoding="utf-8")) or {}
        for k, v in _flatten(raw).items():
            out[f"{name}.{k}"] = v
    for name, sections in _SNAPSHOT_SECTIONS.items():
        raw = yaml.safe_load((data_dir / f"{name}.yaml").read_text(encoding="utf-8")) or {}
        for sec in sections:
            for k, v in _flatten(raw.get(sec), sec).items():
                out[f"{name}.{k}"] = v
    return out


def diff_params(old: dict, new: dict) -> list[dict]:
    keys = sorted(set(old) | set(new))
    return [{"key": k, "old": old.get(k), "new": new.get(k)} for k in keys if old.get(k) != new.get(k)]


# ── 读写 ──


def load_history(path: Path | str | None = None) -> list[dict]:
    path = Path(path) if path is not None else HISTORY_PATH
    if not path.exists():
        return []
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return entries


def make_entry(intent_data: dict, data_dir: Path | str = DATA_DIR) -> dict:
    s = intent_data["summary"]
    commit = current_commit()
    return {
        "date": datetime.now().astimezone().isoformat(timespec="seconds"),
        "commit": commit,
        "short": commit[:7] if commit and commit != "unknown" else "unknown",
        "branch": current_branch(),
        "dirty": is_dirty(),
        "summary": s,
        "metrics": {r["id"]: r["value"] for r in intent_data["intents"] if r["value"] is not None},
        "statuses": {r["id"]: r["status"] for r in intent_data["intents"]},
        "params": snapshot_params(data_dir),
    }


def append_entry(entry: dict, path: Path | str | None = None) -> tuple[bool, list[dict]]:
    """追加一条记录。
    - 同一个 commit + 同为脏/净工作区 → 覆盖最后一条（重复记录不刷屏）
    - 上一条是本地脏工作区的临时记录，这次是干净提交且指标 / 参数完全一致 → 用正式记录替换临时记录
      （本地 --record-history 后提交并 push，CI 不会留下重复的一行）
    返回 (是否写入, 写入后的全部记录)。"""
    path = Path(path) if path is not None else HISTORY_PATH
    entries = load_history(path)
    if entries and entries[-1].get("commit") == entry.get("commit") \
            and entries[-1].get("dirty") == entry.get("dirty"):
        entries[-1] = entry
    elif (entries and entries[-1].get("dirty") and not entry.get("dirty")
          and entries[-1].get("metrics") == entry.get("metrics")
          and entries[-1].get("params") == entry.get("params")):
        entries[-1] = entry
    else:
        entries.append(entry)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in entries) + "\n",
                    encoding="utf-8")
    return True, entries


def record_from_intents(intent_data: dict, *, data_dir: Path | str = DATA_DIR,
                        history_path: Path | str = HISTORY_PATH) -> tuple[dict, list[dict]]:
    entry = make_entry(intent_data, data_dir)
    _, entries = append_entry(entry, history_path)
    return entry, entries


def record_from_reports(intents_data: dict | None = None, *,
                        reports_dir: Path | str | None = None,
                        targets_path: Path | str | None = None,
                        data_dir: Path | str = DATA_DIR,
                        history_path: Path | str = HISTORY_PATH) -> tuple[dict, list[dict]]:
    try:
        from . import intents as intents_mod
    except ImportError:   # 直接运行 reports/history.py
        if str(BALANCE) not in sys.path:
            sys.path.insert(0, str(BALANCE))
        from reports import intents as intents_mod
    if intents_data is None:
        intents_data = intents_mod.evaluate_reports(
            reports_dir or intents_mod.REPORTS_DIR, targets_path or intents_mod.TARGETS_PATH)
    return record_from_intents(intents_data, data_dir=data_dir, history_path=history_path)


# ── 差异（给站点 / 摘要用）──


def metric_deltas(prev: dict, cur: dict, intents: list[dict]) -> list[dict]:
    """上一版 → 这一版的指标变化（只列两边都有读数且值真的变了的）。"""
    out = []
    pm, cm = prev.get("metrics") or {}, cur.get("metrics") or {}
    for t in intents:
        tid = t["id"]
        if tid in pm and tid in cm and pm[tid] != cm[tid]:
            out.append({"id": tid, "title": t.get("title", tid), "format": t.get("format", "pct"),
                        "old": pm[tid], "new": cm[tid], "delta": cm[tid] - pm[tid],
                        "status": (cur.get("statuses") or {}).get(tid, t.get("status", "info"))})
    return out


def latest_pair(history: list[dict]) -> tuple[dict | None, dict | None]:
    """返回 (上一版, 最新版)；只有一条时上一版为 None。"""
    if not history:
        return None, None
    return (history[-2] if len(history) > 1 else None), history[-1]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="把当前设计意图读数追加到 history.jsonl")
    ap.add_argument("--record", action="store_true", help="读 reports/out/intents.json（没有则现算）并追加")
    ap.add_argument("--history", default=str(HISTORY_PATH))
    args = ap.parse_args(argv)
    if not args.record:
        ap.print_help()
        return 0
    entry, entries = record_from_reports(history_path=args.history)
    prev = entries[-2] if len(entries) > 1 else None
    print(f"已记录 {entry['short']}（{'脏工作区' if entry['dirty'] else '干净'}）→ {args.history}"
          f"（共 {len(entries)} 条）")
    if prev:
        pm, cm = prev.get("metrics") or {}, entry.get("metrics") or {}
        changed = [k for k in cm if k in pm and pm[k] != cm[k]]
        print(f"  相对上一条：{len(changed)} 个指标变化" + (f"（{', '.join(changed)}）" if changed else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
