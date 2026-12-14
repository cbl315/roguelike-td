# td-balance — 数值验证工具

把《roguelike-td》GDD（`docs/GAME_DESIGN.md`）里的**战斗公式、敌人曲线、经济数值、抽取权重**编码成可执行、可单测的 Python 代码，在写任何游戏代码之前先验证数值自洽。

这套代码 + `data/*.yaml` 是 **Godot 客户端共享的 single source of truth**（同一套公式 / 数值表；服务端校验器留待后端启动时复用）。

> 对应技术文档 `docs/TECHNICAL_ARCHITECTURE.md` 中的「B 路线」：公式与曲线（B-1）、完整 Run 模拟 + 联动引擎 + 蒙特卡洛（B-3）都已落地；经济（B-2）的读数并入了完整 Run 模拟的大厅逐波统计（`reports/run_report.py`）。
> 这里是数据的 single source of truth：经 `export_json.py` 导出给 Godot 客户端，两端各有测试锁定一致。

---

## 安装

需要 Python 3.11+。本子项目用 **uv** 作包管理（应用项目，`uv.lock` 已提交以保证环境一致）。

```bash
cd balance

# 用 uv（推荐）
uv sync --extra dev --extra reports   # dev=pytest, reports=matplotlib；两个 extra 都要

# 跑命令时用 uv 执行（无需手动 activate）
uv run pytest                         # 仅测试
uv run python validate.py             # 测试 + 生成 JSON
uv run python validate.py --site      # 同上 + 生成 site/ 静态站点
uv run python reports/build_all.py    # 一键：导出 JSON + 全部报告 + site/（GitHub Pages 用的就是这条）
```

> ⚠️ `uv sync` 会**替换** extra 集合（不是追加）。需要测试就 `--extra dev`，需要建站就再加 `--extra reports`，两个都要就都写。

> 没有 uv？先装：`curl -LsSf https://astral.sh/uv/install.sh | sh`
> 实在不想装 uv，也可用标准 pip：`python -m venv .venv && source .venv/bin/activate && pip install -e ".[dev]"`

## 运行

```bash
# 一键：跑全部单测 + 打印 30 波曲线表 + 第 15 波走查
python validate.py

# 仅跑测试（242 用例）
uv run pytest -q
```

## 产出

- **30 波曲线表**（血量 / 总血量 / 时长 / 所需 DPS）—— 对照 GDD §3.3。
- **第 15 波 build 走查**（逐步展开每个乘区）—— 对照 GDD §8。
- **通关模拟**（`reports/run_report.py`：标准种子 400 局 × 会玩的 / 新手两个画像 + 四起点矩阵；2026-12-14：93.5% / 37.3%——难度重定档，w21–30 整段重排、终局按「无词条满配刚能过」定档，联动增幅 +20% → +10%；前一天 98.3% / 77.0%，再往前 42.8% / 29.5%）—— 与 GDD §14.17 的校准表同口径（通关率、买完波次、死亡分布、池满频率、四起点、金币挑战逐波开启率 / 达成率），对不上说明改了数值没更新文档。
- ⚠️ **模拟器的终局死亡在实机上多半不存在**：英雄的伤害全走 0.3 秒全局无敌帧，加上减伤和吸血，带吸血的构筑后半程不致命（测了两种；没吸血的没测）——满配打第 28–30 波波末各剩约 20 只、血量不低于 97%；所需 13% 的弱构筑被 154 只围着照样通关（2026-12-14 Godot MCP 实测，GDD §14.17 七）。承压模型（`run_sim` 的 `STRAGGLER_FREE` / `SWARM_AT` / `NEAR_MISS_TOP`）待按实机规则重写；在那之前这里的通关率只反映前 20 波
- **数值报告站点**（`reports/build_all.py` → `site/`，发布在 https://cbl315.github.io/roguelike-td/ ）：现行规则、波次曲线、通关模拟、大厅购买、公式走查、数据表。
- **分体系诊断**（`diag_paths.py`）与**参数扫描**（`scan_params.py`）—— 调参时看哪个参数动多少。
- 测试失败 = GDD 数值与代码不一致，需 review。

## 目录

```
balance/
  data/*.yaml          内容数据（SSOT，策划改这里）
  td_balance/          核心纯逻辑，主要文件：
    combat/damage.py     伤害公式（Master Damage Pipeline）
    combat_stats.py      effect key → 战斗 / 经济属性
    curves.py            波次曲线（含后 10 波逐波表）
    economy.py           经济公式（升级价格、抽卡价格、击杀金币、金币挑战怪的只数 / 血量 / 奖励 / 只到第几波）
    rogue_pools.py       羁绊阶梯抽取、装备词条池、里程碑
    synergy_engine.py    联动规则匹配
    strategy.py          玩家画像（贪心 / 新手 / 单体系）的花钱、选卡与选词条启发式；
                         贪心的装备词条只看输出——在满配构筑上实算每条词条的提升（affix_dps_gain，GDD §14.16），新手只按金币估值
    wave_sim.py          波内逐拍战斗（刷怪时刻表、集火、大招、金币挑战的「玩家按不按」、承压、回血）
    run_sim.py           一局 30 波的完整模拟（含金币挑战怪金币弹的承压）；run_sim_flags.py 是开关（消融用）
  export_json.py       yaml → client/data/*.json（改了数据必跑）
  validate.py          一键验证；run_report.py / diag_paths.py / scan_params.py 见上
  reports/             报告 + 站点生成器（build_all.py 一键；build_site.py 渲染 site/，charts.py 出图）
  tests/               单测（240；含 GDD §8 走查基线、两端效果键对照、站点生成器回归）
```

## 修改流程

1. 改 `data/*.yaml`（数值）或 `td_balance/`（公式）。
2. 跑 `uv run pytest`（或 `uv run python validate.py`，附带曲线表）。
3. 改了 `data/*.yaml` → 跑 `python3 export_json.py` 同步客户端；`tests/test_effect_key_parity.py` 会拦住没导出的情况。
4. 若 `test_walkthrough` 失败 → 你改动了 GDD 已锁定的基线，确认是否真的要改 GDD，还是改错了代码。
5. 想看报告站点：`uv run python reports/build_all.py`（本地预览 `site/index.html`）；push 到 main 后 Actions 会自动重建并发布。

> 口径原则：模拟器与实际运行的客户端规则不一致时，以客户端为准、改模拟器；客户端有 bug 则两端一起修并补回归。

## 分体系诊断（数值调参主工具）

```bash
python diag_paths.py            # 每体系 400 局：胜率/死亡分布/死亡热点
python diag_paths.py -n 200     # 快速迭代小样本
```

输出各体系的胜率、死亡波次中位、w5-15 死亡数、末期 DPS 与死亡热点——定位
"哪条体系在哪个波次失血"，是历次数值轮的主抓手。

四个可选起点（遮天 / 星辰变 / 宠魅 / 斗破）的强度对照：现行（2026-12-13）新手 25.0–33.3%，见 `docs/GAME_DESIGN.md` §14.14；差距来自每个境界的羁绊张数，拉平每境张数仍是待办。
