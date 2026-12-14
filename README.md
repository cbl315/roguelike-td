# roguelike-td

横屏 **Roguelike 塔防**：英雄即核心（可移动、自动战斗 + 手动大招），30 波防守，
四小说体系构筑（遮天/星辰变/宠魅/斗破）+ 符文融合万金油。Godot 4.6 客户端 +
Python 数值模拟双端同步（同一套数据 SSOT）。

## 当前状态（2026-12）

- **核心玩法全闭环**：开局 180 金、无体系，抽卡抽到种子才解锁体系 → 羁绊三选一（付费抽卡，每次送 1 次免费刷新；集齐当前境界的全部羁绊才升境，池满要取舍）→ 升装备 / 里程碑词条（装备守关者考核）→ Boss Debuff 应对（换/删）→ 手动大招
- **收入**：击杀即得（普通 5.70 / 精英 7.45 / Boss 11.45 金）+ 前 20 波的**金币挑战怪**（玩家手动开启——E 键或按钮，挑战怪会朝英雄扔金币弹；全部击杀才有额外奖励，开了但超时失败；2026-12-13 起只到第 20 波，GDD §14.14）；联动触发有演出卡、常驻条和弹道着色（2026-12-12，GDD §14.10 / §14.11 / §7）
- **回血**（2026-12-14 晚，GDD §14.19）：**吸血机制删除**，弹道命中不再回血。英雄自带**波内每 5 秒回复最大生命 1%**；
  原吸血的四个来源改成加回复（三条 EX 联动 1.5% / 1% / 1%、符文究极奖励 0.5%），生机核心 +1%、圣泉击杀回 1%、
  诅咒焚天 −1%（正好抵掉基线）、Boss Debuff 禁疗之印 ×0.3 都不变。
- **数值**（蒙特卡洛，标准种子 400 局 × 2 画像，英雄会躲）：会玩的 **61.3%** / 新手 **34.3%**——**两条目标带都进**
  （会玩的 50–65%、新手 30–40%）。会玩的死亡 95% 在 w28–30、新手三分之二在 w9–16。四起点：会玩的 55.0–63.3%、新手 24.7–49.7%。
  做法：怪血曲线（第五版，GDD §14.17）没动，新加一张**后段敌人伤害倍率表**（`enemy_damage.late.mult_table`：第 21 波 1.5 倍 →
  第 30 波 10.75 倍，贴身 / 吐弹 / Boss 弹幕 / 召唤物全乘）。没有它，会躲的英雄后期一局都不死（怪血抬到 ×4.5 也没用）。
  大招伤害占比中位 22.3%（验收带 5–15%，出带；「任何一局不扛三成」已回到带内，最高 27.9%）——大招没动。
- **最后一关**（2026-12-14，参考土豆兄弟，GDD §14.18）：第 30 波杀掉本波的 Boss 当场通关，剩下的怪散场；活到计时结束也算。
  散场的怪不结算击杀
- **模拟器 = 实机**（2026-12-14）：承压按客户端规则逐拍结算（二维场地、贴身冷却、全局无敌帧、节拍回复 / 击杀回血），弱构筑站桩 / 会躲、
  后期满配、后期弱构筑四组和 Godot MCP 实机对上；默认打法「会躲」。实机对过五组回血读数（基线 500 → 510、焚天净 0、禁疗 503 / 493、
  弹道命中不回血）和第 21 / 30 波的敌人伤害（普通怪 202.5、Boss 3870）
- **测试**：Python 274 用例（273 过 + 1 条预期失败：大招占比中位 22.3% 出带）+ Godot headless 31 套（`tools/run_headless_tests.sh`），全绿；两端各有一份效果键守卫互相对照
- **数值报告**：[GitHub Pages](https://cbl315.github.io/roguelike-td/)——push 到 main 自动重建；PR 也构建并上传预览 artifact（不部署）。
  页面：**设计意图**（`balance/data/targets.yaml` 的预期 × 实测读数：达标 / 偏离 / 挂起 / 待补 + 历史差异；`must` 项出带 CI 失败）、**构筑**（终局收敛 / 起始体系 / 词条影响 / 成型节奏 / 代表种子时间线）、现行规则、30 波曲线、通关模拟（贪心 / 新手两个画像 + 四起点矩阵，与 GDD 校准表同口径）、大厅购买、公式走查、数据表
- 已完成 Web 导出 + 虚拟摇杆；iOS/Android 打包与服务端在 TODO
- **已知待决**（一页盘点 + 建议顺序见 [TODO](docs/TODO.md) 顶部）：**后段敌人伤害倍率表是新加的设计维度**（不认就删掉整张表，
  回到 97.5% / 52.5%）；**中段的磨**（新手三分之二死在 w9–16）没动；**会玩的画像拿焚天是盲拿的**（只看输出，400 局里 84 局拿了）；
  四个起点的强度差（新手遮天 24.7%）；大招占比 22.3% 对 5–15% 的验收带；模拟器的新手策略会「卡池」；「被围」按你说的先不改

## 目录结构

```
client/    Godot 4.6 客户端（GDScript，数据驱动：data/*.json）
balance/   Python 数值验证与蒙特卡洛模拟（data/*.yaml 是 SSOT）
tools/     gmcp（godot_mcp 自动化实测工具集）、gen_art（AI 素材管线）
docs/      GDD / 技术架构 / TODO
site/      数值报告静态站点（不入库；push 到 main 后由 Actions 重新生成并发布到 GitHub Pages）
```

## 快速开始

```bash
# 客户端：Godot 4.6 打开 client/ 工程，F5 运行
#   调试键：G=+500金 B=跳Boss波 N=秒杀 Q=大招 R=重开 M=静音

# 客户端回归：整工程 headless 启动检查 + client/tests/test_*.gd
tools/run_headless_tests.sh

# 数值端：
cd balance
uv run pytest -q                    # 全部单测（274，含 1 条预期失败）
uv run python validate.py           # 全部单测 + 30 波曲线表 + build 走查
uv run python run_report.py -n 1000 # 蒙特卡洛胜率报告（默认画像，可关 Debuff / 大招做消融）
uv run python reports/run_report.py # 标准种子通关模拟：61.3% / 34.3% 与 GDD 校准表的出处；换成 reports/build_all.py 则连报告站点一起生成
uv run python reports/build_all.py  # 导出 JSON + 全部报告 + 站点（已有 run.json 时加 --reuse-run 跳过 3200 局模拟）
uv run python reports/intents.py    # 设计意图评估：targets.yaml × 实测读数（--gate 做 CI 门禁，--step-summary 出 Markdown）
uv run python reports/gen_vectors.py # 改了数据/公式后重新生成两端对拍向量（client/tests/fixtures/spec_vectors.json）
uv run python diag_paths.py -n 300  # 分体系胜率诊断
python3 export_json.py              # yaml → client/data/*.json 同步（改了 data/*.yaml 必跑）
```

## 文档

- [游戏设计 GDD](docs/GAME_DESIGN.md)（§14 = 最新实现状态实录）
- [技术架构](docs/TECHNICAL_ARCHITECTURE.md)（§11 = 按现行代码的实际架构总览：模块地图 / 一局的运行时序 / 数值管线 / 技术债；§9.7 = 输入与 HUD 的层级）
- [待办 TODO](docs/TODO.md)（顶部是现有问题与后续计划的一页盘点，其后是按日期的实现记录和复查发现）
- [心流与留存设计](docs/ENGAGEMENT_DESIGN.md)（各机制标题下标了实现状态）
- [数值工具](balance/README.md) · [gmcp 实测工具](tools/gmcp/README.md)
