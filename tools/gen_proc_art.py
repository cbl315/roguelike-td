#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = [
#     "pillow>=10.0",
#     "numpy>=1.24",
# ]
# ///
"""程序化美术生成器 + 素材后处理（零生图成本）。

为什么有这个脚本：AI 生图管线（gen_art.py / CogView-3-Flash）产出的图标、特效、光环是
噪点，第二批入库的角色没抠图（RGB，游戏里是不透明方块）。这些类型用代码画/后处理更稳：

  vfx        光环 / 境界徽章 / 弹道 t2 t3 / 大招 / 粒子 / 命中击杀爆裂  —— 覆盖 assets 对应路径
  icons      技能 15 + Boss Debuff 17 图标（矢量图形 + 统一底座；后续 AI 只需换中间的图形层）
  ui         九宫格贴图：面板 / 按钮 / 进度条 / 卡框 / 卡面压暗层
  portraits  Boss 半身像 / 狂暴像（现有 Boss 立绘裁切 + 徽章底）
  cutout     白底/黑底角色抠图 → 256² RGBA；第一批立绘清理（水印胶囊、绿幕残留）
  cardart    羁绊卡面底图（现有 25 张卡面裁内窗 → 统一卡片比例）

用法（python3 或 uv run 都行；默认写回 client/src/assets，--out DIR 重定向预览）：
  python3 tools/gen_proc_art.py all
  python3 tools/gen_proc_art.py vfx --out /tmp/preview

尺寸约定：游戏按「显示尺寸」用 _load_scaled() 加载（Lanczos 缩一次，默认最近邻过滤），
这里一律按显示尺寸的 2–3 倍出图，缩放只发生一次。所有贴图必须是正方形（加载器按正方形缩放）。
"""
from __future__ import annotations

import argparse
import math
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, PngImagePlugin

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
ASSETS = REPO_ROOT / "client" / "src" / "assets"
OUT = ASSETS


# ── 路径 ──────────────────────────────────────────────────────────────
def out_path(rel: str) -> Path:
    p = OUT / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


# PNG tEXt 块：记录本脚本对「原地覆盖」的素材做过哪一步，重跑时跳过（Godot 导入不看这个块）。
# 原地处理的步骤必须幂等：比如回春之核的提对比，每跑一次叠一次。原件在 git 历史里，要重来先 git checkout。
PROC_TAG = "proc_art"
# 原地处理的算法版本：调了 clean1 / cutout 的算法就 bump，已处理的文件会自动重跑。
PROC_VER = {"clean1": 2, "cutout": 1, "chroma": 1}


def save(im: Image.Image, rel: str, proc: str = "") -> None:
    if proc:
        info = PngImagePlugin.PngInfo()
        info.add_text(PROC_TAG, proc)
        im.save(out_path(rel), optimize=True, pnginfo=info)
    else:
        im.save(out_path(rel), optimize=True)


def processed(rel: str, proc: str) -> bool:
    """写回仓库时：该文件是否已被步骤 proc 的当前版本处理过。预览模式（--out）总是重跑。"""
    if OUT != ASSETS or not (ASSETS / rel).exists():
        return False
    with Image.open(ASSETS / rel) as im:
        return f"{proc}.{PROC_VER[proc]}" in (im.info.get(PROC_TAG) or "")


def proc_tag(proc: str) -> str:
    return f"{proc}.{PROC_VER[proc]}"


def load(rel: str) -> Image.Image:
    """读源图：预览模式下如果预览目录里已有（cutout 处理过的）版本就先用它。"""
    src = OUT / rel
    if OUT == ASSETS or not src.exists():
        src = ASSETS / rel
    return Image.open(src).convert("RGBA")


# ══════════════════════════════════════════════════════════════════════
#  抠图 / 清理
# ══════════════════════════════════════════════════════════════════════
def _border_bg(a: np.ndarray) -> np.ndarray:
    """边界 4px 的中位色 = 背景色。"""
    band = np.concatenate([
        a[:4].reshape(-1, 3), a[-4:].reshape(-1, 3),
        a[:, :4].reshape(-1, 3), a[:, -4:].reshape(-1, 3),
    ])
    return np.median(band, axis=0)


def _near_mask(rgb: np.ndarray, bg: np.ndarray, tol: float, light_neutral: bool) -> np.ndarray:
    dist = np.sqrt(((rgb.astype(np.float32) - bg) ** 2).sum(axis=2))
    near = dist < tol
    if light_neutral:
        mx = rgb.max(axis=2)
        mn = rgb.min(axis=2)
        near |= (mn > 105) & ((mx - mn) < 34)
    return near


def _flood(near: np.ndarray, seed: np.ndarray | None = None) -> np.ndarray:
    """从边界（或给定种子）出发，在 near 内做 4 邻域洪泛。"""
    h, w = near.shape
    seen = np.zeros((h, w), bool)
    q: deque = deque()
    if seed is not None:
        ys, xs = np.nonzero(seed)
        for y, x in zip(ys.tolist(), xs.tolist()):
            seen[y, x] = True
            q.append((y, x))
    else:
        for x in range(w):
            for y in (0, h - 1):
                if near[y, x]:
                    seen[y, x] = True
                    q.append((y, x))
        for y in range(h):
            for x in (0, w - 1):
                if near[y, x]:
                    seen[y, x] = True
                    q.append((y, x))
    while q:
        y, x = q.popleft()
        if y > 0 and near[y - 1, x] and not seen[y - 1, x]:
            seen[y - 1, x] = True
            q.append((y - 1, x))
        if y < h - 1 and near[y + 1, x] and not seen[y + 1, x]:
            seen[y + 1, x] = True
            q.append((y + 1, x))
        if x > 0 and near[y, x - 1] and not seen[y, x - 1]:
            seen[y, x - 1] = True
            q.append((y, x - 1))
        if x < w - 1 and near[y, x + 1] and not seen[y, x + 1]:
            seen[y, x + 1] = True
            q.append((y, x + 1))
    return seen


def _dilate(m: np.ndarray) -> np.ndarray:
    o = m.copy()
    o[1:, :] |= m[:-1, :]
    o[:-1, :] |= m[1:, :]
    o[:, 1:] |= m[:, :-1]
    o[:, :-1] |= m[:, 1:]
    return o


def _bg_mask(rgb: np.ndarray, tol: float = 42.0) -> np.ndarray:
    """背景连通域（含脚下的浅色台座/阴影）。半分辨率洪泛，再回原分辨率精修边界。"""
    h, w = rgb.shape[:2]
    sc = 512.0 / max(h, w)
    small = np.asarray(
        Image.fromarray(rgb).resize((max(1, int(w * sc)), max(1, int(h * sc))), Image.BILINEAR)
    )
    bg = _border_bg(small)
    m = _flood(_near_mask(small, bg, tol, False))
    # 第二遍：只放开「浅色低饱和」（台座 / 阴影是灰白渐变，主体靠描边隔开）
    m = _flood(_near_mask(small, bg, tol, True), m)
    big = np.asarray(Image.fromarray(m.astype(np.uint8) * 255).resize((w, h), Image.NEAREST)) > 127
    near = _near_mask(rgb, _border_bg(rgb), tol, True)
    for _ in range(4):
        big = _dilate(big) & near
    return big


def resize_premul(im: Image.Image, size: int) -> Image.Image:
    """预乘 alpha 缩放：避免透明边把白色/黑色掺进主体边缘。"""
    return im.convert("RGBa").resize((size, size), Image.LANCZOS).convert("RGBA")


def _vshift(m: np.ndarray, dy: int) -> np.ndarray:
    """沿 y 平移 dy 行，越界补 False。"""
    out = np.zeros_like(m)
    if dy > 0:
        out[dy:] = m[:-dy]
    elif dy < 0:
        out[:dy] = m[-dy:]
    return out


def _vopen(m: np.ndarray, k: int) -> np.ndarray:
    """竖向开运算：去掉高度不足 2k+1 的横向细条（地线 / 投影），腿这类竖向结构不受影响。"""
    e = m.copy()
    for dy in range(-k, k + 1):
        if dy:
            e &= _vshift(m, dy)
    o = np.zeros_like(m)
    for dy in range(-k, k + 1):
        o |= _vshift(e, dy)
    return o


def cutout(im: Image.Image, size: int = 256) -> Image.Image:
    """纯色/渐变浅色背景立绘 → 透明 PNG。

    源图是 gen_art.py 的产物，固定带两样脏东西（见其 remove_watermark）：
      ① 右下角 (0.78–1.0, 0.90–1.0) 被水印修补涂成了取色补丁 → 抠图前先填成背景色；
      ② 底部一条横贯全图的灰色地线 / 投影 → 只在底部 8% 做竖向开运算去掉。
    然后开运算去文字碎屑、内缩去白边。
    """
    src = im.convert("RGB")
    rgb = np.asarray(src).copy()
    h, w = rgb.shape[:2]
    bgc = _border_bg(rgb).astype(np.uint8)
    px0, py0 = int(w * 0.775), int(h * 0.895)
    rgb[py0:, px0:] = bgc                                # ① 水印补丁先填成背景色
    fg = ~_bg_mask(rgb)
    # 补丁是「左侧一列取色后横向涂抹」：左邻是主体时补丁其实是主体的延伸（小蛰龙的尾巴）。
    # 只在边界列连续 25 行以上都是主体的地方把补丁区还回去（细碎的火苗/尾巴尖不还，免得拉成长条）。
    bnd = fg[:, px0 - 8:px0 - 3].mean(axis=1) > 0.5
    tall = bnd.copy()
    for dy in range(-12, 13):
        if dy:
            tall &= _vshift(bnd, dy)
    rows = np.nonzero(tall)[0]
    rows = rows[rows >= py0 - 12]
    if rows.size:
        fg[rows, px0:] = True                             # 只还「高结构」所在的行，行间不补
    cut = int(h * 0.92)
    fg[cut:] = _vopen(fg, k=12)[cut:]                      # ② 地线 / 投影
    fgi = Image.fromarray(fg.astype(np.uint8) * 255)
    fgi = fgi.filter(ImageFilter.MinFilter(7)).filter(ImageFilter.MaxFilter(7))   # 开运算：去细碎笔画
    fgi = fgi.filter(ImageFilter.MinFilter(7))                                     # 内缩 3px：去白边
    alpha = fgi.filter(ImageFilter.GaussianBlur(1.5))
    out = im.convert("RGBA")
    out.putalpha(alpha)
    return resize_premul(out, size)


PILL_RECT = (0.815, 0.918, 0.995, 1.0)    # gen_art.py 早期小框水印修补的位置（比例坐标，实测 256² 图 x 208–254 / y 235–254）


def _blank_pill(a: np.ndarray) -> np.ndarray:
    """第一批立绘右下角的水印修补块（灰色胶囊）。

    它和脚下的半透明投影连成一块，按连通块删不掉；位置是固定的，直接整块清透明，
    边缘羽化，免得在投影上切出硬缺口。
    """
    h, w = a.shape[:2]
    x0, y0, x1, y1 = (int(v * s) for v, s in zip(PILL_RECT, (w, h, w, h)))
    keep = np.full((h, w), 255, np.uint8)
    keep[y0:y1, x0:x1] = 0
    keep = np.asarray(Image.fromarray(keep).filter(ImageFilter.GaussianBlur(1.2))).astype(np.int32)
    a[..., 3] = (a[..., 3] * keep) // 255          # keep 必须升到 int32：int16×uint8 仍得 int16，255×255 会溢出成负数
    return a


def _drop_small(a: np.ndarray, min_frac: float) -> np.ndarray:
    """删掉面积小于 min_frac 的小连通块（文字碎屑 / 角落的白斑）。"""
    solid = a[..., 3] > 40
    h, w = solid.shape
    seen = np.zeros_like(solid)
    for sy in range(h):
        for sx in range(w):
            if not solid[sy, sx] or seen[sy, sx]:
                continue
            comp = []
            q = deque([(sy, sx)])
            seen[sy, sx] = True
            while q:
                y, x = q.popleft()
                comp.append((y, x))
                for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                    if 0 <= ny < h and 0 <= nx < w and solid[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        q.append((ny, nx))
            if len(comp) < h * w * min_frac:
                for y, x in comp:
                    a[y, x, 3] = 0
    return a


def clean_batch1(rel: str, green=None, boost: float = 1.0) -> None:
    """第一批立绘（已带 alpha）清理：背景薄雾、水印胶囊、绿幕残留、发虚的 Boss 提对比。

    green=((y 起止比例), G 下限)：只在给定高度范围内删「绿主导」像素，保护角色身上的绿色。
    """
    if processed(rel, "clean1"):
        return False
    a = np.asarray(load(rel)).astype(np.int16).copy()
    h, w = a.shape[:2]
    a[a[..., 3] < 12, 3] = 0            # 早期抠图在背景留了 alpha 1–11 的薄雾
    a = _blank_pill(a)
    # 脚下横贯的细地线（莫邪底下那条）：同 cutout，只在底部 8% 做竖向开运算
    cut = int(h * 0.92)
    fg = a[cut:, :, 3] > 40
    a[cut:, :, 3] = np.where(_vopen(fg, k=3), a[cut:, :, 3], 0)
    if green:
        (ya, yb), gmin = green
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        m = (g > r + 20) & (g > b + 30) & (g > gmin)
        m[:int(h * ya)] = False
        m[int(h * yb):] = False
        a[m, 3] = 0
    if boost != 1.0:
        rgb = a[..., :3].astype(np.float32) / 255.0
        grey = rgb.mean(axis=2, keepdims=True)
        rgb = np.clip(grey + (rgb - grey) * boost, 0.0, 1.0)           # 提饱和（过冲的负数要先夹掉：负数开幂 = NaN → 黑点）
        rgb = rgb ** (1.0 / boost)                                     # gamma < 1：把发虚的暗部提上来
        a[..., :3] = np.clip(rgb * 255.0, 0, 255)
        a[..., 3] = np.clip(a[..., 3] * (1.0 + (boost - 1.0) * 0.9), 0, 255)
    save(Image.fromarray(a.astype(np.uint8)), rel, proc_tag("clean1"))
    return True


# 白底/黑底 RGB 立绘 → 抠图（文件名 → 是否绿幕）
# 白魇魔两张没换：候选里它的深青身体和绿幕撞色，抠出来是空的
CUTOUT_CHARS = [
    "baiyanmeng_awakened", "baiyanmeng_perfect",
    "summon_dragonlet", "summon_flower_king", "summon_wind_binder",
]

# 绿幕 RGB 立绘 → 抠图 → 再放大的倍数（进化形态，白毛 / 白袍放白底上抠不出来，见 chroma_cutout）。
# 倍数按「和基础形态在游戏里个头相当」逐张看出来的：候选是整身带飞剑的，不放大就比基础形态小一圈
FORM_CHARS = {
    "moxie_sixtail_evil": 1.0, "moxie_ninetail_fire": 1.0, "moxie_sevensin": 1.0, "moxie_zidi_purple": 1.0,
    "hero_sword_cultivator_v2": 1.2, "hero_sword_cultivator_v3": 1.0, "hero_banmo_form": 1.0,
}


def cmd_cutout() -> None:
    for name in CUTOUT_CHARS:
        rel = f"characters/{name}.png"
        if OUT != ASSETS:
            save(cutout(Image.open(ASSETS / rel)), rel)
        elif processed(rel, "cutout"):
            print(f"  = {rel}（已处理，跳过）")
        else:
            save(cutout(Image.open(ASSETS / rel)), rel, proc_tag("cutout"))
            print(f"  ✓ {rel}")
    for name, zoom in FORM_CHARS.items():
        rel = f"characters/{name}.png"
        if processed(rel, "chroma"):
            print(f"  = {rel}（已处理，跳过）")
        else:
            save(chroma_cutout(Image.open(ASSETS / rel), zoom=zoom), rel, proc_tag("chroma"))
            print(f"  ✓ {rel}（绿幕抠图）")
    # 第一批（已带 alpha）清理。clean() 返回是否真的处理了——跳过的不打 ✓
    def clean(rel: str, note: str = "去薄雾 + 水印残留", **kw) -> None:
        if clean_batch1(rel, **kw):
            print(f"  ✓ {rel}（{note}）")
        else:
            print(f"  = {rel}（已处理，跳过）")

    for rel in ["characters/hero_sword_cultivator.png", "characters/summon_moxie.png",
                "enemies/enemy_runner.png", "enemies/enemy_shaman.png", "enemies/enemy_frost_wraith.png",
                "enemies/boss_blind_eye.png", "enemies/boss_immortal_body.png"]:
        clean(rel)
    # 喽啰：脚下的深绿地影（G 很低，且不能碰黄绿色的眼睛 → 只在底部 20% 删）
    clean("enemies/enemy_grunt.png", "去薄雾 + 水印残留 + 绿幕地影", green=((0.80, 1.0), 55))
    # 蛮兵：双臂圈住的浅绿幕布（全身范围都安全——它是红皮，没有绿色）
    clean("enemies/enemy_brute.png", "去薄雾 + 水印残留 + 绿幕残留", green=((0.0, 1.0), 120))
    clean("enemies/boss_regen_core.png", "去薄雾 + 水印残留 + 提对比", boost=1.5)
    # 白魇魔（第一批，黑底 RGB）：黑底抠图 → 去文字碎屑 → 底部白烟往下淡出
    rel = "characters/summon_baiyanmeng.png"
    if processed(rel, "cutout"):
        print(f"  = {rel}（已处理，跳过）")
    else:
        im = Image.open(ASSETS / rel)
        if "A" not in im.getbands():
            save(cutout_baiyanmeng(im), rel, proc_tag("cutout"))
            print(f"  ✓ {rel}（黑底抠图）")


def cutout_baiyanmeng(im: Image.Image) -> Image.Image:
    """原图下半是一团青白色魂烟，被画框硬切——四边做淡出，让它像虚影散开而不是贴了个方块。"""
    a = _drop_small(np.asarray(cutout(im, 256)).astype(np.int16).copy(), 0.015)
    h, w = a.shape[:2]
    ys = (np.arange(h) + 0.5) / h
    xs = (np.arange(w) + 0.5) / w
    fade_y = np.clip((0.93 - ys) / (0.93 - 0.72), 0.0, 1.0)      # 底部：72% → 93% 淡出到 0
    fade_y = np.minimum(fade_y, np.clip((ys - 0.04) / 0.08, 0.0, 1.0))   # 顶部 4%–12% 淡入
    fade_x = np.clip((xs - 0.02) / 0.14, 0.0, 1.0) * np.clip((0.98 - xs) / 0.14, 0.0, 1.0)
    a[..., 3] = (a[..., 3] * fade_y[:, None] * fade_x[None, :]).astype(np.int16)
    return Image.fromarray(a.astype(np.uint8))


def _big_components(mask: np.ndarray, min_px: int) -> np.ndarray:
    """mask 里面积 ≥ min_px 的连通块（4 邻域）。"""
    keep = np.zeros_like(mask)
    seen = np.zeros_like(mask)
    while True:
        rest = mask & ~seen
        ys, xs = np.nonzero(rest)
        if ys.size == 0:
            return keep
        seed = np.zeros_like(mask)
        seed[ys[0], xs[0]] = True
        comp = _flood(mask, seed)
        seen |= comp
        if comp.sum() >= min_px:
            keep |= comp


def _bg_color_near(bg: np.ndarray, rgb: np.ndarray, k: int = 41):
    """只拿背景像素做盒式均值：每个像素附近的背景色 loc，以及窗口里背景的占比 wb。

    主体深处附近没有背景像素，loc 在那里没有意义——只在背景边缘带内用。
    """
    fbg = bg.astype(np.float32)
    wb = _box(_box(fbg, k, 0), k, 1)
    loc = np.stack([_box(_box(fbg * rgb[..., c], k, 0), k, 1) / np.maximum(wb, 1e-3) for c in range(3)], axis=2)
    return loc, wb


def chroma_cutout(im: Image.Image, size: int = 256, zoom: float = 1.0) -> Image.Image:
    """绿幕立绘（进化形态）→ 透明 PNG。

    白毛 / 白袍放白底上抠不出来（cutout 的「浅色低饱和」第二遍会把它们当背景吃掉），所以进化形态一律绿幕出图。
    模型画的绿幕不是纯色：偏暗、带渐变和暗角，中间常常发青黑，只按「绿主导度」取不全——背景是从边界出发、
    沿「和附近背景色相近」的像素一路长出来的，长不到的圈内背景（剑阵、火焰圈住的）按「背景色板」补上，
    边缘按附近背景色解混。
    最后裁到主体外接框、取正方形等比放进 size²：模型留白忽多忽少，不裁的话游戏里个头忽大忽小。
    zoom > 1 再放大主体（外围的火焰会被画框切掉）。
    """
    rgb = np.asarray(im.convert("RGB")).astype(np.float32)
    h, w = rgb.shape[:2]
    s = rgb[..., 1] - np.maximum(rgb[..., 0], rgb[..., 2])     # 绿主导度：白 / 黑 / 灰 / 青的 s ≈ 0
    # ① 背景：1/4 分辨率从四边往里长（每步先估附近背景色，再并入颜色相近 / 强绿主导的邻像素），回原分辨率精修
    sc = 256.0 / max(h, w)
    sw, sh = max(1, int(w * sc)), max(1, int(h * sc))
    sm = np.asarray(Image.fromarray(rgb.astype(np.uint8)).resize((sw, sh), Image.BOX)).astype(np.float32)
    ss = sm[..., 1] - np.maximum(sm[..., 0], sm[..., 2])
    bg = np.zeros((sh, sw), bool)
    bg[0, :] = bg[-1, :] = bg[:, 0] = bg[:, -1] = True
    for _ in range(400):                                       # 256 宽的图，背景最宽也就 256 步
        loc, wb = _bg_color_near(bg, sm)
        d = np.abs(sm - loc).max(axis=2)
        grow = _dilate(bg) & ((d < 26) | (ss > 60)) & (wb > 0.05)
        if not (grow & ~bg).any():
            break
        bg = grow
    # 被剑阵 / 火焰圈住的背景长不到：颜色落在「背景色板」里、面积够大的块也算背景。色板只收偏绿 / 偏青的中暗色——
    # 背景上的浅色光斑不能进色板，否则白袍会被当成背景吃掉
    qb = (sm // 16).astype(np.int32)
    codes, inv = np.unique(((qb[..., 0] << 8) | (qb[..., 1] << 4) | qb[..., 2])[bg], return_inverse=True)
    cnt = np.bincount(inv)
    pal = np.stack([np.bincount(inv, weights=sm[..., c][bg]) / cnt for c in range(3)], axis=1)
    pal = pal[(pal[:, 1] > pal[:, 0] + 12) & (pal.max(axis=1) < 200)]
    like = np.zeros((sh, sw), bool)
    if len(pal):
        for y0 in range(0, sh, 16):
            part = sm[y0:y0 + 16]
            like[y0:y0 + 16] = (np.abs(part.reshape(-1, 1, 3) - pal[None]).max(axis=2).min(axis=1) < 22).reshape(part.shape[:2])
        like &= ~bg
        like = np.asarray(Image.fromarray(like.astype(np.uint8) * 255).filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))) > 127
        bg |= _big_components(like, 80)
    bg = np.asarray(Image.fromarray(bg.astype(np.uint8)).resize((w, h), Image.NEAREST)) > 0
    loc, _wb = _bg_color_near(bg, rgb)
    d = np.abs(rgb - loc).max(axis=2)
    for _ in range(6):
        bg = _dilate(bg) & ((d < 26) | (s > 60))
    # ② 边缘 6px 带：按「离附近背景色多远」定 alpha，再把背景色解混掉
    band = bg.copy()
    for _ in range(6):
        band = _dilate(band)
    band &= ~bg
    a = np.ones((h, w), np.float32)
    a[bg] = 0.0
    a[band] = np.clip((d - 10.0) / 24.0, 0.0, 1.0)[band]
    # 水印补丁（gen_art.remove_watermark 把右下角涂成了左侧取色的横涂抹）：紧挨补丁左边是主体的那些行，
    # 换成左侧等宽区域的镜像——接缝处颜色连续，袍摆 / 火焰能自然延续过去；左边是背景的行就是背景
    px0, py0 = int(w * 0.775), int(h * 0.895)
    subj = (a[py0:, px0 - 6:px0] > 0.5).any(axis=1)
    a[py0:, px0:] = np.where(subj[:, None], a[py0:, 2 * px0 - w:px0][:, ::-1], 0.0)
    rgb[py0:, px0:] = np.where(subj[:, None, None], rgb[py0:, 2 * px0 - w:px0][:, ::-1], rgb[py0:, px0:])
    # 补丁上方是背景的那些列，顶端 24px 渐隐；补丁里是背景的那些列，上方 24px 也渐隐——
    # 不然镜像出来、或者伸进补丁的剑尖 / 火焰被截断的地方，都是一条硬边
    ramp = np.clip((np.arange(py0, h) - py0) / 24.0, 0.0, 1.0)[:, None]
    a[py0:, px0:] = np.where((a[py0 - 1, px0:] < 0.5)[None, :], a[py0:, px0:] * ramp, a[py0:, px0:])
    up = np.clip((py0 - np.arange(py0 - 24, py0)) / 24.0, 0.0, 1.0)[:, None]
    a[py0 - 24:py0, px0:] = np.where((a[py0, px0:] < 0.5)[None, :], a[py0 - 24:py0, px0:] * up, a[py0 - 24:py0, px0:])
    aa = np.clip(a, 0.02, 1.0)                                 # 解混：C = αF + (1 - α)B
    for c in range(3):
        rgb[..., c] = np.where(band, (rgb[..., c] - (1.0 - aa) * loc[..., c]) / aa, rgb[..., c])
    rgb = np.clip(rgb, 0.0, 255.0)
    # 去绿溢：被绿幕反光染绿的白色（白毛 / 白袍），G 压到不超过 max(R, B)
    rgb[..., 1] = np.minimum(rgb[..., 1], np.maximum(rgb[..., 0], rgb[..., 2]))
    # ③ 脚下的投影：同 cutout，只在底部 8% 做竖向开运算
    solid = a > 0.2
    cut = int(h * 0.92)
    solid[cut:] = _vopen(solid[cut:], k=12)
    a[cut:] = np.where(solid[cut:], a[cut:], 0.0)
    arr = np.asarray(resize_premul(Image.fromarray(np.dstack([rgb, a * 255.0]).astype(np.uint8)), size)).astype(np.int16).copy()
    arr = _drop_small(arr, 0.004)
    al = Image.fromarray(arr[..., 3].astype(np.uint8)).filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(0.7))
    arr[..., 3] = np.asarray(al)
    # ④ 裁到主体外接框（留 3% 边），取正方形；画框不够大就垫一圈再裁
    src = Image.fromarray(arr.astype(np.uint8))
    bb = src.getchannel("A").point(lambda v: 255 if v > 48 else 0).getbbox()
    if bb:
        cx, cy = (bb[0] + bb[2]) / 2.0, (bb[1] + bb[3]) / 2.0
        side = max(bb[2] - bb[0], bb[3] - bb[1]) * 1.03 / zoom
        o = size                                        # 垫一圈：外接框比画框大时不切掉主体
        canvas = Image.new("RGBA", (size * 2, size * 2))
        canvas.paste(src, (o, o))
        src = canvas.crop((int(o + cx - side / 2), int(o + cy - side / 2), int(o + cx + side / 2), int(o + cy + side / 2)))
        return resize_premul(src, size)
    return src


# ══════════════════════════════════════════════════════════════════════
#  合成基元（浮点 RGBA，直通 alpha）
# ══════════════════════════════════════════════════════════════════════
TAU = math.tau


def _grid(n: int):
    """归一化坐标：x 向右、y 向下，范围 (-1, 1)。"""
    t = (np.arange(n) + 0.5) / n * 2.0 - 1.0
    return np.meshgrid(t, t)


def _bump(d, center, width):
    """钟形剖面：环 / 线条。"""
    return np.exp(-((d - center) / width) ** 2)


def _step(e0, e1, x):
    """平滑阶跃：x < e0 → 0，x > e1 → 1。"""
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _seg(ang, count, width, phase: float = 0.0):
    """把圆周等分 count 段，每段中心（+phase）亮、两侧暗——刻度 / 符文 / 方位珠。"""
    ph = ((ang + math.pi) / TAU * count + phase) % 1.0
    return np.maximum(_bump(ph, 0.0, width), _bump(ph, 1.0, width))


def _col(rgb) -> np.ndarray:
    return np.array(rgb, dtype=np.float64) / 255.0


def _layer(mask, rgb, gain=None):
    """mask × 颜色 → RGBA 图层；gain 是逐像素明暗系数。"""
    m = np.clip(np.asarray(mask, dtype=np.float64), 0.0, 1.0)
    c = np.asarray(rgb, dtype=np.float64)
    if c.max() > 1.0:                       # 传 0–255 的颜色元组也行，自动归一化
        c = c / 255.0
    c = np.broadcast_to(c, m.shape + (3,))
    L = np.zeros(m.shape + (4,))
    L[..., :3] = c if gain is None else c * gain[..., None]
    L[..., 3] = m
    return L


def _over(dst, src):
    """正常混合（src 压在 dst 上）。"""
    sa, da = src[..., 3:4], dst[..., 3:4]
    oa = sa + da * (1.0 - sa)
    out = np.zeros_like(dst)
    out[..., :3] = np.where(oa > 1e-6, (src[..., :3] * sa + dst[..., :3] * da * (1.0 - sa)) / np.maximum(oa, 1e-6), 0.0)
    out[..., 3:4] = oa
    return out


def _add(dst, src):
    """发光叠加（预乘相加）——光环 / 弹道这类「光」。"""
    da, sa = dst[..., 3:4], src[..., 3:4]
    oa = np.clip(da + sa, 0.0, 1.0)
    out = np.zeros_like(dst)
    out[..., :3] = (dst[..., :3] * da + src[..., :3] * sa) / np.maximum(oa, 1e-6)
    out[..., 3:4] = oa
    return out


def _img(L) -> Image.Image:
    return Image.fromarray((np.clip(L, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8))


def _box(a: np.ndarray, k: int, axis: int) -> np.ndarray:
    """沿 axis 的盒式均值（边缘复制填充），累加和实现。"""
    pad = k // 2
    ap = np.pad(a, [(pad, pad) if axis == 0 else (0, 0), (pad, pad) if axis == 1 else (0, 0)], mode="edge")
    c = np.cumsum(ap, axis=axis)
    z = list(c.shape)
    z[axis] = 1
    c = np.concatenate([np.zeros(z), c], axis=axis)
    n = a.shape[axis]
    def win(i: int):
        return tuple(slice(i, i + n) if j == axis else slice(None) for j in range(2))
    return (c[win(k)] - c[win(0)]) / k


def _blur(mask, radius: float):
    """浮点掩码高斯模糊（不依赖 scipy）：三次盒式滤波 ≈ 高斯，窗口 k ≈ 2σ。"""
    k = max(1, int(round(radius * 2.0)) | 1)
    m = np.clip(np.asarray(mask, dtype=np.float64), 0.0, 1.0)
    for _ in range(3):
        m = _box(_box(m, k, 0), k, 1)
    return m


def _U(p, s: float):
    """单位坐标 (-1..1) → s×s 画布像素。"""
    return ((p[0] + 1.0) * 0.5 * s, (p[1] + 1.0) * 0.5 * s)


def _shape(n: int, draw, ss: int = 4):
    """矢量形状 → 掩码。draw(d, s) 在 (n·ss)² 画布上画白色图形，抗锯齿靠超采样。"""
    s = n * ss
    im = Image.new("L", (s, s), 0)
    draw(ImageDraw.Draw(im), s)
    return np.asarray(im.resize((n, n), Image.LANCZOS), dtype=np.float64) / 255.0


def _ngon_pts(k: int, r: float, rot: float = -math.pi / 2):
    return [(math.cos(rot + TAU * i / k) * r, math.sin(rot + TAU * i / k) * r) for i in range(k)]


def _star_pts(k: int, r_out: float, r_in: float, rot: float = -math.pi / 2):
    return [(math.cos(rot + math.pi * i / k) * (r_out if i % 2 == 0 else r_in),
             math.sin(rot + math.pi * i / k) * (r_out if i % 2 == 0 else r_in)) for i in range(k * 2)]


def _ellipse_pts(a: float, b: float, rot: float, n: int = 96):
    pts = []
    for i in range(n + 1):
        t = TAU * i / n
        px, py = a * math.cos(t), b * math.sin(t)
        pts.append((px * math.cos(rot) - py * math.sin(rot), px * math.sin(rot) + py * math.cos(rot)))
    return pts


# 体系色：与 hud/bond_pool_bar.gd 的 GROUP_COLORS 对齐
PATH_TINTS = {
    "zhutian": (255, 199, 89), "xingchenbian": (102, 166, 255), "chongmei": (204, 115, 242),
    "doupo": (255, 128, 77), "generic": (140, 179, 153),
}
NEUTRAL = (236, 240, 255)


def _lite(rgb, k: float = 0.45):
    """往白色方向提亮——深色底上的光用它，纯体系色偏闷。"""
    return _col(rgb) + (1.0 - _col(rgb)) * k


# ── 光环 / 法阵 / 徽章 ────────────────────────────────────────────────
def _foot_ring(tier: int, n: int, rx: float, ry: float, cy: float) -> Image.Image:
    """脚下光环（俯视椭圆）：tier 越高环越多、符文刻度越密。中性色，运行时按体系染色。"""
    x, y = _grid(n)
    e = np.sqrt((x / rx) ** 2 + ((y - cy) / ry) ** 2)
    ang = np.arctan2((y - cy) / ry, x / rx)
    tint = _col(NEUTRAL)
    L = _layer(0.30 * np.clip(1.0 - e, 0.0, 1.0) ** 1.6, tint)        # 地面柔光
    rings = [0.90, 0.70, 0.50][:tier]
    for r0 in rings:
        L = _add(L, _layer(_bump(e, r0, 0.014), tint))
    nt = (8, 12, 16)[tier - 1]
    L = _add(L, _layer(_seg(ang, nt, 0.10) * _bump(e, rings[-1] - 0.10, 0.045), tint))
    if tier == 3:                                                      # 外圈细虚线
        L = _add(L, _layer(_seg(ang, 32, 0.22) * _bump(e, 0.98, 0.010) * 0.7, tint))
    return _img(L)


def _magic_circle(pid: str, n: int):
    """升境法阵：双环 + 36 刻度 + 方位珠 + 体系纹样。"""
    x, y = _grid(n)
    r = np.hypot(x, y)
    ang = np.arctan2(y, x)
    base, tint = _col(PATH_TINTS[pid]), _lite(PATH_TINTS[pid])
    L = _layer(0.30 * np.clip(1.0 - r, 0.0, 1.0) ** 2.2, base)
    for r0, w, a in ((0.95, 0.010, 1.0), (0.90, 0.005, 0.65), (0.62, 0.009, 0.90), (0.55, 0.005, 0.55)):
        L = _add(L, _layer(a * _bump(r, r0, w), tint))
    L = _add(L, _layer(_seg(ang, 36, 0.10) * _bump(r, 0.845, 0.040), tint))
    L = _add(L, _layer(_seg(ang, 8, 0.06) * _bump(r, 0.90, 0.028), tint))

    def draw(d: ImageDraw.ImageDraw, s: int) -> None:
        lw = max(1, s // 110)
        if pid == "zhutian":            # 八芒星（两个正八边形交错）：帝王威压
            for rot in (0.0, math.pi / 8):
                d.polygon([_U(p, s) for p in _ngon_pts(8, 0.50, rot)], outline=255, width=lw)
        elif pid == "xingchenbian":     # 三条轨道 + 六颗星
            for rot in (0.0, math.pi / 3, 2 * math.pi / 3):
                d.line([_U(p, s) for p in _ellipse_pts(0.50, 0.15, rot)], fill=255, width=lw, joint="curve")
            for p in _ngon_pts(6, 0.40, -math.pi / 2):
                d.ellipse([_U((p[0] - 0.05, p[1] - 0.05), s), _U((p[0] + 0.05, p[1] + 0.05), s)], fill=255)
        elif pid == "chongmei":         # 三环相扣（魂契）+ 三道兽爪弧
            for cx, cy in ((0.0, -0.20), (-0.17, 0.10), (0.17, 0.10)):
                d.ellipse([_U((cx - 0.31, cy - 0.31), s), _U((cx + 0.31, cy + 0.31), s)], outline=255, width=lw)
            for k in range(3):           # 三道爪痕：大圆的三段弧
                d.arc([_U((-0.46, -0.46), s), _U((0.46, 0.46), s)], start=20 + k * 22, end=95 + k * 22, fill=255, width=lw)
        elif pid == "doupo":            # 十二瓣莲焰
            for k in range(12):
                a = TAU * k / 12
                tip = (math.cos(a) * 0.82, math.sin(a) * 0.82)
                l = (math.cos(a - 0.17) * 0.64, math.sin(a - 0.17) * 0.64)
                rr = (math.cos(a + 0.17) * 0.64, math.sin(a + 0.17) * 0.64)
                d.polygon([_U(tip, s), _U(l, s), _U((0.0, 0.0), s), _U(rr, s)], fill=255)
        else:                           # generic：六边形 + 六芒星
            d.polygon([_U(p, s) for p in _ngon_pts(6, 0.50, 0.0)], outline=255, width=lw)
            for rot in (0.0, math.pi / 3):
                d.line([_U(p, s) for p in _ngon_pts(3, 0.44, rot) + [_ngon_pts(3, 0.44, rot)[0]]], fill=255, width=lw)

    m = _shape(n, draw)
    L = _add(L, _layer(_blur(m, n * 0.010) * 0.7, base))
    L = _add(L, _layer(m * 0.95, tint))
    return L


BADGE_PAL = {   # tier: (面, 暗, 亮, 宝石)
    1: ((126, 132, 146), (62, 66, 78), (178, 184, 198), None),
    2: ((176, 188, 208), (88, 98, 120), (238, 244, 254), None),
    3: ((238, 178, 70), (124, 76, 16), (255, 232, 150), None),
    4: ((244, 190, 80), (116, 70, 14), (255, 240, 172), (110, 226, 255)),
}


def _badge(tier: int, n: int = 128) -> Image.Image:
    """境界徽章：石 → 银 → 金 → 鎏金镶宝。"""
    base, dark, lite, gem = BADGE_PAL[tier]
    rim = _shape(n, lambda d, s: (
        d.polygon([_U((math.cos(TAU * i / 96) * (0.94 + 0.05 * math.cos(12 * TAU * i / 96)),
                       math.sin(TAU * i / 96) * (0.94 + 0.05 * math.cos(12 * TAU * i / 96))), s) for i in range(96)], fill=255),
        d.ellipse([_U((-0.80, -0.80), s), _U((0.80, 0.80), s)], fill=0)))
    face = _shape(n, lambda d, s: d.ellipse([_U((-0.80, -0.80), s), _U((0.80, 0.80), s)], fill=255))
    ring = _shape(n, lambda d, s: (d.ellipse([_U((-0.62, -0.62), s), _U((0.62, 0.62), s)], fill=255),
                                   d.ellipse([_U((-0.57, -0.57), s), _U((0.57, 0.57), s)], fill=0)))
    emb = _shape(n, lambda d, s: d.polygon(
        [_U(p, s) for p in (_star_pts(5, 0.50, 0.21) if tier >= 3 else _ngon_pts(4, 0.46))], fill=255))
    x, y = _grid(n)
    r = np.hypot(x, y)
    light = x * 0.6 + y * 0.8                                   # 左上亮、右下暗
    L = _layer(rim, dark)
    L = _over(L, _layer(rim * (1.0 - _step(-0.3, 0.5, light)), lite))
    L = _over(L, _layer(face, base, 1.10 - 0.22 * (y + 1.0) / 2.0))
    L = _over(L, _layer(face * (1.0 - _step(-0.2, 0.8, light)) * 0.45, lite))
    L = _over(L, _layer(ring, dark))
    L = _over(L, _layer(_blur(emb, n * 0.012) * 0.9, dark))
    L = _over(L, _layer(emb, lite if tier >= 3 else base, 1.06 - 0.18 * (y + 1.0) / 2.0))
    if gem:
        g = _shape(n, lambda d, s: d.ellipse([_U((-0.15, -0.15), s), _U((0.15, 0.15), s)], fill=255))
        L = _over(L, _layer(g, gem))
        L = _over(L, _layer(g * _step(0.1, 0.9, -(x * 0.5 + y * 0.8)) * 0.8, (255, 255, 255)))
    if tier >= 3:                                               # 金徽外发光
        L = _add(L, _layer(_bump(r, 1.02, 0.05) * (0.35 if tier == 3 else 0.55), lite))
    return _img(L)


def _devour_ring(n: int = 192) -> Image.Image:
    """吞噬进度环：四分之三暗、四分之一亮（静态示意，实际进度由 HUD 文字给出）。"""
    x, y = _grid(n)
    r = np.hypot(x, y)
    ang = np.arctan2(y, x)                                      # (-π, π]，-π/2 = 正上
    lit = ((ang + math.pi / 2) % TAU) < math.pi / 2             # 正上 → 正右
    ring = _bump(r, 0.78, 0.035)
    L = _layer(ring * 0.30, _col(NEUTRAL))
    L = _add(L, _layer(ring * lit, _col((255, 214, 120))))
    L = _add(L, _layer(_blur(ring * lit, n * 0.02) * 0.8, _col((255, 190, 80))))
    for a in (-math.pi / 2, 0.0):                               # 两端圆头
        cx, cy = math.cos(a) * 0.78, math.sin(a) * 0.78
        L = _add(L, _layer(_bump(np.hypot(x - cx, y - cy), 0.0, 0.04), _col((255, 236, 180))))
    return _img(L)


# ── 弹道 / 大招 / 粒子 / 命中 ─────────────────────────────────────────
ELEM = {     # 元素：核心 / 辉光 / 白热
    "physical": ((255, 244, 214), (255, 206, 96), (255, 255, 255)),
    "fire": ((255, 190, 84), (255, 84, 20), (255, 248, 220)),
    "ice": ((196, 240, 255), (64, 168, 255), (255, 255, 255)),
    "thunder": ((236, 214, 255), (146, 92, 255), (255, 255, 255)),
}


def _projectile(elem: str, tier: int, n: int = 128) -> Image.Image:
    """元素弹道（游戏里加法混合）：核心 + 辉光；t2 加光环，t3 再加方位珠。"""
    x, y = _grid(n)
    r = np.hypot(x, y)
    th = np.arctan2(y, x)
    core_c, glow_c, hot_c = (_col(c) for c in ELEM[elem])
    wob = 1.0 + (0.10 * np.sin(5.0 * th + 0.7) if elem == "fire" else 0.0)   # 火球边缘不规则
    L = _layer(np.clip(1.0 - r / (0.90 * wob), 0.0, 1.0) ** 2.0 * 0.95, glow_c)
    if elem == "ice":                                           # 冰锥：菱形核心
        core = _step(0.34, 0.27, np.abs(x) * 0.85 + np.abs(y))
    else:
        core = _step(0.26, 0.19, r)
    L = _add(L, _layer(core, core_c))
    L = _add(L, _layer(_step(0.13, 0.05, r), hot_c))
    if elem == "thunder":                                       # 四道短电弧
        def arcs(d: ImageDraw.ImageDraw, s: int) -> None:
            for k in range(4):
                a = TAU * k / 4 + math.pi / 4
                pts = [(0.0, 0.0)]
                for j, (rr, da) in enumerate(((0.26, 0.0), (0.40, 0.22), (0.54, -0.10), (0.68, 0.12))):
                    pts.append((math.cos(a + da) * rr, math.sin(a + da) * rr))
                d.line([_U(p, s) for p in pts], fill=255, width=max(1, s // 40), joint="curve")
        L = _add(L, _layer(_shape(n, arcs), hot_c))
    if tier >= 2:
        L = _add(L, _layer(_bump(r, 0.58, 0.010) * 0.75, hot_c))
    if tier >= 3:
        L = _add(L, _layer(_seg(th, 4, 0.05) * _bump(r, 0.58, 0.03), hot_c))
        L = _add(L, _layer(_bump(r, 0.74, 0.007) * 0.45, core_c))
    return _img(L)


def _ult(pid: str, n: int = 640):
    """体系终极演出：大法阵 + 16 道光芒 + 中心白热。"""
    x, y = _grid(n)
    r = np.hypot(x, y)
    ang = np.arctan2(y, x)
    tint = _lite(PATH_TINTS[pid], 0.55)
    L = _magic_circle(pid, n)
    rays = _seg(ang, 16, 0.10) * np.clip(1.0 - r, 0.0, 1.0) ** 0.6 * _step(0.22, 0.45, r)
    L = _add(L, _layer(rays * 0.55, tint))
    L = _add(L, _layer(np.clip(1.0 - r / 0.50, 0.0, 1.0) ** 1.5 * 0.80, tint))
    L = _add(L, _layer(np.clip(1.0 - r / 0.16, 0.0, 1.0) ** 0.8, (1.0, 1.0, 1.0)))
    return L


def _particle(kind: str, n: int = 64) -> Image.Image:
    """击杀粒子：石屑 / 血滴 / 能量碎片 / 魂火。"""
    x, y = _grid(n)
    if kind == "debris_stone":
        body = _shape(n, lambda d, s: d.polygon(
            [_U(p, s) for p in ((-0.55, -0.30), (-0.05, -0.62), (0.58, -0.22), (0.42, 0.48), (-0.22, 0.60))], fill=255))
        facet = _shape(n, lambda d, s: d.polygon(
            [_U(p, s) for p in ((-0.05, -0.62), (0.58, -0.22), (0.05, 0.05), (-0.55, -0.30))], fill=255))
        L = _layer(body, (104, 98, 90))
        L = _over(L, _layer(facet, (150, 144, 132)))
        return _img(L)
    if kind == "blood_drop":
        body = _shape(n, lambda d, s: (d.ellipse([_U((-0.42, -0.22), s), _U((0.42, 0.72), s)], fill=255),
                                       d.polygon([_U(p, s) for p in ((0.0, -0.80), (-0.40, 0.10), (0.40, 0.10))], fill=255)))
        hi = _shape(n, lambda d, s: d.ellipse([_U((-0.22, -0.05), s), _U((-0.02, 0.22), s)], fill=255))
        L = _layer(body, (150, 22, 30))
        L = _over(L, _layer(hi, (236, 110, 120)))
        return _img(L)
    if kind == "energy_shard":
        shard = _shape(n, lambda d, s: d.polygon(
            [_U(p, s) for p in ((0.0, -0.72), (0.30, 0.0), (0.0, 0.72), (-0.30, 0.0))], fill=255))
        L = _layer(_blur(shard, n * 0.09) * 0.9, (120, 220, 255))
        L = _add(L, _layer(shard, (225, 248, 255)))
        return _img(L)
    flame = _shape(n, lambda d, s: (d.ellipse([_U((-0.38, -0.05), s), _U((0.38, 0.76), s)], fill=255),
                                    d.polygon([_U(p, s) for p in ((0.0, -0.85), (0.26, -0.30), (0.38, -0.05), (-0.38, -0.05))], fill=255)))
    inner = _shape(n, lambda d, s: (d.ellipse([_U((-0.17, 0.12), s), _U((0.17, 0.58), s)], fill=255),
                                    d.polygon([_U(p, s) for p in ((0.0, -0.30), (0.12, 0.10), (-0.12, 0.10))], fill=255)))
    L = _layer(_blur(flame, n * 0.08) * 0.9, (170, 96, 255))
    L = _add(L, _layer(flame, (150, 80, 245)))
    L = _add(L, _layer(inner, (236, 214, 255)))
    return _img(L)


def _burst(tint, n: int, spikes: int = 4, ring: float = 0.0) -> Image.Image:
    """命中 / 击杀爆裂：尖角星芒（+ 冲击环）。"""
    x, y = _grid(n)
    r = np.hypot(x, y)
    star = _shape(n, lambda d, s: d.polygon([_U(p, s) for p in _star_pts(spikes, 0.92, 0.20)], fill=255))
    L = _layer(_blur(star, n * 0.035) * 0.8, _col(tint))
    L = _add(L, _layer(star, _lite(tint, 0.5)))
    L = _add(L, _layer(_step(0.30, 0.10, r), (1.0, 1.0, 1.0)))
    if ring:
        L = _add(L, _layer(_bump(r, ring, 0.018), _col(tint)))
    return _img(L)


def cmd_vfx() -> None:
    # 英雄 / 宠物脚下光环：中性银白，运行时按体系染色
    for t in (1, 2, 3):
        save(_foot_ring(t, 256, 0.90, 0.40, 0.24), f"auras/aura_hero_t{t}.png")
        save(_foot_ring(t, 160, 0.88, 0.42, 0.22), f"auras/aura_pet_t{t}.png")
    # 升境法阵（体系色直出）
    for pid in ("zhutian", "xingchenbian", "chongmei", "doupo", "generic"):
        save(_img(_magic_circle(pid, 256)), f"auras/aura_circle_{pid}.png")
    # 境界徽章 + 吞噬进度环
    for t in (1, 2, 3, 4):
        save(_badge(t), f"auras/badge_realm_t{t}.png")
    save(_devour_ring(), "auras/ring_devour_progress.png")
    # 元素弹道 t2 / t3（t1 是存量的 64px 柔光，保留）
    for e in ELEM:
        save(_projectile(e, 2), f"effects/fx_projectile_{e}_t2.png")
        save(_projectile(e, 3), f"effects/fx_projectile_{e}_t3.png")
    # 体系终极演出
    for pid in ("zhutian", "xingchenbian", "chongmei", "doupo"):
        save(_img(_ult(pid)), f"effects/fx_ult_{pid}.png")
    # 击杀粒子
    for k in ("debris_stone", "blood_drop", "energy_shard", "soul_flame"):
        save(_particle(k), f"particles/particle_{k}.png")
    # 命中 / 击杀爆裂（存量同名的噪点图一并换掉；接线见 game_manager 的命中特效）
    save(_burst((255, 236, 190), 192, 4, 0.70), "effects/fx_hit_normal_t2.png")
    save(_burst((220, 130, 255), 192, 4, 0.74), "effects/fx_hit_crit_t2.png")
    save(_burst((255, 240, 210), 256, 6, 0.72), "effects/fx_kill_burst.png")
    save(_burst((255, 170, 70), 320, 8, 0.70), "effects/fx_kill_burst_elite.png")
    save(_burst((255, 205, 96), 256, 8, 0.62), "effects/fx_aoe_blast.png")
    save(_burst((255, 90, 70), 256, 6, 0.68), "effects/fx_transform_great_sage.png")




# ══════════════════════════════════════════════════════════════════════
#  图标：矢量图形（单色墨）+ 统一底座
#     AI 图标废在「让模型连边框底座一起画」→ 假 UI 截图。这里底座由代码统一画，
#     中间只放一个粗线条图形；后续接 AI 生图也只需替换图形层。
# ══════════════════════════════════════════════════════════════════════
class Pen:
    """单位坐标 (-1..1) 的白色笔画笔。color=255 是墨，0 是「挖空」（在已画图形上刻线）。"""

    def __init__(self, n: int, ss: int = 4) -> None:
        self.s = n * ss
        self.im = Image.new("L", (self.s, self.s), 0)
        self.d = ImageDraw.Draw(self.im)

    def P(self, p):
        return ((p[0] + 1.0) * 0.5 * self.s, (p[1] + 1.0) * 0.5 * self.s)

    def _w(self, w: float) -> int:
        return max(1, int(round(w * self.s * 0.5)))

    def dot(self, c, r: float, color: int = 255) -> None:
        """实心圆，r 是半径（单位坐标）。"""
        x, y = self.P(c)
        rr = r * self.s * 0.5
        self.d.ellipse([x - rr, y - rr, x + rr, y + rr], fill=color)

    def poly(self, pts, color: int = 255) -> None:
        self.d.polygon([self.P(q) for q in pts], fill=color)

    def line(self, pts, w: float, color: int = 255) -> None:
        """折线：圆头 + 圆角接头。"""
        pp = [self.P(q) for q in pts]
        k = self._w(w)
        self.d.line(pp, fill=color, width=k, joint="curve")
        for q in (pp[0], pp[-1]):
            self.d.ellipse([q[0] - k / 2, q[1] - k / 2, q[0] + k / 2, q[1] + k / 2], fill=color)

    def ring(self, c, r: float, w: float, color: int = 255) -> None:
        x, y = self.P(c)
        rr = r * self.s * 0.5
        k = self._w(w)
        self.d.ellipse([x - rr, y - rr, x + rr, y + rr], outline=color, width=k)

    def arc(self, c, r: float, a0: float, a1: float, w: float, color: int = 255) -> None:
        """圆弧（角度制，0° = 正右，顺时针；y 向下）。"""
        x, y = self.P(c)
        rr = r * self.s * 0.5
        self.d.arc([x - rr, y - rr, x + rr, y + rr], start=a0, end=a1, fill=color, width=self._w(w))

    def rect(self, x0, y0, x1, y1, color: int = 255, radius: float = 0.0) -> None:
        a, b = self.P((x0, y0)), self.P((x1, y1))
        self.d.rounded_rectangle([a[0], a[1], b[0], b[1]], radius=radius * self.s * 0.5, fill=color)

    def mask(self, n: int) -> np.ndarray:
        return np.asarray(self.im.resize((n, n), Image.LANCZOS), dtype=np.float64) / 255.0


def _arrow(p: Pen, a, b, w: float = 0.10, head: float = 0.22, color: int = 255) -> None:
    """带箭头的线段 a → b。"""
    p.line([a, b], w, color)
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy) or 1.0
    dx, dy = dx / L, dy / L
    nx, ny = -dy, dx
    p.line([(b[0] - dx * head + nx * head * 0.62, b[1] - dy * head + ny * head * 0.62), b,
            (b[0] - dx * head - nx * head * 0.62, b[1] - dy * head - ny * head * 0.62)], w, color)


def _shield_pts(w: float = 0.64, top: float = -0.70, ys: float = 0.02, bot: float = 0.86, k: float = 1.0):
    """盾形（上平、两侧直、下收成尖）；k 是整体缩放（画内圈用）。"""
    pts = [(-w, top), (w, top), (w, ys)]
    for i in range(1, 13):
        t = math.pi / 2 * i / 12
        pts.append((w * math.cos(t), ys + (bot - ys) * math.sin(t)))
    for i in range(12, 0, -1):
        t = math.pi / 2 * i / 12
        pts.append((-w * math.cos(t), ys + (bot - ys) * math.sin(t)))
    return [(x * k, y * k) for x, y in pts]


def _scale(pts, k: float):
    return [(x * k, y * k) for x, y in pts]


def _slash(p: Pen, a, b) -> None:
    """禁止斜杠：先在图形上挖出一道宽缝，再落墨——压在实心图形上也读得出来。"""
    p.line([a, b], 0.22, 0)
    p.line([a, b], 0.09)


# ── 技能图形 ──────────────────────────────────────────────────────────
def g_sword(p: Pen) -> None:                      # 物伤：斜剑
    p.line([(0.56, -0.80), (-0.08, 0.22)], 0.17)
    p.line([(0.14, 0.40), (-0.34, 0.10)], 0.10)
    p.line([(-0.10, 0.26), (-0.38, 0.70)], 0.12)
    p.dot((-0.43, 0.78), 0.11)


def g_atk(p: Pen) -> None:                        # 攻击力：竖剑 + 两侧上扬的小角
    p.poly([(-0.09, -0.30), (0.0, -0.88), (0.09, -0.30), (0.09, 0.28), (-0.09, 0.28)])
    p.line([(-0.36, 0.28), (0.36, 0.28)], 0.10)
    p.line([(0.0, 0.28), (0.0, 0.64)], 0.11)
    p.dot((0.0, 0.74), 0.10)
    for sx in (-1.0, 1.0):
        p.line([(sx * 0.62, -0.18), (sx * 0.46, -0.34), (sx * 0.30, -0.18)], 0.08)
        p.line([(sx * 0.62, 0.10), (sx * 0.46, -0.06), (sx * 0.30, 0.10)], 0.08)


def g_heart(p: Pen) -> None:                      # 生命：心 + 十字
    pts = []
    for i in range(72):
        t = TAU * i / 72
        pts.append((16 * math.sin(t) ** 3 / 17.0, -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)) / 17.0))
    p.poly(pts)
    p.line([(-0.30, 0.02), (0.30, 0.02)], 0.13, 0)
    p.line([(0.0, -0.28), (0.0, 0.32)], 0.13, 0)


def g_paw(p: Pen) -> None:                        # 宠物攻击：爪印
    p.poly([(x, y + 0.30) for x, y in _ellipse_pts(0.36, 0.29, 0.0)])
    for cx, cy, r in ((-0.44, -0.20, 0.14), (-0.16, -0.42, 0.15), (0.16, -0.42, 0.15), (0.44, -0.20, 0.14)):
        p.dot((cx, cy), r)


def g_arrows3(p: Pen) -> None:                    # 多重射：三箭扇开
    for tip in ((-0.58, -0.40), (0.0, -0.80), (0.58, -0.40)):
        _arrow(p, (0.0, 0.76), tip, 0.10, 0.22)


def g_star(p: Pen) -> None:                       # 暴击率：五角星
    p.poly(_star_pts(5, 0.74, 0.31))


def g_starburst(p: Pen) -> None:                  # 暴伤：四芒星 + 火花
    p.poly(_star_pts(4, 0.86, 0.19))
    for a in (45, 135, 225, 315):
        t = math.radians(a)
        p.dot((math.cos(t) * 0.80, math.sin(t) * 0.80), 0.11)


def g_swirl(p: Pen) -> None:                      # 法伤：旋涡
    pts = []
    for i in range(64):
        t = i / 63.0
        a = t * TAU * 2.1 - math.pi / 2
        r = 0.08 + t * 0.68
        pts.append((math.cos(a) * r, math.sin(a) * r))
    p.line(pts, 0.12)
    p.dot((0.0, 0.0), 0.16)


def g_sun(p: Pen) -> None:                        # 最终伤害：日轮
    p.dot((0.0, 0.0), 0.54)
    for k in range(8):
        a = TAU * k / 8
        p.line([(math.cos(a) * 0.42, math.sin(a) * 0.42), (math.cos(a) * 0.84, math.sin(a) * 0.84)], 0.11)


def g_speed(p: Pen) -> None:                      # 攻速：三道风线 + 箭头
    p.line([(-0.80, -0.40), (0.30, -0.40)], 0.12)
    p.line([(-0.62, 0.00), (0.46, 0.00)], 0.12)
    p.line([(-0.80, 0.40), (0.26, 0.40)], 0.12)
    p.line([(0.40, -0.34), (0.80, 0.00), (0.40, 0.34)], 0.12)


def g_stun(p: Pen) -> None:                       # 眩晕：环 + 三颗小星
    p.ring((0.0, 0.0), 0.60, 0.10)
    for a in (-90, 30, 150):
        t = math.radians(a)
        p.poly([(math.cos(t) * 0.80 + x, math.sin(t) * 0.80 + y) for x, y in _star_pts(4, 0.17, 0.06)])


def g_armor_pen(p: Pen) -> None:                  # 穿甲：箭贯穿盾
    p.line(_shield_pts() + [_shield_pts()[0]], 0.10)
    p.line([(-0.66, 0.66), (0.66, -0.66)], 0.16, 0)      # 给箭让出一道缝，读成「穿过去」
    _arrow(p, (-0.70, 0.70), (0.62, -0.62), 0.10, 0.24)


def g_true_dmg(p: Pen) -> None:                   # 真伤：光刃
    p.poly([(0.0, -0.86), (0.14, -0.30), (0.14, 0.50), (0.0, 0.86), (-0.14, 0.50), (-0.14, -0.30)])
    p.line([(0.0, -0.62), (0.0, 0.60)], 0.04, 0)


def g_drop(p: Pen) -> None:                       # 吸血：血滴
    p.poly([(0.0, -0.82), (0.26, -0.30), (0.44, 0.14)] + _ellipse_pts(0.46, 0.46, 0.0)[18:78] + [(-0.44, 0.14), (-0.26, -0.30)])
    p.dot((-0.14, 0.24), 0.12, 0)


def g_flame(p: Pen) -> None:                      # 火
    p.poly([(0.08, -0.88), (0.30, -0.46), (0.52, -0.06), (0.57, 0.26)] +
           _ellipse_pts(0.57, 0.50, 0.0)[0:61] + [(-0.57, 0.10), (-0.44, -0.20), (-0.26, -0.46), (-0.08, -0.66)])
    p.poly([(0.0, 0.00), (0.25, 0.38), (0.15, 0.68), (0.0, 0.76), (-0.15, 0.68), (-0.25, 0.38)], 0)


def g_snowflake(p: Pen) -> None:                  # 冰
    for k in range(3):
        a = TAU * k / 6 + math.pi / 2
        p.line([(-math.cos(a) * 0.80, -math.sin(a) * 0.80), (math.cos(a) * 0.80, math.sin(a) * 0.80)], 0.10)
    for k in range(6):
        a = TAU * k / 6 + math.pi / 2
        cx, cy = math.cos(a) * 0.48, math.sin(a) * 0.48
        for sgn in (-1, 1):
            b = a + math.pi + sgn * math.pi / 3
            p.line([(cx, cy), (cx + math.cos(b) * 0.24, cy + math.sin(b) * 0.24)], 0.09)


def g_bolt(p: Pen) -> None:                       # 雷
    p.poly([(0.12, -0.86), (-0.40, 0.10), (-0.04, 0.10), (-0.20, 0.86), (0.44, -0.14), (0.06, -0.14)])


def g_shield(p: Pen) -> None:                     # 减伤：实心盾 + 内圈
    p.poly(_shield_pts())
    p.line(_shield_pts(k=0.78) + [_shield_pts(k=0.78)[0]], 0.045, 0)


# ── Boss Debuff 图形 ──────────────────────────────────────────────────
def g_armor_break(p: Pen) -> None:                # 破甲：盾 + 裂纹
    p.line(_shield_pts() + [_shield_pts()[0]], 0.10)
    p.line([(0.02, -0.60), (-0.12, -0.28), (0.10, -0.10), (-0.08, 0.16), (0.07, 0.40), (0.0, 0.72)], 0.09)


def g_blind_eye(p: Pen) -> None:                  # 致盲：眼 + 斜杠
    up = [(x, -0.46 * math.sqrt(max(0.0, 1.0 - (x / 0.80) ** 2))) for x in np.linspace(-0.80, 0.80, 25)]
    lo = [(x, 0.46 * math.sqrt(max(0.0, 1.0 - (x / 0.80) ** 2))) for x in np.linspace(0.80, -0.80, 25)]
    p.line(up + lo + [up[0]], 0.09)
    p.dot((0.0, 0.0), 0.34)
    _slash(p, (-0.58, -0.64), (0.58, 0.64))


def g_bond_suppress(p: Pen) -> None:              # 羁绊压制：断链
    for c in ((-0.40, 0.40), (0.40, -0.40)):
        p.line([(c[0] + x, c[1] + y) for x, y in _ellipse_pts(0.30, 0.18, -math.pi / 4)[:-1]] + [(c[0] + 0.213, c[1] - 0.213)], 0.09)
    for a, b in (((-0.14, -0.02), (-0.04, -0.22)), ((0.04, 0.22), (0.14, 0.02))):
        p.line([a, b], 0.08)


def g_counter_force(p: Pen) -> None:              # 反噬：折返箭
    p.line([(-0.52, 0.46), (0.36, 0.46), (0.36, -0.24), (-0.30, -0.24)], 0.11)
    _arrow(p, (0.0, -0.24), (-0.74, -0.24), 0.11, 0.22)


def g_crit_shatter(p: Pen) -> None:               # 暴击瓦解：碎裂的星
    p.poly(_star_pts(4, 0.74, 0.20))
    p.line([(-0.06, -0.90), (0.06, 0.90)], 0.05, 0)
    p.line([(-0.90, 0.04), (0.90, -0.04)], 0.05, 0)
    for a in (45, 135, 225, 315):
        t = math.radians(a)
        cx, cy = math.cos(t) * 0.84, math.sin(t) * 0.84
        p.poly([(cx + x, cy + y) for x, y in ((-0.08, 0.0), (0.10, -0.07), (0.07, 0.09))])


def g_gold_phage(p: Pen) -> None:                 # 贪婪之噬：被咬掉一块的金币
    p.dot((0.0, 0.0), 0.62)                       # 实心圆盘
    p.ring((0.0, 0.0), 0.44, 0.045, 0)            # 内圈线
    p.dot((0.46, -0.42), 0.26, 0)                 # 咬痕
    for c in ((0.20, -0.72), (0.70, -0.18)):
        p.dot(c, 0.055)                           # 碎屑


def g_haste_order(p: Pen) -> None:                # 急行之令：疾行靴
    p.rect(-0.34, -0.80, 0.02, 0.62, radius=0.06)
    p.poly([(0.02, 0.10), (0.30, 0.30), (0.60, 0.44), (0.62, 0.66), (0.02, 0.66), (-0.34, 0.66), (-0.34, 0.62)])
    p.line([(-0.84, -0.34), (-0.54, -0.34)], 0.09)
    p.line([(-0.88, 0.04), (-0.54, 0.04)], 0.09)


def g_healing_seal(p: Pen) -> None:               # 禁疗：十字 + 禁止符
    p.rect(-0.60, -0.19, 0.60, 0.19)
    p.rect(-0.19, -0.60, 0.19, 0.60)
    p.ring((0.0, 0.0), 0.84, 0.10)
    _slash(p, (-0.58, -0.60), (0.58, 0.60))


def g_immortal_body(p: Pen) -> None:              # 不灭之躯：人形 + 两侧气环
    p.dot((0.0, -0.50), 0.40)
    p.poly([(-0.26, -0.20), (0.26, -0.20), (0.40, 0.72), (-0.40, 0.72)])
    p.arc((0.0, 0.10), 0.82, 122, 238, 0.08)
    p.arc((0.0, 0.10), 0.82, -58, 58, 0.08)


def g_immovable(p: Pen) -> None:                 # 不动如山：山 + 锁链
    p.poly([(-0.82, 0.50), (0.0, -0.74), (0.82, 0.50)])
    p.poly([(0.0, -0.74), (0.20, -0.38), (0.10, -0.44), (0.0, -0.32), (-0.10, -0.44), (-0.20, -0.38)], 0)
    for cx in (-0.40, 0.0, 0.40):
        p.line([(cx + x, 0.66 + y) for x, y in _ellipse_pts(0.17, 0.12, 0.0)[:-1]] + [(cx + 0.17, 0.66)], 0.07)


def g_magic_resist(p: Pen) -> None:               # 法术抗性：盾 + 星
    p.line(_shield_pts() + [_shield_pts()[0]], 0.10)
    p.poly(_star_pts(4, 0.36, 0.13))


def g_mirror_armor(p: Pen) -> None:               # 镜面之甲：盾 + 反光斜线
    p.line(_shield_pts() + [_shield_pts()[0]], 0.10)
    p.line([(-0.32, 0.26), (0.16, -0.44)], 0.09)
    p.line([(-0.12, 0.46), (0.38, -0.22)], 0.09)


def g_phys_resist(p: Pen) -> None:                # 物理抗性：盾 + 弹开的箭
    p.line(_shield_pts() + [_shield_pts()[0]], 0.10)
    p.line([(0.78, 0.64), (0.22, 0.20)], 0.10)
    _arrow(p, (0.22, 0.20), (0.66, -0.56), 0.10, 0.22)


def g_regen_core(p: Pen) -> None:                 # 回春之核：心 + 脉冲
    p.dot((-0.26, -0.20), 0.60)
    p.dot((0.26, -0.20), 0.60)
    p.poly([(-0.53, -0.04), (0.53, -0.04), (0.0, 0.62)])
    p.arc((0.0, -0.02), 0.74, -36, 36, 0.07)       # 两侧脉冲弧（离外环远一点，别粘在一起）
    p.arc((0.0, -0.02), 0.74, 144, 216, 0.07)


def g_sealed_hand(p: Pen) -> None:                # 封印之手：手 + 封条
    for x in (-0.33, -0.11, 0.11, 0.33):
        p.line([(x, -0.56), (x, -0.02)], 0.17)
    p.rect(-0.42, -0.12, 0.42, 0.44, radius=0.08)
    p.line([(-0.38, 0.08), (-0.64, -0.16)], 0.15)
    p.line([(-0.42, 0.16), (0.42, 0.16)], 0.07, 0)
    p.poly([(0.46, 0.06), (0.72, 0.06), (0.72, 0.50), (0.59, 0.40), (0.46, 0.50)])


def g_single_shot(p: Pen) -> None:                # 单发之咒：一实两虚
    for tip in ((-0.52, -0.34), (0.52, -0.34)):
        _arrow(p, (tip[0] * 0.5, 0.70), tip, 0.10, 0.22, 80)
    _arrow(p, (0.0, 0.80), (0.0, -0.80), 0.13, 0.24)


def g_ult_seal(p: Pen) -> None:                   # 大招禁制：能量球 + 锁 + 两侧锁链环
    p.dot((0.0, -0.44), 0.40)
    p.arc((-0.05, -0.50), 0.48, 190, 262, 0.055, 0)
    p.arc((0.0, 0.30), 0.26, 180, 360, 0.07)      # 锁梁
    p.rect(-0.20, 0.30, 0.20, 0.72, radius=0.04)  # 锁体
    for cx in (-0.66, 0.66):
        p.line([(cx + x, 0.54 + y) for x, y in _ellipse_pts(0.13, 0.10, 0.0)[:-1]] + [(cx + 0.13, 0.54)], 0.06)


# 图标表：文件名主体 → (图形, 底座色)
SKILL_ICONS = {
    "multishot": (g_arrows3, (255, 184, 48)), "crit_rate": (g_star, (196, 120, 255)), "crit_dmg": (g_starburst, (196, 120, 255)),
    "phys_dmg": (g_sword, (255, 184, 48)), "magic_dmg": (g_swirl, (96, 156, 255)), "final_dmg": (g_sun, (255, 226, 140)),
    "attack_speed": (g_speed, (150, 226, 255)), "stun": (g_stun, (255, 214, 96)), "armor_pen": (g_armor_pen, (255, 184, 48)),
    "true_dmg": (g_true_dmg, (236, 240, 255)), "lifesteal": (g_drop, (255, 96, 116)), "dmg_reduce": (g_shield, (112, 204, 236)),
    "fire": (g_flame, (255, 132, 52)), "ice": (g_snowflake, (120, 204, 255)), "thunder": (g_bolt, (176, 136, 255)),
    "atk": (g_atk, (255, 150, 80)), "hp": (g_heart, (255, 110, 130)), "pet_atk": (g_paw, (170, 230, 120)),
}
DEBUFF_ICONS = {     # Debuff 底座统一暗红，色相只做点缀
    "armor_break": (g_armor_break, (196, 150, 110)), "blind_eye": (g_blind_eye, (150, 170, 210)),
    "bond_suppress": (g_bond_suppress, (200, 140, 255)), "counter_force": (g_counter_force, (255, 150, 80)),
    "crit_shatter": (g_crit_shatter, (210, 130, 255)), "gold_phage": (g_gold_phage, (255, 196, 90)),
    "haste_order": (g_haste_order, (120, 220, 210)), "healing_seal": (g_healing_seal, (130, 230, 160)),
    "immortal_body": (g_immortal_body, (255, 110, 90)), "immovable": (g_immovable, (190, 190, 200)),
    "magic_resist": (g_magic_resist, (130, 170, 255)), "mirror_armor": (g_mirror_armor, (210, 230, 250)),
    "phys_resist": (g_phys_resist, (210, 190, 150)), "regen_core": (g_regen_core, (130, 236, 160)),
    "sealed_hand": (g_sealed_hand, (210, 150, 255)), "single_shot": (g_single_shot, (200, 200, 210)),
    "ult_seal": (g_ult_seal, (190, 130, 255)),
}


def _icon(glyph, accent, debuff: bool = False, n: int = 128) -> Image.Image:
    """统一底座：径向渐变圆盘 + 图形辉光 + 图形（带投影）+ 金 / 红双环。"""
    p = Pen(n)
    glyph(p)
    m = p.mask(n)
    x, y = _grid(n)
    r = np.hypot(x, y)
    acc = _col(accent)
    face_dark = _col((120, 30, 30)) if debuff else _col((14, 20, 38))
    face_lite = face_dark * 0.55 + acc * 0.45
    L = _layer(_step(1.0, 0.90, r), face_dark)
    L = _over(L, _layer(_step(1.0, 0.90, r) * np.clip(1.0 - r, 0.0, 1.0) ** 0.8, face_lite))      # 中心亮
    L = _over(L, _layer(_step(1.0, 0.90, r), (0.0, 0.0, 0.0), 1.14 - 0.26 * (y + 1.0) / 2.0))   # 上亮下暗
    L = _add(L, _layer(_blur(m, n * 0.055) * 0.42, acc))                                          # 图形辉光
    sh = np.zeros_like(m)
    dx, dy = int(n * 0.022), int(n * 0.034)
    sh[dy:, dx:] = m[:n - dy, :n - dx]
    L = _over(L, _layer(_blur(sh, n * 0.012) * 0.62, (0.0, 0.0, 0.0)))                            # 投影
    L = _over(L, _layer(m, (1.0, 0.94, 0.90) if debuff else (0.97, 0.98, 1.0)))
    L = _over(L, _layer(_bump(r, 0.95, 0.011), _col((255, 96, 80) if debuff else GOLD)))
    L = _over(L, _layer(_bump(r, 0.885, 0.007), (0.0, 0.0, 0.0)))
    return _img(L)


def cmd_icons() -> None:
    # 同名文件是 AI 图标（tools/gen_icons.py 入库，带 proc_art=ai 标记）时保留，不用占位图冲掉；
    # 要回占位图先 git checkout / 删掉那个文件。预览模式（--out）总是写。
    def put(im: Image.Image, rel: str) -> None:
        cur = ASSETS / rel
        if OUT == ASSETS and cur.exists():
            with Image.open(cur) as old:
                if old.info.get(PROC_TAG) == "ai":
                    print(f"  = {rel}（AI 图标，保留）")
                    return
        save(im, rel)

    for name, (g, acc) in SKILL_ICONS.items():
        put(_icon(g, acc), f"skills/skill_{name}.png")
    for name, (g, acc) in DEBUFF_ICONS.items():
        put(_icon(g, acc, True), f"debuffs/debuff_{name}.png")




# ══════════════════════════════════════════════════════════════════════
#  UI 九宫格贴图（配合 core/game_theme.gd 的 StyleBoxTexture）
# ══════════════════════════════════════════════════════════════════════
GOLD = (255, 184, 48)
RARITY_RGB = {     # 与 GameTheme.RARITY 一致，外加两种高亮色
    "N": (112, 120, 144), "SR": (68, 136, 255), "SSR": (170, 85, 255), "UR": (255, 136, 48), "EX": (255, 68, 85),
    "gold": (255, 217, 51), "cyan": (77, 204, 255),
}


def _grad(w: int, h: int, top, bottom) -> Image.Image:
    """竖向渐变 RGBA。"""
    t = (np.arange(h) + 0.5) / h
    arr = np.zeros((h, w, 4))
    for i in range(4):
        arr[..., i] = top[i] + (bottom[i] - top[i]) * t[:, None]
    return Image.fromarray(arr.astype(np.uint8))


def _corner_bracket(d: ImageDraw.ImageDraw, cx: float, cy: float, sx: float, sy: float, col, lw: int, size: float) -> None:
    """角饰：贴在边框外侧的 L 形托角 + 角上一颗菱形珠。cx/cy 是托角的角点，sx/sy = ±1 指向边框内侧。
    放在边框外（margin 圈里，运行时用 StyleBox 的 expand_margin 画到控件矩形之外）——不占内容区。"""
    def P(px: float, py: float):
        return (int(round(px)), int(round(py)))   # PIL 的 line 只吃整数坐标
    d.line([P(cx + sx * size, cy), P(cx, cy), P(cx, cy + sy * size)], fill=col, width=lw, joint="curve")
    r = size * 0.22
    d.polygon([P(cx, cy - sy * r), P(cx + sx * r, cy), P(cx, cy + sy * r), P(cx - sx * r, cy)], fill=col)


def _frame(w: int, h: int, margin: int, radius: float, fill_top, fill_bottom, border, border_w: float,
           ornament=None, glow=None, ss: int = 3) -> Image.Image:
    """通用九宫格框：渐变底 + 圆角描边 + 内高光线 + 外侧托角 + （可选）外发光。margin 内不放内容。
    运行时（game_theme.make_texture_style）：texture_margin = margin + border_w + 2，expand_margin = margin
    → 可见面板正好落在控件矩形上，阴影 / 托角画在矩形外，不挤布局。"""
    W, H = w * ss, h * ss
    im = _grad(W, H, fill_top, fill_bottom)
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle([margin * ss, margin * ss, W - margin * ss, H - margin * ss],
                                           radius=radius * ss, fill=255)
    im.putalpha(mask)
    d = ImageDraw.Draw(im)
    if glow:                                              # 外发光烘在 margin 里
        g = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(g).rounded_rectangle([margin * ss, margin * ss, W - margin * ss, H - margin * ss],
                                            radius=radius * ss, fill=glow)
        from PIL import ImageFilter as _IF
        im = Image.alpha_composite(g.filter(_IF.GaussianBlur(margin * ss * 0.35)), im)
        d = ImageDraw.Draw(im)
    box = [int(margin * ss), int(margin * ss), int(W - margin * ss) - 1, int(H - margin * ss) - 1]
    d.rounded_rectangle(box, radius=radius * ss, outline=border, width=max(1, int(border_w * ss)))
    b = int(border_w * ss * 2)
    d.rounded_rectangle([box[0] + b, box[1] + b, box[2] - b, box[3] - b],
                        radius=max(1.0, radius - border_w * 2) * ss, outline=(255, 255, 255, 26), width=max(1, ss // 2))
    if ornament:
        col, lw, size = ornament
        lw = max(1, int(round(lw * ss)))                   # line 的 width 也只吃整数
        size *= ss
        inset = (margin - max(4.0, size / ss * 0.5)) * ss   # 托角离边框半个 size，整段留在 margin 圈内
        for cx, sx in ((inset, 1), (W - inset, -1)):
            for cy, sy in ((inset, 1), (H - inset, -1)):
                _corner_bracket(d, cx, cy, sx, sy, col, lw, size)
    return im.resize((w, h), Image.LANCZOS)


def _bar_tex(fill: bool, n: int = 24) -> Image.Image:
    """进度条九宫格：槽（暗底 + 内阴影）或填充（中性亮度渐变，运行时用 modulate_color 上色）。"""
    if not fill:
        return _frame(n, n, 5, 3, (8, 10, 16, 255), (6, 7, 12, 255), (58, 66, 86, 255), 1)
    t = (np.arange(n) + 0.5) / n
    lum = np.interp(t, [0.0, 0.18, 0.55, 1.0], [214, 255, 232, 150])     # 上高光 → 下暗
    arr = np.zeros((n, n, 4))
    arr[..., 0] = arr[..., 1] = arr[..., 2] = lum[:, None]
    arr[..., 3] = 255
    im = Image.fromarray(arr.astype(np.uint8))
    mask = Image.new("L", (n, n), 0)
    ImageDraw.Draw(mask).rounded_rectangle([5, 5, n - 6, n - 6], radius=3, fill=255)
    im.putalpha(mask)
    return im


def cmd_ui() -> None:
    orn = (GOLD + (235,), 1.6, 9)
    # 面板：深蓝黑渐变 + 金边 + 外侧托角（HUD 底板 / 大厅卡片外的面板 / 角色面板）
    save(_frame(160, 160, 30, 12, (32, 41, 68, 238), (13, 18, 32, 244), GOLD + (225,), 2, orn,
                glow=(0, 0, 0, 150)), "ui/panel.png")
    # 按钮 4 态（margin 14：hover 的金色外发光烘在这里，画到按钮矩形外；按钮高度 34–60 都能用）
    btn = {
        "normal": ((30, 38, 62, 255), (17, 22, 38, 255), GOLD + (150,), 1.5, None, None),
        "hover": ((52, 64, 100, 255), (26, 33, 56, 255), GOLD + (255,), 2, None, (255, 190, 70, 120)),
        "pressed": ((14, 18, 30, 255), (22, 28, 46, 255), GOLD + (190,), 1.5, None, None),
        "disabled": ((22, 24, 30, 170), (14, 15, 20, 170), (120, 126, 140, 90), 1.5, None, None),
    }
    for name, (ft, fb, bd, bw, orn2, glow) in btn.items():
        save(_frame(128, 56, 14, 9, ft, fb, bd, bw, orn2, glow), f"ui/button_{name}.png")
    # 进度条
    save(_bar_tex(False), "ui/bar_bg.png")
    save(_bar_tex(True), "ui/bar_fill.png")
    # 卡框：7 种颜色（5 稀有度 + 当前境界金 / 同体系青），卡面底图垫在下面，托角在边框外
    for key, rgb in RARITY_RGB.items():
        save(_frame(128, 160, 34, 11, (10, 14, 26, 150), (9, 12, 24, 215), rgb + (255,), 3, (rgb + (255,), 1.6, 12)),
             f"ui/card_frame_{key}.png")
    # 卡面压暗层：上透明 → 下不透明。文字区从卡面 47% 高度起（lobby._fill_wide_card），
    # 那里已经要 ~160 的黑，否则白色主体上读不了字
    t = (np.arange(256) + 0.5) / 256
    alpha = np.interp(t, [0.0, 0.24, 0.42, 0.47, 0.60, 1.0], [0, 0, 90, 165, 228, 246])
    arr = np.zeros((256, 8, 4))
    arr[..., 0] = 12
    arr[..., 1] = 17
    arr[..., 2] = 32
    arr[..., 3] = alpha[:, None]
    save(Image.fromarray(arr.astype(np.uint8)), "ui/card_shade.png")
    # 屏幕暗角（拉伸到全屏；平滑渐变，放大不糊）
    vw, vh = 512, 288
    vx = (np.arange(vw) + 0.5) / vw * 2.0 - 1.0
    vy = (np.arange(vh) + 0.5) / vh * 2.0 - 1.0
    r = np.sqrt(vx[None, :] ** 2 + vy[:, None] ** 2) / math.sqrt(2.0)
    va = np.interp(r, [0.0, 0.45, 0.78, 1.0], [0.0, 0.0, 0.20, 0.58])
    varr = np.zeros((vh, vw, 4))
    varr[..., 2] = 10.0
    varr[..., 1] = 4.0
    varr[..., 3] = va
    save(Image.fromarray(varr.astype(np.uint8)), "ui/vignette.png")


# ══════════════════════════════════════════════════════════════════════
#  地板：无缝石板贴图（按世界坐标 1:1 平铺——不拉伸，所以不糊）
# ══════════════════════════════════════════════════════════════════════
# bg/bg_*.png 是整幅带水印 / UI 的场景插画，铺 3000×2000 的房间要么糊要么抢主体（11-09 已移除）。
# 这里出三张 1024² 无缝贴图：dungeon=蓝黑板岩（普通波）/ arena=暗红玄武岩 + 余烬裂缝（Boss 波）/
# heaven=紫玉金缝（w20+）。板面压得很暗，不跟立绘抢眼。
FLOOR_PAL = {       # mode: (板面亮, 板面暗, 缝, 纹路光)
    "dungeon": ((24, 36, 56), (13, 20, 34), (7, 10, 19), (86, 160, 200)),
    "arena": ((52, 31, 29), (27, 16, 17), (12, 7, 8), (255, 128, 44)),
    "heaven": ((74, 60, 110), (30, 24, 50), (21, 17, 36), (255, 214, 122)),
}
FLOOR_N = 1024


def _blur_wrap(mask, sigma: float):
    """周期边界的高斯模糊（无缝贴图用；_blur 是边缘复制，会在接缝处留下暗带）。"""
    k = max(1, int(round(sigma * 2.0)) | 1)
    pad = k // 2
    m = np.asarray(mask, dtype=np.float64)
    for _ in range(3):
        for axis in (0, 1):
            mp = np.concatenate([m, m, m], axis=axis)        # 环绕：三份拼接后取中段
            c = np.cumsum(mp, axis=axis)
            z = list(c.shape)
            z[axis] = 1
            c = np.concatenate([np.zeros(z), c], axis=axis)
            n = m.shape[axis]
            def win(i: int):
                return tuple(slice(i, i + n) if j == axis else slice(None) for j in range(2))
            m = (c[win(k)] - c[win(0)]) / k
    return m


def _pnoise(n: int, k: int, seed: int) -> np.ndarray:
    """周期值噪声（k×k 随机格点双三次插值），任意平铺无缝。返回 -1..1。"""
    rng = np.random.default_rng(seed)
    g = rng.random((k, k)) * 2.0 - 1.0
    t = (np.arange(n) + 0.5) * k / n
    i0 = np.floor(t).astype(int) % k
    i1 = (i0 + 1) % k
    f = t - np.floor(t)
    f = f * f * f * (f * (f * 6.0 - 15.0) + 10.0)
    a = g[np.ix_(i0, i0)]
    b = g[np.ix_(i0, i1)]
    c = g[np.ix_(i1, i0)]
    d = g[np.ix_(i1, i1)]
    fx = f[None, :]
    fy = f[:, None]
    return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy


def _slab_ids(n: int, rows: int, cols: int, jitter: float, seed: int) -> np.ndarray:
    """错缝砌砖的板 id：行高整除 n，列分界 = 均匀分界 + 抖动后环绕 → 左右无缝。"""
    rng = np.random.default_rng(seed)
    ch = n // rows
    base = np.linspace(0.0, float(n), cols + 1)[:-1]
    xx = np.arange(n)
    ids = np.zeros((n, n), dtype=np.int32)
    for r in range(rows):
        bounds = np.sort(np.mod(base + rng.uniform(-jitter, jitter, cols) * (n / cols), n))
        col = np.searchsorted(bounds, xx, side="right") - 1      # x < 首个分界 → -1（环绕到最后一块）
        ids[r * ch:(r + 1) * ch] = r * cols + (col % cols)[None, :]
    return ids


def _crack_net(n: int, cells: int, width: float, keep: float, warp: float, seed: int) -> np.ndarray:
    """裂纹网：抖动格点 Voronoi 的胞界（周期 → 无缝）。有棱角、带三叉，像石头裂开——
    噪声等值线画出来是一圈圈闭合的等高线，不像裂缝。坐标先做噪声扰动让边界弯折；
    keep = 保留多少胞界（其余「埋在石里」）。返回 0..1 的线覆盖。"""
    rng = np.random.default_rng(seed)
    cell = n / cells
    gx = (np.arange(cells)[None, :] + rng.uniform(-0.42, 0.42, (cells, cells)) + 0.5) * cell
    gy = (np.arange(cells)[:, None] + rng.uniform(-0.42, 0.42, (cells, cells)) + 0.5) * cell
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float64)
    xx += _pnoise(n, 6, seed + 1) * warp
    yy += _pnoise(n, 6, seed + 2) * warp
    d1 = np.full((n, n), 1e9)
    d2 = np.full((n, n), 1e9)
    for i in range(cells):
        for j in range(cells):
            # 贴边的点要补一份环绕拷贝（左边的点同时出现在右边界外），中间的点只用自己
            oxs = (0, n) if j == 0 else ((0, -n) if j == cells - 1 else (0,))
            oys = (0, n) if i == 0 else ((0, -n) if i == cells - 1 else (0,))
            for ox in oxs:
                for oy in oys:
                    d = np.hypot(xx - (gx[i, j] + ox), yy - (gy[i, j] + oy))
                    nearer = d < d1
                    d2 = np.where(nearer, d1, np.minimum(d2, d))
                    d1 = np.where(nearer, d, d1)
    line = np.clip(1.0 - (d2 - d1) / width, 0.0, 1.0)
    k = _pnoise(n, 4, seed + 3)
    return line * np.clip((k - np.quantile(k, 1.0 - keep)) / 0.12, 0.0, 1.0)


def _stone_tile(mode: str, seed: int) -> Image.Image:
    n = FLOOR_N
    light, dark, grout, vein = FLOOR_PAL[mode]
    jade = mode == "heaven"
    rows, cols, jit = (4, 4, 0.0) if jade else ((6, 5, 0.2) if mode == "arena" else (8, 6, 0.34))
    ids = _slab_ids(n, rows, cols, jit, seed)
    lum = np.random.default_rng(seed + 7).uniform(-1.0, 1.0, int(ids.max()) + 2)
    cloud = 0.55 if jade else 0.22        # 玉砖：大块的云絮状明暗（大理石感）
    t = 0.5 + 0.5 * lum[ids] * 0.6 + _pnoise(n, 5, seed + 1) * cloud + _pnoise(n, 192, seed + 2) * 0.10
    t = np.clip(t, 0.0, 1.0)[..., None]
    rgb = np.asarray(dark, dtype=np.float64)[None, None, :] * (1.0 - t) + np.asarray(light, dtype=np.float64)[None, None, :] * t
    # 板缘：与任一邻居不同 id → 缝（环绕取邻居）。缝 = 压暗，缝两侧 3px = 倒角微亮
    edge = np.zeros((n, n), bool)
    for dy, dx in ((0, 1), (1, 0), (0, -1), (-1, 0)):
        edge |= np.roll(ids, (dy, dx), (0, 1)) != ids
    g = _blur_wrap(edge.astype(np.float64), 1.3)
    bevel = np.clip(_blur_wrap(edge.astype(np.float64), 3.4) - g * 1.6, 0.0, 1.0)
    gw = 0.55 if jade else 0.9
    rgb = rgb * (1.0 - g[..., None] * gw) + np.asarray(grout, dtype=np.float64)[None, None, :] * (g[..., None] * gw)
    rgb += bevel[..., None] * 16.0
    # 纹路按模式：暗裂纹 / 余烬裂缝（带辉光）/ 金玉脉
    if mode == "dungeon":
        rgb *= (1.0 - 0.6 * _crack_net(n, 5, 2.6, 0.5, 26.0, seed + 30)[..., None])
    elif mode == "arena":
        v = _crack_net(n, 4, 3.0, 0.62, 40.0, seed + 30)
        rgb += np.asarray(vein, dtype=np.float64)[None, None, :] * (_blur_wrap(v, 5.0) * 0.15)[..., None]
        rgb = rgb * (1.0 - v[..., None]) + np.asarray((226, 138, 72), dtype=np.float64)[None, None, :] * v[..., None]
    else:
        v = _crack_net(n, 3, 2.2, 0.6, 110.0, seed + 30)      # 大胞 + 强扰动 = 长而弯的金玉脉
        rgb += np.asarray(vein, dtype=np.float64)[None, None, :] * (v * 0.55 + _blur_wrap(v, 4.0) * 0.10)[..., None]
    return Image.fromarray(np.clip(rgb + 0.5, 0, 255).astype(np.uint8))


def cmd_floor() -> None:
    for i, mode in enumerate(FLOOR_PAL):
        save(_stone_tile(mode, 11 + i * 101), f"bg/floor_{mode}.png")




# ══════════════════════════════════════════════════════════════════════
#  Boss 半身像：现有 Boss 立绘裁头肩 + 徽章底
# ══════════════════════════════════════════════════════════════════════
def _portrait(boss: str, enraged: bool, n: int = 256) -> Image.Image:
    sprite = load(f"enemies/boss_{boss}.png")
    a = np.asarray(sprite)
    ys, xs = np.nonzero(a[..., 3] > 60)
    bx0, bx1, by0, by1 = xs.min(), xs.max(), ys.min(), ys.max()
    bw, bh = bx1 - bx0, by1 - by0
    side = int(max(0.62 * bh, 0.80 * bw))                  # 以头肩为主，横向至少带到肩宽
    cx = (bx0 + bx1) // 2
    box = (max(0, cx - side // 2), max(0, by0), min(sprite.width, cx - side // 2 + side), min(sprite.height, by0 + side))
    crop = sprite.crop(box)
    big = int(n * 0.92)                                    # 铺满徽章内径
    k = big / max(crop.size)
    crop = crop.resize((max(1, int(crop.width * k)), max(1, int(crop.height * k))), Image.LANCZOS)
    x, y = _grid(n)
    r = np.hypot(x, y)
    hot = _col((255, 64, 40)) if enraged else _col((120, 40, 150))
    # 底：暗红 / 暗紫径向渐变 + 斜向光芒
    L = _layer(np.clip(1.0 - r, 0.0, 1.0) ** 0.7 * 0.85, hot * 0.55)
    ang = np.arctan2(y, x)
    L = _add(L, _layer(_seg(ang, 12, 0.08) * np.clip(1.0 - r, 0.0, 1.0) * 0.16, hot))
    # 头肩：圆形裁切 + 底部淡出（裁切边不露硬线）
    cw, chh = crop.size
    ox, oy = (n - cw) // 2, int(n * 0.06)
    head = np.zeros((n, n, 4))
    head[oy:oy + chh, ox:ox + cw] = np.asarray(crop).astype(np.float64) / 255.0
    if enraged:                                           # 狂暴：压红 + 提亮暗部
        rgb = head[..., :3]
        rgb[..., 0] = np.clip(rgb[..., 0] * 1.25 + 0.10, 0, 1)
        rgb[..., 1] *= 0.62
        rgb[..., 2] *= 0.62
    fade = _step(0.98, 0.80, r) * _step(0.62, 0.42, y)
    head[..., 3] *= fade
    L = _over(L, head)
    # 金环 + 内暗线；狂暴换红环 + 外圈火刺
    ring_c = _col((255, 92, 64) if enraged else (255, 190, 84))
    L = _over(L, _layer(_bump(r, 0.93, 0.014), ring_c))
    L = _over(L, _layer(_bump(r, 0.86, 0.010), (0.0, 0.0, 0.0)))
    if enraged:
        L = _add(L, _layer(_seg(ang, 16, 0.10) * _bump(r, 1.02, 0.06) * 0.9, _col((255, 110, 60))))
    return _img(L)


def cmd_portraits() -> None:
    for boss in ("blind_eye", "regen_core", "immortal_body"):
        save(_portrait(boss, False), f"enemy_states/boss_{boss}_portrait.png")
        save(_portrait(boss, True), f"enemy_states/boss_{boss}_enraged.png")




# ══════════════════════════════════════════════════════════════════════
#  羁绊卡面底图：现有 25 张 AI 卡面裁「内窗」→ 统一卡片比例
# ══════════════════════════════════════════════════════════════════════
# 卡面原图问题：形状五花八门（手机形 / 盾形 / 散件），6 张把「竖屏」画成了手机，带乱码文字。
# 不手填裁切框：按画面梯度自动找主体包围盒，再按形状内缩（卡取内容、手机取屏幕）。
CARD_ART_STEMS = [
    "blackmyth_destiny", "blackmyth_great_sage", "blackmyth_qitian", "cangyan_cangyan", "cangyan_flame_heart",
    "cangyan_thunder_talon", "fengyun_storm_combo", "fengyun_wind_legs", "shouhun_pack_alpha",
    "shouhun_pack_hunt", "shouhun_primal_roar", "taojin_golden_age", "taojin_hoarder", "taojin_midas", "tiebi_bulwark",
    "tiebi_thorns", "tiebi_unbreakable", "xingyun_eye", "xingyun_meteor_hit",
    "zhutian_heaven_emperor", "zhutian_mortal", "zhutian_sage_fruit",
    # 2026-12-15 扩充 15 张（系统 / 第三魂宠 / 符文）
    "zhutian_sea_boat", "zhutian_bridge", "zhutian_cut_dao",
    "xingchen_star_chain", "xingchen_moon", "xingchen_meteor",
    "third_dragon", "third_flower", "third_wind", "chongmei_ninetail",
    "doupo_qinglian", "doupo_bone", "doupo_lotus",
    "rune_blade", "rune_arcane",
]
# 弃用 3 张：fengyun_cloud_palm（乱码英文裁不干净）、xingyun_starfall / zhutian_emperor_cauldron（手机形白边框裁不掉）。
# 体系 → 卡面的映射表在 core/game_theme.gd 的 CARD_ART。
CARD_W, CARD_H = 336, 432          # 280×360 卡面的 1.2 倍


def _cover(im: Image.Image, w: int, h: int) -> Image.Image:
    s = max(w / im.width, h / im.height)
    im = im.resize((max(w, int(im.width * s + 0.5)), max(h, int(im.height * s + 0.5))), Image.LANCZOS)
    x = (im.width - w) // 2
    y = (im.height - h) // 2
    return im.crop((x, y, x + w, y + h))


def _subject_box(im: Image.Image, n: int = 256, frac: float = 0.10, gap: float = 0.03):
    """主体包围盒（比例坐标）：RGB 梯度能量按行 / 列求和，阈值取峰值的 frac，
    从中心向外走到能量掉下去超过 gap 为止（水印小块、角落噪点带不高总和，自然被排除）。"""
    a = np.asarray(im.convert("RGB").resize((n, n), Image.BILINEAR)).astype(np.float64)
    e = np.zeros((n, n))
    for c in range(3):
        ch = a[..., c]
        e[:, :-1] += np.abs(np.diff(ch, axis=1))
        e[:-1, :] += np.abs(np.diff(ch, axis=0))
    e = _blur(e, 1.5)

    def extent(v: np.ndarray):
        on = v > max(v.max() * frac, 1e-6)
        def walk(step: int) -> int:
            i, miss = n // 2, 0
            while 0 <= i + step < n:
                i += step
                if on[i]:
                    miss = 0
                else:
                    miss += 1
                    if miss > gap * n:
                        return i - step * miss
            return i
        return walk(-1), walk(1)

    x0, x1 = extent(e.sum(axis=0))
    y0, y1 = extent(e.sum(axis=1))
    return x0 / n, y0 / n, x1 / n, y1 / n


def cardart_crop(stem: str, im: Image.Image) -> Image.Image:
    x0, y0, x1, y1 = _subject_box(im)
    w, h = x1 - x0, y1 - y0
    ix, iy = (0.08, 0.05) if w / h < 0.52 else (0.04, 0.04)    # 细长的 = 手机形：多缩一点避开边框
    x0, x1, y0, y1 = x0 + w * ix, x1 - w * ix, y0 + h * iy, y1 - h * iy
    W, H = im.size
    return im.crop((int(W * x0), int(H * y0), int(W * x1), int(H * y1)))


def cmd_cardart() -> None:
    # 存 JPEG（不带透明通道）：22 张 PNG 要 4.8MB，JPEG 只要 1.1MB，都会进 web 包
    for stem in CARD_ART_STEMS:
        im = Image.open(ASSETS / f"bonds/bond_{stem}.png").convert("RGB")
        out_path(f"bonds/art/{stem}.jpg")   # 顺带建目录
        _cover(cardart_crop(stem, im), CARD_W, CARD_H).save(
            out_path(f"bonds/art/{stem}.jpg"), "JPEG", quality=88, optimize=True, subsampling=0)


def main() -> None:
    global OUT
    ap = argparse.ArgumentParser(description="程序化美术生成 + 素材后处理")
    ap.add_argument("command", choices=["vfx", "icons", "ui", "floor", "portraits", "cutout", "cardart", "all"])
    ap.add_argument("--out", help="输出目录（默认写回 client/src/assets）")
    args = ap.parse_args()
    if args.out:
        OUT = Path(args.out).expanduser().resolve()
        OUT.mkdir(parents=True, exist_ok=True)
    cmds = {"cutout": cmd_cutout, "vfx": cmd_vfx, "portraits": cmd_portraits, "icons": cmd_icons,
            "ui": cmd_ui, "floor": cmd_floor, "cardart": cmd_cardart}
    todo = cmds.keys() if args.command == "all" else [args.command]   # cutout 在前：半身像要用清理后的 Boss 立绘
    for c in todo:
        print(f"══ {c} ══")
        cmds[c]()


if __name__ == "__main__":
    main()
