# roguelike-td

横屏 **Roguelike 塔防**：英雄即核心（可移动、自动战斗 + 手动大招），30 波防守，
四小说体系构筑（遮天/星辰变/宠魅/斗破）+ 符文融合万金油。Godot 4.6 客户端 +
Python 数值模拟双端同步（同一套数据 SSOT）。

## 当前状态（2026-12）

- **核心玩法全闭环**：开局 180 金、无体系，抽卡抽到种子才解锁体系 → 羁绊三选一（付费抽卡，每次送 1 次免费刷新；集齐当前境界的全部羁绊才升境，池满要取舍）→ 升装备 / 里程碑词条（装备守关者考核）→ Boss Debuff 应对（换/删）→ 手动大招
- **收入**：击杀即得（普通 5.70 / 精英 7.45 / Boss 11.45 金）+ 前 20 波的**金币挑战怪**（玩家手动开启——E 键或按钮，挑战怪会朝英雄扔金币弹；全部击杀才有额外奖励，开了但超时失败；2026-12-13 起只到第 20 波，GDD §14.14）；联动触发有演出卡、常驻条和弹道着色（2026-12-12，GDD §14.10 / §14.11 / §7）
- **数值**：贪心 42.8% / 新手 29.5%（蒙特卡洛，标准种子 400 局 × 2 画像；新手按「看到按钮就按」建模，有挑战的波都开、整波躲金币弹）。会玩的到 w22 才买完全部内容（GDD §14.8 / §14.9 / §14.10 / §14.11）；多重射是纯 AoE——只多打别的目标，单体伤害不随弹数增加，终局三波的怪血为此整体下调 30%（GDD §14.13）；金币挑战只到第 20 波、单发之咒改成弹数减半、羁绊压制修成了真正的 −30% 伤害（GDD §14.14）；满配构筑仍几乎同档，通关率对终局阈值是台阶——
  贪心 50-55% 的目标带目前没有稳健落点，原因见 GDD §14.7
- **测试**：Python 233 用例 + Godot headless 21 套（`tools/run_headless_tests.sh`，含整工程启动检查），全绿；两端各有一份效果键守卫互相对照
- **数值报告**：[GitHub Pages](https://cbl315.github.io/roguelike-td/)——push 到 main 自动重建。现行规则、30 波曲线、通关模拟（贪心 / 新手两个画像 + 四起点矩阵，与 GDD 校准表同口径）、大厅购买、公式走查、数据表
- 已完成 Web 导出 + 虚拟摇杆；iOS/Android 打包与服务端在 TODO
- **已知待决**（一页盘点 + 建议顺序见 [TODO](docs/TODO.md) 顶部）：触屏上角色面板很难关（面板盖住了左下角按钮，只能 Tab / ESC）；校准用的「会玩的」画像不认战斗词条（战斗词条贪心 83–87% vs 纯经济贪心 42%）；四个起点的强度差（新手 25.0–33.3%，遮天最弱——境界越大升境越慢，拉平每境羁绊张数待做）；新手 29.5% 贴着目标带下沿（羁绊压制修好之后真的会减伤）；模拟器高估实机终局的清怪（第 30 波实机波末场上还有 45–50 只，模拟器 25.5）；模拟器的新手策略会「卡池」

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
uv run pytest -q                    # 全部单测（233）
uv run python validate.py           # 全部单测 + 30 波曲线表 + build 走查
uv run python run_report.py -n 1000 # 蒙特卡洛胜率报告（默认画像，可关 Debuff / 大招做消融）
uv run python reports/run_report.py # 标准种子通关模拟：42.8% / 29.5% 与 GDD 校准表的出处；换成 reports/build_all.py 则连报告站点一起生成
uv run python diag_paths.py -n 300  # 分体系胜率诊断
python3 export_json.py              # yaml → client/data/*.json 同步（改了 data/*.yaml 必跑）
```

## 文档

- [游戏设计 GDD](docs/GAME_DESIGN.md)（§14 = 最新实现状态实录）
- [技术架构](docs/TECHNICAL_ARCHITECTURE.md)（§11 = 按现行代码的实际架构总览：模块地图 / 一局的运行时序 / 数值管线 / 技术债；§9.7 = 输入与 HUD 的层级）
- [待办 TODO](docs/TODO.md)（顶部是现有问题与后续计划的一页盘点，其后是按日期的实现记录和复查发现）
- [心流与留存设计](docs/ENGAGEMENT_DESIGN.md)（各机制标题下标了实现状态）
- [数值工具](balance/README.md) · [gmcp 实测工具](tools/gmcp/README.md)
