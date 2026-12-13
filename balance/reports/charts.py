"""matplotlib 图表生成 — 读取 reports/out/*.json，输出 PNG 到 site/assets/。

无头环境友好：强制 Agg backend（CI 里跑）。
中文字体：显式查找跨平台常见 CJK 字体（macOS PingFang / Linux Noto CJK /
Windows 微软雅黑），避免 CI 无中文字体导致中文渲染成 tofu/等字。
所有函数：读 JSON → 画图 → 保存 PNG。不 print，不 return 数据。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")           # 无头后端，CI 友好
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.ticker import FuncFormatter

if str(Path(__file__).resolve().parent.parent) not in sys.path:   # 读金币挑战的波数上限 / 只数分档：和模拟器、客户端同一个公式
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from td_balance.economy import challenge_count, load_economy_params  # noqa: E402


# ── 中文字体解析（跨平台）──
_CJK_CANDIDATES = [
    "PingFang SC",        # macOS
    "Heiti SC",           # macOS 备选
    "Noto Sans CJK SC",   # Linux (apt: fonts-noto-cjk)
    "Noto Sans CJK JP",   # Linux 备选
    "Source Han Sans SC", # 思源黑体
    "WenQuanYi Zen Hei",  # Linux 文泉驿
    "Microsoft YaHei",    # Windows
    "SimHei",             # Windows 备选
]


def _resolve_cjk_font() -> str | None:
    """返回第一个在系统里能找到的 CJK 字体名；找不到返回 None。"""
    available = {f.name for f in font_manager.fontManager.ttflist}
    for name in _CJK_CANDIDATES:
        if name in available:
            return name
    return None


_CJK_FONT = _resolve_cjk_font()

# 暗色主题（契合游戏调性，且在 GitHub 暗色模式下也好看）
plt.rcParams.update({
    "figure.facecolor": "#1a1b26",
    "axes.facecolor": "#1a1b26",
    "axes.edgecolor": "#565f89",
    "axes.labelcolor": "#c0caf5",
    "xtick.color": "#9aa5ce",
    "ytick.color": "#9aa5ce",
    "text.color": "#c0caf5",
    "axes.unicode_minus": False,   # 负号用 ASCII，避免无 minus glyph 报警
    "axes.grid": True,
    "grid.color": "#2f334d",
    "grid.linewidth": 0.6,
})
if _CJK_FONT:
    plt.rcParams["font.sans-serif"] = [_CJK_FONT, "DejaVu Sans"]
else:
    import sys
    print("⚠️  未找到中文字体，图表中文将渲染成 tofu。"
          "CI 请 apt install fonts-noto-cjk；macOS 自带 PingFang。", file=sys.stderr)

REPORTS_OUT = Path(__file__).resolve().parent / "out"
PROFILE_LABEL = {"greedy": "贪心（会玩的）", "novice": "新手"}
PROFILE_COLOR = {"greedy": "#7aa2f7", "novice": "#e0af68"}


def _load(name: str) -> dict | list:
    with (REPORTS_OUT / f"{name}.json").open(encoding="utf-8") as f:
        return json.load(f)


def _fmt(x, _pos=None):
    """1.2k / 3.4M / 5.6B / 1.5T。"""
    for cut, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "k")):
        if abs(x) >= cut:
            return f"{x / cut:.1f}{suffix}"
    return f"{x:.0f}"


def _legend(ax, loc="upper left"):
    ax.legend(loc=loc, facecolor="#1a1b26", edgecolor="#565f89", labelcolor="#c0caf5")


def _positive(values: list) -> list:
    """对数轴用：没打到的波（0）画成断点。"""
    return [v if v > 0 else float("nan") for v in values]


def plot_curves_dps(out_dir: Path) -> Path:
    """30 波所需 DPS 曲线（对数 Y 轴，标注 Boss/精英）。"""
    rows = _load("curves")
    waves = [r["wave"] for r in rows]
    dps = [r["required_dps"] for r in rows]
    boss = [r for r in rows if r["boss"]]
    elite = [r for r in rows if r["elite"]]

    fig, ax = plt.subplots(figsize=(10, 5.5), dpi=120)
    ax.plot(waves, dps, color="#7aa2f7", linewidth=2.2, marker="o", markersize=3.5, label="所需 DPS")
    ax.scatter([r["wave"] for r in boss], [r["required_dps"] for r in boss],
               color="#f7768e", s=120, zorder=5, label="Boss 波", marker="D")
    ax.scatter([r["wave"] for r in elite], [r["required_dps"] for r in elite],
               color="#e0af68", s=80, zorder=4, label="精英波", marker="s")
    ax.set_yscale("log")
    ax.yaxis.set_major_formatter(FuncFormatter(_fmt))
    ax.set_xlabel("波次")
    ax.set_ylabel("所需 DPS（对数轴）")
    ax.set_title("30 波所需 DPS（对数轴）", fontsize=14, pad=12)
    _legend(ax)
    fig.tight_layout()
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "curves_dps.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def plot_curves_hp(out_dir: Path) -> Path:
    """敌人血量 & 总血量曲线。"""
    rows = _load("curves")
    waves = [r["wave"] for r in rows]
    hp = [r["enemy_hp"] for r in rows]
    total = [r["total_hp"] for r in rows]

    fig, ax = plt.subplots(figsize=(10, 5.5), dpi=120)
    ax.plot(waves, hp, color="#bb9af7", linewidth=2.2, marker="o", markersize=3.5, label="单怪血量")
    ax.plot(waves, total, color="#9ece6a", linewidth=2.2, marker="s", markersize=3.5, label="该波总血量")
    ax.set_yscale("log")
    ax.yaxis.set_major_formatter(FuncFormatter(_fmt))
    ax.set_xlabel("波次")
    ax.set_ylabel("血量（对数轴）")
    ax.set_title("敌人血量曲线（单怪 / 总血量）", fontsize=14, pad=12)
    _legend(ax)
    fig.tight_layout()
    path = out_dir / "curves_hp.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def plot_walkthrough_compare(out_dir: Path) -> Path:
    """第 15 波：示例 build DPS / 叠联动后 / 所需 DPS 对比条形。"""
    d = _load("walkthrough")
    labels = ["示例 build\nDPS", "+ 最终伤害\n+100%", "第 15 波\n所需 DPS"]
    vals = [d["build_dps"], d["synergy_dps"], d["required_dps"]]
    colors = ["#e0af68", "#7aa2f7", "#f7768e"]

    fig, ax = plt.subplots(figsize=(8, 5), dpi=120)
    bars = ax.bar(labels, vals, color=colors, width=0.55, edgecolor="#1a1b26")
    for b, v in zip(bars, vals):
        ax.text(b.get_x() + b.get_width() / 2, v * 1.02, f"{v:,.0f}",
                ha="center", va="bottom", color="#c0caf5", fontsize=11, fontweight="bold")
    ax.set_ylabel("DPS")
    ax.set_title(f"第 15 波公式走查（build / 所需 = {d['ratio']*100:.0f}%）", fontsize=14, pad=12)
    ax.set_ylim(0, max(vals) * 1.25)
    ax.yaxis.set_major_formatter(FuncFormatter(_fmt))
    fig.tight_layout()
    path = out_dir / "walkthrough_compare.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def plot_walkthrough_waterfall(out_dir: Path) -> Path:
    """第 15 波伤害乘区瀑布图（逐步累乘）。"""
    d = _load("walkthrough")
    b = d["breakdown"]
    steps = [
        ("ATK×ratio", b["base"]),
        ("× dmg_type", b["base"] * b["dmg_type_mult"]),
        ("× skill", b["base"] * b["dmg_type_mult"] * b["skill_mult"]),
        ("× final", b["base"] * b["dmg_type_mult"] * b["skill_mult"] * b["final_mult"]),
        ("× elemental", b["pre_def"]),
        ("× defense", b["after_def"]),
        ("× 弹数", b["after_def"] * b["proj_mult"]),
        ("× 攻速 = DPS", b["dps"]),
    ]

    fig, ax = plt.subplots(figsize=(10, 5.5), dpi=120)
    ax.plot(range(len(steps)), [s[1] for s in steps], color="#7aa2f7", linewidth=2.2, marker="o", markersize=6)
    for i, (lab, v) in enumerate(steps):
        ax.annotate(f"{v:.1f}", (i, v), textcoords="offset points", xytext=(0, 10),
                    ha="center", color="#c0caf5", fontsize=9)
    ax.set_xticks(range(len(steps)))
    ax.set_xticklabels([s[0] for s in steps], rotation=20, ha="right", fontsize=9)
    ax.set_ylabel("伤害 / DPS")
    ax.set_title("第 15 波 伤害公式逐步展开（乘区瀑布）", fontsize=14, pad=12)
    fig.tight_layout()
    path = out_dir / "walkthrough_waterfall.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def plot_run_dps(out_dir: Path) -> Path:
    """玩家 DPS 中位（两个画像）vs 所需 DPS（对数轴，揭示卡点波次）。"""
    d = _load("run")
    waves = list(range(1, 31))
    fig, ax = plt.subplots(figsize=(10, 5.5), dpi=120)
    ax.plot(waves, _positive(d["required_dps_per_wave"]), color="#f7768e", linewidth=2.2,
            marker="o", markersize=4, label="所需 DPS")
    for prof, a in d["profiles"].items():
        ax.plot(waves, _positive(a["dps_median_per_wave"]), color=PROFILE_COLOR.get(prof), linewidth=2.0,
                marker="s", markersize=3, label=f"{PROFILE_LABEL.get(prof, prof)} DPS 中位")
    ax.set_yscale("log")
    ax.yaxis.set_major_formatter(FuncFormatter(_fmt))
    ax.set_xlabel("波次")
    ax.set_ylabel("DPS（对数轴）")
    ax.set_title("玩家 DPS vs 所需 DPS（曲线断开 = 没有局打到那一波）", fontsize=14, pad=12)
    _legend(ax)
    fig.tight_layout()
    path = out_dir / "run_dps.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def plot_run_death(out_dir: Path) -> Path:
    """死亡波次分布（两个画像并排）。"""
    d = _load("run")
    dists = {prof: {int(w): c for w, c in a["death_wave_distribution"].items()} for prof, a in d["profiles"].items()}
    waves = sorted({w for dist in dists.values() for w in dist})
    fig, ax = plt.subplots(figsize=(10, 5), dpi=120)
    if not waves:
        ax.text(0.5, 0.5, "全员通关，无死亡", ha="center", va="center", fontsize=16)
        ax.axis("off")
    else:
        width = 0.8 / len(dists)
        for i, (prof, dist) in enumerate(dists.items()):
            n = d["profiles"][prof]["n_runs"]
            pos = [w - 0.4 + width * (i + 0.5) for w in waves]
            ax.bar(pos, [dist.get(w, 0) / n * 100 for w in waves], width=width,
                   color=PROFILE_COLOR.get(prof), edgecolor="#1a1b26", label=PROFILE_LABEL.get(prof, prof))
        ax.set_xticks(waves)
        ax.set_xlabel("死亡波次")
        ax.set_ylabel("占该画像局数的 %")
        ax.set_title(f"死亡波次分布（每画像 {d['n_runs']} 局）", fontsize=14, pad=12)
        _legend(ax)
    fig.tight_layout()
    path = out_dir / "run_death.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def plot_lobby_ops(out_dir: Path) -> Path:
    """每波大厅操作数 / 抽卡数中位（真实对局统计）。"""
    d = _load("run")
    waves = list(range(1, 31))
    fig, axes = plt.subplots(2, 1, figsize=(10, 8), dpi=120, sharex=True)
    for prof, a in d["profiles"].items():
        lobby = a["lobby"]
        axes[0].plot(waves, lobby["ops_median_per_wave"], color=PROFILE_COLOR.get(prof), linewidth=2.0,
                     marker="o", markersize=3, label=PROFILE_LABEL.get(prof, prof))
        axes[1].plot(waves, lobby["draws_median_per_wave"], color=PROFILE_COLOR.get(prof), linewidth=2.0,
                     marker="o", markersize=3, label=PROFILE_LABEL.get(prof, prof))
    axes[0].set_ylabel("操作数中位")
    axes[0].set_title("每波大厅的操作数（抽卡 / 刷新 / 升装备 / 升境 …）", fontsize=13, pad=10)
    axes[1].set_ylabel("抽卡数中位")
    axes[1].set_xlabel("进第几波前的那间大厅")
    axes[1].set_title("其中付费抽卡次数", fontsize=13, pad=10)
    for ax in axes:
        _legend(ax)
    fig.tight_layout()
    path = out_dir / "lobby_ops.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def plot_lobby_gold(out_dir: Path) -> Path:
    """每波战斗收入中位（贪心，柱）与两个画像的大厅剩金中位（线）。"""
    d = _load("run")
    waves = list(range(1, 31))
    g = d["profiles"]["greedy"]["lobby"]
    fig, ax = plt.subplots(figsize=(10, 5.5), dpi=120)
    ax.bar(waves, g["income_median_per_wave"], color="#565f89", edgecolor="#1a1b26", label="战斗收入中位（贪心）")
    for prof, a in d["profiles"].items():
        ax.plot(waves, a["lobby"]["gold_left_median_per_wave"], color=PROFILE_COLOR.get(prof), linewidth=2.0,
                marker="o", markersize=3, label=f"大厅花完剩的金币中位（{PROFILE_LABEL.get(prof, prof)}）")
    ax.set_xlabel("波次")
    ax.set_ylabel("金币")
    ax.yaxis.set_major_formatter(FuncFormatter(_fmt))
    ax.set_title("每波收入与大厅剩金（真实对局统计）", fontsize=14, pad=12)
    _legend(ax, "upper left")
    fig.tight_layout()
    path = out_dir / "lobby_gold.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def plot_challenge_win(out_dir: Path) -> Path:
    """金币挑战逐波达成率（两个画像；只算打到过那一波的局；只画到波数上限为止）。
    竖虚线 = 挑战怪只数加档的波次；右端的实线 = 波数上限（之后没有挑战）。"""
    d = _load("run")
    max_wave = max(w for w in range(1, 31) if challenge_count(w))
    waves = list(range(1, max_wave + 1))
    fig, ax = plt.subplots(figsize=(10, 5), dpi=120)
    for prof, a in d["profiles"].items():
        ax.plot(waves, [r * 100 for r in a["challenge"]["win_rate_per_wave"][:max_wave]], color=PROFILE_COLOR.get(prof),
                linewidth=2.2, marker="o", markersize=3.5, label=PROFILE_LABEL.get(prof, prof))
    tiers = [t[0] for t in load_economy_params().challenge_count_tiers if 1 < t[0] <= max_wave]
    for w in tiers:
        ax.axvline(w - 0.5, color="#565f89", linestyle="--", linewidth=1.0)
    ax.axvline(max_wave + 0.5, color="#c0392b", linestyle="-", linewidth=1.6)
    ax.annotate(f"只到第 {max_wave} 波", xy=(max_wave + 0.3, 6), xytext=(0, 0), textcoords="offset points",
                ha="right", va="bottom", fontsize=10, color="#c0392b")   # 右下角是空的：两条线在右端都贴着 90–100%
    ax.set_ylim(0, 105)
    ax.set_xlim(0.5, max_wave + 0.5)
    ax.set_xticks(waves)
    ax.set_xlabel("波次（虚线：挑战怪只数加档；红线：波数上限，之后没有挑战）")
    ax.set_ylabel("达成率 %")
    ax.set_title("金币挑战逐波达成率（打到过这一波的局里，全部击杀的占比）", fontsize=13, pad=12)
    _legend(ax)
    fig.tight_layout()
    path = out_dir / "challenge_win.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def render_all(assets_dir: Path) -> list[Path]:
    """生成全部图，返回路径列表。run.json 没生成时只出曲线与走查图。"""
    out = [
        plot_curves_dps(assets_dir),
        plot_curves_hp(assets_dir),
        plot_walkthrough_compare(assets_dir),
        plot_walkthrough_waterfall(assets_dir),
    ]
    if (REPORTS_OUT / "run.json").exists():
        out += [plot_run_dps(assets_dir), plot_run_death(assets_dir),
                plot_lobby_ops(assets_dir), plot_lobby_gold(assets_dir), plot_challenge_win(assets_dir)]
    return out
