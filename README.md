# roguelike-td

横屏 **Roguelike 塔防**：英雄即核心（可移动、自动战斗 + 手动大招），30 波防守，
四小说体系构筑（遮天/星辰变/宠魅/斗破）+ 符文融合万金油。Godot 4.6 客户端 +
Python 数值模拟双端同步（同一套数据 SSOT）。

## 当前状态（2026-12）

- **核心玩法全闭环**：开局 180 金、无体系，抽卡抽到种子才解锁体系 → 羁绊三选一（付费抽卡，每次送 1 次免费刷新；集齐当前境界的全部羁绊才升境，池满要取舍）→ 升装备 / 里程碑词条（装备守关者考核）→ Boss Debuff 应对（换/删）→ 手动大招
- **数值**：贪心 42% / 新手 29%（蒙特卡洛，标准种子 400 局 × 2 画像）。抽卡每波节流之后会玩的也要到 w23 才买完全部内容（GDD §14.8 / §14.9）；满配构筑仍几乎同档，通关率对终局阈值是台阶——
  贪心 50-55% 的目标带目前没有稳健落点，原因见 GDD §14.7
- **测试**：Python 221 用例 + Godot headless 17 套（`tools/run_headless_tests.sh`，含整工程启动检查），全绿；两端各有一份效果键守卫互相对照
- **数值报告**：[GitHub Pages](https://cbl315.github.io/roguelike-td/)——push 到 main 自动重建。现行规则、30 波曲线、通关模拟（贪心 / 新手两个画像 + 四起点矩阵，与 GDD 校准表同口径）、大厅购买、公式走查、数据表
- 已完成 Web 导出 + 虚拟摇杆；iOS/Android 打包与服务端在 TODO
- **已知待决**：四个起点的强度差（新手 27.7–32.3%，遮天最弱——境界越大升境越慢，拉平每境羁绊张数待做）；大招依赖度高于验收口径——见 [TODO](docs/TODO.md)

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
uv run pytest -q                    # 全部单测（221）
uv run python validate.py           # 全部单测 + 30 波曲线表 + build 走查
uv run python run_report.py -n 1000 # 蒙特卡洛胜率报告（默认画像，可关 Debuff / 大招做消融）
uv run python reports/run_report.py # 标准种子通关模拟：42% / 29% 与 GDD 校准表的出处；换成 reports/build_all.py 则连报告站点一起生成
uv run python diag_paths.py -n 300  # 分体系胜率诊断
python3 export_json.py              # yaml → client/data/*.json 同步（改了 data/*.yaml 必跑）
```

## 文档

- [游戏设计 GDD](docs/GAME_DESIGN.md)（§14 = 最新实现状态实录）
- [技术架构](docs/TECHNICAL_ARCHITECTURE.md)
- [待办 TODO](docs/TODO.md)（按优先级排的待办、实现与设计对齐轮的记录）
- [心流与留存设计](docs/ENGAGEMENT_DESIGN.md)（各机制标题下标了实现状态）
- [数值工具](balance/README.md) · [gmcp 实测工具](tools/gmcp/README.md)
