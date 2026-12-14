"""构筑统计（build_report）+ 站点「构筑」页的回归。

覆盖：构筑元数据 / 单局派生量 / 聚合不变量（起始体系、词条、成型节奏、联动、代表种子）/ 页面渲染。
"""
from __future__ import annotations

import json

import pytest

from reports import build_report, build_site


def _rec(**kw):
    """最小单局记录（只填 build_report 用到的字段）。"""
    base = {
        "seed": 0, "won": False, "death_wave": 20, "done_wave": 99,
        "starting_path": "zhutian", "final_path_realm": {"zhutian": 9},
        "synergies": [], "synergy_first_wave": {},
        "equip_affix_ids": [], "equip_level": 20,
        "dps_per_wave": [1.0] * 30, "hp_per_wave": [0.5] * 30,
        "realm_events": [], "affix_events": [],
    }
    base.update(kw)
    return base


# ── 元数据 / 派生量 ──


def test_meta_covers_paths_synergies_affixes():
    meta = build_report.load_meta()
    assert {"zhutian", "xingchenbian", "chongmei", "doupo", "generic_phys", "generic_magic", "generic_summon"} <= set(meta["paths"])
    assert meta["paths"]["zhutian"]["n_realms"] == 9 and meta["paths"]["generic_phys"]["n_realms"] == 4
    assert len(meta["synergies"]) == 11
    assert sum(1 for v in meta["synergies"].values() if v["is_ex"]) == 7
    assert len(meta["affixes"]) == 27
    for info in meta["affixes"].values():
        assert info["role"] in ("output", "economy", "survival")
    assert meta["affixes"]["glass_cannon"]["is_curse"] is True
    assert meta["affixes"]["synergy_amp"]["role"] == "output"
    assert meta["affixes"]["gold_per_sec_plus"]["role"] == "economy"


def test_per_record_helpers():
    meta = build_report.load_meta()
    r = _rec(starting_path=None, final_path_realm={"xingchenbian": 9, "generic_magic": 4},
             synergy_first_wave={"xingchenbian_star": 12, "xingchenbian_blackhole": 18,
                                 "zhutian_nine_secrets": 15, "xingchenbian_universe": 20})
    assert build_report.start_path_of(r, meta) == "xingchenbian"
    assert build_report.first_synergy_wave(r) == 12
    # 首个 EX：黑壶 w18（18 早于 zhutian 九秘的 15？15 更早 → 应该取 15）
    assert build_report.first_ex(r, meta) == (15, "zhutian_nine_secrets")
    assert build_report.maxed_count(r, meta) == 2   # xingchenbian 9/9 + generic_magic 4/4
    # 词条倾向
    assert build_report.affix_tendency(_rec(equip_affix_ids=[]), meta) == "none"
    assert build_report.affix_tendency(_rec(equip_affix_ids=["synergy_amp"]), meta) == "output"
    assert build_report.affix_tendency(_rec(equip_affix_ids=["synergy_amp", "glass_cannon"]), meta) == "output"
    assert build_report.affix_tendency(_rec(equip_affix_ids=["gold_per_sec_plus", "gold_multiplier"]), meta) == "economy"
    assert build_report.affix_tendency(_rec(equip_affix_ids=["synergy_amp", "gold_per_sec_plus"]), meta) == "mixed"


# ── 聚合 ──


def _sample_records():
    return [
        _rec(seed=1, won=True, death_wave=31, starting_path="zhutian", done_wave=24,
             synergy_first_wave={"zhutian_emperor_fist": 10, "zhutian_nine_secrets": 10},
             equip_affix_ids=["synergy_amp", "glass_cannon"],
             affix_events=[[5, "glass_cannon"], [7, "synergy_amp"]],
             realm_events=[[1, "zhutian", 0], [10, "zhutian", 9]],
             dps_per_wave=[1.0] * 30, hp_per_wave=[0.8] * 30),
        _rec(seed=2, won=False, death_wave=20, starting_path="zhutian",
             synergy_first_wave={"zhutian_emperor_fist": 14},
             equip_affix_ids=["gold_per_sec_plus", "gold_multiplier"],
             affix_events=[[6, "gold_per_sec_plus"], [8, "gold_multiplier"]],
             dps_per_wave=[1.0] * 20, hp_per_wave=[0.4] * 20),
        _rec(seed=3, won=True, death_wave=31, starting_path="xingchenbian", done_wave=25,
             final_path_realm={"xingchenbian": 9}, synergy_first_wave={"xingchenbian_star": 11},
             equip_affix_ids=[],
             dps_per_wave=[2.0] * 30, hp_per_wave=[0.9] * 30),
        _rec(seed=4, won=False, death_wave=15, starting_path="xingchenbian",
             final_path_realm={"xingchenbian": 4}, synergy_first_wave={},
             equip_affix_ids=["atk_from_gold", "crit_from_gold"],
             dps_per_wave=[1.0] * 15, hp_per_wave=[0.2] * 15),
    ]


def test_aggregate_builds_core_invariants():
    meta = build_report.load_meta()
    req = [1.0] * 30
    recs = _sample_records()
    out = build_report.aggregate_builds(recs, req, meta, profile="greedy")
    s = out["summary"]
    assert s["n_runs"] == 4
    assert sum(s["starting_path_share"].values()) == pytest.approx(1.0)
    assert s["starting_path_share"]["zhutian"] == 0.5
    assert s["distinct_affix_combos"] == 3   # r3 没有词条，不计入组合
    assert s["top_affix_combo_share"] == 0.25
    assert s["median_first_synergy_wave"] == 11.0    # 10 / 14 / 11 的中位
    # 起始体系
    assert sum(x["n_runs"] for x in out["by_start"]) == 4
    zh = next(x for x in out["by_start"] if x["id"] == "zhutian")
    assert zh["n_runs"] == 2 and zh["win_rate"] == 0.5
    assert zh["headroom"]["w20"]["n"] == 2
    # 词条
    aff = {a["id"]: a for a in out["affixes"]}
    assert aff["synergy_amp"]["n_runs"] == 1 and aff["synergy_amp"]["win_rate_with"] == 1.0
    assert aff["synergy_amp"]["win_rate_without"] == pytest.approx(1 / 3, abs=0.01)
    assert aff["glass_cannon"]["is_curse"] is True
    # 倾向 / 诅咒
    tend = {t["id"]: t for t in out["by_tendency"]}
    assert tend["output"]["n_runs"] == 2 and tend["economy"]["n_runs"] == 1 and tend["none"]["n_runs"] == 1
    assert sum(x["n_runs"] for x in out["by_curse"]) == 4
    # 矩阵
    st = {row["id"]: row["cells"] for row in out["start_tendency"]}
    assert st["zhutian"]["output"]["n_runs"] == 1 and st["zhutian"]["economy"]["n_runs"] == 1
    # 成型节奏桶合计 = n
    assert sum(b["n_runs"] for b in out["timing"]["buckets"]) == 4
    # 联动
    syn = {x["id"]: x for x in out["synergies"]}
    assert syn["zhutian_emperor_fist"]["n_runs"] == 2
    assert syn["zhutian_emperor_fist"]["median_wave"] == 12
    assert syn["xingchenbian_star"]["trigger_rate"] == 0.25
    # 代表种子：zhutian 胜率 50% → 挑通关局 seed=1；xingchenbian → seed=3
    tls = {t["starting_path"]: t for t in out["timelines"]}
    assert tls["zhutian"]["seed"] == 1 and tls["zhutian"]["won"] is True
    assert tls["xingchenbian"]["seed"] == 3
    assert tls["zhutian"]["affix_events"] == [[5, "glass_cannon"], [7, "synergy_amp"]]
    assert tls["zhutian"]["profile"] == "greedy"


def test_representative_prefers_loss_when_group_loses():
    """败局为主的组（新手典型）选失败局，死波最接近失败组中位——不只展示赢家。"""
    meta = build_report.load_meta()
    recs = [
        _rec(seed=10, won=False, death_wave=12, starting_path="zhutian", dps_per_wave=[1.0] * 12),
        _rec(seed=11, won=False, death_wave=14, starting_path="zhutian", dps_per_wave=[1.0] * 14),
        _rec(seed=12, won=False, death_wave=18, starting_path="zhutian", dps_per_wave=[1.0] * 18),
        _rec(seed=13, won=True, death_wave=31, starting_path="zhutian"),
    ]
    out = build_report.aggregate_builds(recs, [1.0] * 30, meta, profile="novice")
    tl = out["timelines"][0]
    assert tl["won"] is False and tl["seed"] == 11   # 死波 14 最接近中位 14


def test_aggregate_builds_handles_old_or_sparse_records():
    """旧记录 / 字段缺省时不能崩（build_report 用 .get 兜底）。"""
    meta = build_report.load_meta()
    recs = [{"won": False, "death_wave": 5, "seed": 0}]
    out = build_report.aggregate_builds(recs, [1.0] * 30, meta, profile="greedy")
    assert out["summary"]["n_runs"] == 1
    assert out["summary"]["median_first_synergy_wave"] is None
    assert out["by_start"][0]["id"] == "none"


# ── 页面渲染 ──


def test_render_builds_without_run_or_builds(tmp_path, monkeypatch):
    monkeypatch.setattr(build_site, "REPORTS_OUT", tmp_path)
    page = build_site.render_builds()
    assert "未生成" in page and "None" not in page and "nan" not in page
    (tmp_path / "run.json").write_text(json.dumps({"profiles": {}}), encoding="utf-8")
    page = build_site.render_builds()
    assert "未生成" in page and "None" not in page and "nan" not in page


def test_render_builds_and_index_card(tmp_path, monkeypatch):
    monkeypatch.setattr(build_site, "REPORTS_OUT", tmp_path)
    meta = build_report.load_meta()
    req = [1.0] * 30
    recs = _sample_records()
    builds = {"meta": meta}
    for prof in ("greedy", "novice"):
        builds[prof] = build_report.aggregate_builds(recs, req, meta, profile=prof)
    run = {
        "n_runs": 4,
        "profiles": {"greedy": {"win_rate": 0.5, "n_runs": 4, "wins": 2, "death_bands": {},
                                "buy_done_wave": {"median": 24}, "median_death_wave": 20,
                                "devoured_realms_median": 4, "lobby": {
                                    "pool_full_replace_per_run": {"runs_with_any": 0.5, "median": 1},
                                    "pool_full_at_lobby_entry": {"runs_with_any": 0.0},
                                }, "challenge": {"tries_median": 1, "wins_median": 1,
                                                 "gold_share_median": 0.02},
                                "win_rate_with_synergy": 0.5, "win_rate_without_synergy": 0.5,
                                "synergy_trigger_rate": 0.75, "low_hp_buckets": {"under_20": 0}},
                    "novice": {"win_rate": 0.25, "n_runs": 4, "wins": 1, "death_bands": {},
                               "buy_done_wave": {"median": 99}, "median_death_wave": 15,
                               "devoured_realms_median": 3, "lobby": {
                                   "pool_full_replace_per_run": {"runs_with_any": 0.25, "median": 0},
                                   "pool_full_at_lobby_entry": {"runs_with_any": 0.0},
                               }, "challenge": {"tries_median": 0, "wins_median": 0,
                                                "gold_share_median": 0.0},
                               "win_rate_with_synergy": None, "win_rate_without_synergy": None,
                               "synergy_trigger_rate": 0.5, "low_hp_buckets": {"under_20": 0}}},
        "per_start": {},
        "targets": {"greedy": [0.5, 0.65], "novice": [0.3, 0.4]},
        "target_status": {"greedy": "ok", "novice": "off"},
        "builds": builds,
        "required_dps_per_wave": req,
    }
    (tmp_path / "run.json").write_text(json.dumps(run, ensure_ascii=False), encoding="utf-8")
    # index 里需要这三份基础报告
    (tmp_path / "tests.json").write_text(json.dumps(
        {"passed": 1, "failed": 0, "errors": 0, "xfailed": 0, "total": 1, "all_passed": True}), encoding="utf-8")
    (tmp_path / "walkthrough.json").write_text(json.dumps({
        "wave": 15, "required_dps": 1, "build_dps": 2, "ratio": 2.0, "note": "",
        "breakdown": {}, "build_description": {"bonds": [], "affixes": []}}), encoding="utf-8")
    (tmp_path / "curves.json").write_text(json.dumps([{"wave": 30, "required_dps": 1.0}]), encoding="utf-8")

    page = build_site.render_builds()
    for text in (page,):
        assert "None" not in text and "nan" not in text
    assert "起始体系" in page and "构筑矩阵：起始体系 × 词条倾向" in page
    assert "成型节奏" in page and "词条构筑" in page and "代表种子时间线" in page
    assert "联动增幅" in page and "遮天" in page
    assert "assets/builds_timing.png" in page and "assets/builds_affix.png" in page
    assert "assets/build_timeline_greedy_1.png" in page
    index = build_site.render_index()
    assert "None" not in index and "nan" not in index
    assert "构筑" in index and 'href="builds.html"' in index
