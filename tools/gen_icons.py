#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "pyyaml>=6.0",
#     "zhipuai>=2.1",
#     "sniffio",      # zhipuai 实际依赖但未在 its metadata 中声明
#     "pillow>=10.0",
#     "numpy>=1.24",
# ]
# ///
"""AI 图标（方案 2）：出候选 → 抠图质检 → 对比表 → 挑选入库。

上一批（2026-11，gen_art.py gen --category skills）坏在管线而不是模型：提示词里的
「图标 / 卡牌手游 / UI 图标风」让模型画了一张带乱码英文的假 UI 截图，入库又不裁不抠，
768² 直接缩到 24px 就成了噪点。这里改成：
  1. 提示词只描述物体，不提 UI、卡片、图标风格；
  2. 每个图标出 N 张候选，先进缓存目录 tools/.icon_cache/，不直接入库；
  3. 自动抠图（白底洪水填充）+ 裁主体 + 缩放，可嵌回程序化图标的圆盘底座（成套感）；
  4. 出对比表（128px 与实际显示的 24px 并排）人工挑选，选中的同名覆盖 skills/ debuffs/，
     文件里写 PNG 元数据标记 proc_art=ai，gen_proc_art.py icons 重跑不会冲掉。
程序化图标留在 git 里（f72a671），不满意随时 git checkout 回去。

用法（uv run 直接运行脚本，自动装依赖）：
  uv run tools/gen_icons.py gen --only skill_fire,debuff_regen_core   # 先试几个（每个 3 张候选）
  uv run tools/gen_icons.py gen                                       # 全部 35 个
  uv run tools/gen_icons.py sheet                                     # 重出对比表
  uv run tools/gen_icons.py install --pick skill_fire=2 debuff_regen_core=1
  uv run tools/gen_icons.py install --all-best                        # 每个取第一张过了质检的候选
环境变量：ZHIPU_API_KEY（模型 cogview-3-flash，免费）
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402
import yaml  # noqa: E402
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, PngImagePlugin  # noqa: E402

import gen_art  # noqa: E402  call_cogview / download
import gen_proc_art as pa  # noqa: E402  抠图与合成基元

CACHE = HERE / ".icon_cache"
ICON_N = 128             # 入库尺寸（游戏里显示 24 / 32px）
CANDIDATES = 3
ICON_STYLE_HEAD = (
    "游戏道具的原画：{subject}。画面正中只有这一个物体，完整、不被裁切，物体四周留出成片的空白；"
    "厚涂风格，粗深色描边，颜色饱和明亮，边缘一圈暖色轮廓光；纯{bg}色背景，"
    "没有地面、水面、投影和装饰花纹，没有文字、字母、数字、边框、卡片、按钮、界面、水印。"
)


# ── 条目 ──────────────────────────────────────────────────────────────
def icon_entries() -> list[dict]:
    """art_prompts.yaml 里 skills / debuffs 两类：id、主体描述、底座色（取程序化图标的那套）。"""
    cfg = yaml.safe_load((HERE / "art_prompts.yaml").read_text(encoding="utf-8"))
    out: list[dict] = []
    for cat in cfg["categories"]:
        if cat["id"] not in ("skills", "debuffs"):
            continue
        table = pa.SKILL_ICONS if cat["id"] == "skills" else pa.DEBUFF_ICONS
        for item in cat["items"]:
            eid: str = item["id"]
            name = eid.split("_", 1)[1]
            # 描述形如 图标'暴击率'——一颗闪耀的紫色暴击星：只取破折号后面的主体
            subject = re.sub(r"^图标['“].*?['”]\s*——\s*", "", item["prompt"]).strip()
            # bg: black —— 主体本身是白 / 浅色（纯白光刃这类），放白底上会被当背景抠空
            out.append({"id": eid, "name": name, "debuff": cat["id"] == "debuffs",
                        "subject": subject, "accent": table[name][1], "bg": item.get("bg", "white")})
    return out


def select(entries: list[dict], only: str | None, limit: int | None) -> list[dict]:
    if only:
        want = [s.strip() for s in only.split(",") if s.strip()]
        missing = [w for w in want if w not in [e["id"] for e in entries]]
        if missing:
            sys.exit(f"art_prompts.yaml 里没有这些条目：{missing}")
        entries = [e for e in entries if e["id"] in want]
    return entries[:limit] if limit else entries


def raw_path(e: dict, k: int) -> Path:
    return CACHE / e["id"] / f"{k}.png"


def cut_path(e: dict, k: int) -> Path:
    return CACHE / e["id"] / f"{k}_cut.png"


def metric_path(e: dict, k: int) -> Path:
    return CACHE / e["id"] / f"{k}_cut.json"


# ── 抠图 + 质检 ────────────────────────────────────────────────────────
INSET = (0.03, 0.03, 0.97, 0.89)     # 先裁掉四周：右下角是「AI生成」水印（x ≥ 78%、y ≥ 90%）


def key_icon(raw: Image.Image, bg: str = "white") -> tuple[Image.Image | None, dict]:
    """候选原图 → 透明底的正方形主体 + 质检指标。

    白底：洪水填充抠背景。黑底（画面是「黑底上的光」）：亮度直接当 alpha，光的边缘自然半透明。
    coverage 主体占裁剪框的比例；clip 主体占裁剪框四条边的比例（0 = 四周留白、完整，1 = 撑满整幅）；
    edges 横向 + 纵向梯度密度，供人工参考（整张 UI 截图 / 带文字的图偏高，细节多的正经图也可能高）。
    """
    w, h = raw.size
    inset = raw.convert("RGB").crop(tuple(int(v * d) for v, d in zip(INSET, (w, h, w, h))))
    rgb = np.asarray(inset)
    if bg == "black":
        alpha = np.clip(rgb.max(axis=2).astype(np.float32) * 1.25, 0, 255).astype(np.uint8)
        fg = alpha > 70
        rgba = Image.fromarray(np.dstack([rgb, alpha]), "RGBA")
    else:
        fg = ~pa._bg_mask(rgb, tol=40.0)
        # 内缩 2px 去白边
        alpha = np.asarray(Image.fromarray(fg.astype(np.uint8) * 255).filter(ImageFilter.MinFilter(5)))
        rgba = Image.fromarray(np.dstack([rgb, alpha]), "RGBA")
    small = np.asarray(inset.resize((256, 256), Image.BILINEAR).convert("L")).astype(np.float32)
    metrics = {
        "coverage": round(float(fg.mean()), 3),
        "clip": round(float(np.concatenate([fg[0], fg[-1], fg[:, 0], fg[:, -1]]).mean()), 3),
        "edges": round(float(np.abs(np.diff(small, axis=1)).mean() + np.abs(np.diff(small, axis=0)).mean()), 2),
        "aspect": 1.0,
    }
    ys, xs = np.nonzero(fg)
    if ys.size == 0 or metrics["coverage"] < 0.03:
        return None, metrics
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
    metrics["aspect"] = round((x1 - x0) / (y1 - y0), 2)

    # 裁主体（留 4% 边）→ 补成正方形
    m = int(max(x1 - x0, y1 - y0) * 0.04) + 1
    x0, y0 = max(0, x0 - m), max(0, y0 - m)
    x1, y1 = min(inset.width, x1 + m), min(inset.height, y1 + m)
    side = max(x1 - x0, y1 - y0)
    sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    sq.paste(rgba.crop((x0, y0, x1, y1)), ((side - (x1 - x0)) // 2, (side - (y1 - y0)) // 2))
    big = pa.resize_premul(sq, 512)
    # 缩到 512 后收 1px 边 + 羽化：残留在轮廓上的白边去掉，落在深色底座上不发灰（黑底的光只羽化）
    a_img = big.getchannel("A").filter(ImageFilter.GaussianBlur(0.8))
    if bg != "black":
        a_img = a_img.filter(ImageFilter.MinFilter(3))
    big.putalpha(a_img)
    return big, metrics


def passed(m: dict) -> bool:
    """只淘汰真坏图：没抠出东西，或者「撑满四边 + 占比极高 + 线条极密」的整张 UI 截图。其余交人工挑。"""
    return bool(m["coverage"] >= 0.03 and not (m["clip"] > 0.9 and m["coverage"] > 0.84 and m["edges"] > 15.0))


def _base(n: int, accent, debuff: bool) -> Image.Image:
    """程序化图标的圆盘底座（不含图形 / 双环）：与 skills/ debuffs/ 现有占位图同一套。"""
    x, y = pa._grid(n)
    r = np.hypot(x, y)
    acc = pa._col(accent)
    face_dark = pa._col((120, 30, 30)) if debuff else pa._col((14, 20, 38))
    face_lite = face_dark * 0.55 + acc * 0.45
    L = pa._layer(pa._step(1.0, 0.90, r), face_dark)
    L = pa._over(L, pa._layer(pa._step(1.0, 0.90, r) * np.clip(1.0 - r, 0.0, 1.0) ** 0.8, face_lite))
    L = pa._over(L, pa._layer(pa._step(1.0, 0.90, r), (0.0, 0.0, 0.0), 1.14 - 0.26 * (y + 1.0) / 2.0))
    return pa._img(L)


def compose(subject: Image.Image, accent, debuff: bool, clip: float = 0.0, n: int = ICON_N) -> Image.Image:
    """主体嵌回圆盘底座 + 金 / 红双环——35 个图标来自 35 次生图，靠底座成套。

    四周留白的主体（clip 小）：原样缩到底座里。撑满画面的主体（火球、特写）：放大到盖住圆环，
    再用圆形蒙版裁掉——裁切边落在环外，看起来是「徽章里嵌一幅画」。
    """
    base = _base(n, accent, debuff)
    sub = subject.copy()
    if clip < 0.08:
        sub.thumbnail((int(n * 0.80), int(n * 0.80)), Image.LANCZOS)
    else:
        sub = sub.resize((int(n * 1.76), int(n * 1.76)), Image.LANCZOS)
    layer = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    layer.paste(sub, ((n - sub.width) // 2, (n - sub.height) // 2))
    if clip >= 0.08:
        r = np.hypot(*pa._grid(n))
        mask = Image.fromarray((np.clip((0.86 - r) / 0.03, 0.0, 1.0) * 255).astype(np.uint8), "L")
        layer.putalpha(ImageChops.multiply(layer.getchannel("A"), mask))
    base.alpha_composite(layer)
    L = np.asarray(base).astype(np.float64) / 255.0
    r = np.hypot(*pa._grid(n))
    L = pa._over(L, pa._layer(pa._bump(r, 0.95, 0.011), pa._col((255, 96, 80) if debuff else pa.GOLD)))
    L = pa._over(L, pa._layer(pa._bump(r, 0.885, 0.007), (0.0, 0.0, 0.0)))
    return pa._img(L)


# ── 命令 ──────────────────────────────────────────────────────────────
def cmd_gen(args: argparse.Namespace) -> None:
    api_key = os.environ.get("ZHIPU_API_KEY")
    if not api_key:
        sys.exit("请先设置环境变量 ZHIPU_API_KEY")
    entries = select(icon_entries(), args.only, args.limit)
    n = args.n or CANDIDATES
    todo = [(e, k) for e in entries for k in range(n) if not raw_path(e, k).exists()]
    print(f"═══ 出候选：{len(entries)} 个图标 × {n} 张，待生成 {len(todo)} 张（{gen_art.MODEL}）═══")
    failed: list[str] = []
    for i, (e, k) in enumerate(todo, 1):
        raw_path(e, k).parent.mkdir(parents=True, exist_ok=True)
        try:
            url = gen_art.call_cogview(ICON_STYLE_HEAD.format(subject=e["subject"], bg=e["bg"]), "1024x1024", api_key)
            gen_art.download(url, raw_path(e, k))
            print(f"  [{i}/{len(todo)}] ✓ {e['id']} #{k}")
        except Exception as ex:  # noqa: BLE001
            failed.append(f"{e['id']}#{k}")
            print(f"  [{i}/{len(todo)}] ✗ {e['id']} #{k}：{ex}")
        if i < len(todo):
            time.sleep(gen_art.RATE_LIMIT_SEC)
    print(f"  完成，失败 {len(failed)}：{failed}（重跑 gen 会补上）")


def process_all(entries: list[dict]) -> dict:
    """缓存里每张原图 → <k>_cut.png + <k>_cut.json（质检指标），算过的不再算。返回 {id: {k: 指标}}。"""
    all_m: dict = {}
    for e in entries:
        ms: dict = {}
        for k in range(CANDIDATES):
            if not raw_path(e, k).exists():
                continue
            if cut_path(e, k).exists() and metric_path(e, k).exists():
                ms[str(k)] = json.loads(metric_path(e, k).read_text())
                continue
            cut, m = key_icon(Image.open(raw_path(e, k)), e["bg"])
            m["ok"] = passed(m)
            if cut is not None:
                cut.save(cut_path(e, k))
            metric_path(e, k).write_text(json.dumps(m, ensure_ascii=False))
            ms[str(k)] = m
            print(f"  {e['id']} #{k}: {'✓' if m['ok'] else '✗'} {m}")
        if ms:
            all_m[e["id"]] = ms
    return all_m


def _label(d: ImageDraw.ImageDraw, xy, text: str, fill) -> None:
    """对比表上的标注：尽量用界面的中文字体，缺字 / 没字体就退回默认（标注不影响流程）。"""
    try:
        font = ImageFont.truetype(str(HERE.parent / "client/src/assets/fonts/NotoSansSC-subset.otf"), 14)
        d.text(xy, text, fill=fill, font=font)
    except Exception:  # noqa: BLE001
        try:
            d.text(xy, text.encode("ascii", "ignore").decode(), fill=fill)
        except Exception:  # noqa: BLE001
            pass


def cmd_sheet(args: argparse.Namespace) -> None:
    entries = select(icon_entries(), args.only, args.limit)
    metrics = process_all(entries)
    per, rows, cell = 7, 190, 510
    for page in range(0, len(entries), per):
        chunk = entries[page:page + per]
        sheet = Image.new("RGB", (200 + cell * CANDIDATES + 10, rows * len(chunk) + 10), (24, 27, 36))
        d = ImageDraw.Draw(sheet)
        for row, e in enumerate(chunk):
            y0 = row * rows + 8
            _label(d, (8, y0 + 4), e["id"], (235, 235, 245))
            _label(d, (8, y0 + 24), e["subject"][:13], (150, 155, 170))
            for k in range(CANDIDATES):
                x = 200 + k * cell
                m = metrics.get(e["id"], {}).get(str(k))
                if m is None:
                    d.text((x + 20, y0 + 70), "(missing)", fill=(120, 120, 130))
                    continue
                if raw_path(e, k).exists():
                    w, h = Image.open(raw_path(e, k)).size
                    thumb = Image.open(raw_path(e, k)).convert("RGB")
                    thumb = thumb.crop(tuple(int(v * s) for v, s in zip(INSET, (w, h, w, h)))).resize((150, 150), Image.LANCZOS)
                    sheet.paste(thumb, (x, y0 + 10))                               # 原图
                if cut_path(e, k).exists():
                    cut = pa.resize_premul(Image.open(cut_path(e, k)), 110)
                    sheet.paste(cut, (x + 158, y0 + 30), cut)                       # 纯主体
                    comp = compose(Image.open(cut_path(e, k)), e["accent"], e["debuff"], float(m.get("clip", 0.0)))
                    sheet.paste(comp, (x + 276, y0 + 30), comp)                     # 嵌底座
                    # 游戏里的实际显示尺寸（词条 24 / Debuff 32），放大 3 倍看
                    shown = comp.resize(((32 if e["debuff"] else 24),) * 2, Image.LANCZOS)
                    zoom = shown.resize((shown.width * 3, shown.height * 3), Image.NEAREST)
                    sheet.paste(zoom, (x + 394, y0 + 55), zoom)
                ok = bool(m.get("ok"))
                _label(d, (x + 158, y0 + 150),
                       f"#{k} {'OK' if ok else 'X'}  cover {m['coverage']:.2f}  clip {m.get('clip', 0):.2f}  edges {m['edges']:.1f}",
                       (170, 200, 140) if ok else (230, 140, 130))
        out = CACHE / f"sheet_{page // per + 1:02d}.png"
        sheet.save(out)
        print(f"  对比表：{out}")


def cmd_install(args: argparse.Namespace) -> None:
    by_id = {e["id"]: e for e in icon_entries()}
    picks: list[tuple[dict, int]] = []
    if args.pick:
        for tok in args.pick:
            eid, _, k = tok.partition("=")
            if eid not in by_id or not k.isdigit():
                sys.exit(f"--pick 写法不对或条目不存在：{tok}")
            picks.append((by_id[eid], int(k)))
    if args.all_best:
        metrics = process_all(icon_entries())
        for e in icon_entries():
            if any(p[0]["id"] == e["id"] for p in picks):
                continue
            ms = metrics.get(e["id"], {})
            best = min((int(k) for k, m in ms.items() if m.get("ok") and cut_path(e, int(k)).exists()), default=None)
            if best is None:
                print(f"  = {e['id']} 没有过了质检的候选，保留原图标")
                continue
            picks.append((e, best))
    if not picks:
        sys.exit("没有要入库的图标（--pick 或 --all-best）")
    for e, k in picks:
        src = cut_path(e, k)
        if not src.exists():
            print(f"  = {e['id']} #{k} 没有候选图，跳过")
            continue
        met = json.loads(metric_path(e, k).read_text()) if metric_path(e, k).exists() else {}
        im = compose(Image.open(src), e["accent"], e["debuff"], float(met.get("clip", 0.0)))
        rel = f"{'debuffs' if e['debuff'] else 'skills'}/{e['id']}.png"
        info = PngImagePlugin.PngInfo()
        info.add_text(pa.PROC_TAG, "ai")       # gen_proc_art.py icons 见到这个标记不覆盖
        pa.out_path(rel)
        im.save(pa.ASSETS / rel, optimize=True, pnginfo=info)
        print(f"  ✓ {rel} ← 候选 #{k}")
    print("  入库后要让 Godot 重新导入：Godot --headless --path client --import")


def main() -> None:
    ap = argparse.ArgumentParser(description="AI 图标：出候选 → 抠图质检 → 对比表 → 挑选入库")
    sub = ap.add_subparsers(dest="command", required=True)
    for name, func, help_ in (("gen", cmd_gen, "调 CogView-3-Flash 出候选"), ("sheet", cmd_sheet, "抠图 + 出对比表"),
                              ("install", cmd_install, "挑选入库")):
        p = sub.add_parser(name, help=help_)
        p.add_argument("--only", help="只处理这些条目（逗号分隔的 id）")
        p.add_argument("--limit", type=int, help="只处理前 N 个")
        p.set_defaults(func=func)
        if name == "gen":
            p.add_argument("--n", type=int, help=f"每个图标几张候选（默认 {CANDIDATES}）")
        if name == "install":
            p.add_argument("--pick", nargs="*", metavar="id=k", help="指定每个图标用第几张候选")
            p.add_argument("--all-best", action="store_true", help="没指定的条目各取第一张过了质检的候选")
    args = ap.parse_args()
    CACHE.mkdir(exist_ok=True)
    args.func(args)


if __name__ == "__main__":
    main()
