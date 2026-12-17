# 《Project Roguelike-TD》技术架构设计（v0.1）

> 目标平台优先级：**iOS / Android（P0）** ＞ Web（P1）＞ Linux/桌面（P2）。
> 设计目标：**一份代码、多端导出**；**数据驱动内容**（策划可改数值不动代码）；**核心逻辑与表现分离**（可单测、可复现、未来可做异步对战）。

---

## 1. 引擎选型

### 1.1 结论：**Godot 4.x（推荐）**，备选 Cocos Creator 3.x。

理由：本作是 **2D、移动端优先、需 Web + 桌面** 的轻量 Rogue 游戏。Godot 4 在这个画像下综合最优。

### 1.2 对比

| 维度 | **Godot 4**（推荐） | Cocos Creator 3 | Unity |
|---|---|---|---|
| 授权/费用 | MIT，**免费无分成** | 免费（企业版收费） | 有分成门槛，条款常变 |
| 2D 能力 | ★★★★★ 原生 2D | ★★★★★（TS/JS，Web 强） | ★★★（2D 非原生） |
| 多端导出 | iOS/Android/Web/Linux/Win/macOS | 同上（Web 尤其强） | 同上 |
| 包体/启动速度 | 小、快（移动端友好） | 小、快 | 较大 |
| 语言 | GDScript（易上手）/ C# / C++ | TypeScript / JavaScript | C# |
| 数据驱动 | Resource 系统天然支持 | JSON/Prefab | ScriptableObject |
| 学习曲线 | 低 | 中 | 中高 |
| 生态/招聘 | 增长快，偏独立向 | 国内 2D 手游多 | 最大 |

> 若团队**重度 Web 经验 / TS 背景**，Cocos Creator 是同等优秀的选项。Unity 在本场景"杀鸡用牛刀"，且授权成本对独立项目不友好。

### 1.3 语言策略

- **业务/玩法**：GDScript（迭代快、生态好）。
- **性能热点**（如大量弹幕/碰撞）：GDScript 足矣，必要时用 C# 或 GDExtension(C++) 重写。
- **核心数值/经济/抽取逻辑**：写成**纯逻辑类**（不依赖节点/渲染），便于单测与跨端复用。

---

## 2. 总体架构（分层 + 数据驱动）

```mermaid
flowchart TB
    subgraph 表现层 Presentation
        UI[UI: 战斗HUD/羁绊3选1/体系面板]
        R[渲染: 精灵/粒子/特效]
        A[音频/震屏/手感]
    end
    subgraph 系统层 Systems
        SM[关卡/波次状态机]
        CB[战斗系统<br/>实体/AI/碰撞]
        RM[Run Manager<br/>构筑/存档]
    end
    subgraph 核心层 Core 纯逻辑可单测
        CM[战斗数学<br/>Master Damage Pipeline]
        EC[经济系统]
        RG[Rogue 抽取池<br/>羁绊抽取]
        SY[联动规则引擎]
        WV[波次/敌人曲线]
    end
    subgraph 数据层 Data
        D[(内容数据 .tres/.json<br/>技能/装备/羁绊/词条/联动)]
        SV[(存档: 局内+meta)]
    end
    subgraph 平台层 Platform 抽象
        IN[输入: 触摸/键鼠]
        CS[云存档/IAP/广告/排行]
        AN[埋点/成就/崩溃]
    end
    UI & R & A --> SM
    SM --> CB --> CM
    SM --> RM --> RG & EC
    CM & RG & EC & SY --> D
    SY --> D
    SM --> SV
    CB --> IN
    RM --> CS
    RM --> AN
```

### 2.1 分层职责

| 层 | 职责 | 关键约束 |
|---|---|---|
| **Core 核心层** | 战斗数学、经济、抽取池、联动引擎、曲线 | **纯逻辑、不依赖引擎节点**、可单测、可 seed 复现 |
| **Systems 系统层** | 关卡状态机、战斗实体（英雄/怪/弹）、Run 管理、存档 | 桥接 Core 与表现，事件驱动 |
| **Presentation 表现层** | 渲染、UI、特效、音效 | 只读 Core 事件，不写玩法逻辑 |
| **Data 数据层** | 所有内容 = 数据；存档 | 策划可编辑，热重载 |
| **Platform 平台层** | 输入、IAP、广告、云存档、埋点 | **接口抽象**，各端实现不同 |

### 2.2 关键解耦手段

- **事件总线（EventBus / Godot Signals）**：`enemy_killed`、`resource_changed`、`choice_presented`、`bond_devoured` … 表现层订阅，玩法层发布。
- **状态机**驱动游戏流：`Menu → Run → Wave → Choice → Boss → RunEnd`。
- **组件组合**做实体（英雄 = [Mover][Attacker][Health][SkillSet]…）。
- **种子化 RNG**：所有随机（抽取、掉落、暴击）走同一个可种子化的随机源 → 可复现 bug、可做回放/异步排行。

---

## 3. 数据驱动内容（核心设计）

> 原则：**技能/装备/羁绊/词条/联动 = 数据，不是代码**。策划在 `balance/data/*.yaml` 里改数值，无需改代码、无需重新编译。

### 3.1 现行管线：`balance/data/*.yaml`（SSOT）→ JSON → 客户端

> 2026-12-06 更新。最初设想的 `.tres` Resource 方案没有落地，下面是实际在跑的管线。

```
balance/data/*.yaml ──(python3 balance/export_json.py)──▶ client/data/*.json ──▶ DataLoader 按需读取
  skills / bonds / equipment / synergies / waves / economy / boss_debuffs / consumables
```

- **为什么是 yaml 而不是 `.tres`**：同一份数据要同时喂 Python 模拟器（`balance/td_balance/`）和 Godot 客户端——两端共用一套数值，"模拟 = 实机"才成立。Python 端直接读 yaml，客户端读导出的 JSON，零依赖。
- **改数值的流程**：改 yaml → `cd balance && uv run pytest` → `python3 balance/export_json.py` → 重启客户端。
- **守卫**（防"文档写了、实现没接"）：
  - `balance/tests/test_effect_key_parity.py` 与 `client/tests/test_effect_keys.gd` 成对：两端处理的 key 集合一致、每个战斗类 key 喂进去属性必须变化、解析器不留没人用的分支、每个 key 都有中文显示模板、`client/data/*.json` 与 yaml 逐项一致。
  - 背景：UR 羁绊「兵字秘」把键写错成 `armor_pen`，两端静默忽略，两个多月没人发现。
- **effect key 落在哪**：
  - 战斗类 → `CombatStats`（客户端 `effect_resolver.gd` / Python `combat_stats.PlayerCombat`）：攻击、暴击、攻速、物 / 法 / 元素伤、最终伤害、真伤、穿甲、弹数、连锁弹射、节拍回复等，现行 26 个分支（吸血 2026-12-14 删除，`lifesteal_pct` 两端都已移除）。
  - 经济 / 结构类 → `BuildState`（Python `PlayerState`）：抽卡价格、升级价格、刷新次数、池上限、抽卡倍率、传说概率、一次性金币。
- **现行内容量**：技能 4（每体系 1 个起点技能，未接线——现行开局不选体系、抽到种子才解锁）、羁绊 170、装备词条 27（19 正面 + 8 诅咒）、联动 11、Boss Debuff 17、应对道具（换 / 删各 3 档）。

### 3.2 联动规则引擎——✅ 已实现

- `SynergyEngine`（客户端 `core/synergy_engine.gd` / Python `synergy_engine.py` 同构）在 `assemble_stats()` 时按各体系境界和已选装备词条求 active 规则。
- 触发条件三种：`bond_devoured_set`（体系修满）、`path_realm`（某体系 ≥N 境）、`equipment_affix`（持有某词条）；`trigger.all` 是 AND。
- 效果两类：数值加成（当普通 effect 累加）、`chain_extra_bounces`（连锁弹射）。
- 每条联动每局首次生效时 `BuildState.synergy_triggered` → `game_manager` → `HUD.show_synergy_trigger`（2026-12-12 呈现 v1：底部演出卡，同一次选卡的几条并成一张、每条一行，末行「联动合计输出 A → B」；另有常驻联动条、弹道转青、面板联动图鉴 `SynergyEngine.progress()`、选卡预览 `BuildState.synergy_preview()`、输出对照 `synergy_output_report()`）。`assemble_stats(announce=false)` 供只读的预览 / 对照用，不重复发信号。
- 新增联动 = 加一条数据 + 过守卫（`test_synergy.gd` / `test_synergy_engine.py` 校验每条的触发条件可达：词条条件必须引用池内词条）。

### 3.3 换表格 / 导入工具——未做

现量级（170 羁绊 / 27 词条）直接编辑 yaml 够用；Google Sheet → yaml 的导入器等非技术策划加入再做。

---

## 4. 目录结构（Godot）

```
res://
  data/                 # 内容数据（.tres/.json）
    skills/ equipment/ bonds/ affixes/ synergies/ waves/ enemies/
  core/                 # 纯逻辑（可单测）
    combat/ economy/ rogue_pools/ synergy_engine/ curves/
  systems/              # 系统层
    run_manager/ wave_spawner/ combat_system/ inventory/
  scenes/               # 场景：battle/menu/choice_ui/run_end
  ui/                   # UI 组件（HUD、羁绊3选1卡牌、羁绊池面板）
  entities/             # hero/enemy/projectile 场景+组件
  art/ audio/ fonts/ shaders/
  platform/             # 平台服务实现（ios/android/web/linux）
  save/                 # 存档读写
  tests/                # 单元测试（GUT 框架）
```

> **实际落地（2026-12）与上图不同**：没有 `res://data/skills/…` 分目录，也没有 GUT。现为 `client/data/*.json`（平铺）、`client/src/{core,systems,scenes,ui,assets}/`、`client/tests/test_*.gd`（一次性 `-s` 脚本，无测试框架）、`client/addons/`（godot_mcp 实测插件，导出前移除）；`save/`、`platform/` 尚未建立。

---

## 5. 跨平台策略（一份代码多端导出）

### 5.1 平台矩阵

| 平台 | 优先级 | 输入 | 注意点 |
|---|---|---|---|
| Android | P0 | 触摸 | 包体优化、ARM64；适配全面屏/刘海 |
| iOS | P0 | 触摸 | 签名/TestFlight；内存与发热控制；App Store 审核（IAP 强制走原生） |
| Web | P1 | 触摸+键鼠 | Godot Web 导出（WASM）；首包要小、流式加载；移动浏览器性能边界 |
| Linux/桌面 | P2 | 键鼠为主 | 导出模板即可；可作为开发/调试主平台 |

### 5.2 关键工程要点

- **输入抽象**：定义 `InputProvider` 接口（tap/drag），触摸与键鼠各自实现，玩法层不感知。
- **响应式 UI（横屏优先）**：基准分辨率 1920×1080（横屏），用 Godot 锚点/容器在手机/平板/浏览器自适应；窄屏设备（手机横屏）按高度缩放，保证战场与构筑 UI 同屏可见。
- **性能预算（移动端）**：
  - 弹幕/敌人**对象池**（关键！多重射 + 大量怪 = 海量节点，必须池化复用）。
  - 控制 draw call：图集（TextureAtlas）、合并粒子。
  - 物理：大量弹用简化的碰撞（距离判定/Area2D），避免 RigidBody 满天飞。
  - 目标：60 FPS，发热可控。
- **资源策略**：纹理按平台压缩（ETC2/ASTC for mobile）；音乐 OGG、音效 WAV/MP3。
- **Web 特别注意**：Godot Web 导出对大包不友好，首屏资源 < 20MB，其余流式/按关卡加载。

---

## 6. 存档与后端（含服务端）

> 决策：**需要服务端**。单局战斗仍**客户端本地计算**（不卡实时、省服务器），但**所有跨局、跨设备的持久状态与经济流都经服务端**，做权威校验、防作弊与社交功能。

### 6.1 客户端 / 服务端职责切分

| 职责 | 归属 | 说明 |
|---|---|---|
| 单局战斗模拟 | **客户端** | 实时性要求高，不上云；用种子化 RNG 保证可复现 |
| 局内 RunState | 客户端 + 云备份 | 断线可续；服务端只存检查点，不参与逐帧 |
| Meta 进度（局外成长、货币） | **服务端权威** | 客户端只读展示，所有增减由服务端结算 |
| 通关结算 / 奖励发放 | **服务端** | 客户端上报"通关凭证(种子+build+结果)"，服务端校验后发奖 |
| IAP / 激励广告奖励 | **服务端校验** | 凭平台回执到服务端入账，防伪造 |
| 云存档 | 服务端 | 跨设备同步 MetaState |
| 排行榜 / 每日种子 / 异步挑战 | 服务端 | 因 RNG 可种子化，天然支持"每日同一种子全网比拼" |
| 账号 / 鉴权 | 服务端 | 游客账号 + 平台账号（Apple/Google）登录 |

> **局外 Meta 进度的预留口子（GDD Q2 决策：要做，首版不做）**：
> 上表中"Meta 进度"虽为首版**不实现**功能，但架构**现在就预留**，避免后期改不动：
> - `RunState` / `MetaState` schema 分离：`RunState`（局内）首版实现，`MetaState`（局外：货币、解锁项、成就）首版为空壳但字段位占好。
> - 通关结算接口首版只回 `RunState` 结算，但签名预留 `meta_rewards` 返回值（首版返回空数组）。
> - 失败结算首版**清零 RunState**（无 meta 保留），但结算页 UI 预留"meta 奖励"区域（首版隐藏）。
> 这样后续开启局外成长时，只填 `MetaState` + 打开 UI，无需改协议/服务端主流程。

### 6.2 技术选型（建议，待确认）

- **后端语言/框架**：Go（gin）或 Node（Nest）——轻量、并发好、招人容易；玩法校验逻辑可与 Python 数值验证脚本共享同一套**纯数据/公式定义**（见 B 路线产出）。
- **存储**：PostgreSQL（玩家/meta/排行）+ Redis（排行榜 ZSET / 限流 / 会话）+ 对象存储（存档快照）。
- **通信**：REST（结算、商店、排行）即可；无需 WebSocket（无实时对战）。
- **防作弊**：通关凭证 = `种子 + 关键随机序列哈希 + build 快照`，服务端可用同一种子**重放校验**结果是否合理（这是种子化 RNG 的额外红利）。

> 详细服务端架构（表结构、API、部署、CI）在进入 M7 前另起一份文档；当前阶段先以 B 路线的**数值验证脚本**统一"权威公式与数值表"，作为客户端与服务端共享的 single source of truth。

---

## 7. 测试与平衡工具

- **单元测试**（GUT 框架）：覆盖 `DamagePipeline`、`Economy`、`RoguePools` 权重、`SynergyEngine` 触发。
- **平衡调试面板**（仅 debug build）：一键加资源、刷波、强制刷指定词条/羁绊、显示实时 DPS。
- **DPS/经济曲线工具**：从数据计算理论 DPS 与所需 DPS 曲线（可做成一个独立小脚本/表格），playtest 前先做静态校验。

> **现状（2026-12-06）**
> - 单元测试没用 GUT：客户端是 `client/tests/test_*.gd` 一次性 headless 脚本（34 套，`tools/run_headless_tests.sh` 一键跑，第一项是整工程启动 20 帧抓解析错误——`game_manager.gd` / `hud.gd` 引用 autoload，`-s` 单测编译不到它们）；Python 端 `cd balance && uv run pytest`（280 用例，含设计意图 / 历史 / 对拍向量）。两端各有一份效果键守卫互相对照。
> - 调试面板已实现（`client/src/ui/debug_panel.gd`；调试键 G=+500 金 / B=跳 Boss 波 / N=秒杀 / Q=大招 / R=重开 / M=静音）。
> - DPS / 经济曲线工具已实现：`balance/validate.py` 曲线表、`run_report.py` 蒙特卡洛、`diag_paths.py` 分体系诊断、`scan_params.py` 扫参；理论 DPS 之外还有按客户端机制逐拍模拟的 `wave_sim.py`（2026-12-14 起是二维场地：英雄会躲或站桩、贴身冷却、全局无敌帧、节拍回复 / 击杀回血、大招；后段敌人伤害按 `curves.enemy_damage_mult()` 逐波放大）。
> - 数值报告站点：`balance/reports/build_all.py` 生成 JSON 报告并渲染 `site/`（现行规则 / 波次曲线 / 通关模拟 / 大厅购买 / 公式走查 / 数据表），`.github/workflows/pages.yml` 在 push 到 main 时重建并发布到 GitHub Pages（https://cbl315.github.io/roguelike-td/ ）。`tests/test_reports.py` 锁住生成器（数据页清单 = `data/*.yaml`、只有基础报告时也能出页面）。
> - 真机实测走 MCP：`godot_run_project` + `godot_exec` 注入 GDScript 读运行态（§9.2）。


---

## 8. 开发路线（建议分阶段，避免摊大饼）

| 阶段 | 范围 | 产出 |
|---|---|---|
| **M0 引擎与骨架** ✅ | Godot 项目、分层架构、EventBus autoload、数据 JSON 接入、debug 面板 | `client/` 能打开运行，显示数据加载校验（20技能/71羁绊/8路径/29词条/9联动） |
| **M1 核心战斗循环** ✅ | 英雄自动战斗 + 波次刷怪 + 基础敌人曲线 + Master Pipeline | 能"打怪、清波、看血条" |
| **M2 技能 3 选 1** ✅ | 抽取池、词条、3 选 1 UI、羁绊抽取、英雄=核心、弹道锁定、卡片加成显示 | **第一个可玩 vertical slice**（注：技能抽取已在后续重构中改为"体系入口"，见 [`archive/skill_refactor_design.md`](archive/skill_refactor_design.md)；此处为里程碑历史记录） |
| **M3 装备经济** ✅ | 升级 / 里程碑词条（当时 +3/+6/+9；现行 +6/+12/+18/+24、+24 保底正面、升级 22+8n、上限 +24，见 GDD §5 / §14.20）、诅咒（代价换收益）、经济循环（gold_per_sec/per_kill/gold_mult/double_gold） | 经济滚雪球 |
| **M4 联动引擎** ✅ | SynergyEngine 11 条联动（现行 4 条 SSR + 7 条 EX，清单见 GDD §7）、连锁弹射、规则匹配引擎 | 1+2+3 缝合完成 |
| **M5 内容与平衡**（持续） | 多套系、多技能、曲线调参 | 可玩性达标 |
| **M5.5 美术替换**（1 周） | AI 批量出图 → 逐类替换占位色块 → 精灵接入 + 图集合并 → 移动端性能验证 | 占位素材全部替换为正式美术 |
| **M6 跨端与发布**（2–3 周） | iOS/Android/Web 导出、IAP/广告、云存档 | 上架/itch.io |

> 建议 **M2 结束就做第一次 playtest**，验证"羁绊 3 选 1 + 自动战斗"是否好玩，再决定后续投入。

### 8.1 客户端实现现状（M0–M2 + 房间生存重构，截至 2026-07-11；表格 2026-12-06 按现行代码校订）

> 本节记录 Godot 客户端**实际落地**的架构，与上方"建议路线"对照。

**核心设计决策：英雄 = 核心（hero-as-core）+ 房间生存**

英雄既是防守目标（被怪接触 = 扣英雄血），又是唯一输出（自动开火）。**没有独立的 Core/基地节点**。怪在房间边缘随机刷出、追击英雄；英雄可 WASD/方向键自由移动、自动攻击范围内敌人。参考土豆兄弟/吸血鬼幸存者。

**分层落地（strict-typed GDScript，Godot 4.6）**：

| 层 | 文件 | 职责 |
|---|---|---|
| Core | `combat_stats.gd` | Master Damage Pipeline（移植自 Python，常量一致：ATK=50/暴击5%/暴伤1.5/攻速1.0/护甲K=100）；`expected_dps` = 满场 DPS（含多重射的额外弹），`single_target_dps` = 单体 DPS（不随弹数增加） |
| Core | `effect_resolver.gd` | 26 个战斗类 effect key → CombatStats（攻击 / 暴击 / 攻速 / 物法元素伤 / 最终 / 真伤 / 穿甲 / 弹数 / 连锁弹射 / 节拍回复 / 击杀回血 + atk_ratio_delta）；经济类 key 不在这里处理 |
| Core | `rogue_pools.gd` | 羁绊抽取（170 张，严格阶梯：已选体系当前境界里还没拿到的（升境要集齐整个境界，3–6 张；升过的境界不再出卡）；+ 符文各系已解锁档位；已拥有 / 已吞噬不重复；权重体系 4 / 种子 6 / 符文 1，当前境界所需羁绊再 ×2（2026-12-17）；无体系时候选 = 4 张种子 + 初级符文）+ 装备词条池（27 条）与里程碑三选一；加载 bonds / equipment JSON。技能不抽取（4 个起点技能是未接线的占位） |
| Core | `wave_curves.gd` | 读 waves.json，算 hp/count/duration（每波 ×1.09；w17–20 逐波放大；w21–30 逐波表 `late.growth_table`，与 Python `curves.py` 同式）+ 敌人伤害倍率 `enemy_damage_mult()`（第 1–20 波 `enemy_damage.early.mult=0.35`；21–27 波 late ×0.15 缓冲、28–30 波 ×1.12 终局压力；enemy.gd 的 `leak_damage` 乘它） |
| Systems | `game_manager.gd` | 波次状态机（WAVE_IN_PROGRESS→WAVE_CLEARED→WON/LOST），连接 spawner/hero/hud/lobby；传 room_rect；另管大招充能 / 释放、Boss Debuff 挂接、金币挑战的开启（E 键 / HUD 按钮）与结算、左上挑战提示（`_update_challenge_hint` 每帧：本局的挑战到头了 → 收掉按钮；否则三选一：可开 / 进行中 / 冷却；进上限后第一波由 `_announce_challenge_end` 提示一次）、多重射齐射（`_spawn_volley`：纯 AoE——主弹 + 每根额外弹打一个别的敌人，没有别的敌人就不多发）、联动演出（演出卡 / 常驻条 / 弹道着色）；左下角三个按钮的点击判定（`_input` 问 `HUD.side_button_at()`：按按钮的真实布局，按下即触发，§9.7） |
| Systems | `wave_spawner.gd` | Timer 节点驱动刷怪；房间边缘随机出生（离英雄≥300px）；setup(hero, room_rect)；Boss 召唤物登记、外部击杀登记（`on_external_died`）、金币挑战怪（只到第 `CHALLENGE_MAX_WAVE` = 20 波：`challenge_count()` 过了上限归 0，`challenge_ended()` 判「到头了」；玩家手动开启：`start_challenge()` → 金圈预告 0.7 秒 → 在预告点登场，没开就不登场；全部击杀发 `challenge_completed`，超时发 `challenge_failed` 并让剩下的逃跑） |
| Systems | `boss_debuffs.gd` | Boss Debuff 生命周期（每局抽 3 个绑 10/20/30 波，波内生效）与效果挂接；`modify_stats()` 叠在 `assemble_stats()` 的结果上（开波 / 大厅确认 / 召唤单位各一次）：暴伤 / 暴率 / 穿甲 / 弹数（`projectile_delta` 加减、`projectile_mult` 乘法向下取整）/ 羁绊压制（往 `final_dmg_mults` 原样塞 −0.3——这个列表每条是「+x」增量）/ 双抗 |
| Systems | `build_state.gd` | 已解锁体系（抽到种子）、羁绊池（容量 10；池满时拿卡走替换；池上限被压到持有数以下时强制丢弃——现行词条池里没有词条动它）、境界与吞噬（集齐当前境界的全部羁绊）、开局金币 STARTING_GOLD = 180、装备等级 / 守卫 / 里程碑词条 / +24 后精炼（`equip_refinements` + `buy_refinement()`，一次性效果进 accumulated_effects）、累积 effect；bond_draw_cost()=min(60, 30+10n) + 100×max(0, 本波第几张 − 原价额度)（额度 6，w18 起每波 +1；`begin_draw_cycle` 每次波次结算开新一轮，退款回退计数）；assemble_stats() / assemble_pet_stats()→CombatStats（联动在这里生效） |
| Systems | `event_bus.gd` | autoload 全局信号总线（enemy_killed/reached_core/gold_changed/...） |
| Systems | `target_priority.gd` | 目标选择（最近/最远/最高血/最低血）；`regulars_first`：有普通怪就不打金币挑战怪 |
| Scenes | `hero.gd` | 英雄=核心：max_hp/take_damage、WASD/方向键移动（320px/s）、450px 圆形攻击范围自动开火、HP 环显示、点击切换目标优先级、房间边界约束 |
| Scenes | `enemy.gd` | Node2D 自主追击英雄（120/90/60 px/s）；set_current_hp setter；数据驱动 kill_reward/leak_damage；接触英雄伤害+冷却；房间边界约束；金币挑战怪（`is_challenge`：不掉金币、不被击退 / 眩晕、没有接触伤害，停在英雄射程 70% 处，每 2.6 秒朝英雄扔一枚金币弹（`Projectile.setup_enemy`，伤害 = leak_damage × 0.8），超时逃跑） |
| Scenes | `projectile.gd` | **追踪锁定**：持有 target 引用，飞到目标当前位置才结算伤害（不会误伤途中敌人）；`plan_volley`（齐射计划：主弹 + 每根额外弹打一个**别的**敌人，一只怪最多吃一根；多重射是纯 AoE，周围没有别的怪就不多发）、`pick_scatter_targets`（额外弹选靶：主目标 320px 内的其它敌人，普通怪优先）；联动生效时 `energy` = 青色光晕 + 青色拖尾 |
| Scenes | `hud.gd` | 波次 / 倒计时 / 敌人数 / 金币 / 英雄血条 / Boss 大血条（含 debuff 说明）/ 大招能量条与释放 / 升境大字 / 联动演出卡 / 常驻联动条 / 金币挑战开启按钮（冷却中置灰写剩余秒数）与进度 / 「羁绊」按钮下的原价额度小字 / 角色面板（含联动图鉴）/ 结算画面（差距诊断）；羁绊 / 装备按钮按需打开 lobby；左上信息栏（战况标签 + 金币挑战按钮 / 进度行 + 联动条）在大厅 / 角色面板开着时整组收起（§9.7） |
| Scenes | `lobby.gd` | 构筑大厅：羁绊页（3 选 1，显示加成数值；付费抽卡送 1 次免费刷新）/ 装备页（升级 + 里程碑词条三选一 + 满级精炼按钮）/ 池满替换与强制丢弃（池上限超额）；Tab 切页、z_index=100 不被怪遮挡。原技能 tab / 技能抽取 UI 已删除 |

**数据管线**：`balance/data/*.yaml`（Python SSOT）→ `export_json.py` → `client/data/*.json`（Godot 原生读取，零依赖）。导出后由两端的效果键守卫锁定与 yaml 一致（§3.1）。

**已知缺口（后续里程碑补）**：
- ~~联动精确效果（transform/chain/followup）~~ ✅ M4 已实现（chain_extra_bounces 连锁弹射）
- ~~装备系统~~ ✅ M3 已实现（升级 + 里程碑词条 + 诅咒 + 经济循环）
- 服务端未做（M6+）
- 存档 / 续局未做（RunState 序列化；目前只有音量设置写 `user://settings.cfg`）
- 装备掉落轨（精英/Boss 掉成品）→ 后续 spice，首版不做
- ~~诅咒的生存层效果（dmg_taken_mult 等）~~ ✅ 已生效（2026-12-06 核对）：受伤倍率在 `hero.gd` 结算伤害处，每 5 秒流失在 `game_manager._apply_hp_tick`（走 `apply_raw_damage`，无视减伤和无敌帧）；Python `run_sim` 同式
- 心流设计里还没做的（敌人血池进度条、伤害数字逐段弹出、付费递增重投 / 单卡锁定、技能随境界升级、图鉴）按优先级记在 `TODO.md`「实现与设计对齐轮」

### 8.2 M2.5 计划：手感打磨（已 review 通过，待实现）

**#1 扩大地图 + 相机跟随**
- 地图从 1920×1080（一屏看尽）扩大到 ~3000×2000，英雄不在画面正中时相机跟随。
- `Camera2D` 作为 Hero 子节点（零代码自动跟随，`position_smoothing_enabled`）。
- 改动：`main.tscn`（Camera2D + RoomBorder 扩大）、`game_manager.gd`（room_rect 放大）。

**#2 波次倒计时**
- 每波有倒计时（`WaveCurves.wave_duration(wave)`：base 25 + per_wave 1 秒）。
- HUD 显示 `第 3 波 | 剩余 28s | 敌人 12`。
- **超时 = 过关**（撑住就算赢，土豆兄弟式）；清完怪也提前结束。**主线最后一波（第 30 波）杀掉本波的 Boss 当场通关**（2026-12-14，
  参考土豆兄弟；`game_manager._finish_final_wave` → `_on_wave_finished(true)`），活到计时结束也算——两种都走 `_scatter_final_wave`：
  场上剩的怪散场、不结算击杀、敌方弹道清掉、HUD 敌人数清零（GDD §14.18）。只认 `wave_spawner.wave_boss()`，突破守关者不算。
  2026-12-12 起没有剩余时间奖励：收入是击杀即得 + 金币挑战怪，场上只剩挑战怪时波次不提前结束（等它出结果，见 GDD §14.10）；挑战由玩家手动开启（同日由自动登场改过来，见 GDD §14.11）。
- 改动：`game_manager.gd`（WAVE_IN_PROCESS 减计时）、`hud.gd`（TimerLabel）、`main.tscn`。

**#3 弹道/击杀特效**
- 弹道拖尾（`_draw` 渐变线段）、击杀爆裂动画（0.2s 放大圆环）、受击闪白（0.08s）。
- 轻量程序化，不引入美术资源/粒子系统。
- 改动：`projectile.gd`、`enemy.gd`。

**#4 数值平衡** → **不做**，留 M5（系统不完整调了也白调）。

**#5 Bug：羁绊按钮金币不刷新**
- `update_bond_cost()` 只在波次开始调一次；买羁绊后 `bonds_drawn++` 但 HUD 不刷新。
- 修复：`_on_lobby_confirmed` 加一行 `_hud.update_bond_cost(_build.bond_draw_cost())`。

**#6 Tab 角色面板**
- 战斗中 Tab（或左下角按钮）→ 打开角色面板（暂停游戏），显示当前属性（ATK/暴击/攻速/DPS）+ 已有羁绊列表 + 已有技能 + 境界进度。Tab / C / ESC 关闭。
  面板从 x=380 起、让开左下角按钮这一列，开着时三个按钮照常可点（§9.7）。
- lobby 里 Tab 仍切换技能/羁绊页（不动现有行为）。
- 改动：`hud.gd`（角色面板渲染）、`game_manager.gd`（Tab 键处理）。

**#7 渐进式刷怪（波次越大刷越快）**
- `spawn_interval = wave_duration / enemy_count`，让怪均匀铺满整波。
- 波 1：2.6s/只（宽松）→ 波 30：1.0s/只（高压）。首只延迟 1s，间隔下限 0.3s。
- 依赖 #2（wave_duration 倒计时），紧接其后实现。
- 改动：`wave_spawner.gd`。

**实现顺序**：#5 → #1 → #2 → #7 → #6 → #3（#4 不做）

---

### 8.3 M4 联动引擎设计（已 review 通过后实现）

> **状态：✅ 已实现（2026-11）。本节保留为当初的设计稿。** 现行 11 条联动 = 四体系各 1 条 SSR（修满即触发）+ 7 条 EX（修满之外再叠一个条件：6 条要同流派的符文 ≥2 境或修满——2026-12-13 起是固定搭配，不再要「联动增幅」词条；「九秘合一·神禁」只要求修满遮天）。下表 9 条是旧名单，只有「天帝之拳」留到现在，现行清单见 GDD §7。下面「不做的」里：`equipment_affix` 已按已选词条精确判断、变身（transform）已从数据移除、触发横幅已补（2026-12-06）；追击（followup）仍无。

**联动 = 三大系统（羁绊×技能×装备）之间的交叉触发奖励。** 单个系统给基础加成，跨系统组合触发额外大倍率效果。这是"1+2+3 缝合"的核心卖点（GDD §7）。

#### 数据层（已有，无需改动）

`synergies.json` 有联动规则，每条 = `trigger`（条件组合）+ `effect`（效果）。触发条件统一用 `bond_devoured_set` / `path_realm`（境界触发）。

| 联动 | Rarity | 触发（跨系统） | 效果 |
|------|------|---------------|------|
| 天帝之拳 | S | 修满遮天 | 最终伤害 +100% |
| 风雷合击 | S | 羁绊(吞噬风云) × 路径境界 | 连锁弹射 +3 |
| 大圣闹天 | S | 羁绊(吞噬黑神话) × 装备(金币倍增) | 变身金币 ×2 |
| 圣体真伤 | A | 羁绊(吞噬遮天) × 词条(真伤) | 真伤占比 +15% |
| 星陨爆击 | A | 羁绊(吞噬星陨) × 词条(暴击精通) | 暴击伤害 +50% |
| 元素过载 | A | 羁绊(吞噬苍炎) × 路径境界 | 元素伤害 +30% + 连锁 +2 |
| 铁壁荆棘 | B | 羁绊(吞噬铁壁) × 装备(反伤) | 反伤 50% + 减伤 10% |
| 黄金帝国 | B | 羁绊(吞噬淘金) × 装备(金币倍增) | 金币 +50% + ATK +15% |
| 兽群狂猎 | B | 羁绊(吞噬兽魂) × 路径境界 | 攻速 +30% + 每 5 秒回血 0.5% |

#### 触发条件类型

| 条件 key | 语义 | 客户端检查方式 |
|----------|------|---------------|
| `bond_devoured_set` | 该体系已修满顶级境界（所有联动统一走此条件） | `build.path_realm[id] >= max_realm - 1` |
| `path_realm` | `{path_id: ">=N"}` 某体系修到第 N 境（0-indexed） | `build.path_realm[id] >= N` |
| `equipment_affix` | 装备了该词条（M3 装备系统后） | 查 affix ids |

> 所有条件用 `trigger.all` 组合（AND 逻辑）。联动 = 修炼到顶的终极奖励，门槛高、回报大。build_state 仍记录 devoured_bonds（供未来扩展）。

#### 效果类型（3 类）

**A. 数值加成**（直接走 EffectResolver → CombatStats）
- `final_dmg_mult`、`crit_dmg_delta`、`true_dmg_pct_delta`、`atk_pct_delta`、`attack_speed_delta`、`elemental_dmg_mult`、`gold_mult`、`hp_regen_pct_per_5s`、`reflect_pct`、`damage_reduction_delta`
- 实现：联动 effect 当作普通 effect dict 累加到 `build.accumulated_effects`

**B. 连锁弹射（chain）** — 命中后额外弹射
- `chain_extra_bounces: N`：每次命中额外弹射 N 次（递减 decay 0.7×）
- 实现：CombatStats 新增 `chain_extra_bounces` 字段；hero._fire 命中后找附近敌人弹射

**C. 变身（transform）** — 周期性 buff
- `transform_gold_mult`：变身期间金币倍率
- 实现：M4 首版简化——不做变身周期机制，只把 `transform_gold_mult` 转成 `gold_mult` 常驻效果（变身覆盖率由 Python 验证为 ~50%，简化为常驻 ×0.5 近似）

#### 实现方案

**新增文件：`client/src/core/synergy_engine.gd`**

```gdscript
class_name SynergyEngine
# 移植自 Python synergy_engine.py
# 加载 synergies.json，提供 active(build, pools) → Array[Dictionary]
# 每次玩家状态变化（选技能/抽羁绊/吞噬）时重算
```

**改动现有文件：**

| 文件 | 改动 |
|------|------|
| `synergy_engine.gd`（新） | 加载 synergies.json；`active()` 检查 3 种触发条件（`bond_devoured_set`/`path_realm`/`equipment_affix`）；返回 active effect 列表 |
| `build_state.gd` | `assemble_stats()` 前先 `synergy_engine.active()` → 把联动 effect 追加到 accumulated_effects |
| `combat_stats.gd` | 新增 `chain_extra_bounces: int` 字段 |
| `effect_resolver.gd` | 处理 `chain_extra_bounces` key |
| `hero.gd` | `_fire()` 命中后，如果 `chain_extra_bounces > 0`，找最近 N 个敌人弹射（每弹 0.7× 递减） |
| `hud.gd` | 角色面板显示 "已触发联动" 列表（联动名 + 效果摘要） |

#### 不做的（M4 首版简化）

- **变身周期机制**（transform_cooldown/duration/aoe）：简化为常驻效果
- **追击（followup）**：当前 9 条联动无 followup 触发，暂不实现
- **装备词条触发**（equipment_affix）：M3 装备系统未做，当前简化为检查技能 affix
- **联动触发特效/音效**：后续美术资源到位再补

#### 验证标准

- Python 验证结论：触发联动的局通关率 **90%** vs 未触发 **14%**
- 客户端验证：选齐天帝拳 + 吞噬遮天后，角色面板显示"天帝之拳"联动 + 最终伤害明显提升
- 连锁弹射：风雷合击触发后，弹道命中后弹射到附近敌人（视觉可见）

**实现顺序**：
1. `synergy_engine.gd`（规则匹配引擎）
2. `build_state.gd`（接入 assemble_stats）
3. `effect_resolver.gd` + `combat_stats.gd`（chain_extra_bounces）
4. `hero.gd`（连锁弹射逻辑）
5. `hud.gd`（角色面板显示联动）
6. 验证 + 调试

---

### 8.4 M5.5 美术替换（系统冻结后的换皮窗口）

> **时机原则**：不能早做（M3/M4 还在加系统，UI 布局/特效会变，过早出图白费）；不能放到 M6（发布期混着导出/签名/IAP，美术大换血引入的回归 bug 会混作一团）。**M5（内容与平衡）后期是稳定窗口**——系统冻结、内容定型、只剩调参，正是换皮的好时机。

#### 依赖

- **M3 装备系统 UI 定型**（装备槽、词条显示布局冻结）
- **M4 联动特效定型**（连锁弹射、变身的视觉规格确定）
- M5 内容池冻结（羁绊/技能/debuff 的 id 和数量不再变 → `art_prompts.yaml` 无需返工）

#### 管线（工具已就绪）

素材生成走 [`docs/ART_PIPELINE.md`](ART_PIPELINE.md) 的双模型分工：**CogView-3-Flash 出草图 + 批量素材（免费），Seedream 4.5 / GLM-Image 精修一致性敏感素材**。批量生图脚本 [`tools/gen_art.py`](../tools/gen_art.py) + prompt 配置 [`tools/art_prompts.yaml`](../tools/art_prompts.yaml) 已就绪，77 条素材 prompt 基于项目真实数据预填。

#### 任务分解

| # | 任务 | 说明 |
|---|---|---|
| 1 | 风格锚图 | 先出 3 张（英雄 + 羁绊卡 + 敌人），确定全游戏画风 |
| 2 | 批量产图 | `uv run tools/gen_art.py gen`，CogView 出图标/特效/debuff，Seedream 精修羁绊卡面/英雄/Boss |
| 3 | 逐类替换 | 按优先级替换占位色块：羁绊卡面 → 图标 → 敌人/Boss → 英雄 → 特效 → 背景 → UI |
| 4 | 精灵接入 | Godot import 设置（filter/mipmap/compress）；精灵替换 ColorRect/Label 占位 |
| 5 | 图集合并 | 高频小图（图标/特效）合并为 TextureAtlas，降 draw call |
| 6 | 移动端性能验证 | draw call、内存、包体；纹理按平台压缩（ETC2/ASTC） |
| 7 | 一致性巡检 | 逐类检查风格统一性（参考 [`visual-qa`](../.agents/skills/visual-qa/SKILL.md) 技能做自动化检查） |

#### 退出标准

- ✅ 所有占位色块替换为正式美术
- ✅ 移动端 60FPS 不掉（弹幕+大量怪场景）
- ✅ 包体不超预算（Web 首包 < 20MB，移动端纹理压缩到位）
- ✅ 8 套羁绊色彩可区分、英雄多角度一致

---

- GitHub Actions：每个平台一个导出 job（Godot CLI headless 导出）。
- 主分支自动构建 Web 版部署到 itch.io / GitHub Pages，便于随时试玩分享。
- iOS/Android 走 TestFlight / Play 内测轨道。

---

## 10. 决策记录与剩余开放问题

### 已确认决策（2026-07-03）
1. **引擎**：✅ Godot 4。
2. **朝向**：✅ 横屏（基准 1920×1080）。
3. **服务端**：✅ 需要。客户端跑战斗、服务端管 meta/经济/排行/校验（见第 6 节）。

### 剩余开放问题
4. **后端语言**：Go 还是 Node？（建议 Go，待定）
5. **多语言/本地化**：首发中文，是否预留 i18n？（建议预留，成本低）
6. **变现模式**：买断 / 内购 + 广告 / 免费+激励广告？（影响 IAP 接入时机与是否需要更重的服务端校验）
7. **服务端部署目标**：自建 / 云厂商 BaaS / Firebase？（影响运维成本）

---

## 9. 实现现状增补（2026-12-06 起，之后的增补按日期挂在后面）

> §8.1 之后落地的架构演进。

### 9.1 测试基建

- **Python**：280 用例（`cd balance && uv run pytest`；曲线锚点 / 经济 / 联动 / 策略 / 波内模拟 / 胜率复现 / 效果键守卫 / 对拍向量 / 设计意图与历史 / 报告与站点生成器）
- **Godot headless**：34 套 `-s` 脚本测试，`tools/run_headless_tests.sh` 一键跑（合计 34 项：第 1 项是整工程 headless 启动 20 帧抓解析错误）
  —— `BuildState` 已解耦 `EventBus` autoload（改自有 signal `realm_devoured`，game_manager 桥接），headless 可测。
  二进制依次找 `$GODOT_BIN` → PATH 里的 `godot` → `~/Downloads` → `/Applications`（2026-12-13：Godot 搬家后旧默认路径失效）。
  提交时的 GDScript 编译检查 `.githooks/pre-commit`（`git config core.hooksPath .githooks` 启用）用的是同一条查找链——
  它此前停在 `~/Downloads`，搬家之后每次提交都走「未找到、跳过」，检查静默停了一阵才被发现。
- **界面回归**（2026-12-13 起有两套）：headless 里把合成的 `InputEventMouseButton` 直接喂给 `game_manager._input()`，
  按控件的真实布局取点（`test_side_buttons.gd`）；面板开合走 HUD / Lobby 的真实入口（`test_hud_info_overlays.gd`）。
  headless 没有窗口，验不了「像素上叠不叠字、真实鼠标点下去是谁接」——那一步用探针起真实窗口：
  点击走 `Input.parse_input_event()`（和系统鼠标事件同一条路；先按 `root.get_final_transform()` 把设计坐标换成窗口坐标），
  再读 `lobby.visible` / `_current_tab` / `hud.is_char_panel_open()` 并截图。
- **交互回归**：`tools/gmcp/regression.py`（种子→吞噬→Boss→换删道具→大招，10/10）
- **运行态实测**：MCP `godot_run_project` / `godot_exec`（注入 GDScript 读 `GameManager` 的 build / HUD / spawner）/ `godot_screenshot`。数值改动后的验收以这条链路的读数为准（例：大招保底 12% → 单发 ×8 = 512.5 时，对 1e9 血的怪恰好扣 1.2e8）。
  编辑器没开这个工程时（6550 连不上）的替代：`PROBE_VARIANT=… godot --path client -s /tmp/…/probe.gd`——探针 `extends SceneTree`，
  自己实例化 `main.tscn`、逐帧驱动，`root.get_viewport().get_texture().get_image().save_png()` 截图；跑的同样是真实主场景。

### 9.2 godot_mcp 工具链（`tools/gmcp/`）

直连编辑器 godot_mcp 插件（WebSocket 127.0.0.1:6550），AI 实测游戏的全套能力：

| 文件 | 用途 |
|---|---|
| `driver.py` | WebSocket 直连客户端 + CLI |
| `mcp_bridge.py` | stdio MCP server（ZCode 原生 7 个 `godot_*` 工具，截图直返图片） |
| `regression.py` | 一键交互回归剧本 |

> 历史：曾配 npm `@satelliteoflove/godot-mcp`（协议不匹配导致"空调用"退化）——已移除，勿回退。

### 9.3 宠魅三区数据管线

`bonds.yaml` 卡级 `pet_scope`（body/moxie/baiyanmeng）→ 双端分流组装：
`assemble_stats()`（本体）/`assemble_pet_stats(pet)`（宠物 ×0.55 基础）——
Python `resolve_player`/`resolve_pets` 同构，魂朽境(realm 6) 白魇魔并入本体。

### 9.4 装备守关者

升装备到里程碑档（+6 / +12 / +18 / +24）时，该档词条被守关者看守：`BuildState.equip_upgrade()` 发 `equip_guard_required` → `BreakthroughController` 在波间召唤守关者（HP = 当前波怪血 ×11 ×(1 + (档位/5 − 1) × 20%)，紫色、Boss 待遇、击杀 60 金）→ 击杀后 `clear_equip_guard` 解锁；活到波末撤退（召唤物一起撤），波间可再挑战——每次被拦都发 `equip_guard_required`，
再点升级按钮就重新召唤；守关者的召唤物和普通 Boss 一样登记（`register_enemy` 接 `minion_spawned`，GDD §14.12）。升境（吞噬）本身不看守关者——集齐羁绊即升。

Python 不模拟这场战斗：波间 DPS ≥ 当前波需求 ×0.55（`strategy.BREAKTHROUGH_DPS_REQ`）即视为通过，否则先去抽羁绊——所以守卫战在模拟里几乎没有压力（见 `TODO.md`「模拟精度」）。

### 9.5 多重射 = 纯 AoE

每次开火 1 发主弹打主目标（全额伤害），每根额外弹打一个**别的**敌人（×0.85），一只怪最多吃一根；
周围没有别的敌人就不多发——多重射只增加「同时打几个目标」，单体伤害不随弹数增加（GDD §3.2、§14.13）。

- **客户端**：`Projectile.plan_volley()`（纯函数：主目标 + `pick_scatter_targets` 选出的其它敌人）→ `game_manager._spawn_volley()`
  按计划逐根发射；召唤单位走同一个函数。此前候选不足的部分会叠回主目标，满配 19 根弹在残局全打一只怪。
- **模拟器**：`wave_sim` 的 `volley()`——主弹打 `alive[0]`，额外弹各打一个排在后面的怪。
- **DPS 口径**：`expected_dps` = 满场（公式不变），新增 `single_target_dps` = 单体（不乘弹数）；两端同名。
  角色面板「预期 DPS: 满场 X | 单体 Y」、大厅「DPS: X · 单体 Y」、公式走查多一行。
- **曲线补偿**：终局三波（w28–30）整体 ×0.7（`waves.yaml` 只动 28 行，形状不变），标准种子 400 局：贪心 42.8% / 新手 31.3%。

### 9.6 金币挑战的波数上限 + Debuff 乘区的坑

- **波数上限**（GDD §14.14）：`economy.yaml challenge.max_wave: 20` → Python `loader` 并进 `IncomeDef.challenge_max_wave`、
  `economy.challenge_count()` 过了上限返回 0（`run_sim` / 报告 / 站点都从这个函数取「这一波有没有挑战」）；
  客户端 `WaveSpawner.CHALLENGE_MAX_WAVE` 同值（`balance/tests/test_economy.py` 核对源码）。
  只数分档删掉了 w21 起四只那一档——上限之后用不到。`challenge_reward()` 仍是纯公式 8 + 3×波次，有没有挑战看 `challenge_count()`。
- **`final_dmg_mults` 的每一项是增量**（`CombatStats.final_mult` = Π(1+x)）：羁绊效果键 `final_dmg_mult`、吞噬共鸣、联动
  都按 +x 填。往里塞倍率本身（0.7）就成了 +70%——「羁绊压制」在实机上是这样错了很久，2026-12-13 修成原样塞 −0.3，
  两端的测试都改成断言「乘出来的结果」而不是列表里的那一项。
- **Boss Debuff 的新键** `projectile_mult`（单发之咒：弹数 ×0.5，向下取整，至少 1）：`BossDebuffs.modify_stats()` /
  `run_sim._apply_debuff_to_combat()` 同式，先 `projectile_delta` 加减后乘。

### 9.7 输入与 HUD 的层级（2026-12-13）

左下角三个按钮（羁绊 / 装备 / 角色面板）、大厅、角色面板这几层叠在一起，「谁接点击、谁压着谁」出过两次问题
（点「装备」弹出的是角色面板；面板开着时左上信息栏透出来叠字）。现行规则：

**谁接输入**

| 输入 | 处理者 | 什么时候响应 |
|---|---|---|
| 左键按在左下角三个按钮 / 大厅卡片上的按钮 / 暂停 / 标题按钮 | 控件自己的 GUI 命中 → `pressed` 信号（2026-12-15 起统一） | HUD 是 ALWAYS；大厅是 WHEN_PAUSED；标题场景常驻。已删掉 `GameManager._input` 手动判定与 `card_click_rects` |
| 左键点敌人（设集火）/ 点英雄（切自动索敌）/ 点空白（取消集火） | `GameManager._unhandled_input()` → `handle_world_click_world()` | 未暂停且 `WAVE_IN_PROGRESS`；屏幕坐标用 `get_canvas_transform().affine_inverse()` 转世界坐标。`Background` ColorRect `mouse_filter=IGNORE` 否则会吃掉世界点击 |
| Q 大招 / E 开金币挑战 / Tab·C 角色面板 / ESC 关面板 | `GameManager._unhandled_input()` | 未暂停 |
| Tab·C·ESC 角色面板 / ESC 暂停·继续 / R 重开（结算画面） | `HUD._unhandled_input()` | 任何时候，含暂停（HUD 是 `PROCESS_MODE_ALWAYS`） |
| 左上「暂停」/ 暂停面板按钮 | HUD 自己的按钮 `pressed`（`_open_pause_menu` / `_close_pause_menu` / 音效开关） | HUD 是 `ALWAYS`，面板内按钮暂停时也响应 |
| 大厅里 Tab 切页 / ESC 关 | `Lobby._unhandled_input()` | 暂停时（`WHEN_PAUSED`；第三魂宠三选一期间临时改 `ALWAYS`） |
| 点英雄：切换目标优先级 | `hero._unhandled_input()` | 未暂停 |
| 触屏摇杆 | `VirtualJoystick._unhandled_input()` | — |
| 调试键 G / B / N，M 静音 | `DebugKeys`（`ALWAYS`）/ `SoundManager`（`ALWAYS`） | — |

- **暂停的语义**：`GameManager` 是 `Node2D`，`process_mode` 默认 INHERIT——树一暂停，它的 `_input` / `_unhandled_input` / `_process`
  都不调；HUD、`SoundManager`、`DebugKeys` 显式设了 `ALWAYS`，Lobby 是 `WHEN_PAUSED`。所以大厅 / 角色面板开着时
  「面板里的东西」和「HUD 的键盘回调」活着，「战场那一套」全停。
- **输入统一走 GUI（2026-12-15）**：此前左下按钮和池满替换 / 阵营界面卡片是「手动判定 + 控件自己的 `pressed`」两条路（`GameManager._input` 里写死的矩形 / `HUD.side_button_at`、`lobby.card_click_rects`），
  2026-12-13 点「装备」弹出角色面板就是因为手动矩形没跟上按钮布局。现在手动判定整段删掉：只剩控件自己的 GUI 命中
  （Godot 的 `Control` 点击 + `pressed` 信号；触屏模拟鼠标事件同一条路）。测试用 `root.push_input(ev, true)` 走真实输入管线。
- **被面板压着的 HUD 要整组收起**：大厅 / 角色面板打开时调 `HUD.set_status_labels_visible(false)`，藏的是左上信息栏整组——
  四个战况标签 + 金币挑战按钮 / 进度行 + 联动条（大厅的遮罩是半透明的，不藏就透出来压在大厅左侧的文字上）。
  后三个成员由 game_manager 每帧刷新（`_update_challenge_hint` 等），直接改 `visible` 会被下一次刷新盖掉，
  所以各记一个「刷新要显示吗」（`*_wanted`），显示与否统一由 `_sync_info_overlays()` 算：想显示，且没有面板压着。
- **角色面板让开左下角按钮这一列**（2026-12-13 稍后；2026-12-14 改锚点）：面板左 / 上边缘在 380 / 60、右 / 下各留 −100 / −60，
  滚动区占满面板内侧（`_build_char_panel`）；内容为双列卡片（左：本体属性 / 宠物 / 装备；右：修炼境界 / 羁绊 / 联动图鉴，
  `_render_char_panel`）。面板开着时三个按钮可见可点：按钮文字换成「收起面板」，再点一次就关；点「羁绊 / 装备」时
  `GameManager` 先调 `_close_char_panel_for_lobby()` 收面板再开大厅——不收的话大厅（z 100）压在面板（z 90）上。
- **布局与主题（2026-12-14 UI 轮）**：HUD / 大厅不再按 1920×1080 写死坐标——右上信息区 `TopRight`（核心血量文字 + 血条 +
  「大招」标签 + 能量条 + Boss 预告）锚右上、左下按钮列锚底、底部羁绊池条锚底通栏、Boss 条 / 波次 / 突破大字锚屏幕中线、
  大厅顶栏锚顶通栏、卡片区左右伸缩、动作区锚中线、左栏 320 宽；`_layout_synergy_card` 用 `get_rect().size`。
  项目级主题 `src/assets/ui/theme.tres`（`GameTheme.build_theme()` 生成，`project.godot` `gui/theme/custom`），字号 / 语义色走
  `GameTheme.FS_*` / `TEXT_*`，粗体用 `FontVariation`（`GameTheme.font(true)`）。字体子集重建为超集（3906 字形），
  界面文案不再有字体外字符。结算时 `HUD.show_result` 收起侧按钮 / 右上信息区 / Boss 条 / 横幅 / 底部池条，
  `GameManager._show_result()` 负责收底部池条，面板入口加 `_run_over()` 守卫；结算正文自动换行 + 「再来一局（R）」按钮。
- **标题 / 设置 / Boss 身份 / 卡面（2026-12-15 三轮）**：入口场景改为 `src/scenes/title.tscn`（`title.gd`：开始游戏 / 设置 / 操作说明；
  `main.tscn` 保持原样供测试直接加载）。`SettingsBox`（`src/ui/settings_box.gd`）在标题设置与暂停面板共用：主音量 / 音乐音量滑条 + 音效开关
  → `SoundManager.master_volume / bgm_volume / muted`（`user://settings.cfg` 的 audio 段）；设置块另有「全屏：开 / 关」写 `[display] fullscreen`，
  标题场景启动时恢复。Boss 身份在 `boss_identities`（盲眼魔君 / 回春妖后 /
  不灭魔尊，按 `wave % 3`）；`boss_spawned` 发本体名，debuff 名 + 说明常驻血条下。`bonds/art` 22 → 37 张（新增 15 张 CogView 提示词）。
- **回归**：`client/tests/test_side_buttons.gd`（39 项：三个按钮各 9 个点 + 按钮外 4 个点 + 面板与按钮 / 额度小字不相交、
  滚动区在视口内、按钮文字开关、`root.push_input(ev, true)` 走真实 GUI 路径点「收起面板」、面板开着开大厅），
  `test_hud_info_overlays.gd`（17 项）；`test_result_ui.gd`（11 项：居中 / 换行 / 再来一局 / 锁 HUD / 状态守卫）、
  `test_ui_layout.gd`（21 项：锚点 / 容器 / 替换模式 / Boss 开场 / Boss 身份 / 文案）、`test_ui_pause_polish.gd`（15 项：暂停 / 静音 /
  底板 / 迷你卡 / 升境文案）、`test_title_settings.gd`（13 项：标题 / 设置 / 音量 / 切场景）、`test_ui_overlap.gd`（9 项：几何不相交）。
- **还没解决的**：界面控件仍是代码 `new()` 为主（没有独立界面场景）；像素级叠字 / 遮挡仍靠实机截图（几何不相交已进 `test_ui_overlap`）。

## 11. 实际架构总览（2026-12-13 按现行代码）

> §2 是立项时的分层设计，§8.1 是逐个模块的现状（文件里排在它后面的 §10 是决策记录，编号沿用历史）。这一节回答「现在这个项目实际是怎么拼起来的」：模块地图、
> 一局的运行时序、数值怎么从 yaml 走到客户端和报告站点、现存的技术债。分工原则没变：
> **以实际运行的客户端为准，模拟器的作用就是模拟**——规则差异一律改模拟端。

### 11.1 模块地图

**客户端 `client/`**（Godot 4.6，strict-typed GDScript，`src/` 下约 9.4k 行）

| 目录 | 文件 | 一句话 |
|---|---|---|
| `src/core/`（纯逻辑，headless 可单测） | `combat_stats.gd` / `combat_math.gd` | Master Damage Pipeline（`expected_dps` 满场 / `single_target_dps` 单体）；护甲减伤与单发 / 期望 DPS 的基础公式 |
| | `effect_resolver.gd` | effect key → CombatStats（战斗类 26 个分支） |
| | `rogue_pools.gd` | 羁绊抽取（阶梯 + 种子解锁）、装备词条池与里程碑三选一 |
| | `synergy_engine.gd` | 联动规则匹配 `active(build, pools)` |
| | `wave_curves.gd` | waves.json → 每波血量 / 只数 / 时长 |
| | `data_loader.gd` / `data_types.gd` | 读 `data/*.json`；内容数据的纯数据类（对应 Python `schemas.py`） |
| | `game_const.gd` / `num_fmt.gd` / `game_theme.gd` | 房间矩形等常量；大数缩写（万 / 亿 / 万亿 / 京）；暗色 UI 主题 |
| | `sprite_atlas.gd` / `frame_animator.gd` / `juice.gd` / `skeletal_juice.gd` | 贴图集中预加载；帧动画；程序化动画状态机；多部件骨骼演出 |
| `src/systems/`（桥接 Core 与表现） | `game_manager.gd` | 一局的总指挥：状态机、信号接线、大招、金币挑战、齐射、Boss Debuff 挂接（最大的文件，约 1200 行） |
| | `build_state.gd` | 局内玩家状态：体系 / 羁绊池 / 境界 / 装备 / 金币 / 累积 effect → `assemble_stats()` |
| | `wave_spawner.gd` | 刷怪时刻表、Boss 召唤物、金币挑战怪、外部击杀登记 |
| | `boss_debuffs.gd` / `breakthrough_controller.gd` | Boss Debuff 生命周期；装备守关者 |
| | `target_priority.gd` / `event_bus.gd` / `sound_manager.gd` / `debug_keys.gd` | 索敌；全局信号总线；音频；调试键（发布构建自动失效） |
| `src/scenes/`（场景与表现） | `main.tscn` / `main.gd` | 主场景：`GameManager`（下挂 `WaveSpawner`、`Hero`）+ `UILayer`（`HUD`、`VirtualJoystick`、`Lobby`） |
| | `entities/hero.gd` / `enemy.gd` / `projectile.gd` / `summon_unit.gd` / `shockwave.gd` / `floating_text.gd` | 英雄 = 核心、怪、追踪弹（`plan_volley`）、召唤单位、大招冲击波、飘字 |
| | `hud/hud.gd` / `hud/bond_pool_bar.gd` | HUD（第二大的文件，约 1250 行）；底部羁绊池条 |
| | `lobby/lobby.gd` | 构筑大厅：羁绊页 / 装备页 / 池满替换与丢弃 |
| | `floor_renderer.gd` / `virtual_joystick.gd` | 地板与背景；触屏摇杆 |
| `src/ui/` | `debug_panel.gd` | 调试面板 |
| `src/assets/` | `characters/ enemies/ bonds/ debuffs/ effects/ ui/ bg/ audio/ fonts/ …` | 美术 / 音频 / 字体（管线见 `ART_PIPELINE.md`） |
| `addons/` | `godot_mcp`、`sparkle_lite` | 实测桥（导出前移除）；打击反馈播放器 |
| `data/` | 8 个 JSON | 从 `balance/data/*.yaml` 导出，不手改 |
| `tests/` | 21 个 `test_*.gd` | 一次性 headless 脚本，无测试框架 |

autoload：`EventBus`、`SoundManager`、`SpriteAtlas`、`SparkleLitePresets`、`DebugKeys`、`GameConst`（开发期另有 `MCPGameBridge`）。

**数值端 `balance/`**（Python，uv 管理）

| 部分 | 内容 |
|---|---|
| `data/*.yaml` | SSOT：bonds / equipment / skills / synergies / waves / economy / boss_debuffs / consumables |
| `td_balance/` | 模拟器：`loader` + `schemas`（读 yaml 并校验）→ `rogue_pools` / `economy` / `curves`（规则，与客户端同式）→ `combat_stats`（从 `PlayerState` 组装战斗属性）→ `wave_sim`（按客户端机制逐拍模拟波内战斗）→ `run_sim`（整局）+ `strategy`（贪心 / 新手画像；贪心的装备词条只看输出——在满配构筑上按真实伤害公式实算每条词条的提升，GDD §14.16）；`rng` 种子化；`run_sim_flags` 消融开关 |
| `validate.py` / `run_report.py` / `diag_paths.py` / `scan_params.py` | 入口脚本：校验与曲线表、蒙特卡洛、分体系诊断、扫参 |
| `reports/` | 标准种子报告 + 静态站点生成器（`build_all.py` → `site/`），GitHub Actions 在 push 到 main 时重建并发布 |
| `export_json.py` | yaml → `client/data/*.json` |
| `tests/` | 280 用例：曲线锚点 / 经济 / 联动 / 策略 / 波内模拟 / 胜率复现 / 效果键守卫 / 对拍向量 / 设计意图与历史 / 报告生成器 |

**工具 `tools/`**：`run_headless_tests.sh`（客户端回归）、`gmcp/`（MCP 实测）、AI 素材脚本（`gen_art.py` / `gen_icons.py` /
`gen_proc_art.py` + `art_prompts.yaml`）、`build_ui_font_subset.py`（界面字体子集）。

### 11.2 一局的运行时序

`main.tscn` 起来 → `GameManager._ready()`：建 `RoguePools` / `BuildState`（开局 180 金、无体系），把 spawner / hero / HUD /
lobby / EventBus 的信号接到自己的处理函数上，`call_deferred("_start_next_wave")`。之后是一个循环：

1. **开波** `_start_next_wave()`：波次 +1（超过 30 波 = 通关）→ 激活本波的 Boss Debuff → `_hero.refresh_stats()`
   （`BuildState.assemble_stats()`：累积 effect + 联动）→ `BossDebuffs.modify_stats()` 叠上去 → 刷怪器 `start_wave()`。
2. **波内**（`_process`，每帧）：大招充能、给英雄和召唤单位推敌人列表、倒计时、每秒金币、每 5 秒的生命节拍、
   刷左上的金币挑战提示（可开 / 进行中 / 冷却）。英雄自动索敌开火 → `_spawn_volley()` 出弹 → 命中结算 →
   怪死发 `enemy_killed` → `_on_enemy_killed()`：击杀金币走收入结算（`BuildState.earn`）、回血、特效、大招充能。
3. **波结束** `_on_wave_finished()`：全清或计时归零 → `WAVE_CLEARED`、守关者撤退、停用 Boss Debuff、开新一轮抽卡额度，
   进入 1.5 秒的波间。波间里玩家可以点左下角「羁绊 / 装备」进大厅（暂停）或开角色面板（暂停）；不操作就自动进下一波。
4. **大厅** `lobby.gd`：付费抽卡 → 三选一（池满走替换 / 丢弃）→ 升境（集齐当前境界的全部羁绊）、联动首次生效出演出；
   装备页升级（到里程碑档触发守关者）→ 关面板（`confirmed`）→ `_on_lobby_confirmed()` 刷新按钮和属性。
5. **结束**：英雄血量归零 = `RUN_LOST`；第 30 波计时归零 = `RUN_WON`（Boss 还活着也算）。`HUD.show_result()` 出结算 + 差距诊断，R 重开。

英雄属性在开波、波结束、大厅确认时各重算一次（`hero.refresh_stats()`，召唤单位另算），每次都是 `assemble_stats()`
出一份新的 `CombatStats`——开波和大厅确认之后把 Boss Debuff 叠上去，所以 Debuff 不会残留到下一份。

### 11.3 数值管线

```
balance/data/*.yaml ─┬─ export_json.py ──▶ client/data/*.json ──▶ 客户端（事实源）
                     ├─ td_balance（loader / schemas）──▶ run_sim / wave_sim ──▶ reports/build_all.py ──▶ site/（GitHub Pages）
                     └─ tests（pytest 280）：两端同式、效果键守卫、对拍向量、胜率复现、设计意图 / 历史、报告生成器
```

改一个数值的完整回路：改 yaml → `uv run pytest` → `export_json.py` → `tools/run_headless_tests.sh` →
需要重新校准就跑 `reports/build_all.py`（标准种子 400 局 × 2 画像，约 8 分钟）→ 实机（MCP 或探针）→ 回写 GDD §14。

### 11.4 现存技术债

按「最近咬过人」的程度排：

- **HUD / 大厅 / 输入仍以代码摆控件为主**：2026-12-14 UI 轮已把布局改成锚点 / 容器（§9.7），HUD / 大厅 / 池条在宽屏
  （2340×1080）下不再错位；但 `hud.gd`（约 1450 行）和 `lobby.gd`（约 920 行）里大半控件仍是代码 `new()` 出来，
  没有独立界面场景，面板与 HUD 的遮挡关系靠 `set_status_labels_visible` / `set_lobby_open` / `_result_shown` 显式处理。
  角色面板左缘仍写 `CHAR_PANEL_LEFT`（380）对齐按钮列——按钮列宽度变了要跟着改。
- **输入已统一走 GUI（2026-12-15）**：删掉了 `GameManager._input` 手动判定与 `card_click_rects`；按下 / 松开都走控件自己的 `pressed`。
- **两个超大脚本**：`game_manager.gd`（约 1200 行）同时管状态机、输入、大招、挑战、齐射、特效生成、召唤、演出；
  `hud.gd` 同理。没有拆分的硬需求前不动，新增功能时优先往新文件放（`bond_pool_bar.gd` / `target_priority.gd` 是先例）。
- **界面没有端到端的自动化**：headless 能测锚点 / 几何相交 / 信号（`test_result_ui` / `test_ui_layout` / `test_ui_overlap` / `test_side_buttons` /
  `test_title_settings` / `test_ui_pause_polish`），但像素级叠字、遮挡、真实窗口的多宽高比渲染仍要靠探针起真实窗口 + 人眼看截图。
- **模拟器与实机的已知差**：承压 / 致死性 2026-12-14 已经对齐（模拟器改成二维场地逐拍结算，站桩 / 会躲 / 后期满配 / 后期弱构筑
  四组和 Godot 实机对上，GDD §14.18；回血机制与后段伤害倍率 2026-12-14 晚换成节拍回复 + `enemy_damage.late.mult_table`，GDD §14.19），剩下的是：**英雄的打法只有两档**（`run_sim_flags.HERO_KITE`：会躲 = 默认、站桩；读数差一个数量级，
  真人介于其间、校准按会躲所以真人大概率低于 59.8%）、金币弹承压系数是假设、新手策略会「卡池」、承伤几乎不决定生死（所以贪心选词条时只看输出——真人会不会为了生存放弃输出没验证，
  GDD §14.16）——都在 `TODO.md` 各自的小节里。
- **发布前要清的**：`addons/godot_mcp` + autoload `MCPGameBridge`；`game_manager` 里两处 `../UILayer/...` 相对路径。
