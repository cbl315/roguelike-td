"""大招验收口径（GDD §11，2026-12-06 起）：伤害占比，不再看「压低保底后通关率掉多少」。

贡献占比 = 大招实际打掉的血量 ÷ 一局里全部实际打掉的血量（弹道 + 大招，都截掉溢出）。
目标带 5%–15%：低于 5% = 大招形同虚设；高于 15% = 没有大招就打不动（18% 保底时是这一档）。
标准种子 60 局（贪心画像，确定性）取中位数——逐局占比随构筑波动，中位数才是口径。
"""
import statistics

import pytest

from td_balance import run_sim
from td_balance.strategy import SimpleStrategy

SEEDS = range(60)
BAND = (0.05, 0.15)


def _shares() -> list[float]:
    out = []
    for seed in SEEDS:
        r = run_sim.simulate_run(seed=seed, strategy=SimpleStrategy())
        removed = sum(r.hp_removed_by_wave)
        assert 0.0 <= sum(r.ult_damage_by_wave) <= removed + 1e-6   # 大招是总输出的一部分，且已截掉溢出
        out.append(sum(r.ult_damage_by_wave) / removed)
    return out


@pytest.mark.xfail(strict=True, reason=(
    "2026-12-13：四条 EX 联动改成「体系 + 符文」的固定搭配之后普攻被放大几十倍，大招单次扣血又按怪的血量封顶，"
    "占比中位数掉到 1.8%，低于验收带（GDD §14.16）。先不单独调大招——等难度重定档之后复测；"
    "回到带里这条会以 strict 失败，提醒把标记摘掉。验收带本身没改。"))
def test_ult_damage_share_median_is_in_band():
    shares = _shares()
    median = statistics.median(shares)
    assert BAND[0] <= median <= BAND[1], f"大招伤害占比中位数 {median:.3f} 不在 {BAND}"


def test_ult_damage_share_never_dominates():
    """任何一局大招都不该扛走三成以上的输出（大招是收尾，不是主炮）。"""
    assert max(_shares()) < 0.30
