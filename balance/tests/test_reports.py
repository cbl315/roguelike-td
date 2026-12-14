"""报告 / 站点生成器的回归 — 这部分代码只在建站时运行，坏了要等 GitHub Pages 部署失败才会被发现
（2026-12-06：数据页还在遍历已删除的 affixes.yaml，构建直接崩）。这里用不跑大批模拟的部分锁住。"""
from __future__ import annotations

import json
from collections import Counter

from reports import build_site, build_walkthrough, run_report, test_report
from td_balance.player import ActionType
from td_balance.run_sim import simulate_run
from td_balance.strategy import SimpleStrategy


def test_data_pages_match_the_yaml_files():
    """数据页的表清单 = data/ 里的 yaml：少一张会漏展示，多一张会让构建崩。"""
    yaml_names = {p.stem for p in build_site.DATA_DIR.glob("*.yaml")}
    assert set(build_site.DATA_TITLES) == yaml_names


def test_rules_page_is_rendered_from_yaml():
    """现行规则页只读 yaml：开局金币、升境条件、体系表、逐波表都在页面上，没有空值。"""
    page = build_site.render_rules()
    starting_gold = build_site._yaml("economy")["income"]["starting_gold"]
    capacity = build_site._yaml("bonds")["bond_pool"]["capacity"]
    table = build_site._yaml("waves")["enemy_hp"]["late"]["growth_table"]
    assert "开局金币" in page and f"{starting_gold:g}" in page
    assert "当前境界的羁绊<b>全部</b>在池里才自动吞噬" in page and f"上限 {capacity} 张" in page
    assert "<code>zhutian</code>" in page and "<code>generic_summon</code>" in page
    for wave in table:
        assert f"<tr><td>{wave}</td><td>×" in page
    assert "None" not in page and "nan" not in page


def test_rules_page_income_section_matches_economy_yaml():
    """现行规则页的「收入与金币挑战」读 economy.yaml：击杀金币、只数分档、血量占比、奖励公式。
    清波 / 时间奖励 2026-12-12 取消——数据里不该再有这两个键。"""
    page = build_site.render_rules()
    income = build_site._yaml("economy")["income"]
    ch = build_site._yaml("economy")["challenge"]
    assert "收入与金币挑战" in page and "没有清波奖励和时间奖励" in page
    for key in ("per_kill", "per_kill_elite", "per_kill_boss"):
        assert f"{income[key]:.2f}" in page
    assert "per_wave_clear" not in income and "time_bonus_per_sec" not in income
    for tier in ch["count_tiers"]:
        assert f"w{tier['from']} 起 {tier['count']} 只" in page
    assert f"×（{ch['hp_share_base']:g} + {ch['hp_share_per_level']:g} × 挑战等级）" in page
    assert f"{ch['reward_base']:g} + {ch['reward_per_level']:g} × 挑战等级" in page


def _write_basic_reports(tmp_path) -> None:
    """曲线 / 走查 / 测试三份 JSON（validate.py --site 的路径下只有这三份）。"""
    curves = build_walkthrough.get_walkthrough_data()
    (tmp_path / "walkthrough.json").write_text(json.dumps(curves), encoding="utf-8")
    (tmp_path / "curves.json").write_text(json.dumps([
        {"wave": 1, "enemy_hp": 100.0, "enemy_count": 10, "total_hp": 1000.0, "duration": 26, "required_dps": 38.5,
         "boss": False, "elite": False},
        {"wave": 30, "enemy_hp": 1.6e12, "enemy_count": 53, "total_hp": 8.5e13, "duration": 55,
         "required_dps": 1.5e12, "boss": True, "elite": False}]), encoding="utf-8")
    (tmp_path / "tests.json").write_text(json.dumps(
        {"passed": 3, "failed": 0, "errors": 0, "total": 3, "returncode": 0, "all_passed": True}), encoding="utf-8")


def test_pages_render_with_only_the_basic_reports(tmp_path, monkeypatch):
    """只有曲线 / 走查 / 测试三份 JSON 时（validate.py --site 的路径）也出得了页面：
    通关模拟与大厅购买显示「未生成」，首页不读它们的关键字段。"""
    monkeypatch.setattr(build_site, "REPORTS_OUT", tmp_path)
    _write_basic_reports(tmp_path)
    pages = {
        "index": build_site.render_index(),
        "curves": build_site.render_curves(),
        "walk": build_site.render_walkthrough(),
        "run": build_site.render_run(),
        "econ": build_site.render_economy(),
    }
    assert "未生成" in pages["run"] and "未生成" in pages["econ"]
    assert "通关模拟（run.json） 未生成" in pages["index"]
    assert "1.50e12" in pages["curves"] and "1.50e12" in pages["index"]
    for name, page in pages.items():
        assert "None" not in page and "nan" not in page, name


def test_flatten_keeps_nested_rows_without_truncation():
    """通用数据表：嵌套 dict / list 摊平成完整行（旧版把长值截到 200 字符）。"""
    rows = build_site._flatten({"a": {"b": [1, 2, {"c": True}], "d": {}}, "e": "x" * 300})
    assert rows[:4] == [("a.b[0]", "1"), ("a.b[1]", "2"), ("a.b[2].c", "true"), ("a.d", "{}")]
    assert rows[4][0] == "e" and len(rows[4][1]) == 300


def test_synergy_trigger_is_human_readable():
    text = build_site._fmt_trigger(
        {"all": [{"bond_devoured_set": "zhutian"}, {"path_realm": {"generic_magic": ">=2"}},
                 {"equipment_affix": "synergy_amp"}]},
        {"zhutian": "遮天", "generic_magic": "符文·奥术"})
    assert text == "修满 遮天 + 境界 符文·奥术 >=2 + 已选词条 synergy_amp"


def test_band_status_and_one_recorded_run():
    """目标带判定；再实跑 1 局，确认大厅逐波记录（含池满的两个口径）与买完波次记得下来。"""
    assert run_report.band_status(0.425, (0.40, 0.55)) == "ok"
    assert run_report.band_status(0.29, (0.30, 0.40)) == "edge"
    assert run_report.band_status(0.60, (0.40, 0.55)) == "off"
    rec = run_report._run_one(("greedy", None, 0))
    assert rec["won"] or 1 <= rec["death_wave"] <= 30
    assert 1 <= len(rec["lobby"]) <= 30
    for wave, *_rest in rec["lobby"]:
        assert 1 <= wave <= 30
    for _wave, _ops, _draws, _rerolls, gold_in, gold_out, _replaces, full_on_entry in rec["lobby"]:
        assert gold_in >= gold_out
        assert isinstance(full_on_entry, bool)
    assert rec["done_wave"] == run_report.NEVER or 1 <= rec["done_wave"] <= 30
    assert len(rec["challenge_by_wave"]) == len(rec["lobby"])          # 每打到一波记一次：1 达成 / 0 开了没成 / -1 没开
    assert all(ok in (-1, 0, 1) for ok in rec["challenge_by_wave"])
    stats = run_report._lobby_stats([rec], 180.0)
    assert len(stats["income_median_per_wave"]) == 30 and min(stats["income_median_per_wave"]) >= 0
    ch = run_report._challenge_stats([rec], 180.0)
    assert len(ch["win_rate_per_wave"]) == 30 and all(0.0 <= r <= 1.0 for r in ch["win_rate_per_wave"])
    assert ch["wins_median"] == rec["challenge_by_wave"].count(1)
    assert ch["tries_median"] == sum(1 for v in rec["challenge_by_wave"] if v >= 0)
    # 打到过的波里逐波达成率只有 0 / 1（只有一局；没开 = 0），没打到的波记 0
    reached = len(rec["challenge_by_wave"])
    assert ch["win_rate_per_wave"][:reached] == [1.0 if x == 1 else 0.0 for x in rec["challenge_by_wave"]]
    assert len(ch["try_rate_per_wave"]) == 30 and len(ch["win_rate_when_tried_per_wave"]) == 30
    full_waves = [row[0] for row in rec["lobby"] if row[7]]
    entry = stats["pool_full_at_lobby_entry"]
    assert entry["runs_with_any"] == (1.0 if full_waves else 0.0)
    assert entry["median_first_wave"] == (full_waves[0] if full_waves else None)
    assert stats["pool_full_replace_per_run"]["runs_with_any"] == (1.0 if any(row[6] for row in rec["lobby"]) else 0.0)


def test_test_report_counts_failures_without_a_summary_line():
    """pytest 9 的 -q 有失败时不打统计行：要从进度行数 'F'，且不能把回溯里的路径（tests/test_a.py）当成通过的点。
    2026-12-13 实测：1 条失败被记成「249 通过 / 0 失败」。"""
    out = ("....F...[ 50%]\n....[100%]\n=========================== FAILURES ==\n"
           "____ test_a ____\ntests/test_a.py:29: in test_a\nE   assert 0.05 <= 0.018\n"
           "FAILED tests/test_a.py::test_a - Ass...\n")
    assert test_report.parse_pytest_output(out) == (11, 1, 0, 0)
    assert test_report.parse_pytest_output("....[100%]\n7 passed in 1.0s\n") == (7, 0, 0, 0)
    assert test_report.parse_pytest_output("=== 1 failed, 7 passed in 1.0s ===") == (7, 1, 0, 0)


def test_test_report_counts_expected_failures_separately():
    """预期失败（xfail）不算失败，但要单独数出来：站点上要显示「N 条预期失败」——那是明知不过、挂起了的验收
    （大招伤害占比，2026-12-13）。'1 xfailed' 不能被当成 '1 failed'；strict 的 xfail 意外通过要记成失败。"""
    parse = test_report.parse_pytest_output
    assert parse("1 xfailed, 239 passed in 60.0s\n") == (239, 0, 0, 1)
    assert parse("..x.[100%]\n") == (3, 0, 0, 1)                       # 没有摘要行：从进度行数 'x'
    assert parse("1 xpassed, 239 passed in 60.0s\n") == (239, 1, 0, 0)  # strict：意外通过 = 失败
    assert parse("1 xpassed, 1 xfailed, 238 passed in 60.0s\n") == (238, 1, 0, 1)


def test_pct_rounds_in_decimal_not_binary():
    """百分比按十进制四舍五入：230/400 = 57.5% 要显示 58%。直接 f"{x * 100:.0f}" 时浮点下 0.575 × 100 = 57.499…，
    会显示 57%。日志和站点共用一个函数：393/400 = 98.25% 两边都是 98.3%（f"{x * 100:.1f}" 会给出 98.2%）。"""
    assert build_site._pct(230 / 400, 0) == "58%"
    assert build_site._pct(0.0225, 1) == "2.3%"
    assert build_site._pct(0.29) == "29.0%" and build_site._pct(0.06, 0) == "6%"
    assert build_site._pct(None) == "—"
    assert build_site._pct(393 / 400) == run_report.pct(393 / 400) == "98.3%"
    assert run_report.pct(0.77) == "77.0%" and run_report.pct(299 / 300) == "99.7%"


def test_run_pages_render_from_recorded_runs(tmp_path, monkeypatch):
    """有 run.json 时（每个画像实跑 1 局、打到第 30 波）总览 / 通关模拟 / 大厅购买都出得了页面，
    池满的两个口径都在页面上。这几页原来只测过「run.json 未生成」的分支。"""
    monkeypatch.setattr(build_site, "REPORTS_OUT", tmp_path)
    _write_basic_reports(tmp_path)
    full_run = lambda prof: next(r for s in range(40) if len((r := run_report._run_one((prof, None, s)))["lobby"]) == 30)
    agg = {prof: run_report._aggregate([full_run(prof)]) for prof in ("greedy", "novice")}
    (tmp_path / "run.json").write_text(json.dumps({
        "n_runs": 1, "per_start_runs": 1, "profiles": agg,
        "per_start": {"zhutian": {p: {"n_runs": 1, "win_rate": a["win_rate"]} for p, a in agg.items()}},
        "targets": run_report.TARGETS, "target_status": {p: "off" for p in agg}}), encoding="utf-8")
    index, run, econ = build_site.render_index(), build_site.render_run(), build_site.render_economy()
    for page in (index, run, econ):
        assert "未生成" not in page and "None" not in page and "nan" not in page
    assert "进大厅时池子就已经满了的局" in index
    # 目标带写成「50–65%」（原来百分号挂在前半个数上，显示成「40%–55」）
    assert "（目标带 50–65%）" in index and "（目标带 30–40%）" in index
    assert "目标带 50–65%" in run and "目标带 30–40%" in run
    assert "金币挑战（只到第 %d 波、玩家手动开启的金币挑战怪" % build_site.CHALLENGE_MAX_WAVE in index
    assert "至少替换过一次" in econ and "进大厅时池子已满" in econ
    assert "金币挑战" in econ and "贪心开启率" in econ and "贪心达成率" in econ and "新手达成率" in econ
    assert 'assets/challenge_win.png' in econ
    # 波数上限（2026-12-13）：过了上限的那些波在表里记「—」，不再显示只数 / 血量 / 奖励
    cap = build_site.CHALLENGE_MAX_WAVE
    assert cap == 20 and "只到第 %d 波的金币挑战怪" % cap in econ
    assert econ.count("没有挑战（只到第 %d 波）" % cap) == sum(1 for w in set(build_site.KEY_WAVES) | {cap} if w > cap)
    assert "<td>第 %d 波</td><td>—</td>" % (cap + 1) not in econ or (cap + 1) in build_site.KEY_WAVES


def test_lobby_record_columns_match_what_they_claim():
    """大厅记录的每一列对得上自己的口径，汇总时读的也是对的那一列。
    2026-12-07：站点「大厅购买」页的「操作数」显示的其实是抽卡数、「抽卡」显示的是刷新数（汇总时下标读错）。"""
    truth, strat = [], SimpleStrategy()
    base = strat.spend_lobby

    def spy(state, pools, econ, wave=1, wave_params=None, reroll_delta=0):
        drawn = state.bonds_drawn
        acts = base(state, pools, econ, wave, wave_params, reroll_delta)
        c = Counter(a.type for a in state.history[-1])
        truth.append((len(state.history[-1]), state.bonds_drawn - drawn, c[ActionType.BOND_REROLL]))
        return acts

    strat.spend_lobby = spy
    simulate_run(seed=0, strategy=strat)
    rec = run_report._run_one(("greedy", None, 0))
    assert [(r.ops, r.draws, r.rerolls) for r in rec["lobby"]] == truth
    assert sum(t[1] for t in truth) == rec["bonds_drawn"] > 100      # 抽卡数 = 抽卡计数的逐波增量
    assert rec["lobby"][0].gold_in == 180.0 and rec["lobby"][0].wave == 1
    rest = [0] * (30 - len(truth))
    stats = run_report._lobby_stats([rec], 180.0)
    assert stats["ops_median_per_wave"] == [t[0] for t in truth] + rest
    assert stats["draws_median_per_wave"] == [t[1] for t in truth] + rest
    assert stats["reroll_rate_per_wave"] == [float(t[2] > 0) for t in truth] + rest
    assert stats["gold_left_median_per_wave"][:len(truth)] == [round(r.gold_out, 1) for r in rec["lobby"]]
