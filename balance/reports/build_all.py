"""一键生成全部 JSON 报告 + 静态站点（供 CI / 本地用）。

等价于：
  export_json + curves + walkthrough + tests + run 蒙特卡洛（含大厅统计）
  + intents（设计意图评估）+ [可选] history 记录 + build_site

CI 用这个单入口，避免 workflow 里写多行内联 Python（YAML 易错）。
本地也可直接：
  uv run python reports/build_all.py
  uv run python reports/build_all.py --reuse-run         # 已有 reports/out/run.json 时跳过 3200 局模拟
  uv run python reports/build_all.py --record-history    # 把本次读数追加到 balance/history.jsonl
"""
from __future__ import annotations

import argparse

# 兼容 uv run python reports/build_all.py（直接运行）与 -m（模块运行）
if __package__ in (None, ""):
    from pathlib import Path
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from reports import build_site, build_walkthrough, curves_report, history, intents, run_report, test_report
    from export_json import export_all as export_game_data
else:
    from . import build_site, build_walkthrough, curves_report, history, intents, run_report, test_report
    import sys as _sys, pathlib as _pl
    _sys.path.insert(0, str(_pl.Path(__file__).resolve().parent.parent))
    from export_json import export_all as export_game_data


def build_all(reuse_run: bool = False, record_history: bool = False) -> None:
    print("═══ 1/7 导出游戏数据 JSON（供 Godot）═══")
    exported = export_game_data()
    print(f"  导出 {len(exported)} 个 JSON 到 client/data/")
    print("\n═══ 2/7 生成波次曲线 JSON ═══")
    curves_report.main()
    print("\n═══ 3/7 生成第 15 波公式走查 JSON ═══")
    build_walkthrough.main()
    print("\n═══ 4/7 生成测试结果 JSON ═══")
    test_report.main()
    print("\n═══ 5/7 通关模拟（两个画像 + 四起点矩阵；大厅购买统计也来自这里）═══")
    run_path = run_report.OUT_DIR / "run.json"
    if reuse_run and run_path.exists():
        print(f"  --reuse-run：复用已有的 {run_path}（跳过 3200 局模拟）")
    else:
        run_report.main()
    print("\n═══ 6/7 设计意图评估（targets.yaml × 实测 JSON）═══")
    intent_data = intents.evaluate_reports(intents.REPORTS_DIR, intents.TARGETS_PATH)
    intents.write_json(intent_data)
    print(f"  {intent_data['summary']['headline']}")
    if record_history:
        entry, entries = history.record_from_intents(intent_data)
        print(f"  已记录历史：{entry['short']}{'（脏工作区）' if entry['dirty'] else ''} → "
              f"{history.HISTORY_PATH}（共 {len(entries)} 条）")
    print("\n═══ 7/7 生成静态站点 ═══")
    site = build_site.build_site()
    print(f"\n✅ 全部完成。站点：{site}/index.html")


def main() -> None:
    ap = argparse.ArgumentParser(description="导出 JSON + 全部报告 + 站点")
    ap.add_argument("--reuse-run", action="store_true",
                    help="reports/out/run.json 已存在时跳过通关模拟（CI 用缓存命中）")
    ap.add_argument("--record-history", action="store_true",
                    help="把本次设计意图读数追加到 balance/history.jsonl")
    args = ap.parse_args()
    build_all(reuse_run=args.reuse_run, record_history=args.record_history)


if __name__ == "__main__":
    main()
