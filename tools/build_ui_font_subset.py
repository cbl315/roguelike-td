#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["fonttools>=4.50"]
# ///
"""重建界面字体子集（NotoSansSC-subset.otf）——只做「超集」：现有子集里的字一个不丢，
再加上项目界面文案用到、但子集里还没有的字。

背景：界面字体是裁过的子集（3944 字形）。数据和界面文案里新写了子集外的字，运行时不会报错，
只是交给系统字体回退（client/tests/test_font_coverage.gd 会把它们列出来）。想让这些字也用
同一套字体渲染，就用本脚本重建。

全量字体不在仓库里，自己下载一份（Google Fonts 仓库的可变字体，约 18MB）：
  curl -L -o /tmp/NotoSansSC-VF.ttf \\
    "https://github.com/google/fonts/raw/main/ofl/notosanssc/NotoSansSC%5Bwght%5D.ttf"

用法（用 uv run 直接运行脚本，自动装依赖；勿加 python）：
  uv run tools/build_ui_font_subset.py /tmp/NotoSansSC-VF.ttf              # 直接覆盖
  uv run tools/build_ui_font_subset.py /tmp/NotoSansSC-VF.ttf --out /tmp/new.otf   # 先出一份对比

脚本结束会对比新旧字体的竖直度量和每个共有字的步进宽度，不一致就报出来（布局不该变）。
覆盖后回到 Godot 编辑器会自动重新导入；再跑一遍 test_font_coverage.gd 确认。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

ROOT = Path(__file__).resolve().parent.parent
CLIENT = ROOT / "client"
OLD_FONT = CLIENT / "src" / "assets" / "fonts" / "NotoSansSC-subset.otf"

# 只补中文 / 中文标点 / 全角符号 / 常用标点；emoji 与各种符号走系统字体回退（彩色 emoji 子集字体也画不了）
def _is_cjk(code: int) -> bool:
    return (0x3000 <= code <= 0x9FFF or 0x2000 <= code <= 0x206F
            or 0xFF00 <= code <= 0xFFEF or 0x3400 <= code <= 0x4DBF)


def _project_chars(client: Path) -> set[str]:
    """client/data/*.json 的全部字符串 + client/src/**/*.gd 的字符串字面量（注释不算）。"""
    used: set[str] = set()

    def walk(v) -> None:
        if isinstance(v, str):
            used.update(v)
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    for p in (client / "data").glob("*.json"):
        walk(json.loads(p.read_text(encoding="utf-8")))
    literal = re.compile(r'"((?:[^"\\\n]|\\.)*)"')
    for p in (client / "src").rglob("*.gd"):
        src = p.read_text(encoding="utf-8")
        src = re.sub(r"(^|\s)#.*$", r"\1", src, flags=re.M)
        for m in literal.finditer(src):
            used.update(m.group(1))
    return used


def _metrics(f: TTFont) -> dict:
    h, os2 = f["hhea"], f["OS/2"]
    return {"upm": f["head"].unitsPerEm, "asc": h.ascent, "desc": h.descent, "gap": h.lineGap,
            "typoAsc": os2.sTypoAscender, "typoDesc": os2.sTypoDescender, "typoGap": os2.sTypoLineGap,
            "winAsc": os2.usWinAscent, "winDesc": os2.usWinDescent,
            "weight": os2.usWeightClass, "width": os2.usWidthClass}


def main() -> int:
    ap = argparse.ArgumentParser(description="重建界面字体子集（超集）")
    ap.add_argument("font", type=Path, help="全量 Noto Sans SC 字体（可变字体或常规体）")
    ap.add_argument("--out", type=Path, default=OLD_FONT, help="输出路径（默认覆盖现有子集）")
    args = ap.parse_args()

    old = TTFont(OLD_FONT)
    old_cmap = old.getBestCmap()
    keep = set(map(chr, old_cmap.keys()))
    add = {c for c in _project_chars(CLIENT)
           if ord(c) > 127 and c not in keep and _is_cjk(ord(c))}
    text = "".join(sorted(keep | add, key=ord)) + "".join(chr(c) for c in range(32, 127))
    print(f"现有子集 {len(keep)} 字；项目用到而子集没有的：{len(add)} 个 {''.join(sorted(add, key=ord)) or '（无）'}")

    font = TTFont(args.font)
    if "fvar" in font:                       # 可变字体 → 取常规字重实例
        font = instancer.instantiateVariableFont(font, {"wght": 400})
    with tempfile.NamedTemporaryFile(suffix=".ttf", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    font.save(tmp_path)

    opts = subset.Options()
    opts.name_IDs = ["*"]
    opts.name_legacy = True
    opts.name_languages = ["*"]
    opts.layout_features = ["*"]
    work = subset.load_font(str(tmp_path), opts)
    subsetter = subset.Subsetter(opts)
    subsetter.populate(text=text)
    subsetter.subset(work)
    subset.save_font(work, str(args.out), opts)
    tmp_path.unlink(missing_ok=True)
    print(f"已写出 {args.out}（{args.out.stat().st_size} 字节，原 {OLD_FONT.stat().st_size}）")

    new = TTFont(args.out)
    new_cmap = new.getBestCmap()
    lost = [chr(c) for c in old_cmap if c not in new_cmap]
    width_diff = [chr(c) for c in old_cmap if c in new_cmap
                  and old["hmtx"][old_cmap[c]][0] != new["hmtx"][new_cmap[c]][0]]
    same_metrics = _metrics(old) == _metrics(new)
    print(f"校验：丢字 {len(lost)} 个；共有字步进宽度不同 {len(width_diff)} 个；竖直度量{'一致' if same_metrics else '不同'}")
    if lost or width_diff or not same_metrics:
        print("  ⚠️ 与原字体不完全兼容，布局可能变化——先别覆盖，用 --out 出到别处对比", file=sys.stderr)
        return 1
    print("  ✅ 新字体是原字体的超集：布局不变，只是多了一些字")
    return 0


if __name__ == "__main__":
    sys.exit(main())
