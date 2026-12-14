# gen_art — AI 批量生图工具

把 `art_prompts.yaml` 里定义的所有素材，批量调 [CogView-3-Flash](https://docs.bigmodel.cn/cn/guide/models/free/cogview-3-flash)（智谱，免费）生成图片，自动下载并按命名规范入库到 `client/src/assets/`。

> 管线设计见 [`docs/ART_PIPELINE.md`](../docs/ART_PIPELINE.md)：CogView 出草图与批量素材，Seedream 4.5 / GLM-Image 精修一致性敏感素材。

## 安装

无需手动安装依赖。脚本用 [PEP 723](https://peps.python.org/pep-0723/) 内联声明了依赖（`pyyaml`、`zhipuai`），用 `uv run` 直接运行脚本时会自动安装。

> 需要 [uv](https://docs.astral.sh/uv/)：`curl -LsSf https://astral.sh/uv/install.sh | sh`

## 配置 API Key

去 [open.bigmodel.cn](https://open.bigmodel.cn/) 注册 → 控制台生成 API Key，设为环境变量：

```bash
export ZHIPU_API_KEY="你的key"
```

## 用法

> ⚠️ 用 `uv run tools/gen_art.py ...`（直接运行脚本），**不要**写 `uv run python tools/gen_art.py`——后者不会触发 PEP 723 自动装依赖。

```bash
# 1. 预览：不调 API，只看会生成什么
uv run tools/gen_art.py dry-run
uv run tools/gen_art.py dry-run --category bonds

# 2. 生成（默认跳过已存在的文件）
uv run tools/gen_art.py gen                      # 全部
uv run tools/gen_art.py gen --category bonds     # 只生成羁绊卡面
uv run tools/gen_art.py gen --id bond_zhutian_emperor_cauldron  # 只生成一张
uv run tools/gen_art.py gen --force              # 强制覆盖已有

# 3. 精修后替换：用 Seedream/GLM-Image 精修过的图替换 CogView 草图
uv run tools/gen_art.py sync --id bond_zhutian_emperor_cauldron --ref ~/downloads/refined.png
```

## 输出

图片入库到 `client/src/assets/{category}/{filename}`，分类即目录：

```
client/src/assets/
├── bonds/        羁绊卡面（25 张）
├── debuffs/      Boss debuff 图标（17 张）
├── skills/       技能词条图标（15 张）
├── enemies/      敌人 + Boss 立绘（8 张）
├── characters/   英雄/召唤兽立绘 + 进化形态（15 张）
├── effects/      特效贴图：弹道/命中/击杀/终极演出（24 张）
├── auras/        升境法阵/境界徽章/光环（16 张）
├── enemy_states/ 敌人受击/死亡状态帧 + Boss 狂态/半身像（16 张）
├── particles/    碎屑粒子贴图（4 张）
├── ui/           血条等 UI 贴图（2 张）
└── bg/           场景背景（3 张）
```

> VFX 计划（羁绊视觉升级 + 打击感）的 66 张资源设计见 [`docs/ART_VFX_PLAN.md`](../docs/ART_VFX_PLAN.md)。
> 其中莫邪 / 剑修的 7 张进化形态已用「身份锚点」提示词重出（见下面 `gen_proc_art` 的「进化形态」）；
> 状态帧需以现有立绘为参考图、用带参考图的模型生成，CogView 直出仅作占位。

## 推荐工作流

1. **先跑一张试风格**：`gen --id hero_sword_cultivator`，看画风满不满意
2. **定风格锚图**：满意后，这张就是全项目风格参考
3. **批量出草图**：`gen --category skills`（图标类最适合 CogView 批量）
4. **精修重点素材**：把羁绊卡面/Boss 的草图拿去 Seedream 精修，再用 `sync` 替换回来

## 调整 prompt

编辑 `art_prompts.yaml`，加/改 `items`。每条只需写正文，`style_prefix` 和分类级 `style_suffix` 会自动拼接。

## 限流说明

- CogView-3-Flash 免费但有速率限制，脚本默认每次调用间隔 1 秒（`RATE_LIMIT_SEC`）
- 失败自动重试 3 次，指数退避（4s → 8s → 16s）
- 全部 145 张约需 3-5 分钟跑完

---

# gen_proc_art — 程序化美术 / 素材后处理（不调 API）

零成本处理现有素材 + 生成特效、UI、地板贴图。把生成结果直接写回 `client/src/assets/`
（会覆盖同名文件，原件在 git 历史里）。依赖由 PEP 723 头自动装（pillow / numpy）。

```bash
uv run tools/gen_proc_art.py all            # 全部七步：cutout → vfx → portraits → icons → ui → floor → cardart
uv run tools/gen_proc_art.py cutout         # 只跑一步（vfx / portraits / icons / ui / floor / cardart）
uv run tools/gen_proc_art.py ui --out /tmp/preview   # 输出到别处先看效果，不动仓库
```

跑完要让 Godot 重新导入（编辑器切到前台会自动扫；也可以命令行）：

```bash
~/Downloads/Godot.app/Contents/MacOS/Godot --headless --path client --import
```

| 步骤 | 做什么 | 产物 |
|---|---|---|
| `cutout` | 白底立绘抠图（底色洪水填充 + 水印修补 + 地线剔除）、首批小图去薄雾 / 去绿幕；7 张进化形态走绿幕抠图（见下） | `characters/` `enemies/` 原地覆盖成 256² RGBA |
| `vfx` | 光环、境界徽章、弹道、大招法阵、粒子、命中火花 | `auras/` `effects/` `particles/` |
| `portraits` | 现有 Boss 立绘裁头肩 + 徽章底，出常态 / 狂暴两张 | `enemy_states/boss_*_portrait.png` `*_enraged.png` |
| `icons` | 词条 / Debuff 图标（统一底座 + 矢量图形） | `skills/` `debuffs/` |
| `ui` | 面板 / 按钮四态 / 进度条 / 卡框九宫格、卡面压暗层、屏幕暗角 | `ui/` |
| `floor` | 1024² 无缝地板贴图：dungeon 蓝黑板岩 / arena 余烬裂缝 / heaven 紫玉金脉 | `bg/floor_*.png` |
| `cardart` | 现有 AI 卡面裁内窗（存 JPEG），按体系给大厅卡片垫底 | `bonds/art/*.jpg` |

对接的代码：九宫格样式在 `client/src/core/game_theme.gd`（贴图缺失自动退回 StyleBoxFlat），
卡面 → 体系的映射表是 `GameTheme.CARD_ART`，地板在 `client/src/scenes/floor_renderer.gd`。

注意事项：

- `cutout` 是原地覆盖：处理过的文件里写了 PNG 元数据标记，重跑会跳过；想从原件重来先 `git checkout` 那几张
- 卡面原图有 3 张没进 `CARD_ART_STEMS`（乱码英文 / 手机白边裁不干净），不要加回去
- 程序化图标是占位水平：要更好的图标走下面的 `gen_icons`
- `bg/bg_*.png` 三张整幅场景插画、`enemy_states/*_hit|_death.png` 十张状态帧还在仓库里但已不加载

### 进化形态（绿幕）

莫邪 4 张、剑修 3 张进化形态要求「还是同一个角色」。cogview-3-flash 是纯文生图，
接口没有参考图参数，靠两件事保住身份：

- 提示词写成「身份锚点」：每条把基础形态的固定长相原样写一遍，只改这一级新增的东西
  （`art_prompts.yaml` 的进化链一节）。原先写的「参考上一形态」模型看不到
- 每个形态多出几张候选，挑最像基础形态的那张。重出某一张：

  ```bash
  uv run tools/gen_art.py gen --id moxie_sevensin --force   # 直接把原图盖进 assets（记得之后跑 cutout）
  uv run tools/gen_proc_art.py cutout
  ```

  手里有挑好的图就用 `gen_art.py sync --id moxie_sevensin --ref <图>` 替换，同样要跑 `cutout`

白毛 / 白袍放白底上抠不出来（`cutout` 的「浅色低饱和」第二遍会把它们当背景吃掉），所以这 7 条的背景写的是绿幕，
入库前跑 `cutout` 走绿幕抠图（`chroma_cutout`）：按附近背景色取背景、边缘解混、去绿溢，再裁到主体外接框等比放进 256²
（模型留白忽多忽少，不裁的话游戏里个头忽大忽小）。右下角的水印块换成左侧的镜像（接缝连续，袍摆 / 火焰能延续过去）。
两处要留意：

- 绿幕抠图只认「和背景一个颜色」，角色本身是大片深绿 / 青黑的别用绿幕，否则会被抠掉。
  白魇魔两张就卡在这（深青色的身体），所以没换

---

# gen_icons — AI 图标：出候选 → 抠图质检 → 对比表 → 挑选入库

替换 `skills/` `debuffs/` 下的 35 个程序化占位图标。不要用 `gen_art.py gen --category skills` 那条老路：
它把模型原图直接写进仓库，上一批图标就是「带乱码英文的假 UI 截图」不裁不抠缩到 24px，成了噪点。

```bash
export ZHIPU_API_KEY=...                                 # 智谱开放平台（模型 cogview-3-flash，免费）
uv run tools/gen_icons.py gen --only skill_fire,debuff_regen_core   # 先试几个，每个 3 张候选
open tools/.icon_cache/sheet_01.png                       # 对比表：原图 / 纯主体 / 嵌底座 / 3 倍显示尺寸
uv run tools/gen_icons.py gen                             # 全部 35 个（缺的候选会补）
uv run tools/gen_icons.py install --all-best              # 每个取第一张过了质检的候选
uv run tools/gen_icons.py install --pick skill_fire=2     # 或指定某几个用第几张
~/Downloads/Godot.app/Contents/MacOS/Godot --headless --path client --import
```

- 候选和对比表在 `tools/.icon_cache/`（已 gitignore），不进仓库
- 自动质检只淘汰两类：没抠出东西；「撑满四边 + 占比极高 + 线条极密」的整张 UI 截图（旧的那批占比 84%–99%）。
  其余都算通过，由人看对比表挑——每张候选旁边印着 占比 / `clip`（主体占四条边的比例）/ `edges`（线条密度）
- 模型不爱留白：主体撑满画面的（`clip` ≥ 0.08）会被放大后用圆形蒙版裁掉，变成「徽章里嵌一幅画」；
  四周留白的原样缩进底座。写描述时避开「竖着的细长物体」（缩到 24px 只剩一条线）和「纯白主体」（会被当白底抠掉）
- 入库的图标带 `proc_art=ai` 标记，`gen_proc_art.py icons` 重跑不会冲掉；想回占位图就 `git checkout` 那几个文件
- 提示词取 `art_prompts.yaml` 里 skills / debuffs 每条的主体描述，风格由 `gen_icons.py` 统一拼。描述写「一个物体」：竖着的细长物（剑、箭）缩到 24px 只剩一条线，整幅场景会画进无关的东西
- 主体本身是白 / 浅色的条目（如真伤的白色光刃）在 yaml 里标 `bg: black`：黑底出图，亮度直接当 alpha；放白底上会被当背景抠空
- 报 `429 / 1309`「GLM Coding Plan 套餐已到期」是账号问题：换一把开放平台的普通 key，或续订后重跑

---

# gmcp — godot_mcp 游戏自动化工具集

驱动编辑器 godot_mcp 插件（WebSocket 6550）做游戏内交互实测：按键注入、
GDScript exec、截图、ZCode 原生 MCP 工具桥。详见 [`gmcp/README.md`](gmcp/README.md)。

```bash
python3 tools/gmcp/regression.py   # 一键交互回归（种子→吞噬→Boss→道具→大招）
```

---

# build_ui_font_subset — 界面字体子集重建

界面字体 `client/src/assets/fonts/NotoSansSC-subset.otf` 是裁过的子集。数据 / 界面文案里写了子集外的字，
运行时不报错，只是交给系统字体回退。`client/tests/test_font_coverage.gd` 会把这些字列出来；
想让它们也用同一套字体渲染，就用本脚本重建（只做超集：现有子集的字一个不丢，布局不变）。

```bash
# 全量字体不在仓库里，先下载（约 18MB）
curl -L -o /tmp/NotoSansSC-VF.ttf \
  "https://github.com/google/fonts/raw/main/ofl/notosanssc/NotoSansSC%5Bwght%5D.ttf"

uv run tools/build_ui_font_subset.py /tmp/NotoSansSC-VF.ttf --out /tmp/new.otf   # 先出一份对比
uv run tools/build_ui_font_subset.py /tmp/NotoSansSC-VF.ttf                      # 覆盖
```

---

# run_headless_tests — 客户端 headless 回归

```bash
tools/run_headless_tests.sh                      # Godot 路径取 $GODOT_BIN，否则用 ~/Downloads/Godot.app 里的
GODOT_BIN=/path/to/Godot tools/run_headless_tests.sh
```

两步：① 整工程 headless 启动 20 帧，抓脚本的解析 / 加载错误；② 逐个跑 `client/tests/test_*.gd`，
退出码和输出里的 `FAIL` / `SCRIPT ERROR` 都算失败（脚本中途出错时退出码可能仍是 0）。
每个测试有超时（`PER_TEST_TIMEOUT`，默认 150 秒），卡死会被杀掉。Python 侧另跑：`cd balance && uv run pytest -q`。

> 为什么要有 ①：`game_manager.gd` / `hud.gd` 这类脚本引用了 autoload，`-s` 模式的单测编译不到它们，
> 解析错误只在真正启动时暴露。
