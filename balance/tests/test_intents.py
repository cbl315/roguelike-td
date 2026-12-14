"""设计意图评估 / 历史记录 / 站点「设计意图」页的回归。

这些是「review 用」的元层：targets.yaml 写预期，intents.py 对实测 JSON 判达标 / 偏离 / 挂起，
history.py 记录每次构建并给出差异。坏了会让 review 结论失真，所以锁住判定边界和渲染。
"""
from __future__ import annotations

import json

import pytest

from reports import build_site, history, intents


def _metrics(**kw):
    base = {k: None for k in intents.METRIC_KEYS}
    base.update(kw)
    return base


def _synthetic_run() -> dict:
    return {
        "n_runs": 400,
        "per_start_runs": 300,
        "profiles": {
            "greedy": {
                "n_runs": 400, "wins": 245, "win_rate": 0.6125,
                "death_bands": {"early": {"label": "w12 及以前", "deaths": 4},
                                "mid": {"label": "w13–20", "deaths": 4},
                                "late": {"label": "w21–27", "deaths": 0},
                                "final": {"label": "w28–30", "deaths": 147}},
                "low_hp_buckets": {"died": 155, "under_20": 36, "20_to_50": 84, "50_plus": 125},
                "buy_done_wave": {"p10": 23, "median": 25, "p90": 26, "never": 10},
                "lobby": {"pool_full_replace_per_run": {"median": 0.0, "mean": 0.01, "runs_with_any": 0.005},
                          "pool_full_at_lobby_entry": {"runs_with_any": 0.0025}},
                "challenge": {"tries_median": 15, "wins_median": 15, "gold_share_median": 0.024},
                "synergy_trigger_rate": 0.988,
                "win_rate_with_synergy": 0.62, "win_rate_without_synergy": 0.0,
                "ult_share_60": {"n": 60, "median": 0.223, "max": 0.279, "p10": 0.164, "p90": 0.262},
            },
            "novice": {
                "n_runs": 400, "wins": 137, "win_rate": 0.3425,
                "death_bands": {"early": {"label": "w12 及以前", "deaths": 66},
                                "mid": {"label": "w13–20", "deaths": 120},
                                "late": {"label": "w21–27", "deaths": 13},
                                "final": {"label": "w28–30", "deaths": 64}},
                "low_hp_buckets": {"died": 263, "under_20": 50, "20_to_50": 70, "50_plus": 17},
                "buy_done_wave": {"p10": 25, "median": 30, "p90": 99, "never": 199},
                "lobby": {"pool_full_replace_per_run": {"median": 1.0, "mean": 2.23, "runs_with_any": 0.5425},
                          "pool_full_at_lobby_entry": {"runs_with_any": 0.2625}},
                "challenge": {"tries_median": 20, "wins_median": 15, "gold_share_median": 0.0169},
                "synergy_trigger_rate": 0.535,
                "win_rate_with_synergy": None, "win_rate_without_synergy": None,
            },
        },
        "per_start": {
            "zhutian": {"greedy": {"win_rate": 0.6267}, "novice": {"win_rate": 0.2467}},
            "xingchenbian": {"greedy": {"win_rate": 0.55}, "novice": {"win_rate": 0.4967}},
            "chongmei": {"greedy": {"win_rate": 0.6333}, "novice": {"win_rate": 0.3967}},
            "doupo": {"greedy": {"win_rate": 0.62}, "novice": {"win_rate": 0.3333}},
        },
        "targets": {"greedy": [0.50, 0.65], "novice": [0.30, 0.40]},
        "target_status": {"greedy": "ok", "novice": "ok"},
    }


def _write_reports(tmp_path, run=None):
    (tmp_path / "tests.json").write_text(json.dumps(
        {"passed": 250, "failed": 0, "errors": 0, "xfailed": 1, "total": 251,
         "returncode": 0, "all_passed": True}), encoding="utf-8")
    if run is not None:
        (tmp_path / "run.json").write_text(json.dumps(run, ensure_ascii=False), encoding="utf-8")


# ── targets.yaml ──


def test_targets_yaml_is_valid_and_expresses_gdd_acceptance():
    targets = intents.load_targets()
    ids = [t["id"] for t in targets]
    assert len(ids) == len(set(ids))
    for required in ("win_rate.greedy", "win_rate.novice", "ult.share_median", "ult.share_max",
                     "debuff.reroll_use_rate", "debuff.remove_use_rate", "debuff.winrate_gap"):
        assert required in ids
    by_id = {t["id"]: t for t in targets}
    assert by_id["win_rate.greedy"]["band"] == [0.50, 0.65]
    assert by_id["win_rate.novice"]["band"] == [0.30, 0.40]
    assert by_id["ult.share_median"]["band"] == [0.05, 0.15]
    assert by_id["ult.share_median"]["suspended"] is True
    assert by_id["ult.share_median"]["level"] == "must"
    # 每条都有出处；must 都有目标带（load_targets 已校验，这里再确认入口没用错）
    assert all(t["gdd"].startswith("§") for t in targets)
    assert all(t.get("group") for t in targets)


def test_load_targets_rejects_bad_definitions(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("intents:\n  - id: a\n    title: t\n    intent: i\n    metric: nope\n"
                   "    level: must\n    gdd: '§1'\n", encoding="utf-8")
    with pytest.raises(ValueError, match="未知指标"):
        intents.load_targets(bad)
    dup = tmp_path / "dup.yaml"
    dup.write_text("intents:\n  - {id: a, title: t, intent: i, metric: win_rate.greedy, "
                   "band: [0.4, 0.5], level: want, gdd: '§1'}\n"
                   "  - {id: a, title: t, intent: i, metric: win_rate.greedy, "
                   "band: [0.4, 0.5], level: want, gdd: '§1'}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="重复"):
        intents.load_targets(dup)
    noband = tmp_path / "noband.yaml"
    noband.write_text("intents:\n  - {id: a, title: t, intent: i, metric: win_rate.greedy, "
                      "level: must, gdd: '§1'}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="band"):
        intents.load_targets(noband)


# ── 判定 ──


def _t(tid, metric, band, level="must", **kw):
    base = {"id": tid, "title": tid, "intent": "x", "metric": metric, "band": band,
            "level": level, "gdd": "§1"}
    base.update(kw)
    return base


def test_evaluate_status_boundaries():
    targets = [
        _t("ok", "win_rate.greedy", [0.5, 0.65]),
        _t("edge", "win_rate.novice", [0.3, 0.4], edge=0.015),
        _t("off", "ult.share_max", [0.0, 0.3]),
        _t("suspended", "ult.share_median", [0.05, 0.15], suspended=True),
        _t("info", "buy_done_median.greedy", None, level="info"),
        _t("nodata", "debuff.reroll_use_rate", [0.3, 0.5], level="want"),
    ]
    metrics = _metrics(**{
        "win_rate.greedy": 0.65, "win_rate.novice": 0.29, "ult.share_max": 0.31,
        "ult.share_median": 0.223, "buy_done_median.greedy": 25,
        "debuff.reroll_use_rate": None,
    })
    res = {r["id"]: r for r in intents.evaluate(targets, metrics)}
    assert res["ok"]["status"] == "ok"
    assert res["edge"]["status"] == "edge"            # 0.29 离 0.30 差 0.01 ≤ 0.015
    assert res["off"]["status"] == "off"              # 0.31 超出 0.30 且在 edge=0 之外
    assert res["suspended"]["status"] == "suspended"
    assert res["suspended"]["raw_status"] == "off"    # 挂起不改写原始判定
    assert res["info"]["status"] == "info"
    assert res["nodata"]["status"] == "no_data"


def test_suspended_intent_that_returns_to_band_shows_ok():
    targets = [_t("u", "ult.share_median", [0.05, 0.15], suspended=True)]
    res = intents.evaluate(targets, _metrics(**{"ult.share_median": 0.09}))[0]
    assert res["status"] == "ok"


def test_summary_gate_ignores_suspended_but_flags_must_off():
    targets = [
        _t("g", "win_rate.greedy", [0.5, 0.65]),
        _t("u", "ult.share_median", [0.05, 0.15], suspended=True),
        _t("w", "buy_done_median.greedy", None, level="info"),
    ]
    ok = intents.summarize(intents.evaluate(
        targets, _metrics(**{"win_rate.greedy": 0.6, "ult.share_median": 0.22, "buy_done_median.greedy": 25})))
    assert ok["gate_ok"] is True
    assert ok["must_total"] == 2 and ok["must_ok"] == 1 and ok["must_suspended"] == 1
    bad = intents.summarize(intents.evaluate(
        targets, _metrics(**{"win_rate.greedy": 0.3, "ult.share_median": 0.22, "buy_done_median.greedy": 25})))
    assert bad["gate_ok"] is False and bad["gate_failures"] == ["g"]


# ── 读数收集 ──


def test_collect_metrics_from_synthetic_run(tmp_path):
    _write_reports(tmp_path, _synthetic_run())
    m = intents.collect_metrics(tmp_path)
    assert m["win_rate.greedy"] == 0.6125 and m["win_rate.novice"] == 0.3425
    assert m["ult.share_median"] == 0.223 and m["ult.share_max"] == 0.279
    assert m["buy_done_median.greedy"] == 25 and m["buy_done_median.novice"] == 30
    assert m["pool_full_replace.novice"] == 0.5425
    assert m["challenge_gold_share.greedy"] == 0.024
    assert m["synergy_trigger_rate.greedy"] == 0.988
    assert m["start.spread.novice"] == pytest.approx(0.25, abs=1e-4)
    assert m["start.spread.greedy"] == pytest.approx(0.0833, abs=1e-4)
    assert m["debuff.reroll_use_rate"] is None and m["debuff.winrate_gap"] is None


def test_collect_metrics_without_run_is_all_none(tmp_path):
    # 不写 run.json：所有指标为 None，不抛异常；页面应显示「无读数 / —」而不是 None/nan
    m = intents.collect_metrics(tmp_path)
    assert set(m) == set(intents.METRIC_KEYS) and all(v is None for v in m.values())


def test_evaluate_reports_marks_real_targets(tmp_path):
    _write_reports(tmp_path, _synthetic_run())
    data = intents.evaluate_reports(tmp_path, intents.TARGETS_PATH)
    res = {r["id"]: r for r in data["intents"]}
    assert res["win_rate.greedy"]["status"] == "ok"
    assert res["win_rate.novice"]["status"] == "ok"
    assert res["ult.share_median"]["status"] == "suspended"
    assert res["ult.share_max"]["status"] == "ok"
    assert res["debuff.reroll_use_rate"]["status"] == "no_data"
    assert data["summary"]["gate_ok"] is True
    assert "必须项" in data["summary"]["headline"]
    md = intents.markdown_summary(data)
    assert "设计意图门禁" in md and "挂起" in md and "达标" in md


# ── 历史 ──


def test_snapshot_params_captures_tunables():
    snap = history.snapshot_params()
    assert "waves.enemy_hp.growth" in snap
    assert "waves.enemy_hp.late.growth_table.30" in snap
    assert "waves.enemy_damage.late.mult_table.30" in snap
    assert "economy.income.starting_gold" in snap
    assert "economy.challenge.reward_base" in snap
    assert "bonds.bond_pool.capacity" in snap
    assert "equipment.upgrade_curve.cost_base" in snap


def test_diff_params_reports_changed_removed_added():
    old = {"a": 1, "b": 2, "c": 3}
    new = {"a": 1, "b": 2.5, "d": 4}
    d = {x["key"]: x for x in history.diff_params(old, new)}
    assert set(d) == {"b", "c", "d"}
    assert d["b"]["old"] == 2 and d["b"]["new"] == 2.5
    assert d["c"]["new"] is None and d["d"]["old"] is None


def test_append_history_replaces_same_commit_and_appends_new(tmp_path):
    hp = tmp_path / "history.jsonl"
    entries = [
        {"commit": "aaa", "short": "aaa", "dirty": False, "date": "d1", "metrics": {"win_rate.greedy": 0.5},
         "summary": {"must_ok": 1, "must_total": 2, "gate_ok": False, "suspended": 0}, "params": {}},
        {"commit": "bbb", "short": "bbb", "dirty": False, "date": "d2", "metrics": {"win_rate.greedy": 0.6},
         "summary": {"must_ok": 2, "must_total": 2, "gate_ok": True, "suspended": 0}, "params": {}},
    ]
    history.append_entry(entries[0], hp)
    history.append_entry(entries[1], hp)
    assert [e["short"] for e in history.load_history(hp)] == ["aaa", "bbb"]
    # 同一个 commit 且同为干净工作区 → 覆盖最后一条，不追加重复
    history.append_entry({**entries[1], "date": "d3"}, hp)
    loaded = history.load_history(hp)
    assert len(loaded) == 2 and loaded[-1]["date"] == "d3"
    # 不同 dirty 标记且指标不同（本地修改后记录）→ 追加
    history.append_entry({**entries[1], "dirty": True, "date": "d4",
                          "metrics": {"win_rate.greedy": 0.61}}, hp)
    assert len(history.load_history(hp)) == 3
    # 上一条是本地脏记录、这次是干净提交且指标 / 参数一致 → 替换临时记录
    history.append_entry({**entries[1], "commit": "ccc", "short": "ccc", "dirty": False,
                          "date": "d5", "metrics": {"win_rate.greedy": 0.61}}, hp)
    loaded = history.load_history(hp)
    assert len(loaded) == 3 and loaded[-1]["short"] == "ccc" and loaded[-1]["dirty"] is False


def test_metric_deltas_and_latest_pair(tmp_path):
    targets = [{"id": "win_rate.greedy", "title": "会玩的通关率", "format": "pct", "status": "ok"},
               {"id": "ult.share_median", "title": "大招", "format": "pct", "status": "suspended"}]
    prev = {"metrics": {"win_rate.greedy": 0.6125, "ult.share_median": 0.223}, "statuses": {}}
    cur = {"metrics": {"win_rate.greedy": 0.63, "ult.share_median": 0.223},
           "statuses": {"win_rate.greedy": "ok"}}
    deltas = history.metric_deltas(prev, cur, targets)
    assert len(deltas) == 1
    d = deltas[0]
    assert d["id"] == "win_rate.greedy" and d["old"] == 0.6125 and d["new"] == 0.63
    assert d["delta"] == pytest.approx(0.0175)
    # 未变的不出现
    assert all(x["id"] != "ult.share_median" for x in deltas)
    assert history.latest_pair([]) == (None, None)
    only = [{"short": "a"}]
    assert history.latest_pair(only) == (None, only[0])
    pair = [{"short": "a"}, {"short": "b"}]
    assert history.latest_pair(pair) == (pair[0], pair[1])


def test_record_from_intents_creates_file(tmp_path):
    _write_reports(tmp_path, _synthetic_run())
    data = intents.evaluate_reports(tmp_path, intents.TARGETS_PATH)
    hp = tmp_path / "history.jsonl"
    entry, entries = history.record_from_intents(data, data_dir=history.DATA_DIR, history_path=hp)
    assert hp.exists() and len(entries) == 1
    assert entry["summary"]["must_total"] >= 1 and entry["summary"]["gate_ok"] is True
    assert "waves.enemy_hp.growth" in entry["params"]
    assert entry["metrics"]["win_rate.greedy"] == 0.6125
    assert entry["metrics"]["ult.share_median"] == 0.223


# ── 站点页面 ──


def _mini_walkthrough():
    return {
        "wave": 15, "required_dps": 323.3, "build_dps": 344.7, "single_dps": 186.3, "ratio": 1.066,
        "synergy_dps": 689.3, "synergy_ratio": 2.132,
        "breakdown": {"atk": 67.5, "atk_ratio": 1.0, "base": 67.5, "dmg_type_mult": 1.6,
                      "skill_mult": 1.25, "final_mult": 1.15, "elemental_mult": 1.0,
                      "crit_factor": 1.33, "pre_def": 206.5, "defense_mult": 0.7519,
                      "after_def": 155.25, "true_dmg_pct": 0.0, "hit_expected": 155.25,
                      "projectile_count": 2.0, "proj_mult": 1.85, "attack_speed": 1.2, "dps": 344.655},
        "build_description": {"bonds": ["ATK +15%"], "affixes": ["物伤 +60%"]},
        "note": "示例 build 能清第 15 波",
    }


def test_intents_page_renders_without_run(tmp_path, monkeypatch):
    """只有测试 JSON（没有 run.json）时：全部读数显示「—」，不出现 None / nan。"""
    monkeypatch.setattr(build_site, "REPORTS_OUT", tmp_path)
    monkeypatch.setattr(history, "HISTORY_PATH", tmp_path / "history.jsonl")
    _write_reports(tmp_path, None)
    page = build_site.render_intents()
    assert "None" not in page and "nan" not in page
    assert "设计意图" in page and "无读数" in page and "—" in page
    assert "必须项 0/4 达标" in page
    assert "还没有历史记录" in page


def test_intents_page_shows_history_delta_and_params(tmp_path, monkeypatch):
    monkeypatch.setattr(build_site, "REPORTS_OUT", tmp_path)
    monkeypatch.setattr(history, "HISTORY_PATH", tmp_path / "history.jsonl")
    _write_reports(tmp_path, _synthetic_run())
    (tmp_path / "walkthrough.json").write_text(json.dumps(_mini_walkthrough()), encoding="utf-8")
    (tmp_path / "curves.json").write_text(json.dumps([
        {"wave": 30, "enemy_hp": 1.6e12, "enemy_count": 53, "total_hp": 8.5e13,
         "duration": 55, "required_dps": 1.5e12, "boss": True, "elite": False}]), encoding="utf-8")
    prev = {"commit": "aaaaaaa1", "short": "aaa", "dirty": False, "date": "2026-12-13T10:00:00+08:00",
            "summary": {"must_ok": 2, "must_total": 4, "gate_ok": False, "suspended": 1},
            "metrics": {"win_rate.greedy": 0.6, "win_rate.novice": 0.3425},
            "statuses": {"win_rate.greedy": "ok"},
            "params": {"waves.enemy_hp.growth": 1.10, "economy.income.starting_gold": 180, "old.key": 1}}
    cur = {"commit": "bbbbbbb2", "short": "bbb", "dirty": False, "date": "2026-12-14T10:00:00+08:00",
           "summary": {"must_ok": 3, "must_total": 4, "gate_ok": True, "suspended": 1},
           "metrics": {"win_rate.greedy": 0.6125, "win_rate.novice": 0.3425},
           "statuses": {"win_rate.greedy": "ok"},
           "params": {"waves.enemy_hp.growth": 1.11, "economy.income.starting_gold": 180, "new.key": 2}}
    (tmp_path / "history.jsonl").write_text(
        json.dumps(prev, ensure_ascii=False) + chr(10) + json.dumps(cur, ensure_ascii=False) + chr(10),
        encoding="utf-8")

    page = build_site.render_intents()
    index = build_site.render_index()
    for html_text in (page, index):
        assert "None" not in html_text and "nan" not in html_text
    assert "61.3%" in page and "34.3%" in page
    assert "达标" in page and "挂起" in page and "待补读数" in page
    # 历史差异：百分比差显示成百分点（0.6125 − 0.6 = +1.25 → +1.3 个点）
    assert "aaa → bbb" in page and "+1.3 个点" in page
    assert "参数变化（3 项）" in page and "waves.enemy_hp.growth" in page
    assert "1.1</td><td>1.11" in page
    # 总览：设计意图摘要卡 + 必须项计数
    assert "设计意图（review 入口）" in index and "必须项 3/4 达标，1 项挂起" in index
