"""大招验收口径（GDD §11，2026-12-06 起）：伤害占比，不再看「压低保底后通关率掉多少」。

贡献占比 = 大招实际打掉的血量 ÷ 一局里全部实际打掉的血量（弹道 + 大招，都截掉溢出）。
目标带 5%–15%：低于 5% = 大招形同虚设；高于 15% = 没有大招就打不动（18% 保底时是这一档）。
标准种子 60 局（贪心画像，确定性）取中位数——逐局占比随构筑波动，中位数才是口径。

读数沿革：2026-12-06 立口径时 5.9%；2026-12-13 四条 EX 改固定搭配后掉到 1.8%（出带，当时标成预期失败）；
2026-12-14 难度重定档（终局按「无词条满配刚能过」）后回到 8.8%——普攻不再对终局怪碾压，摘掉了预期失败。
大招自己的倍率 / 上限一直没动。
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


def test_ult_damage_share_median_is_in_band():
    shares = _shares()
    median = statistics.median(shares)
    assert BAND[0] <= median <= BAND[1], f"大招伤害占比中位数 {median:.3f} 不在 {BAND}"


@pytest.mark.xfail(strict=True, reason=(
    "2026-12-14：难度重定档后第 26–30 波的怪对落后的构筑太硬，普攻几乎打不动，大招（按血量百分比扣）成了它们主要的输出——"
    "60 局里 1 局（第 33 号种子，w27 就倒的构筑）占比 87.5%。通关的局最高 10.6%。按「大招先不动」没有调大招，"
    "这条验收先挂着（GDD §14.17）；回到「任何一局都低于三成」时 strict 会失败，提醒摘标记。"))
def test_ult_damage_share_never_dominates():
    """任何一局大招都不该扛走三成以上的输出（大招是收尾，不是主炮）。"""
    assert max(_shares()) < 0.30
