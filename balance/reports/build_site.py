"""静态站点生成器 — 读 reports/out/*.json + data/*.yaml，渲染 site/（GitHub Pages 发布的就是它）。

数据与展示分离：数值一律读 reports/out/*.json（构建时实测）和 data/*.yaml（SSOT），这里只放版式和
少量说明文字。改了数值 push 到 main，CI 重跑脚本、重建站点（.github/workflows/pages.yml）。

产出：
  site/index.html        总览（设计意图摘要 + 关键读数 + 各页入口 + 里程碑现状）
  site/intents.html      设计意图：targets.yaml × 实测读数（达标 / 偏离 / 挂起 / 待补）+ 历史变化
  site/rules.html        现行规则速览（数值从 yaml 读）
  site/curves.html       30 波曲线 + 图 + 数据表
  site/builds.html       构筑：终局收敛 / 起始体系 / 词条影响 / 成型节奏 / 代表种子时间线
  site/run.html          通关模拟：两个画像 + 四起点矩阵
  site/economy.html      大厅购买（真实对局的逐波收入 / 操作 / 剩金）
  site/walkthrough.html  第 15 波公式走查 + 图
  site/data.html         9 张 YAML 数据表 + 原文（含 targets.yaml）
  site/assets/           style.css + PNG（charts.py）
"""
from __future__ import annotations

import html
import json
import shutil
from datetime import datetime
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BALANCE = HERE.parent
REPORTS_OUT = HERE / "out"
DATA_DIR = BALANCE / "data"
SITE_DIR = BALANCE.parent / "site"

if str(BALANCE) not in sys.path:   # 读挑战怪只数 / 血量 / 奖励：和模拟器、客户端同一个公式
    sys.path.insert(0, str(BALANCE))
from td_balance.curves import enemy_damage_mult  # noqa: E402
from td_balance.economy import challenge_count, challenge_reward, challenge_unit_hp  # noqa: E402

try:
    from . import history as history_mod, intents as intents_mod
except ImportError:   # 直接运行 reports/build_site.py
    from reports import history as history_mod, intents as intents_mod

REPO = "https://github.com/cbl315/roguelike-td"
PROFILE_LABEL = {"greedy": "贪心（会玩的）", "novice": "新手"}
SHORT_PROFILE = {"greedy": "贪心", "novice": "新手"}
PROFILE_NOTE = {
    "greedy": "追最优卡；装备词条只看输出（在满配构筑上按真实伤害公式实算），有输出词条一定拿，一张净正的都没有才按金币估值",
    "novice": "买得散、不追最优；会同时修几个体系；装备词条只按金币估值",
}
KEY_WAVES = [1, 2, 4, 6, 8, 10, 13, 16, 19, 22, 25, 28, 30]
_KITE_LABEL = {True: "会躲（run_sim_flags.HERO_KITE，默认）", False: "站桩不躲（对照）"}
CHALLENGE_MAX_WAVE = max(w for w in range(1, 31) if challenge_count(w))   # 金币挑战只到第几波（economy.yaml challenge.max_wave）

DATA_TITLES = {
    "waves": "敌人曲线（waves.yaml）",
    "economy": "经济（economy.yaml）",
    "skills": "技能定义（skills.yaml · 设计稿，未接线）",
    "bonds": "羁绊 + 境界树（bonds.yaml）",
    "equipment": "装备与里程碑词条（equipment.yaml）",
    "synergies": "联动规则（synergies.yaml）",
    "boss_debuffs": "Boss Debuff（boss_debuffs.yaml）",
    "consumables": "应对道具：换 / 删（consumables.yaml）",
    "targets": "设计意图与目标带（targets.yaml）",
}

CSS = """
:root{--bg:#1a1b26;--card:#24283b;--border:#2f334d;--txt:#c0caf5;--mut:#9aa5ce;
--accent:#7aa2f7;--good:#9ece6a;--warn:#e0af68;--bad:#f7768e;}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--txt);font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;line-height:1.6}
.container{max-width:1040px;margin:0 auto;padding:24px 20px 80px}
h1{font-size:1.8rem;margin:0 0 4px}
h2{font-size:1.3rem;border-bottom:1px solid var(--border);padding-bottom:6px;margin-top:36px}
h3{font-size:1.05rem;color:var(--accent);margin-top:22px}
.subtitle{color:var(--mut);font-size:.9rem;margin-bottom:8px}
nav{display:flex;gap:8px;flex-wrap:wrap;margin:16px 0}
nav a{background:var(--card);border:1px solid var(--border);color:var(--accent);padding:6px 14px;border-radius:6px;text-decoration:none;font-size:.9rem}
nav a:hover,nav a.active{border-color:var(--accent)}
nav a.active{color:var(--txt);background:#2f334d}
.card{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:18px 20px;margin:12px 0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}
.stat{text-align:center}
.stat .num{font-size:1.7rem;font-weight:700}
.stat .lbl{color:var(--mut);font-size:.8rem;text-transform:uppercase;letter-spacing:.03em}
.good{color:var(--good)}.warn{color:var(--warn)}.bad{color:var(--bad)}.mut{color:var(--mut)}
.tag{display:inline-block;padding:1px 8px;border-radius:4px;font-size:.78rem;font-weight:600;border:1px solid var(--border);white-space:nowrap}
.tag.ok{color:var(--good)}.tag.edge{color:var(--warn)}.tag.off{color:var(--bad)}
.tag.info{color:var(--accent)}.tag.suspended{color:var(--warn);background:#e0af6822;border-color:#e0af6866}
.tag.no_data{color:var(--mut);border-style:dashed}
table.intents td{vertical-align:top}
table.intents td.text,table.intents th.text{text-align:left}
table.intents td:not(.text),table.intents th:not(.text){white-space:nowrap}
.delta{font-family:'SF Mono',Consolas,monospace}
.scroll{overflow-x:auto}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0 12px}
.chip{display:inline-block;padding:2px 9px;border:1px solid var(--border);border-radius:999px;font-size:.78rem;background:#1f2335;max-width:100%;line-height:1.5}
.chip b{color:var(--accent);margin-right:4px}
.chip.bad{border-color:#f7768e66;color:var(--bad)}
.chip.good{border-color:#9ece6a66;color:var(--good)}
.entries{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px}
.entry{display:block;background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px 16px;text-decoration:none;color:var(--txt)}
.entry:hover{border-color:var(--accent)}
.entry b{color:var(--accent)}
dl{margin:0}.kv{display:grid;grid-template-columns:minmax(120px,30%) 1fr;gap:4px 14px;padding:6px 0;border-bottom:1px dashed var(--border)}
.dt{color:var(--mut)}.kv:last-child{border-bottom:0}
img{max-width:100%;height:auto;border-radius:8px;border:1px solid var(--border);margin:10px 0}
table{border-collapse:collapse;width:100%;font-size:.85rem;margin:10px 0}
th,td{border:1px solid var(--border);padding:6px 10px;text-align:right}
th{background:var(--card);color:var(--mut);font-weight:600;text-align:left}
td:first-child,th:first-child{text-align:left}
code,pre{font-family:'SF Mono',Consolas,monospace;font-size:.82rem}
pre{background:var(--card);border:1px solid var(--border);border-radius:8px;padding:14px;overflow:auto;white-space:pre-wrap;word-break:break-word}
.badge{display:inline-block;padding:2px 8px;border-radius:4px;font-size:.75rem;font-weight:600}
.badge.boss{background:#f7768e33;color:#f7768e}
.badge.elite{background:#e0af6833;color:#e0af68}
.rarity-N{color:var(--mut)}.rarity-SR{color:var(--accent)}.rarity-SSR{color:#bb9af7}
.rarity-UR{color:var(--warn);font-weight:700}
.rarity-EX{color:var(--warn);font-weight:700;background:#e0af6833;padding:2px 6px;border-radius:4px}
.data-table td code{background:#00000022;padding:1px 4px;border-radius:3px}
.note{color:var(--mut);font-size:.88rem}
footer{color:var(--mut);font-size:.8rem;text-align:center;margin-top:40px;padding-top:16px;border-top:1px solid var(--border)}
a{color:var(--accent)}
"""

NAV = [
    ("index", "index.html", "总览"),
    ("intents", "intents.html", "设计意图"),
    ("builds", "builds.html", "构筑"),
    ("rules", "rules.html", "现行规则"),
    ("curves", "curves.html", "波次曲线"),
    ("run", "run.html", "通关模拟"),
    ("econ", "economy.html", "大厅购买"),
    ("walk", "walkthrough.html", "公式走查"),
    ("data", "data.html", "数据表"),
]


# ── 基础工具 ──


def _load_json(name: str):
    with (REPORTS_OUT / f"{name}.json").open(encoding="utf-8") as f:
        return json.load(f)


def _try_load(name: str):
    try:
        return _load_json(name)
    except FileNotFoundError:
        return None


def _yaml(name: str):
    import yaml
    return yaml.safe_load((DATA_DIR / f"{name}.yaml").read_text(encoding="utf-8"))


def _doc(label: str, path: str) -> str:
    return f'<a href="{REPO}/blob/main/{path}">{label}</a>'


def _esc(x) -> str:
    return html.escape(str(x))


def _sci(x: float, digits: int = 2) -> str:
    """科学计数法，不带正号里的加号：1.50e12。"""
    return f"{x:.{digits}e}".replace("e+", "e").replace("e-0", "e-")


def _num(x: float) -> str:
    """1e7 以上用科学计数（曲线后段），其余千分位。"""
    if x is None:
        return "—"
    if abs(x) >= 1e7:
        return _sci(x)
    return f"{x:,.0f}" if float(x).is_integer() else f"{x:,.1f}"


def _wave(x) -> str:
    """买完波次的分位数；99 = 这批局里有没买完的。"""
    return "没买完" if x == 99 else f"w{x}"


def _gold(x: float) -> str:
    return "—" if x is None else f"{x:,.0f}"


def _pct(x, digits: int = 1) -> str:
    """百分比（run_report.pct：按十进制四舍五入，和日志、文档里的读数是同一个数）；没有读数时留白。"""
    if x is None:
        return "—"
    from . import run_report   # 延迟导入：run_report 要装模拟器，建站只读 JSON
    return run_report.pct(x, digits)


def _death_bands(a: dict) -> str:
    """一个画像的死亡波段压成一句话：「w12 及以前 1 · w13–20 3 · …」（没死的波段也列出来，免得读成「没有这一段」）。"""
    return " · ".join(f"{v['label']} {v['deaths']}" for v in a["death_bands"].values())


def _tag(status: str) -> str:
    text = {"ok": "在目标带内", "edge": "贴线（差一个抽样误差）", "off": "偏离目标带"}.get(status, status)
    return f'<span class="tag {status}">{text}</span>'


_INTENT_TAG_TEXT = {"ok": "达标", "edge": "贴线", "off": "偏离", "info": "观察", "no_data": "无读数", "suspended": "挂起"}
TENDENCY_LABELS_TEXT = {"output": "输出流", "economy": "经济流", "mixed": "混合流", "none": "无词条"}
_INTENT_TAG_MARK = {"ok": "✅", "edge": "≈", "off": "❌", "info": "·", "no_data": "❓", "suspended": "⏸"}


def _intent_tag(status: str) -> str:
    text = _INTENT_TAG_TEXT.get(status, status)
    mark = _INTENT_TAG_MARK.get(status, "")
    return f'<span class="tag {_esc(status)}">{_esc(mark)} {_esc(text)}</span>'


def _intents_data() -> dict:
    """targets.yaml × 当前 reports/out 的实测读数（不读可能过期的 intents.json）。"""
    return intents_mod.evaluate_reports(REPORTS_OUT, DATA_DIR / "targets.yaml")


def _fmt_intent_value(r: dict) -> str:
    return _esc(intents_mod.format_value(r.get("value"), r.get("format", "pct")))


def _fmt_intent_band(r: dict) -> str:
    return _esc(intents_mod.format_band(r.get("band"), r.get("format", "pct")))


def _fmt_param(v) -> str:
    """参数快照里的值；被删除 / 新增的键有一侧是 None → 显示「—」。"""
    return "—" if v is None else _esc(v)


def _fmt_delta(delta, fmt: str) -> str:
    if delta is None:
        return "—"
    sign = "+" if delta > 0 else "−" if delta < 0 else ""
    if fmt in ("pct", "pp"):
        return f'<span class="delta">{sign}{_esc(intents_mod.format_value(abs(delta), "pp"))}</span>'
    return f'<span class="delta">{sign}{abs(delta):g}</span>'


_BUILD_META: dict | None = None


def _build_meta() -> dict:
    global _BUILD_META
    if _BUILD_META is None:
        commit = history_mod.current_commit()
        short = commit[:7] if commit and commit != "unknown" else ""
        _BUILD_META = {"commit": commit if short else "", "short": short,
                       "dirty": history_mod.is_dirty()}
    return _BUILD_META


def _footer() -> str:
    meta = _build_meta()
    commit_html = (f' · commit <a href="{REPO}/commit/{meta["commit"]}"><code>{meta["short"]}</code></a>'
                   + ("（工作区有未提交改动）" if meta["dirty"] else "")
                   if meta["short"] else "")
    return (f"构建时由 <code>balance/reports/</code> 实测生成 · {datetime.now().strftime('%Y-%m-%d %H:%M')}"
            f"{commit_html} · 数值的 single source of truth 是 <code>balance/data/*.yaml</code>")


def _page(title: str, body: str, active: str = "") -> str:
    nav = "".join(
        f'<a href="{href}"{" class=active" if key == active else ""}>{label}</a>'
        for key, href, label in NAV
    )
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · Roguelike-TD 数值</title>
<link rel="stylesheet" href="assets/style.css"></head>
<body><div class="container">
<h1>{title}</h1>
<nav>{nav}</nav>
{body}
<footer>{_footer()}</footer>
</div></body></html>"""


def _missing(what: str) -> str:
    return f'<p class="subtitle">{what} 未生成（跑 reports/build_all.py）。</p>'


# ── 总览 ──


def render_index() -> str:
    tests = _load_json("tests")
    walk = _load_json("walkthrough")
    run = _try_load("run")
    curves = _try_load("curves")
    status = "good" if tests["all_passed"] else "bad"
    status_txt = "✅ 全部通过" if tests["all_passed"] else f"❌ {tests['failed']} 失败"
    xfailed = tests.get("xfailed") or 0       # 预期失败：不算失败，但要让人看见（明知不过、挂起了的验收）

    stats = [
        f'<div class="stat"><div class="num {status}">{tests["passed"]}</div><div class="lbl">单测通过 / {tests["total"]}'
        + (f"（{xfailed} 条预期失败）" if xfailed else "") + "</div></div>"
    ]
    if run:
        for prof, a in run["profiles"].items():
            stats.append(f'<div class="stat"><div class="num">{_pct(a["win_rate"])}</div>'
                         f'<div class="lbl">{PROFILE_LABEL[prof]} 通关率</div></div>')
    if curves:
        stats.append(f'<div class="stat"><div class="num">{_num(curves[-1]["required_dps"])}</div>'
                     f'<div class="lbl">第 {curves[-1]["wave"]} 波所需 DPS</div></div>')
    ratio_cls = "bad" if walk["ratio"] < 1 else "good"

    now_html = _missing("通关模拟（run.json）")
    if run:
        g, n = run["profiles"]["greedy"], run["profiles"]["novice"]
        bands = lambda a: " / ".join(f"{v['label']} {_pct(v['deaths'] / a['n_runs'], 0)}" for v in a["death_bands"].values())
        # 池满抉择的两个口径：做过替换的局 / 进大厅时池子就已经满了的局
        replaced = lambda a: _pct(a["lobby"]["pool_full_replace_per_run"]["runs_with_any"], 0)
        full = lambda a: _pct(a["lobby"]["pool_full_at_lobby_entry"]["runs_with_any"], 0)
        now_html = f"""
<div class="card">
  <p>标准种子 {run['n_runs']} 局 × 两个画像：<b>{PROFILE_LABEL['greedy']} {_pct(g['win_rate'])}</b>
  （目标带 {_pct(run['targets']['greedy'][0], 0).replace('%', '')}–{_pct(run['targets']['greedy'][1], 0)}）、
  <b>{PROFILE_LABEL['novice']} {_pct(n['win_rate'])}</b>（目标带 {_pct(run['targets']['novice'][0], 0).replace('%', '')}–{_pct(run['targets']['novice'][1], 0)}）。</p>
  <p>买完全部内容的中位波次：贪心 w{g['buy_done_wave']['median']}、新手 w{n['buy_done_wave']['median']}。
  死亡分布——贪心：{bands(g)}；新手：{bands(n)}。</p>
  <p>池满抉择（「先修哪个境界 / 哪张让位」）：至少替换过一次的局——新手 {replaced(n)}、贪心 {replaced(g)}
  （新手每局中位 {n['lobby']['pool_full_replace_per_run']['median']:g} 次）；进大厅时池子就已经满了的局——
  新手 {full(n)}、贪心 {full(g)}。两个数不一样：池子多半是在大厅里抽着抽着才满的。</p>
  <p>金币挑战（只到第 {CHALLENGE_MAX_WAVE} 波、玩家手动开启的金币挑战怪，计时结束前全部击杀才算达成）：每局开启 / 达成次数中位——贪心
  {g['challenge']['tries_median']:g} / {g['challenge']['wins_median']:g} 次、
  新手 {n['challenge']['tries_median']:g} / {n['challenge']['wins_median']:g} 次；打满 30 波的局里，挑战奖励占整局收入中位——
  贪心 {_pct(g['challenge']['gold_share_median'], 0)}、新手 {_pct(n['challenge']['gold_share_median'], 0)}。</p>
  <p class="note">按法是建模假设：贪心按「开了能打完才开」（打不完就不开、不挨金币弹），新手按「看到按钮就按」——每波都开，
  整波都要躲金币弹。真人玩家的「开不开」判断在两者之间。</p>
  <p class="note">与 GDD §14.19 的校准表同一组种子（历史各节同口径）；对不上说明改了数值没更新文档。细节见通关模拟页。</p>
</div>"""

    entries = "".join(
        f'<a class="entry" href="{href}"><b>{label}</b><br>{desc}</a>'
        for href, label, desc in [
            ("intents.html", "设计意图", "设计预期 → 指标 → 目标带：对照实测读数，看达标 / 偏离 / 挂起 + 历史变化"),
            ("builds.html", "构筑", "终局收敛 / 起始体系 / 词条影响 / 成型节奏 / 代表种子时间线"),
            ("rules.html", "现行规则", "开局、升境、抽卡价格、收入与金币挑战、曲线结构——数值直接读 yaml"),
            ("curves.html", "波次曲线", "30 波血量 / 所需 DPS 表与图"),
            ("run.html", "通关模拟", "两个画像的通关率、死亡分布、购买节奏 + 四起点矩阵"),
            ("economy.html", "大厅购买", "真实对局里每波收入、操作数、剩金 + 金币挑战逐波达成率"),
            ("walkthrough.html", "公式走查", "第 15 波：示例 build 的乘区逐步展开"),
            ("data.html", "数据表", f"{len(DATA_TITLES)} 张 YAML 的可读表 + 原文"),
        ])

    syn = _yaml("synergies")["synergies"]
    rarity_count: dict[str, int] = {}
    for s in syn:
        rarity_count[s.get("rarity") or "N"] = rarity_count.get(s.get("rarity") or "N", 0) + 1
    syn_counts = "、".join(f"{k} {v} 条" for k, v in sorted(rarity_count.items(), reverse=True))
    syn_effect = ""
    if run:
        g = run["profiles"]["greedy"]
        if g["win_rate_with_synergy"] is not None and g["win_rate_without_synergy"] is not None:
            syn_effect = (f"<p>贪心画像里，触发过联动的局通关 {_pct(g['win_rate_with_synergy'])}，"
                          f"没触发的 {_pct(g['win_rate_without_synergy'])}（触发率 {_pct(g['synergy_trigger_rate'], 0)}）。</p>")
        else:
            syn_effect = (f"<p>贪心画像的联动触发率 {_pct(g['synergy_trigger_rate'], 0)}——"
                          f"几乎没有没触发的局，没法拿两者对比。</p>")

    ints = _intents_data()
    isum = ints["summary"]
    gate_cls = "good" if isum["gate_ok"] else "bad"
    must_rows = "".join(
        f"<tr><td>{_intent_tag(r['status'])}</td><td class='text'>{_esc(r['title'])}</td>"
        f"<td><b>{_fmt_intent_value(r)}</b></td><td>{_fmt_intent_band(r)}</td>"
        f"<td class='text'>{_esc(r['gdd'])}</td></tr>"
        for r in ints["intents"] if r["level"] == "must"
    )
    intent_html = f"""
<h2>设计意图（review 入口）</h2>
<div class="card">
  <p><b class="{gate_cls}">{_esc(isum['headline'])}</b>
  <span class="mut">· 观察指标 {isum['info']} 项 · 待补读数 {isum['no_data']} 项</span></p>
  <table class="intents"><thead><tr><th>状态</th><th class="text">必须守住的意图</th><th>当前读数</th>
  <th>目标带</th><th class="text">出处</th></tr></thead><tbody>{must_rows}</tbody></table>
  <p><a href="intents.html">看全部意图 · 观察指标 · 历史变化 →</a></p>
</div>"""

    build_html = ""
    if run and run.get("builds") and "greedy" in run["builds"]:
        gs = run["builds"]["greedy"]["summary"]
        build_html = f"""
<h2>构筑</h2>
<div class="card">
  <p>会玩的终局 <b>{_pct(gs['all_paths_maxed_share'], 0)}</b> 的局修满全部体系、<b>{_pct(gs['all_synergies_share'], 0)}</b> 触发全部联动——
  构筑在终局几乎收敛成同一张脸；分化在<b>起始体系</b>、<b>词条</b>与<b>成型节奏</b>。
  首条联动中位 <b>{_opt_wave(gs['median_first_synergy_wave'])}</b>、首条 EX 中位 <b>{_opt_wave(gs['median_first_ex_wave'])}</b>，
  共 <b>{gs['distinct_affix_combos']}</b> 种词条组合，<b>{_pct(gs['curse_run_share'], 0)}</b> 的局带诅咒。</p>
  <p><a href="builds.html">看构筑总览 / 词条影响 / 代表种子时间线 →</a></p>
</div>"""

    # 「已知待决」里的读数：没有 run.json 时留白，不让首页整页报错
    win_g = _pct(g["win_rate"]) if run else "—"
    win_n = _pct(run["profiles"]["novice"]["win_rate"]) if run else "—"
    starts = [v["novice"]["win_rate"] for v in (run.get("per_start") or {}).values()] if run else []
    n_min, n_max = (f"{min(starts) * 100:.0f}", f"{max(starts) * 100:.0f}") if starts else ("?", "?")
    n = run["profiles"]["novice"] if run else None
    lost_g = g["n_runs"] - g["wins"] if run else 0
    lost_n = (n["n_runs"] - n["wins"]) if n else 0
    low_g = g["low_hp_buckets"] if run else None
    u60 = (g.get("ult_share_60") or {}) if run else {}

    body = f"""
<p class="subtitle">数值验证报告 · 每次 push 到 main 由 GitHub Actions 重跑脚本、重建本页</p>
<div class="card"><div class="grid">{''.join(stats)}</div></div>
{intent_html}
{build_html}
<h2>一眼看现状</h2>
{now_html}
<h2>各页入口</h2>
<div class="entries">{entries}</div>
<h2>公式走查（第 {walk['wave']} 波）</h2>
<div class="card">
  <p>示例 build 的 DPS {walk['build_dps']:.0f}，所需 {walk['required_dps']:,.0f}：
  <b class="{ratio_cls}">{walk['ratio']*100:.0f}%</b>（战斗公式各乘区由 {tests['passed']} 个单测锁定）。
  {walk['note']}</p>
  <p><a href="walkthrough.html">看逐步展开 →</a></p>
</div>
<h2>联动</h2>
<div class="card">
  <p>共 {len(syn)} 条（{syn_counts}）。触发条件统一是「修满某体系」；EX 再叠一个条件——同流派的符文 ≥2 境或修满，
  是固定搭配、不依赖任何词条（「九秘合一·神禁」只要求修满遮天）。</p>
  <p class="note">客户端里的呈现：首次触发弹演出卡（哪几条、合计把输出从多少提到多少），左上常驻「联动 ×N（输出 +X%）」，
  生效期间弹道转青；角色面板有联动图鉴和每条的条件进度，选卡时卡片上标「选此触发联动」。</p>
  {syn_effect or '<p class="note">通关模拟未生成，暂无触发率读数。</p>'}
  <p><a href="data.html">看联动清单 →</a></p>
</div>
<h2>里程碑与待决</h2>
<div class="card">
  <p>✅ <b>核心玩法闭环</b>：开局 180 金、无体系 → 抽到种子解锁体系 → 羁绊三选一（集齐当前境界的全部羁绊才升境，池满要取舍）
  → 装备 / 里程碑词条（守关者考核）→ +24 后<b>精炼</b>（5 项一次性，9000–14000 金）→ Boss Debuff 应对（换 / 删）→ 手动大招，共 30 波。</p>
  <p>✅ Web 导出 + 虚拟摇杆。iOS / Android 打包与服务端在 TODO。</p>
  <p>✅ <b>难度落进目标带</b>（2026-12-17，GDD §14.21）：怪血曲线没动；前 20 波接触伤害 ×0.35、21–27 波 ×0.15 缓冲（0.225→0.836）、
  28–30 波 ×1.12 保留<b>终局压力</b>（7.773 / 9.673 / 12.04）——「会玩的」{win_g}、新手 {win_n}
  （英雄会躲；目标带 50–65% / 30–40%），两条都进。会玩的没过的 {lost_g} 局（{_death_bands(g) if run else '—'}）全在终局；
  新手没过的 {lost_n} 局（{_death_bands(n) if n else '—'}）也主要在终局。活下来的局里 {low_g['under_20'] if low_g else '—'} 局
  中途掉到过 20% 血以下。
  模拟器的承压按客户端规则逐拍结算（二维场地、0.3 秒全局无敌帧、节拍回复 / 击杀回血、精炼吸血 / 闪避、血量归零才死），默认打法「会躲」。
  另：种子权重 4→6、境界偏好 ×4→×2（三选一至少一张其他系种子 76.9%）；大招伤害占比中位 {_pct(u60.get('median', 0.0)) if u60 else '—'}
  （验收带 5–15%，中位那条挂起；「任何一局不扛三成」在带内，最高 {_pct(u60.get('max', 0.0)) if u60 else '—'}；大招没动）；
  四个起点的强度差（新手 {n_min}–{n_max}%）。主线最后一波是<b>杀掉 Boss 当场通关</b>
  （参考土豆兄弟；活到计时结束也算，两种都散场，GDD §14.18）。
  详见 {_doc('README', 'README.md')}、{_doc('TODO', 'docs/TODO.md')}、{_doc('GDD', 'docs/GAME_DESIGN.md')} §14.21。</p>
</div>"""
    return _page("数值验证总览", body, "index")


# ── 设计意图 ──


def _history_section(results: list[dict]) -> str:
    entries = history_mod.load_history(history_mod.HISTORY_PATH)
    head = "<h2>历史与变化</h2>"
    if not entries:
        return head + """
<div class="card"><p class="subtitle">还没有历史记录。CI 在 main 构建后会把读数追加到
<code>balance/history.jsonl</code>；本地可用 <code>uv run python reports/build_all.py --record-history</code> 生成。</p></div>"""
    prev, cur = history_mod.latest_pair(entries)
    fmt_by_id = {r["id"]: r.get("format", "pct") for r in results}
    title_by_id = {r["id"]: r.get("title", r["id"]) for r in results}
    parts = [head]
    if prev and cur:
        pm, cm = prev.get("metrics") or {}, cur.get("metrics") or {}
        changed = [k for k in cm if k in pm and pm[k] != cm[k]]
        if changed:
            delta_rows = "".join(
                f"<tr><td class='text'>{_esc(title_by_id.get(k, k))}</td>"
                f"<td>{_esc(intents_mod.format_value(pm[k], fmt_by_id.get(k, 'pct')))}</td>"
                f"<td><b>{_esc(intents_mod.format_value(cm[k], fmt_by_id.get(k, 'pct')))}</b></td>"
                f"<td>{_fmt_delta(cm[k] - pm[k], fmt_by_id.get(k, 'pct'))}</td>"
                f"<td>{_intent_tag((cur.get('statuses') or {}).get(k, 'info'))}</td></tr>"
                for k in changed)
            delta_html = ("""<table class="intents"><thead><tr><th class="text">指标</th><th>上一版</th><th>本版</th>
<th>变化</th><th>状态</th></tr></thead>""" + f"<tbody>{delta_rows}</tbody></table>")
        else:
            delta_html = '<p class="subtitle">指标读数与上一版相同。</p>'
        param_changes = history_mod.diff_params(prev.get("params") or {}, cur.get("params") or {})
        if param_changes:
            p_rows = "".join(
                f"<tr><td class='text'><code>{_esc(c['key'])}</code></td>"
                f"<td>{_fmt_param(c['old'])}</td><td>{_fmt_param(c['new'])}</td></tr>"
                for c in param_changes[:40])
            more = (f"<p class='note'>还有 {len(param_changes) - 40} 项参数变化未列出。</p>"
                    if len(param_changes) > 40 else "")
            param_html = (f"<details><summary>参数变化（{len(param_changes)} 项）</summary>"
                          """<table class="intents"><thead><tr><th class="text">参数</th><th>上一版</th><th>本版</th></tr></thead>"""
                          f"<tbody>{p_rows}</tbody></table>{more}</details>")
        else:
            param_html = '<p class="subtitle">参数快照无变化（只改了代码 / 文档时会出现）。</p>'
        parts.append(f"""
<div class="card">
  <p><b>{_esc(prev.get('short', '?'))} → {_esc(cur.get('short', '?'))}</b>
  <span class="mut">（{_esc(str(prev.get('date', ''))[:16])} → {_esc(str(cur.get('date', ''))[:16])}）</span></p>
  {delta_html}
  {param_html}
</div>""")
    elif cur:
        parts.append(f"""<div class="card"><p class="subtitle">第一条历史记录（{_esc(cur.get('short', '?'))}）；
下一版构建后这里会出现指标 / 参数的差异。</p></div>""")

    rows = ""
    for e in reversed(entries[-10:]):
        sm = e.get("summary") or {}
        me = e.get("metrics") or {}
        commit = e.get("short") or "?"
        dirty = "*" if e.get("dirty") else ""
        date = str(e.get("date", ""))[:16]
        gate_cls = "good" if sm.get("gate_ok", True) else "bad"
        commit_html = (f"<a href='{REPO}/commit/{_esc(e.get('commit', ''))}'>{_esc(commit)}</a>{dirty}"
                       if e.get("commit") and e.get("commit") != "unknown" else _esc(commit) + dirty)
        rows += (f"<tr><td class='text'>{commit_html}</td><td class='text'>{_esc(date)}</td>"
                 f"<td class='{gate_cls}'>{sm.get('must_ok', '—')}/{sm.get('must_total', '—')}</td>"
                 f"<td>{_esc(intents_mod.format_value(me.get('win_rate.greedy'), 'pct'))}</td>"
                 f"<td>{_esc(intents_mod.format_value(me.get('win_rate.novice'), 'pct'))}</td>"
                 f"<td>{sm.get('suspended', 0)}</td></tr>")
    parts.append(f"""<h3>全部记录（最近 {min(len(entries), 10)} / {len(entries)} 条，* = 记录于脏工作区）</h3>
<div class="card"><table class="intents"><thead><tr><th class="text">版本</th><th class="text">时间</th>
<th>必须项达标</th><th>会玩的</th><th>新手</th><th>挂起</th></tr></thead><tbody>{rows}</tbody></table></div>""")
    return "".join(parts)


def render_intents() -> str:
    data = _intents_data()
    s = data["summary"]
    results = data["intents"]
    gate_cls = "good" if s["gate_ok"] else "bad"
    failure_html = ""
    if s["gate_failures"]:
        failure_html = (f"<p class='bad'>❌ 必须守住的设计意图偏离："
                        f"{_esc('、'.join(s['gate_failures']))}（CI 门禁会失败）</p>")
    stats = [
        f'<div class="stat"><div class="num {gate_cls}">{s["must_ok"]}/{s["must_total"]}</div><div class="lbl">必须项达标</div></div>',
        f'<div class="stat"><div class="num {"warn" if s["suspended"] else "good"}">{s["suspended"]}</div><div class="lbl">已知挂起</div></div>',
        f'<div class="stat"><div class="num">{s["info"]}</div><div class="lbl">观察指标</div></div>',
        f'<div class="stat"><div class="num">{s["no_data"]}</div><div class="lbl">待补读数</div></div>',
    ]
    groups: list[str] = []
    for r in results:
        g = r.get("group") or "其他"
        if g not in groups:
            groups.append(g)
    sections = ""
    for g in groups:
        rows = ""
        for r in results:
            if (r.get("group") or "其他") != g:
                continue
            note = f'<div class="note">{_esc(r["note"])}</div>' if r.get("note") else ""
            rows += (f"<tr><td>{_intent_tag(r['status'])}</td>"
                     f"<td class='text'><b>{_esc(r['title'])}</b><br><span class='mut'>{_esc(r['intent'])}</span>{note}</td>"
                     f"<td><b>{_fmt_intent_value(r)}</b></td>"
                     f"<td>{_fmt_intent_band(r)}</td>"
                     f"<td class='text'>{_esc(r['gdd'])}</td></tr>")
        sections += f"""<h2>{_esc(g)}</h2>
<div class="card"><table class="intents"><thead><tr><th>状态</th><th class="text">意图</th>
<th>当前读数</th><th>目标带</th><th class="text">出处</th></tr></thead><tbody>{rows}</tbody></table></div>"""
    body = f"""
<p class="subtitle">这张表把 <code>balance/data/targets.yaml</code> 里写的<b>设计预期</b>和构建时的<b>实测读数</b>并排摆出来：
状态由 <code>balance/reports/intents.py</code> 判定；<code>must</code> 项出带（未挂起）CI 门禁失败。
改数值之前先看这里哪些条会动。</p>
<div class="card">
  <div class="grid">{''.join(stats)}</div>
  <p><b class="{gate_cls}">{_esc(s['headline'])}</b></p>
  {failure_html}
</div>
{sections}
{_history_section(results)}"""
    return _page("设计意图", body, "intents")


# ── 现行规则 ──


def _rule_facts() -> dict:
    econ, bonds, waves, equip, cons = (_yaml(n) for n in ("economy", "bonds", "waves", "equipment", "consumables"))
    seeds = [b for b in bonds["bonds"] if b.get("is_seed")]
    systems = [p for p in bonds["paths"] if not p["id"].startswith("generic_")]
    runes = [p for p in bonds["paths"] if p["id"].startswith("generic_")]
    sizes = [len(r["bonds"]) for p in bonds["paths"] for r in p["realms"]]
    return {
        "econ": econ, "waves": waves, "equip": equip, "cons": cons,
        "capacity": bonds["bond_pool"]["capacity"],
        "seeds": seeds, "systems": systems, "runes": runes,
        "size_min": min(sizes), "size_max": max(sizes),
        "n_bonds": sum(1 for b in bonds["bonds"] if not b.get("is_seed")),
    }


def render_rules() -> str:
    f = _rule_facts()
    income, costs, waves_late = f["econ"]["income"], f["econ"]["costs"], f["waves"]["enemy_hp"]["late"]
    hp = f["waves"]["enemy_hp"]
    curve = f["equip"]["upgrade_curve"]
    rows = ""
    for p in f["systems"] + f["runes"]:
        per = [len(r["bonds"]) for r in p["realms"]]
        rows += (f"<tr><td>{_esc(p['name'])}</td><td style='text-align:left'><code>{p['id']}</code></td><td>{len(p['realms'])}</td>"
                 f"<td>{' / '.join(str(x) for x in per)}</td><td>{sum(per)}</td></tr>")
    growth_table = "".join(f"<tr><td>{w}</td><td>×{f'{g:g}' if g < 1000 else _sci(g, 3)}</td></tr>"
                           for w, g in waves_late["growth_table"].items())
    seed_names = "、".join(_esc(s["name"]) for s in f["seeds"])
    ch = f["econ"]["challenge"]
    challenge_tiers = "、".join(f"w{t['from']} 起 {t['count']} 只" for t in ch["count_tiers"])
    challenge_cap = ch["max_wave"]
    body = f"""
<p class="subtitle">这一页的数值都是构建时从 yaml 读出来的；规则本身的设计与取舍见
{_doc('GDD', 'docs/GAME_DESIGN.md')}（§3 经济与曲线、§4 技能与体系、§6 羁绊）。</p>

<h2>开局与体系入口</h2>
<div class="card"><dl>
  <div class="kv"><dt class="dt">开局金币</dt><dd>{_gold(income['starting_gold'])}（种子 {_gold(f['seeds'][0]['seed_gold'] if f['seeds'] else 0)} + 前三张羁绊卡）</dd></div>
  <div class="kv"><dt class="dt">体系入口</dt><dd>开局不选体系。大厅抽到<b>种子卡</b>才解锁对应体系：{seed_names}；种子不占池位、不加属性，只解锁体系并给金币。</dd></div>
  <div class="kv"><dt class="dt">种子金币</dt><dd>{_gold(f['seeds'][0]['seed_gold'])}（吃金币乘区，相当于一次抽卡的首付）</dd></div>
</dl></div>

<h2>升境与羁绊池</h2>
<div class="card"><dl>
  <div class="kv"><dt class="dt">升境条件</dt><dd>当前境界的羁绊<b>全部</b>在池里才自动吞噬（免费）。境界有 {f['size_min']}–{f['size_max']} 张。</dd></div>
  <div class="kv"><dt class="dt">羁绊池</dt><dd>上限 {f['capacity']} 张（现行词条池里没有词条动它）。池满时再拿卡要先选一张池中的丢掉；也可以取消并退全款。</dd></div>
  <div class="kv"><dt class="dt">抽卡池</dt><dd>已选体系<b>当前境界</b>里还没拿到的羁绊 + 符文三系已解锁档位 + 未解锁体系的种子；升过境界的卡不再出现。共 {f['n_bonds']} 张羁绊。</dd></div>
  <div class="kv"><dt class="dt">抽卡权重</dt><dd>体系羁绊 4、种子 6、符文 1；已选体系当前境界还缺的羁绊再 ×2（2026-12-17：种子 4→6、境界偏好 4→2，继续提高其他体系出现率）</dd></div>
</dl></div>
<table><thead><tr><th>体系</th><th>id</th><th>境界数</th><th>每境羁绊张数</th><th>合计</th></tr></thead>
<tbody>{rows}</tbody></table>

<h2>抽卡价格</h2>
<div class="card"><dl>
  <div class="kv"><dt class="dt">基础价</dt><dd>{costs['draw_bond']} + {costs['bond_draw_increment']} × 本局已抽次数，封顶 {costs['bond_draw_cap']}</dd></div>
  <div class="kv"><dt class="dt">每波节流</dt><dd>每波前 {costs['bond_wave_allowance']} 张按基础价，超出后每张 +{costs['bond_wave_overage']:g}；下一波重置。
  从第 {costs['bond_wave_allowance_growth_from']} 波起，每波的原价额度 +1。</dd></div>
  <div class="kv"><dt class="dt">退款</dt><dd>付费抽卡后没拿卡就关面板 = 退全款、不占本轮原价额度；候选保留到下一波开始。</dd></div>
  <div class="kv"><dt class="dt">刷新</dt><dd>每次付费抽卡送 {f['econ']['shop_reroll']['reroll_cap_per_draw']} 次免费刷新</dd></div>
</dl></div>

<h2>收入与金币挑战</h2>
<div class="card"><dl>
  <div class="kv"><dt class="dt">击杀即得</dt><dd>普通怪 {income['per_kill']:.2f} / 精英 {income['per_kill_elite']:.2f} / Boss {income['per_kill_boss']:.2f} 金。
  没有清波奖励和时间奖励——漏掉的怪以后补杀照常给钱。</dd></div>
  <div class="kv"><dt class="dt">金币挑战怪</dt><dd>前 {challenge_cap} 波每波都可以开，由玩家手动开启（E 键或 HUD 按钮；每波一次，剩余时间不足 {ch['min_time_left_sec']:g} 秒不能开——冷却中按钮显示到下一波还有几秒）：{challenge_tiers}。
  第 {challenge_cap} 波之后不再有金币挑战（2026-12-13：后期输出早就甩开挑战难度，它成了固定补贴；按钮收掉，进第 {challenge_cap + 1} 波时提示一次）。
  按下后 {ch['telegraph_sec']:g} 秒在出生点亮金圈预告，挑战怪在金圈处登场。不掉金币、不被击退 / 眩晕、奶妈不奶它；停在英雄射程的七成距离处，
  朝英雄扔金币弹（每 {ch['fire_cd_sec']:g} 秒一发，伤害 = ({ch['proj_dmg_base']:g} + {ch['proj_dmg_per_level']:g} × 波次) × {ch['proj_dmg_mult']:g}，直线、可躲，没有接触伤害）；
  场上有普通怪时英雄先打普通怪，只剩挑战怪才打它。</dd></div>
  <div class="kv"><dt class="dt">血量</dt><dd>全部挑战怪的总血量 = 本波曲线总血量 ×（{ch['hp_share_base']:g} + {ch['hp_share_per_level']:g} × 挑战等级），挑战等级 = 波次</dd></div>
  <div class="kv"><dt class="dt">奖励</dt><dd>计时结束前<b>全部</b>击杀 → {ch['reward_base']:g} + {ch['reward_per_level']:g} × 挑战等级 金（走收入结算，吃「贪婪之噬」）；
  开了但超时没杀完 → 挑战失败，剩下的逃走，杀了几只都不给钱；整波都没开 = 这一波没有挑战，不算失败。</dd></div>
</dl></div>
<p class="note">逐波的只数 / 血量 / 奖励和两个画像的达成率见 <a href="economy.html">大厅购买</a>；为什么这么定见 GDD §14.10，
  为什么只到第 {challenge_cap} 波见 GDD §14.14。</p>

<h2>敌人曲线（{f['waves']['main_quest']['waves']} 波）</h2>
<div class="card"><dl>
  <div class="kv"><dt class="dt">单怪血量</dt><dd>{hp['base']:g} × {hp['growth']:g}^（波次−1） × 后段倍率；怪物数 = round({f['waves']['enemy_count']['base']} + {f['waves']['enemy_count']['per_wave']:g} × 波次)</dd></div>
  <div class="kv"><dt class="dt">后段</dt><dd>第 {waves_late['from_wave']} 波之后逐波放大（×{hp['growth']:g} × {waves_late['accel']:g}^（波次−{waves_late['from_wave']}））到第 {waves_late['peak_wave']} 波；之后查逐波表（下表，相邻两波的单怪血量系数）</dd></div>
</dl></div>
<table><thead><tr><th>波次</th><th>单怪血量系数</th></tr></thead>
<tbody>{growth_table}</tbody></table>
<p class="note">逐波表的读法与校准见 <a href="curves.html">波次曲线</a>；终局三行（w28–30）决定通关率落在哪一档。</p>

<h2>装备</h2>
<div class="card"><dl>
  <div class="kv"><dt class="dt">升级</dt><dd>{curve['cost_base']} + {curve['cost_per_level']} × 当前等级，上限 +{curve['max_level']}；逐级给固定经济属性</dd></div>
  <div class="kv"><dt class="dt">里程碑</dt><dd>{' / '.join('+' + str(x) for x in f['equip']['milestones'])} 各抽一条词条（含诅咒）；升到里程碑级之前要先打赢装备守关者</dd></div>
</dl></div>
<h2>精炼（+{curve['max_level']} 后）</h2>
<div class="card"><table><thead><tr><th>精炼</th><th>价格</th><th class="text">效果</th></tr></thead>
<tbody>{''.join(f"<tr><td>{_esc(r['name'])}</td><td>{_gold(r['cost'])}</td><td class='text'>{_esc(r.get('desc', ''))}</td></tr>" for r in f['equip'].get('refinements', []))}</tbody></table>
<p class="note">满级 +{curve['max_level']} 后解锁；每项限购一次，效果进 accumulated_effects。覆盖羁绊没有的机制（吸血 / 闪避 / 减伤）与大量数值（最终伤害 / 生命 / 回复），是后期金币出口。</p></div>

<h2>Boss Debuff 应对</h2>
<div class="card"><dl>
  <div class="kv"><dt class="dt">换</dt><dd>{f['cons']['reroll']['cost']} 金，重新随机当前 Boss 的 Debuff</dd></div>
  <div class="kv"><dt class="dt">删</dt><dd>{f['cons']['remove']['cost']} 金，直接移除</dd></div>
</dl></div>"""
    return _page("现行规则", body, "rules")


# ── 波次曲线 ──


def render_curves() -> str:
    rows = _load_json("curves")
    img = '<img src="assets/curves_dps.png" alt="所需DPS曲线"><img src="assets/curves_hp.png" alt="血量曲线">'
    boss_badge = '<span class="badge boss">Boss</span>'
    elite_badge = '<span class="badge elite">精英</span>'
    table_rows = ""
    prev = None
    for r in rows:
        step = "—" if prev is None else "×" + (f"{r['enemy_hp'] / prev:.3g}" if r['enemy_hp'] / prev < 1000 else _sci(r['enemy_hp'] / prev, 3))
        prev = r["enemy_hp"]
        dmg = enemy_damage_mult(r['wave'])
        dmg_cell = "×1" if dmg == 1.0 else f"×{dmg:g}"
        table_rows += (f"<tr><td>{r['wave']}</td><td>{step}</td><td>{_num(r['enemy_hp'])}</td><td>{r['enemy_count']}</td>"
                       f"<td>{_num(r['total_hp'])}</td><td>{r['duration']:.0f}s</td><td>{_num(r['required_dps'])}</td>"
                       f"<td>{dmg_cell}</td>"
                       f"<td>{boss_badge if r['boss'] else elite_badge if r['elite'] else ''}</td></tr>")
    body = f"""
<p class="subtitle">前 16 波纯指数；w17–20 逐波放大去追玩家的滚雪球；w21–30 每一波的系数直接写在
{_doc('waves.yaml', 'balance/data/waves.yaml')} 的 <code>enemy_hp.late.growth_table</code> 里（两端同读）。
规则速览见 <a href="rules.html">现行规则</a>，校准过程见 GDD §14.7–14.9、§14.17。</p>
<h2>所需 DPS 曲线</h2>{img}
<h2>30 波数据表</h2>
<table><thead><tr><th>波次</th><th>相对上一波</th><th>单怪血量</th><th>怪物数</th><th>总血量</th><th>时长</th><th>所需 DPS</th><th>敌人伤害</th><th>类型</th></tr></thead>
<tbody>{table_rows}</tbody></table>
<p class="note">2026-12-14 重定档（第五版，GDD §14.17）：四体系和三条符文修满的构筑约 4.7×10¹³，而且任何修满的构筑都四条 EX 全亮，
所以终局三行（w28–30）按「无词条满配刚能过」定档：所需 2.0 / 2.2 / 2.42×10¹³ = 满配的 1/2.4 → 1/1.9；
w21–24 按慢构筑排，w25–27 追滚雪球（最大一步 w26 ×285）。定档当时的读数是会玩的 93.5% / 新手 37.3%。
新手的终局 DPS 挤在满配附近，终局三行整体动 4%、通关率就动 33 个点（刀锋）。</p>
<p class="note"><b>「敌人伤害」是 2026-12-14 晚新加、2026-12-17 重定档的一列</b>（GDD §14.19 / §14.21）：前 20 波 <code>enemy_damage.early.mult=0.35</code>；
  第 21–27 波 <code>enemy_damage.late.mult_table</code> ×0.15 缓冲（0.225→0.836）、第 28–30 波 ×1.12 终局压力（7.773 / 9.673 / 12.04，相邻两波 ×1.2446）；
  远程吐弹 ×0.8、Boss 弹幕 ×0.35、召唤物 ×0.25 都按它折算。模拟器的承压按实机规则重写之后，会躲的英雄后期只有「每一下挨多痛」伤得到他——
  现行校准下会玩的没过局 100% 死在 w28–30、新手 57.75% 死在 w28–30。怪血曲线一个字没动。现行读数见 <a href="run.html">通关模拟</a>。</p>"""
    return _page("波次曲线", body, "curves")


# ── 通关模拟 ──


def render_run() -> str:
    d = _try_load("run")
    if not d:
        return _page("通关模拟", _missing("通关模拟（run.json）"), "run")
    sections = ""
    for prof, a in d["profiles"].items():
        dist = a["death_wave_distribution"]
        dist_rows = "".join(f"<tr><td>第 {w} 波</td><td>{c}</td><td>{_pct(c / a['n_runs'])}</td></tr>"
                            for w, c in dist.items()) or "<tr><td colspan=3>没有死亡局</td></tr>"
        band_rows = "".join(f"<tr><td>{v['label']}</td><td>{v['deaths']}</td><td>{_pct(v['deaths'] / a['n_runs'])}</td></tr>"
                            for v in a["death_bands"].values())
        low, med_low = a["low_hp_buckets"], a["survivor_min_hp_median"]
        b = a["buy_done_wave"]
        sections += f"""
<h2>{PROFILE_LABEL[prof]} <span class="mut" style="font-size:.75rem;font-weight:400">{_pct(a['win_rate'])} · 目标带 {_pct(d['targets'][prof][0], 0).replace('%', '')}–{_pct(d['targets'][prof][1], 0)}</span></h2>
<p class="subtitle">{_tag(d['target_status'][prof])} &nbsp; {PROFILE_NOTE[prof]}</p>
<div class="card">
  <div class="grid">
    <div class="stat"><div class="num">{_wave(b['p10'])} / {_wave(b['median'])} / {_wave(b['p90'])}</div><div class="lbl">买完全部内容的波次 p10 / 中位 / p90</div></div>
    <div class="stat"><div class="num">{b['never']}</div><div class="lbl">没买完的局（{a['n_runs']} 局里）</div></div>
    <div class="stat"><div class="num">w{a['median_death_wave']:.0f}</div><div class="lbl">死亡局的中位死波</div></div>
    <div class="stat"><div class="num">{a['devoured_realms_median']:g}</div><div class="lbl">已吞噬境界数（中位）</div></div>
  </div>
  <table><thead><tr><th>死亡波段</th><th>局数</th><th>占比</th></tr></thead><tbody>{band_rows}</tbody></table>
  <details open><summary>全程最低血量（波末口径；血量归零才死，「死时血量」恒为 0，看的是有多少局中途濒死）</summary>
  <p>活下来的局里：掉到过 20% 以下 <b>{low['under_20']}</b> · 最低 20–50% <b>{low['20_to_50']}</b> · 一直在 50% 以上 <b>{low['50_plus']}</b>；
  最低血量的中位 <b>{_pct(med_low or 0.0, 0)}</b></p></details>
  <details><summary>逐波死亡局数</summary><table><thead><tr><th>死亡波次</th><th>局数</th><th>占比</th></tr></thead><tbody>{dist_rows}</tbody></table></details>
</div>"""
    matrix_rows = "".join(
        f"<tr><td>{path}</td>" + "".join(f"<td>{_pct(cells[p]['win_rate'])}</td>" for p in d["profiles"]) + "</tr>"
        for path, cells in d["per_start"].items())
    matrix_head = "".join(f"<th>{PROFILE_LABEL[p]}</th>" for p in d["profiles"])
    body = f"""
<p class="subtitle">标准种子 0..{d['n_runs'] - 1} × 两个画像，构建时实测。和 GDD 的校准表同一组种子：对不上说明改了数值没更新文档。
英雄打法：{_KITE_LABEL.get(d.get('hero_kite'), '会躲（默认）')}。</p>
<img src="assets/run_dps.png" alt="玩家 DPS vs 所需 DPS">
<img src="assets/run_death.png" alt="死亡波次分布">
{sections}
<h2>四起点矩阵</h2>
<p class="subtitle">固定第一个种子 = 指定体系，每格 {d['per_start_runs']} 局。差距来自每个境界的羁绊张数：境界越大，升境越慢。</p>
<div class="card"><table><thead><tr><th>起点</th>{matrix_head}</tr></thead><tbody>{matrix_rows}</tbody></table></div>
<p class="note">2026-12-14 的两次改动（GDD §14.18 / §14.19）：① 承压按实机规则重写——英雄在二维场地上按客户端规则逐拍挨打，
贴身各按 1 秒冷却、全局 0.3 秒无敌帧、远程和 Boss 的弹道，血量归零才死、计时器归零不清场；② 吸血删除、换成节拍回复
（波内每 5 秒回 1% 最大生命 + 词条 / 联动的回复来源），并给第 21–30 波加了敌人伤害倍率。
2026-12-17（GDD §14.21）重定档：前 20 波 ×0.35、21–27 波 ×0.15 缓冲、28–30 波 ×1.12 终局（7.773→12.04），
并加入 +24 后精炼（吸血 / 闪避 / 减伤 / 最终伤害 / 生命）与种子权重 4→6、境界偏好 ×4→×2。
这一页的英雄会躲（run_sim_flags.HERO_KITE，默认），每 0.1 秒挑一个离怪最远的方向走；校准按会躲——真人挨打只会更多。
会玩的死亡 {_death_bands(d['profiles']['greedy']) if 'greedy' in d['profiles'] else ''}，全部在 w28–30；
新手 {_death_bands(d['profiles']['novice']) if 'novice' in d['profiles'] else ''}，也主要在终局。重校准之前的读数是 58.8% / 30.8%（§14.20）和更早的 61.3% / 34.3%（§14.19）。
大招伤害占比中位 20.6%（p10 15.9%、p90 26.1%；验收带 5–15%，中位那条挂起；「任何一局不扛三成」最高 27.5%，已回到带内；GDD §11，大招没动）。
「每波买多少、剩多少金币」见 <a href="economy.html">大厅购买</a>。</p>"""
    return _page("通关模拟", body, "run")


# ── 构筑 ──


def _opt_wave(x) -> str:
    return "—" if x is None else f"w{x:g}"


def _ratio(x) -> str:
    if x is None:
        return "—"
    if x >= 1000:
        return _sci(x, 2) + "×"
    if x >= 100:
        return f"{x:.0f}×"
    return f"{x:.1f}×"


def _lift(x) -> str:
    if x is None:
        return "—"
    sign = "+" if x > 0 else "−" if x < 0 else ""
    return f"{sign}{intents_mod.format_value(abs(x), 'pp')}"


def _timeline_chips(tl: dict, meta: dict) -> str:
    """把代表种子的关键事件按波次拼成 chips：体系解锁 / 修满、符文 2·4 境、词条 / 诅咒、联动、买完全部。"""
    events: list[tuple[int, str]] = []
    paths = meta.get("paths", {})
    main_paths = set(meta.get("main_paths", []))
    runes = set(meta.get("runes", []))
    affixes = meta.get("affixes", {})
    synergies = meta.get("synergies", {})
    for wave, pid, lvl in tl.get("realm_events", []):
        wave, lvl = int(wave), int(lvl)
        info = paths.get(pid)
        if not info:
            continue
        if lvl == 0 and pid in main_paths:
            events.append((wave, f"解锁 {info['name']}"))
        elif pid in main_paths and lvl >= info["n_realms"]:
            events.append((wave, f"修满 {info['name']}"))
        elif pid in runes and lvl == 2:
            events.append((wave, f"{info['name']} 2 境"))
    for wave, aid in tl.get("affix_events", []):
        info = affixes.get(aid, {})
        name = info.get("name", aid)
        events.append((int(wave), ("诅咒 " if info.get("is_curse") else "词条 ") + name))
    first_syn = tl.get("first_synergy_wave")
    for wave, sid in tl.get("synergy_events", []):
        info = synergies.get(sid, {})
        if info.get("is_ex") or int(wave) == first_syn:
            events.append((int(wave), info.get("name", sid)))
    if tl.get("done_wave") and tl["done_wave"] != 99:
        events.append((int(tl["done_wave"]), "买完全部内容"))
    grouped: dict[int, list[str]] = {}
    for wave, text in sorted(events, key=lambda x: x[0]):
        grouped.setdefault(wave, [])
        if text not in grouped[wave]:
            grouped[wave].append(text)
    chips = "".join(
        f'<span class="chip"><b>w{w}</b>' + " · ".join(_esc(t) for t in grouped[w]) + "</span>"
        for w in sorted(grouped))
    result = ('<span class="chip good">通关</span>' if tl.get("won")
              else f'<span class="chip bad">w{tl.get("death_wave")} 阵亡</span>')
    return chips + result


def _build_timeline_cards(builds: dict, prof: str, meta: dict) -> str:
    cards = []
    for tl in builds.get(prof, {}).get("timelines", []):
        img = f"assets/build_timeline_{prof}_{tl.get('seed')}.png"
        cards.append(f"""
<div class="card">
  <h3>{PROFILE_LABEL.get(prof, prof)} · {_esc(tl.get('start_name', ''))} · 种子 #{tl.get('seed')}
  <span class="mut" style="font-size:.8rem;font-weight:400">首联动 {_opt_wave(tl.get('first_synergy_wave'))} ·
  首 EX {_opt_wave(tl.get('first_ex_wave'))} · 装备 +{tl.get('equip_level', '—')}</span></h3>
  <div class="chips">{_timeline_chips(tl, meta)}</div>
  <img src="{img}" alt="代表种子 #{tl.get('seed')} 时间线">
</div>""")
    return "".join(cards) or '<p class="subtitle">没有可用的代表种子。</p>'


def render_builds() -> str:
    d = _try_load("run")
    if not d:
        return _page("构筑", _missing("通关模拟（run.json，构筑统计来自它）"), "builds")
    builds = d.get("builds")
    if not builds:
        return _page("构筑", _missing("构筑统计（run.json 的 builds 段，重跑 build_all.py）"), "builds")
    meta = builds.get("meta") or {}
    profiles = [p for p in ("greedy", "novice") if p in builds]
    role_label = {"output": "输出", "economy": "经济", "survival": "生存"}
    label = lambda p: PROFILE_LABEL.get(p, p)

    # 第一屏：两个画像的终局与成型摘要
    kpi = ""
    if "greedy" in builds:
        gs, gp = builds["greedy"]["summary"], d["profiles"]["greedy"]
        kpi = f"""
<div class="card"><div class="grid">
  <div class="stat"><div class="num">{_pct(gp['win_rate'])}</div><div class="lbl">会玩的通关率</div></div>
  <div class="stat"><div class="num">{_pct(gs['all_paths_maxed_share'])}</div><div class="lbl">终局修满 7/7 体系</div></div>
  <div class="stat"><div class="num">{_pct(gs['all_synergies_share'])}</div><div class="lbl">终局触发 11/11 联动</div></div>
  <div class="stat"><div class="num">{_opt_wave(gs['median_first_synergy_wave'])}</div><div class="lbl">首条联动中位波次</div></div>
  <div class="stat"><div class="num">{_pct(gs['curse_run_share'])}</div><div class="lbl">有诅咒的局</div></div>
</div></div>"""

    summary_rows = ""
    for key, title, fn in (
        ("win_rate", "通关率", lambda p: _pct(d["profiles"][p]["win_rate"])),
        ("all_paths_maxed_share", "终局修满全部体系（7/7）", lambda p: _pct(builds[p]["summary"]["all_paths_maxed_share"])),
        ("all_synergies_share", "终局触发全部联动（11/11）", lambda p: _pct(builds[p]["summary"]["all_synergies_share"])),
        ("median_first_synergy_wave", "首条联动中位波次", lambda p: _opt_wave(builds[p]["summary"]["median_first_synergy_wave"])),
        ("median_first_ex_wave", "首条 EX 中位波次", lambda p: _opt_wave(builds[p]["summary"]["median_first_ex_wave"])),
        ("median_done_wave", "买完全部内容中位波次（只算买完的局）", lambda p: _opt_wave(builds[p]["summary"]["median_done_wave"])),
        ("median_affixes", "每局词条数中位", lambda p: f"{builds[p]['summary']['median_affixes']:g}" if builds[p]['summary']['median_affixes'] is not None else "—"),
        ("curse_run_share", "有诅咒的局占比", lambda p: _pct(builds[p]["summary"]["curse_run_share"])),
        ("distinct_affix_combos", "出现过的词条组合数", lambda p: str(builds[p]["summary"]["distinct_affix_combos"])),
        ("top_affix_combo_share", "最高频词条组合占比", lambda p: _pct(builds[p]["summary"]["top_affix_combo_share"])),
    ):
        summary_rows += (f"<tr><td class='text'>{title}</td>"
                         + "".join(f"<td>{fn(p)}</td>" for p in profiles) + "</tr>")
    summary_table = ("<div class='scroll'><table><thead><tr><th class='text'>指标</th>"
                     + "".join(f"<th>{label(p)}</th>" for p in profiles)
                     + f"</tr></thead><tbody>{summary_rows}</tbody></table></div>")

    # 起始体系
    start_rows = ""
    for p in profiles:
        for row in builds[p]["by_start"]:
            hr = row["headroom"]
            start_rows += (f"<tr><td>{label(p)}</td><td class='text'>{_esc(row['name'])}</td><td>{row['n_runs']}</td>"
                           f"<td>{_pct(row['share'])}</td><td>{_pct(row['win_rate'])}</td>"
                           f"<td>{_pct(row['formed_by_w20_share'])}</td>"
                           f"<td>{_opt_wave(row['median_first_synergy_wave'])}</td>"
                           f"<td>{_opt_wave(row['median_death_wave'])}</td>"
                           f"<td>{_ratio(hr['w20']['median'])}</td><td>{_ratio(hr['w25']['median'])}</td>"
                           f"<td>{_ratio(hr['w28']['median'])}</td></tr>")
    start_table = f"""<div class="scroll"><table><thead><tr><th>画像</th><th class="text">起始体系</th><th>局数</th>
<th>占比</th><th>胜率</th><th>w20 前已有联动</th><th>首联动中位</th><th>中位死波</th>
<th>w20 余量</th><th>w25 余量</th><th>w28 余量</th></tr></thead><tbody>{start_rows}</tbody></table></div>"""

    # 成型节奏
    timing_buckets = builds.get("greedy", {}).get("timing", {}).get("buckets", [])
    if not timing_buckets and builds.get("novice"):
        timing_buckets = builds["novice"]["timing"]["buckets"]
    timing_rows = ""
    for i, b in enumerate(timing_buckets):
        cells = f"<td class='text'>{_esc(b['label'])}</td>"
        for p in profiles:
            pb = builds[p]["timing"]["buckets"][i] if i < len(builds[p]["timing"]["buckets"]) else None
            cells += (f"<td>{pb['n_runs']}</td><td>{_pct(pb['share'])}</td><td>{_pct(pb['win_rate'])}</td>"
                      if pb else "<td>—</td><td>—</td><td>—</td>")
        timing_rows += f"<tr>{cells}</tr>"
    short = lambda p: SHORT_PROFILE.get(p, p)
    timing_head = "<th class='text'>首条联动触发</th>" + "".join(
        f"<th>{short(p)} 局数</th><th>{short(p)} 占比</th><th>{short(p)} 胜率</th>" for p in profiles)
    timing_table = f"""<div class="scroll"><table><thead><tr>{timing_head}</tr></thead><tbody>{timing_rows}</tbody></table></div>"""

    # 联动首次触发
    syn_rows = ""
    syn_by_prof = {p: {x["id"]: x for x in builds[p]["synergies"]} for p in profiles}
    for sid, info in meta.get("synergies", {}).items():
        cells = (f"<tr><td class='text'>{_esc(info['name'])}</td>"
                 f"<td><span class='rarity-{_esc(info.get('rarity', 'N'))}'>{_esc(info.get('rarity', 'N'))}</span></td>")
        for p in profiles:
            r = syn_by_prof[p].get(sid)
            cells += (f"<td>{_pct(r['trigger_rate'], 0)}</td><td>{_opt_wave(r['median_wave'])}</td>"
                      if r else "<td>—</td><td>—</td>")
        syn_rows += cells + "</tr>"
    syn_head = "<th class='text'>联动</th><th>稀有度</th>" + "".join(
        f"<th>{short(p)} 触发率</th><th>{short(p)} 首亮中位</th>" for p in profiles)
    syn_table = f"<div class='scroll'><table><thead><tr>{syn_head}</tr></thead><tbody>{syn_rows}</tbody></table></div>"

    # 词条影响表
    affix_by_prof = {p: {a["id"]: a for a in builds[p]["affixes"]} for p in profiles}
    all_affix_ids = [a["id"] for a in builds.get("greedy", builds[profiles[0]])["affixes"]]
    all_affix_ids = sorted(all_affix_ids, key=lambda aid: (
        -max(affix_by_prof[p].get(aid, {}).get("pick_rate", 0) or 0 for p in profiles),
        all_affix_ids.index(aid)))
    affix_rows = ""
    for aid in all_affix_ids:
        info = meta.get("affixes", {}).get(aid, {})
        if not any((affix_by_prof[p].get(aid, {}).get("n_runs") or 0) > 0 for p in profiles):
            continue
        cells = (f"<tr><td class='text'>{_esc(info.get('name', aid))}</td>"
                 f"<td class='text'>{role_label.get(info.get('role'), info.get('role'))}"
                 + ("·诅咒" if info.get("is_curse") else "") + "</td>")
        for p in profiles:
            r = affix_by_prof[p].get(aid, {})
            cells += (f"<td>{_pct(r.get('pick_rate'))}</td><td>{_pct(r.get('win_rate_with'))}</td>"
                      f"<td>{_lift(r.get('lift'))}</td><td>{_opt_wave(r.get('median_pick_wave'))}</td>")
        affix_rows += cells + "</tr>"
    affix_head = "<th class='text'>词条</th><th class='text'>类型</th>" + "".join(
        f"<th>{short(p)} 选择率</th><th>{short(p)} 拿胜率</th><th>{short(p)} 提升</th><th>{short(p)} 取得中位</th>"
        for p in profiles)
    affix_table = f"""<div class="scroll"><table><thead><tr>{affix_head}</tr></thead><tbody>{affix_rows}</tbody></table></div>"""

    # 倾向 / 诅咒
    tend_rows = ""
    tend_by_prof = {p: {x["id"]: x for x in builds[p]["by_tendency"]} for p in profiles}
    for key in ("output", "economy", "mixed", "none"):
        cells = f"<tr><td class='text'>{TENDENCY_LABELS_TEXT[key]}</td>"
        for p in profiles:
            r = tend_by_prof[p].get(key)
            cells += (f"<td>{r['n_runs']}</td><td>{_pct(r['share'])}</td><td>{_pct(r['win_rate'])}</td>"
                      if r else "<td>—</td><td>—</td><td>—</td>")
        tend_rows += cells + "</tr>"
    tend_head = "<th class='text'>词条倾向</th>" + "".join(
        f"<th>{short(p)} 局数</th><th>{short(p)} 占比</th><th>{short(p)} 胜率</th>" for p in profiles)
    curse_rows = ""
    curse_by_prof = {p: builds[p]["by_curse"] for p in profiles}
    for i in range(3):
        cells = f"<tr><td class='text'>{['0 张', '1 张', '2+ 张'][i]}</td>"
        for p in profiles:
            b = curse_by_prof[p][i] if i < len(curse_by_prof[p]) else None
            cells += (f"<td>{b['n_runs']}</td><td>{_pct(b['share'])}</td><td>{_pct(b['win_rate'])}</td>"
                      if b else "<td>—</td><td>—</td><td>—</td>")
        curse_rows += cells + "</tr>"
    curse_head = "<th class='text'>诅咒数量</th>" + "".join(
        f"<th>{short(p)} 局数</th><th>{short(p)} 占比</th><th>{short(p)} 胜率</th>" for p in profiles)
    tend_tables = f"""<div class="scroll"><table><thead><tr>{tend_head}</tr></thead><tbody>{tend_rows}</tbody></table></div>
<div class="scroll"><table><thead><tr>{curse_head}</tr></thead><tbody>{curse_rows}</tbody></table></div>"""

    combo_bits = []
    for p in profiles:
        s_ = builds[p]["summary"]
        combo_bits.append(f"{label(p)} {s_['n_runs']} 局出现 {s_['distinct_affix_combos']} 种词条组合、"
                          f"最高频组合只占 {_pct(s_['top_affix_combo_share'])}")
    combo_html = (f"<p class='subtitle'>词条组合非常碎片化：{'；'.join(combo_bits)}。"
                  "按单条词条和倾向角色看比背组合更有意义。</p>")

    # 起始体系 × 词条倾向矩阵
    matrix_parts = []
    for p in profiles:
        rows_st = builds[p].get("start_tendency", [])
        if not rows_st:
            continue
        base_wr = d["profiles"][p]["win_rate"]
        m_rows = ""
        for row in rows_st:
            cells = f"<tr><td class='text'><b>{_esc(row['name'])}</b></td>"
            for key in ("output", "economy", "mixed", "none"):
                c = row["cells"].get(key)
                if not c:
                    cells += "<td class='mut'>—</td>"
                else:
                    wr = c["win_rate"]
                    cls = "good" if wr >= base_wr + 0.05 else "bad" if wr <= base_wr - 0.05 else ""
                    cells += f"<td><b class='{cls}'>{_pct(wr, 0)}</b><div class='mut'>n={c['n_runs']}</div></td>"
            m_rows += cells + "</tr>"
        matrix_parts.append(
            f"<h3>{label(p)} <span class='mut' style='font-size:.8rem;font-weight:400'>总通关率 {_pct(base_wr)}</span></h3>"
            f"<div class='scroll'><table><thead><tr><th class='text'>起始体系</th>"
            + "".join(f"<th>{TENDENCY_LABELS_TEXT[k]}</th>" for k in ("output", "economy", "mixed", "none"))
            + f"</tr></thead><tbody>{m_rows}</tbody></table></div>")
    matrix_html = "".join(matrix_parts) or "<p class='subtitle'>没有构筑矩阵数据。</p>"

    # 代表种子时间线
    greedy_tl = _build_timeline_cards(builds, "greedy", meta) if "greedy" in builds else ""
    novice_tls = builds.get("novice", {}).get("timelines", [])
    novice_tl = (_build_timeline_cards(builds, "novice", meta) if novice_tls else "")
    novice_block = (f"<details><summary>新手画像的代表种子（{len(novice_tls)} 条：多在前中期倒下）</summary>"
                    f"{novice_tl}</details>") if novice_tl else ""

    body = f"""
<p class="subtitle">构筑在这款游戏里<b>不是终局快照</b>：会玩的买完全部内容后 7 个体系全修满、11 条联动全触发，
终局状态几乎收敛成同一个样子。真正分化的是<b>起始体系</b>（决定伤害类型与开局节奏）、<b>装备里程碑词条</b>
（4 次三选一：输出 / 经济 / 生存 / 诅咒）和<b>成型节奏</b>（首条联动 / 首条 EX 在哪一波亮）。
本页数据来自标准种子 400 局 × 两个画像；代表种子每个起始体系挑一局。</p>
{kpi}

<h2>两个画像对照</h2>
<div class="card">{summary_table}
<p class="note">「终局修满 7/7 体系」= 4 个主体系各 9 境 + 3 条符文各 4 境都修满；「全联动 11/11」= 触发 synergies.yaml 全部联动。
这两个数很高本身就是构筑收敛的信号：想拉长 build 差异，得从这里入手。</p></div>

<h2>起始体系</h2>
<div class="card">
<p class="subtitle">按本局第一个种子解锁的体系（= 起始体系，也决定弹道伤害类型）分组。
「w20 前已有联动」= 首条联动在 w20 及以前触发的局占比；余量 = 玩家 DPS 中位 ÷ 该波所需 DPS（只算打到该波的局）。</p>
{start_table}
<p class="note">注：这是标准种子 0..399 里实际抽到的起始体系分布，不是上面的「四起点矩阵」（那是强制固定第一个种子）。</p></div>

<h2>构筑矩阵：起始体系 × 词条倾向</h2>
<div class="card">
<p class="subtitle">词条倾向按本局拿到的 4 条装备里程碑词条分类（输出 / 经济 / 生存；诅咒另标）。
每格是 胜率（小字：局数）。颜色相对该画像总通关率：高出 5 个点以上绿、低 5 个点以上红。</p>
{matrix_html}
<p class="note">贪心的「输出流」占 86%，新手「经济流」占 72.5%——倾向本身被画像策略强烈影响；
新手侧「输出流」反而更弱（28%），因为新手拿输出词条往往意味着没拿成经济滚雪球，同时早死样本也多。别把倾向当因果。</p></div>

<h2>成型节奏</h2>
<div class="card">
<img src="assets/builds_timing.png" alt="首条联动触发波次分布与胜率">
{timing_table}
<p class="note">首条联动一般在「起始体系修满」那一波触发（SSR 联动只要求修满体系）；EX 还要看对应符文是否到 2/4 境。
越早成型胜率越高，但注意这是相关性：抽得顺的局通常也死得晚。</p></div>

<h2>联动首次触发</h2>
<div class="card">
{syn_table}
<p class="note">终局两条画像的多数通关局都会触发全部联动；这张表看的是<b>各条联动第一次亮起的波次</b>——EX 比 SSR 晚一步，因为要等符文。</p></div>

<h2>词条构筑</h2>
<div class="card">
<img src="assets/builds_affix.png" alt="词条选择率与胜率提升">
{affix_table}
<p class="note">「提升」= 拿了该词条的局胜率 − 没拿的局胜率（百分点），是观察性口径：贪心画像会主动按输出估值拿输出词条，
所以输出词条的提升还混着「会玩的更会选」；不要直接当因果。词条角色按机制归主角色，诅咒另标。</p>
</div>
<h3>词条倾向与诅咒</h3>
<div class="card">{tend_tables}</div>
<h3>词条组合分散度</h3>
<div class="card">{combo_html}</div>

<h2>代表种子时间线</h2>
<p class="subtitle">每个起始体系挑一局：优先通关局里首条联动最接近组中位的；没有通关局就挑死波最接近组中位的。
时间线上方是 DPS（本局 vs 所需，对数轴），下方是英雄血量%；虚线标首联动 / 首 EX / 买完全部 / 阵亡。</p>
{greedy_tl}
{novice_block}"""
    return _page("构筑", body, "builds")


# ── 大厅购买 ──


def render_economy() -> str:
    d = _try_load("run")
    if not d:
        return _page("大厅购买", _missing("通关模拟（run.json，大厅逐波统计来自它）"), "econ")
    g, n = (d["profiles"][p]["lobby"] for p in ("greedy", "novice"))
    cg, cn = (d["profiles"][p]["challenge"] for p in ("greedy", "novice"))
    table_rows = "".join(
        f"<tr><td>第 {w} 波</td><td>{_gold(g['income_median_per_wave'][w - 1])}</td>"
        + "".join(f"<td>{l['ops_median_per_wave'][w - 1]:g}</td><td>{l['draws_median_per_wave'][w - 1]:g}</td>"
                  f"<td>{_pct(l['reroll_rate_per_wave'][w - 1], 0)}</td><td>{_gold(l['gold_left_median_per_wave'][w - 1])}</td>"
                  for l in (g, n))
        + "</tr>"
        for w in KEY_WAVES)
    def ch_row(w: int) -> str:
        if w > CHALLENGE_MAX_WAVE:        # 过了波数上限：这一波没有挑战
            return (f"<tr><td>第 {w} 波</td><td>—</td><td>—</td><td>—</td>"
                    f"<td colspan=4 style='text-align:center'>没有挑战（只到第 {CHALLENGE_MAX_WAVE} 波）</td></tr>")
        return (f"<tr><td>第 {w} 波</td><td>{challenge_count(w)}</td><td>{_num(challenge_unit_hp(w))}</td>"
                f"<td>{challenge_reward(w):g}</td><td>{_pct(cg['try_rate_per_wave'][w - 1], 0)}</td>"
                f"<td>{_pct(cg['win_rate_per_wave'][w - 1], 0)}</td><td>{_pct(cn['try_rate_per_wave'][w - 1], 0)}</td>"
                f"<td>{_pct(cn['win_rate_per_wave'][w - 1], 0)}</td></tr>")
    challenge_rows = "".join(ch_row(w) for w in sorted(set(KEY_WAVES) | {CHALLENGE_MAX_WAVE}))
    def pf(l):
        rep, entry = l["pool_full_replace_per_run"], l["pool_full_at_lobby_entry"]
        first = entry["median_first_wave"]
        return (f"每局中位 {rep['median']:g} 次替换，{_pct(rep['runs_with_any'], 0)} 的局至少替换过一次；"
                f"{_pct(entry['runs_with_any'], 0)} 的局进大厅时池子已满"
                + (f"（首次中位 w{first:g}）" if first is not None else ""))
    body = f"""
<p class="subtitle">从 <a href="run.html">通关模拟</a> 的真实对局里逐波记下来的（进每一波前的那间大厅）：收入 = 上一波战斗赚到的金币，
操作数 = 这间大厅里记下的动作数（抽卡 / 刷新 / 升装备 / 升境 / 退款）；刷新使用率 = 用过免费刷新的局占比。没打到那一波的局不计入。</p>
<div class="card">
  <div class="grid">
    <div class="stat"><div class="num">{_gold(g['total_income_median'])}</div><div class="lbl">贪心 整局收入中位</div></div>
    <div class="stat"><div class="num">{_gold(n['total_income_median'])}</div><div class="lbl">新手 整局收入中位</div></div>
    <div class="stat"><div class="num">{_gold(d['profiles']['greedy']['final_gold_median'])}</div><div class="lbl">贪心 终局剩金中位</div></div>
    <div class="stat"><div class="num">{_gold(d['profiles']['novice']['final_gold_median'])}</div><div class="lbl">新手 终局剩金中位</div></div>
  </div>
</div>
<img src="assets/lobby_gold.png" alt="每波收入与大厅剩金">
<img src="assets/lobby_ops.png" alt="每波大厅操作数">
<h2>关键波次明细</h2>
<table><thead><tr><th rowspan=2>大厅</th><th rowspan=2>战斗收入中位<br>（贪心）</th>
<th colspan=4>贪心</th><th colspan=4>新手</th></tr>
<tr><th>操作</th><th>抽卡</th><th>刷新使用率</th><th>花完剩金</th><th>操作</th><th>抽卡</th><th>刷新使用率</th><th>花完剩金</th></tr></thead>
<tbody>{table_rows}</tbody></table>
<img src="assets/challenge_win.png" alt="金币挑战逐波达成率">
<h2>金币挑战</h2>
<div class="card">
  <div class="grid">
    <div class="stat"><div class="num">{cg['wins_median']:g}</div><div class="lbl">贪心 每局达成次数（中位）</div></div>
    <div class="stat"><div class="num">{cn['wins_median']:g}</div><div class="lbl">新手 每局达成次数（中位）</div></div>
    <div class="stat"><div class="num">{_pct(cg['gold_share_median'])}</div><div class="lbl">贪心 挑战奖励占整局收入（中位）</div></div>
    <div class="stat"><div class="num">{_pct(cn['gold_share_median'])}</div><div class="lbl">新手 挑战奖励占整局收入（中位）</div></div>
  </div>
  <p>只到第 {CHALLENGE_MAX_WAVE} 波的金币挑战怪：只数、单只血量、全部击杀的奖励，以及打到过这一波的局里开启 / 达成（计时结束前全部击杀）的占比。
  第 {CHALLENGE_MAX_WAVE} 波之后没有挑战（表里记「—」）。「占整局收入」只算打满 30 波的局，奖励按标准额度计。</p>
  <table><thead><tr><th>波次</th><th>只数</th><th>单只血量</th><th>奖励</th><th>贪心开启率</th><th>贪心达成率</th>
  <th>新手开启率</th><th>新手达成率</th></tr></thead>
  <tbody>{challenge_rows}</tbody></table>
  <p class="note">挑战是手动开的，两个画像的按法是建模假设：贪心按「开了能打完才开」（模拟里先试跑一遍，打不完就不开——判断零失误的上界，
  所以开启率 = 达成率），新手按「看到按钮就按」，有挑战的波都开、整波挨金币弹。挑战怪吃的是清完普通怪之后多余的输出：贪心 w10 起波波达成，
  新手 w16 起也接近 100%——后期它不再是挑战，所以 2026-12-13 起只到第 {CHALLENGE_MAX_WAVE} 波；
  新手前期达成率反而更高——新手开局先抽卡拿输出，贪心开局先把金币花在升装备上。
  规则见 <a href="rules.html">现行规则</a>，校准见 GDD §14.10 / §14.11，波数上限见 GDD §14.14。</p>
</div>
<h2>池满替换</h2>
<div class="card">
  <p>升境要集齐整个境界，几个体系一起修时羁绊池会满：再拿卡得先丢一张（「先修哪个境界 / 哪张让位」）。</p>
  <p>贪心：{pf(g)}。新手：{pf(n)}。</p>
  <p class="note">两个数为什么不一样：池子多半是在大厅里抽着抽着才满的，当场就替换了；「进大厅时已满」是满着跨过了上一波的局。
  会玩的升境快、池子随升境腾空，所以很少碰到。</p>
</div>
<p class="note">抽卡价格、每波节流与退款规则见 <a href="rules.html">现行规则</a>；这条规则的校准见 GDD §14.8 / §14.9。</p>"""
    return _page("大厅购买", body, "econ")


# ── 公式走查 ──


def render_walkthrough() -> str:
    d = _load_json("walkthrough")
    b = d["breakdown"]
    steps = [
        ("ATK × ratio", f"{b['atk']:.1f} × {b['atk_ratio']:.2f} = {b['base']:.2f}"),
        ("× dmg_type (1+物伤+法伤)", f"× {b['dmg_type_mult']:.2f}"),
        ("× skill_mult (1+技能倍率)", f"× {b['skill_mult']:.2f}"),
        ("× final_mult (Π)", f"× {b['final_mult']:.4f}"),
        ("× elemental (1+属性)", f"× {b['elemental_mult']:.2f}"),
        ("× crit_factor (期望)", f"× {b['crit_factor']:.4f}"),
        ("= 护甲前 (无减伤)", f"= {b['pre_def']:.2f}"),
        ("× defense_mult (护甲)", f"× {b['defense_mult']:.4f}"),
        ("= 护甲后 (单发期望)", f"= {b['after_def']:.2f}"),
        ("× 弹数有效（满场；多重射是纯 AoE，只多打别的敌人）", f"× {b['proj_mult']:.2f} (弹{b['projectile_count']:.0f})"),
        ("× 攻速", f"× {b['attack_speed']:.2f}"),
        ("= 满场 DPS", f"= {b['dps']:.1f}"),
    ]
    if d.get("single_dps"):     # 单体 DPS：周围只有一个怪时只发主弹，不乘弹数
        steps.append(("（单体 DPS：不乘弹数）", f"{d['single_dps']:.1f}"))
    steps_html = "".join(f'<div class="step" style="display:flex;justify-content:space-between;padding:4px 0;'
                         f'border-bottom:1px dashed var(--border)"><span>{lab}</span>'
                         f'<span style="color:var(--accent);font-family:monospace">{val}</span></div>'
                         for lab, val in steps)
    desc = d["build_description"]
    bonds = "".join(f"<li>{x}</li>" for x in desc["bonds"])
    affixes = "".join(f"<li>{x}</li>" for x in desc["affixes"])
    body = f"""
<p class="subtitle">用一个每个数值都能追溯的示例 build，把伤害公式的各个乘区逐步乘一遍，对照第 {d['wave']} 波的所需 DPS。
它验证的是<b>公式自洽</b>（各乘区的口径与客户端一致），不是现行对局里真实凑得出的 build——羁绊名字只是给数值贴的标签。</p>
<h2>示例 build</h2>
<div class="card">
  <h3>基础数值（来自羁绊的示例）</h3><ul>{bonds}</ul>
  <h3>额外乘区（来自词条的示例）</h3><ul>{affixes}</ul>
</div>
<h2>伤害公式逐步展开</h2>
<div class="card">{steps_html}</div>
<img src="assets/walkthrough_compare.png" alt="build vs 所需对比">
<img src="assets/walkthrough_waterfall.png" alt="乘区瀑布">
<h2>对照</h2>
<div class="card">
  <p>第 {d['wave']} 波所需 DPS = <b>{d['required_dps']:,.0f}</b></p>
  <p>build DPS / 所需 = <b class="{'bad' if d['ratio'] < 1 else 'good'}">{d['ratio'] * 100:.0f}%</b>（差 {d['required_dps'] - d['build_dps']:,.0f} DPS）</p>
  <p>最终伤害再 +100% → DPS×2 ≈ {d['synergy_dps']:,.0f}，达成 {d['synergy_ratio'] * 100:.0f}%</p>
  <p class="note">{d['note']}</p>
</div>"""
    return _page("公式走查", body, "walk")


# ── 数据表 ──


def render_data() -> str:
    sections = []
    data_site_dir = SITE_DIR / "data"
    data_site_dir.mkdir(parents=True, exist_ok=True)
    for name, title in DATA_TITLES.items():
        src = DATA_DIR / f"{name}.yaml"
        dst = data_site_dir / f"{name}.txt"
        shutil.copyfile(src, dst)
        try:
            table_html = _yaml_to_table(name, _yaml(name))
        except Exception as exc:  # 单张表渲染失败不影响其它表；原文仍可下载
            table_html = f'<p class="subtitle">渲染失败（{_esc(exc)}），<a href="data/{name}.txt">查看原始 YAML</a></p>'
        sections.append(f'<h2 id="{name}">{title} <a href="data/{name}.txt" class="subtitle" style="font-size:0.6em">[YAML 原文]</a></h2>{table_html}')
    body = f"""
<p class="subtitle">所有数值的 single source of truth：<code>balance/data/*.yaml</code>。改了 yaml，push 到 main 后 CI 重跑脚本、本页自动更新；
客户端读的是由它导出的 <code>client/data/*.json</code>。</p>
<p class="subtitle">跳到：{' · '.join(f'<a href="#{n}">{t.split("（")[0]}</a>' for n, t in DATA_TITLES.items())}</p>
{''.join(sections)}"""
    return _page("数据表", body, "data")


def _yaml_to_table(name: str, data) -> str:
    """把 YAML 数据渲染成可读的 HTML 表格。"""
    if data is None:
        return "<p class='subtitle'>（空）</p>"
    if name == "skills":
        return _render_skills_table(data)
    if name == "bonds":
        return _render_bonds_table(data)
    if name == "equipment":
        return _render_equipment_table(data)
    if name == "synergies":
        return _render_synergies_table(data)
    return _render_generic_table(data)


def _render_skills_table(data) -> str:
    skills = data.get("skills", [])
    rows = "".join(
        f"<tr><td><code>{_esc(s.get('id', ''))}</code></td><td>{_esc(s.get('name', ''))}</td>"
        f"<td><span class='rarity-{_esc(s.get('rarity', 'N'))}'>{_esc(s.get('rarity', ''))}</span></td>"
        f"<td>{', '.join(_esc(t) for t in s.get('tags', []))}</td><td>{s.get('atk_ratio', '')}</td></tr>"
        for s in skills
    )
    return f"""<div class="card"><table class="data-table">
<tr><th>id</th><th>名称</th><th>稀有度</th><th>标签</th><th>倍率（设计稿）</th></tr>
{rows}</table>
<p class="note">现行不读取技能倍率：体系入口是种子卡，英雄 atk_ratio 全程 1.0。</p></div>"""


def _render_bonds_table(data) -> str:
    bonds = [b for b in data.get("bonds", [])]
    paths = data.get("paths", [])
    rows = "".join(
        f"<tr><td><code>{_esc(b.get('id', ''))}</code></td><td>{_esc(b.get('name', ''))}</td>"
        f"<td>{_esc(b.get('set', ''))}</td>"
        f"<td><span class='rarity-{_esc(b.get('rarity', 'N'))}'>{_esc(b.get('rarity', ''))}</span></td>"
        f"<td>{_fmt_effect(b.get('effect', {}))}</td></tr>"
        for b in bonds
    )
    bonds_table = f"""<div class="card"><h3>全部条目（{len(bonds)}，含种子卡）</h3>
<table class="data-table"><tr><th>id</th><th>名称</th><th>体系</th><th>稀有度</th><th>效果</th></tr>
{rows}</table>
<p class="note">升境要集齐整个境界的羁绊；羁绊池上限 {data.get('bond_pool', {}).get('capacity', '?')}。</p></div>"""
    path_html = []
    for p in paths:
        realm_rows = "".join(
            f"<tr><td>{i}</td><td>{_esc(r.get('name', ''))}</td>"
            f"<td style='text-align:left'>{'、'.join(_esc(b) for b in r.get('bonds', []))}（{len(r.get('bonds', []))} 张）</td>"
            f"<td style='text-align:left'>{_fmt_effect(r.get('reward', {}))}</td></tr>"
            for i, r in enumerate(p.get("realms", []))
        )
        path_html.append(f"""<div class="card"><h3>{_esc(p.get('name', ''))}（<code>{_esc(p.get('id', ''))}</code>）— {len(p.get('realms', []))} 境</h3>
<table class="data-table"><tr><th>境界</th><th>名称</th><th style="text-align:left">需要羁绊（全部集齐才升境）</th><th style="text-align:left">升境奖励</th></tr>
{realm_rows}</table></div>""")
    return bonds_table + "".join(path_html)


def _render_equipment_table(data) -> str:
    affixes = data.get("affixes", [])
    pos = [a for a in affixes if a.get("polarity", "positive") != "curse"]
    curs = [a for a in affixes if a.get("polarity") == "curse"]
    pos_rows = "".join(
        f"<tr><td><code>{_esc(a.get('id', ''))}</code></td><td>{_esc(a.get('name', ''))}</td>"
        f"<td style='text-align:left'>{_fmt_effect(a.get('effect', {}))}</td></tr>"
        for a in pos
    )
    cur_rows = "".join(
        f"<tr><td><code>{_esc(a.get('id', ''))}</code></td><td>{_esc(a.get('name', ''))}</td>"
        f"<td class='bad' style='text-align:left'>代价: {_fmt_effect(a.get('cost', {}))}</td>"
        f"<td class='good' style='text-align:left'>收益: {_fmt_effect(a.get('benefit', {}))}</td></tr>"
        for a in curs
    )
    rest = {k: v for k, v in data.items() if k != "affixes"}
    return f"""{_render_generic_table(rest)}
<div class="card"><h3>正面词条 ({len(pos)})</h3>
<table class="data-table"><tr><th>id</th><th>名称</th><th style="text-align:left">效果</th></tr>{pos_rows}</table></div>
<div class="card"><h3>诅咒词条 ({len(curs)})</h3>
<table class="data-table"><tr><th>id</th><th>名称</th><th style="text-align:left">代价</th><th style="text-align:left">收益</th></tr>{cur_rows}</table></div>"""


def _render_synergies_table(data) -> str:
    path_names = {p.get("id"): p.get("name", "") for p in _yaml("bonds").get("paths", [])}
    syns = data.get("synergies", [])
    rows = "".join(
        f"<tr><td>{_esc(s.get('name', ''))}</td>"
        f"<td><span class='rarity-{_esc(s.get('rarity', '') or 'N')}'>{_esc(s.get('rarity', '') or 'N')}</span></td>"
        f"<td style='text-align:left'>{_fmt_trigger(s.get('trigger', {}), path_names)}</td>"
        f"<td style='text-align:left'>{_fmt_effect(s.get('effect', {}))}</td></tr>"
        for s in syns
    )
    return f"""<div class="card"><table class="data-table">
<tr><th>联动</th><th>Rarity</th><th style="text-align:left">触发条件</th><th style="text-align:left">效果</th></tr>
{rows}</table></div>"""


def _flatten(data, prefix: str = "") -> list[tuple[str, str]]:
    """嵌套 dict / list 摊平成 (key 路径, 值) 行，不截断。"""
    rows: list[tuple[str, str]] = []
    dumps = lambda v: json.dumps(v, ensure_ascii=False)
    if isinstance(data, dict):
        for k, v in data.items():
            key = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, dict) and v:
                rows.extend(_flatten(v, key))
            elif isinstance(v, list) and v and all(not isinstance(x, (dict, list)) for x in v):
                rows.append((key, dumps(v)))
            elif isinstance(v, (dict, list)) and v:
                rows.extend(_flatten(v, key))
            else:
                rows.append((key, dumps(v) if isinstance(v, (dict, list, bool)) else str(v)))
    else:
        for i, x in enumerate(data):
            key = f"{prefix}[{i}]"
            if isinstance(x, dict):
                rows.extend(_flatten(x, key))
            else:
                rows.append((key, dumps(x)))
    return rows


def _render_generic_table(data) -> str:
    rows = "".join(f"<tr><td>{_esc(k)}</td><td style='text-align:left'><code>{_esc(v)}</code></td></tr>" for k, v in _flatten(data))
    return f'<div class="card"><table class="data-table"><tr><th>key</th><th style="text-align:left">value</th></tr>{rows}</table></div>'


def _fmt_effect(eff: dict) -> str:
    """格式化 effect dict 为简洁文本。"""
    if not eff:
        return "—"
    return f"<code>{html.escape(json.dumps(eff, ensure_ascii=False))}</code>"


def _fmt_trigger(trigger: dict, path_names: dict) -> str:
    """格式化触发条件。"""
    label = {"bond_devoured_set": "修满", "path_realm": "境界", "equipment_affix": "已选词条"}
    name = lambda v: path_names.get(str(v).lstrip(">=").strip(), str(v)) if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    parts = []
    for c in trigger.get("all", []):
        for k, v in c.items():
            if isinstance(v, dict):
                parts.append(" / ".join(f"境界 {name(kk)} {vv}" for kk, vv in v.items()))
            else:
                parts.append(f"{label.get(k, k)} {name(v)}")
    return " + ".join(parts)


def build_site() -> Path:
    """生成完整站点。返回 SITE_DIR。"""
    assets = SITE_DIR / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "style.css").write_text(CSS, encoding="utf-8")
    from reports import charts   # 需要 matplotlib：放到这里，单测可以只导入本模块渲染页面

    charts.render_all(assets)
    pages = {
        "index.html": render_index(),
        "intents.html": render_intents(),
        "builds.html": render_builds(),
        "rules.html": render_rules(),
        "curves.html": render_curves(),
        "run.html": render_run(),
        "economy.html": render_economy(),
        "walkthrough.html": render_walkthrough(),
        "data.html": render_data(),
    }
    for fname, html_text in pages.items():
        (SITE_DIR / fname).write_text(html_text, encoding="utf-8")
    return SITE_DIR


def main() -> None:
    site = build_site()
    print(f"✅ 站点已生成：{site}/index.html")
    print("   本地预览：浏览器打开上述 index.html")


if __name__ == "__main__":
    main()
