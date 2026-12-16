"""大招验收口径（GDD §11，2026-12-06 起）：伤害占比，不再看「压低保底后通关率掉多少」。

贡献占比 = 大招实际打掉的血量 ÷ 一局里全部实际打掉的血量（弹道 + 大招，都截掉溢出）。
目标带 5%–15%：低于 5% = 大招形同虚设；高于 15% = 没有大招就打不动（18% 保底时是这一档）。
标准种子 60 局（贪心画像，确定性）取中位数——逐局占比随构筑波动，中位数才是口径。

读数沿革：2026-12-06 立口径时 5.9%；2026-12-13 四条 EX 改固定搭配后掉到 1.8%（出带，当时标成预期失败）；
2026-12-14 难度重定档（终局按「无词条满配刚能过」）后回到 8.8%——普攻不再对终局怪碾压，摘掉了预期失败。
同日稍后模拟器的承压按实机规则重写（GDD §14.18）：英雄血量逐拍结算、多重射的邻居按 320px 选、奶妈光环按规则回血，
怪群积得住，按血量百分比扣的大招占比升到中位 22.5%（站桩 15.1%）——两条验收都出带，挂起。大招自己的倍率 / 上限一直没动。
同日再晚一步（吸血删掉换成节拍回复 + 后段敌人伤害倍率表，GDD §14.19）：中位 22.3%（p10 16.4%、p90 26.2%），
单局最高 27.9%（第 16 号种子）——「任何一局都不扛三成」回到带里，摘掉了那条预期失败；中位仍在 15% 上方，继续挂着。
2026-12-15 平衡包（联动/经济/曲线）后：普通怪上限 45%→36%、Boss 15%→12%；60 局中位 20.9%（p10 14.6%、p90 26.2%），
单局最高 27.5%——单局验收仍在带内，中位那条继续 strict xfail。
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
    "2026-12-15 平衡包之后：中位 20.9%（p10 14.6%、p90 26.2%），仍高于 15% 的上沿；上限已从 45%/15% 下调到 36%/12%，"
    "单局最高回到 27.5%（<30%）。中位验收继续挂着（GDD §14.20）；回到带里时 strict 会失败，提醒摘标记。"))
def test_ult_damage_share_median_is_in_band():
    shares = _shares()
    median = statistics.median(shares)
    assert BAND[0] <= median <= BAND[1], f"大招伤害占比中位数 {median:.3f} 不在 {BAND}"


def test_ult_damage_share_never_dominates():
    """任何一局大招都不该扛走三成以上的输出（大招是收尾，不是主炮）。
    2026-12-14 承压重写后一度到 30.8%（第 2 号种子）；删吸血 + 后段伤害倍率表之后最高 27.9%（第 16 号种子）；
    2026-12-15 平衡包（大招上限 36%/12%）之后最高 27.5%。"""
    assert max(_shares()) < 0.30
