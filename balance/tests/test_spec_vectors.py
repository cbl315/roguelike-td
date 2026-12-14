"""对拍向量的 Python 侧守卫：fixture 必须与当前 SSOT（yaml + 公式）一致。

改了数据 / 公式却忘了重新生成 client/tests/fixtures/spec_vectors.json → 这条测试失败，
避免客户端拿旧向量「对拍通过」。client/tests/test_spec_vectors.gd 在 Godot headless 里逐项实算比对。
"""
from __future__ import annotations

import json

from reports import gen_vectors


def test_fixture_is_current():
    assert gen_vectors.FIXTURE_PATH.exists(), "缺对拍向量：先运行 python reports/gen_vectors.py"
    fixture = json.loads(gen_vectors.FIXTURE_PATH.read_text(encoding="utf-8"))
    current = json.loads(json.dumps(gen_vectors.build_vectors(), ensure_ascii=False))
    assert fixture == current, "client/tests/fixtures/spec_vectors.json 过期：重新运行 python reports/gen_vectors.py"


def test_vectors_cover_waves_combat_and_economy():
    data = gen_vectors.build_vectors()
    assert len(data["waves"]) == 30
    assert data["waves"][0]["enemy_count"] == 10 and data["waves"][29]["is_boss_wave"] is True
    assert any(c["stats"]["damage_type"] == "magic" for c in data["combat"])
    assert any(c["stats"]["true_dmg_pct"] > 0 for c in data["combat"])
    assert any(c["stats"]["projectile_count"] > 1 for c in data["combat"])
    assert data["economy"]["starting_gold"] > 0
    assert any(c["count"] == 0 for c in data["economy"]["challenges"])   # 过了波数上限的波没有挑战
    assert len(data["economy"]["draw_costs"]) >= 6 and len(data["economy"]["equip_costs"]) >= 4
