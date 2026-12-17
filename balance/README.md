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

# 仅跑测试
uv run pytest -q

# 设计意图评估（读 reports/out/*.json；写 intents.json ± 门禁 / Actions 摘要）
uv run python reports/intents.py
uv run python reports/intents.py --gate --step-summary

# 改了公式 / 数值后：重新生成两端对拍向量（client/tests/fixtures/spec_vectors.json）
uv run python reports/gen_vectors.py

# 本地记录一条历史（debug 站点历史页用；CI 在 main 构建时自动记录）
uv run python reports/history.py --record
```

## 产出

- **30 波曲线表**（血量 / 总血量 / 时长 / 所需 DPS）—— 对照 GDD §3.3。
- **第 15 波 build 走查**（逐步展开每个乘区）—— 对照 GDD §8。
- **通关模拟**（`reports/run_report.py`：标准种子 400 局 × 会玩的 / 新手两个画像 + 四起点矩阵；2026-12-17 精炼/概率包 + 完整校准之后：**59.8% / 33.5%**——英雄会躲，会玩的 40.25% 死在 w28–30（w28 前 0 死）、新手 57.75% 死在 w28–30；2026-12-15 版是 58.8% / 30.8%，更早见 GDD §14.20 / §14.19）—— 与 GDD §14.21 的校准表同口径（通关率、买完波次、死亡分布、池满频率、四起点、金币挑战逐波开启率 / 达成率），对不上说明改了数值没更新文档。
- **模拟器的承压 2026-12-14 起按实机规则算**（GDD §14.18）：`wave_sim` 是二维场地，英雄和怪逐拍走位——贴身各按 1 秒冷却、0.3 秒全局无敌帧、减伤、
  节拍回复 / 击杀回血（夹上限；吸血 2026-12-14 晚删除，GDD §14.19；+24 后精炼可再获得吸血，每秒上限 8% 最大生命，GDD §14.21），**血量归零才死**。原先「漏怪多就掉血」的抽象（`STRAGGLER_FREE` / `SWARM_AT` / `NEAR_MISS_TOP`）删掉了。
  和 Godot 实机对照过四组（弱构筑站桩 / 会躲、后期满配、后期弱构筑）。英雄的打法由 `run_sim_flags.HERO_KITE` 定：会躲（默认，也是校准口径）/ 站桩；
  还没对上的：打法只有两档（真人介于其间）。
- **后段敌人伤害倍率表**（2026-12-14 晚新增，GDD §14.19；2026-12-17 重定档 §14.21）：`waves.yaml` 的 `enemy_damage`——前 20 波 `early.mult=0.35`；
  第 21–27 波 late ×0.15 缓冲（0.225→0.836）、28–30 波 ×1.12 终局压力（7.773 / 9.673 / 12.04，相邻两波 ×1.2446）；贴身 / 吐弹 / Boss 弹幕 / 召唤物全乘。
  模拟器的 `curves.enemy_damage_mult(wave)` 和客户端的 `WaveCurves.enemy_damage_mult()` 同读一张表。
  怪血曲线没动——会躲的英雄不吃怪血，难度只能从「每一下挨多痛」加。
- **数值报告站点**（`reports/build_all.py` → `site/`，发布在 https://cbl315.github.io/roguelike-td/ ）：设计意图、现行规则、波次曲线、通关模拟、大厅购买、公式走查、数据表。
  - **设计意图**（`data/targets.yaml` + `reports/intents.py`）：把「预期 → 指标 → 目标带」写成数据，对照实测 JSON 判 `ok / edge / off / info / no_data / suspended`；`level: must` 出带且未挂起 → CI 门禁失败；`intents.py --step-summary` 写 Actions 摘要。
  - **构筑**（`reports/build_report.py` → `run.json` 的 `builds` 段）：终局收敛度（会玩的 97.5% 修满 7/7 体系、触发 11/11 联动）、起始体系 × 词条倾向矩阵、词条选择率 / 胜率提升 / 诅咒影响、首条联动与首条 EX 的成型节奏、按起始体系挑代表种子的时间线（DPS / 血量 + 境界 / 词条 / 联动事件）。
  - **历史与变化**（`reports/history.py` + `history.jsonl`，入库）：main 构建自动追加本次指标 + 参数快照；站点展示「上一版 → 本版」的指标变化和 `waves.yaml` / `economy.yaml` 等参数 diff。
  - **CI 预览**：PR 上同样构建并上传 `site` 预览 artifact（不部署）；`run.json`（3200 局模拟）按数据 + 模拟器源码哈希缓存，未命中才重跑（`build_all.py --reuse-run`）。
- **两端公式对拍**（`reports/gen_vectors.py` → `client/tests/fixtures/spec_vectors.json`）：Python SSOT 生成期望值，Python 侧 `tests/test_spec_vectors.py` 防过期，客户端 headless `client/tests/test_spec_vectors.gd` 逐项实算比对（30 波曲线 / 伤害主公式 / 经济公式）。
- **分体系诊断**（`diag_paths.py`）与**参数扫描**（`scan_params.py`）—— 调参时看哪个参数动多少。
- 测试失败 = GDD 数值与代码不一致，需 review。

## 目录

```
balance/
  data/*.yaml          内容数据（SSOT，策划改这里）
  td_balance/          核心纯逻辑，主要文件：
    combat/damage.py     伤害公式（Master Damage Pipeline）
    combat_stats.py      effect key → 战斗 / 经济属性
    curves.py            波次曲线（含后 10 波逐波表 + 后段敌人伤害倍率表）
    economy.py           经济公式（升级价格、抽卡价格、击杀金币、金币挑战怪的只数 / 血量 / 奖励 / 只到第几波）
    rogue_pools.py       羁绊阶梯抽取、装备词条池、里程碑
    synergy_engine.py    联动规则匹配
    strategy.py          玩家画像（贪心 / 新手 / 单体系）的花钱、选卡与选词条启发式；
                         贪心的装备词条只看输出——在满配构筑上实算每条词条的提升（affix_dps_gain，GDD §14.16），新手只按金币估值
    wave_sim.py          一波的时间步进模拟（2026-12-14 起是二维场地）：刷怪时刻表与出生点、英雄走位（会躲 / 站桩）、
                         贴身与无敌帧（含后段伤害倍率）、远程 / Boss / 金币挑战怪的弹道、奶妈光环、多重射选靶、大招、
                         节拍回复 / 击杀回血；主线最后一波杀掉 Boss 即结束
    run_sim.py           一局 30 波的完整模拟（英雄血量逐波往下带）；run_sim_flags.py 是开关（消融用：Debuff / 大招 / HERO_KITE）
  data/targets.yaml    设计意图与目标带（review 用：意图 → 指标 → 目标带；`reports/intents.py` 读）
  history.jsonl        每次 main 构建的指标 + 参数快照（`reports/history.py` 写，入库）
  export_json.py       yaml → client/data/*.json（改了数据必跑）
  validate.py          一键验证；run_report.py / diag_paths.py / scan_params.py 见上
  reports/             报告 + 站点生成器（build_all.py 一键；build_site.py 渲染 site/，charts.py 出图）
    intents.py           设计意图评估 + CI 门禁 + Markdown 摘要
    build_report.py      构筑统计（起始体系 / 词条 / 成型节奏 / 联动首亮 / 代表种子时间线 → run.json 的 builds）
    history.py           指标历史记录 / 参数 diff
    gen_vectors.py       两端公式对拍向量生成（写 client/tests/fixtures/spec_vectors.json）
  tests/               单测（含 GDD §8 走查基线、两端效果键对照、对拍向量守卫、设计意图 / 历史 / 站点生成器回归）
```

## 修改流程

1. 改 `data/*.yaml`（数值）或 `td_balance/`（公式）。
2. 跑 `uv run pytest`（或 `uv run python validate.py`，附带曲线表）。
3. 改了 `data/*.yaml` → 跑 `python3 export_json.py` 同步客户端；`tests/test_effect_key_parity.py` 会拦住没导出的情况。
4. 若 `test_walkthrough` 失败 → 你改动了 GDD 已锁定的基线，确认是否真的要改 GDD，还是改错了代码。
5. 改了公式 / 数值后跑 `uv run python reports/gen_vectors.py`（两端对拍向量），否则 `tests/test_spec_vectors.py` 会拦。
6. 设计预期变了（目标带 / 新增验收）→ 改 `data/targets.yaml`；review 结论看站点「设计意图」页或 `uv run python reports/intents.py`。
7. 想看报告站点：`uv run python reports/build_all.py`（本地预览 `site/index.html`；已有 run.json 时加 `--reuse-run` 跳过模拟）；push 到 main 后 Actions 会自动重建、过门禁、发布，并把本次读数记进 `history.jsonl`。

> 口径原则：模拟器与实际运行的客户端规则不一致时，以客户端为准、改模拟器；客户端有 bug 则两端一起修并补回归。

## 分体系诊断（数值调参主工具）

```bash
python diag_paths.py            # 每体系 400 局：胜率/死亡分布/死亡热点
python diag_paths.py -n 200     # 快速迭代小样本
```

输出各体系的胜率、死亡波次中位、w5-15 死亡数、末期 DPS 与死亡热点——定位
"哪条体系在哪个波次失血"，是历次数值轮的主抓手。

四个可选起点（遮天 / 星辰变 / 宠魅 / 斗破）的强度对照：现行（2026-12-13）新手 25.0–33.3%，见 `docs/GAME_DESIGN.md` §14.14；差距来自每个境界的羁绊张数，拉平每境张数仍是待办。
