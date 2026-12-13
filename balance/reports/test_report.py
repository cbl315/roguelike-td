"""测试结果报告 — 跑 pytest 并写 reports/out/tests.json。

供 build_site 渲染"验证结论"卡。CI 也用同一份 JSON。
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent / "out"
BALANCE_DIR = Path(__file__).resolve().parent.parent


def parse_pytest_output(out: str) -> tuple[int, int, int, int]:
    """从 pytest -q 的输出里数 (passed, failed, errors, xfailed)。

    优先匹配摘要行 "1 failed, 238 passed"。匹配不到就从进度行数 '.' / 'F' / 'E' / 'x'：pytest 9 的 -q
    在有失败时不打统计行（只有 short summary 的 FAILED …）。进度行以「[ nn%]」结尾——只看这些行，
    回溯里的路径（tests/test_x.py）也带点，整份输出数点会把失败记成通过（2026-12-13 实测：1 条失败被记成 249 通过 / 0 失败）。
    预期失败（xfail）单独数：它不算失败，但「N 条预期失败」要显示在站点上——那是明知不过、挂起了的验收。
    """
    counts = [0, 0, 0, 0]
    for i, word in enumerate(("passed", "failed", "error", "xfailed")):
        m = re.search(rf"(\d+)\s+{word}", out)
        if m:
            counts[i] = int(m.group(1))
    if any(counts):
        # strict 的 xfail 意外通过 = 失败
        m = re.search(r"(\d+)\s+xpassed", out)
        counts[1] += int(m.group(1)) if m else 0
        return counts[0], counts[1], counts[2], counts[3]
    progress = "".join(line.split("[")[0] for line in out.splitlines() if re.search(r"\[\s*\d+%\]\s*$", line))
    return progress.count("."), progress.count("F"), progress.count("E"), progress.count("x")


def run_tests() -> dict:
    """跑 pytest，解析结果，返回结构化 dict。"""
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=short"],
        cwd=BALANCE_DIR,
        capture_output=True,
        text=True,
    )
    out = proc.stdout + proc.stderr
    passed, failed, errors, xfailed = parse_pytest_output(out)

    return {
        "passed": passed,
        "failed": failed,
        "errors": errors,
        "xfailed": xfailed,
        "total": passed + failed + errors + xfailed,
        "returncode": proc.returncode,
        "all_passed": proc.returncode == 0,
        "output_tail": "\n".join(out.splitlines()[-15:]),
    }


def write_json(data: dict | None = None) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / "tests.json"
    if data is None:
        data = run_tests()
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return path


def main() -> dict:
    data = run_tests()
    path = write_json(data)
    status = "✅ 全部通过" if data["all_passed"] else f"❌ {data['failed']} 失败"
    if data["xfailed"]:
        status += f"（其中 {data['xfailed']} 条预期失败，见下方 XFAILED 的原因）"
    print(f"\n═══ 测试结果 ═══\n  {status}  ({data['passed']}/{data['total']} 通过)\n  JSON: {path}\n")
    return data
