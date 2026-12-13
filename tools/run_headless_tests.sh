#!/usr/bin/env bash
# run_headless_tests.sh — 客户端 headless 回归一键跑：
#   1) 整工程 headless 启动 20 帧：抓脚本解析 / 加载错误。
#      game_manager.gd / hud.gd 这类引用了 autoload 的脚本，-s 模式的单测编译不到，
#      解析错误只在真正启动时暴露（2026-12-06 一处缩进错误让 GameManager 整个没加载，单测却全绿）。
#   2) client/tests/test_*.gd 逐个跑：退出码 + 输出里的 FAIL / SCRIPT ERROR 都算失败
#      （脚本中途出错时可能退出码仍是 0，必须 grep）。
#
# 用法：tools/run_headless_tests.sh            # Godot 路径取 $GODOT_BIN，否则按下方的默认顺序找
#       GODOT_BIN=/path/to/Godot tools/run_headless_tests.sh
set -u

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# 默认二进制依次找：PATH 里的 godot（brew / 软链接）→ ~/Downloads（最早的位置）→ /Applications
_default_bin="$(command -v godot || true)"
[ -x "$_default_bin" ] || _default_bin="$HOME/Downloads/Godot.app/Contents/MacOS/Godot"
[ -x "$_default_bin" ] || _default_bin="/Applications/Godot.app/Contents/MacOS/Godot"
GODOT_BIN="${GODOT_BIN:-$_default_bin}"
PER_TEST_TIMEOUT="${PER_TEST_TIMEOUT:-150}"   # 秒；卡死的测试（脚本错误后不退出）到点杀掉
BOOT_TIMEOUT="${BOOT_TIMEOUT:-100}"

if [ ! -x "$GODOT_BIN" ]; then
  # 变量名后面留一个半角空格：macOS 自带的 bash 3.2 会把紧跟的全角括号首字节并进变量名，报「unbound variable」
  echo "找不到 Godot：${GODOT_BIN} （用 GODOT_BIN=<路径> 指定）" >&2
  exit 2
fi

# 到点杀进程：macOS 没有 timeout 命令，用 perl alarm 包一层
run_capped() { perl -e 'alarm shift; exec @ARGV' -- "$@"; }

failed=0
passed=0

echo "═══ 1) 整工程 headless 启动（解析 / 加载错误检查）═══"
boot_out="$(cd "$ROOT" && run_capped "$BOOT_TIMEOUT" "$GODOT_BIN" --headless --path client --quit-after 20 2>&1)"
boot_errs="$(printf '%s\n' "$boot_out" | grep -E 'SCRIPT ERROR|Parse Error|Failed to load script' || true)"
if [ -n "$boot_errs" ]; then
  echo "  ❌ 启动时有脚本错误："
  printf '%s\n' "$boot_errs" | head -20 | sed 's/^/     /'
  failed=$((failed + 1))
else
  echo "  ✅ 无脚本错误"
  passed=$((passed + 1))
fi

echo "═══ 2) client/tests/test_*.gd ═══"
for path in "$ROOT"/client/tests/test_*.gd; do
  name="$(basename "$path" .gd)"
  out="$(cd "$ROOT" && run_capped "$PER_TEST_TIMEOUT" "$GODOT_BIN" --headless --path client -s "tests/$name.gd" 2>&1)"
  code=$?
  n_err="$(printf '%s\n' "$out" | grep -cE 'SCRIPT ERROR|Parse Error|❌ FAIL|^  FAIL' || true)"
  summary="$(printf '%s\n' "$out" | grep -E '结果:|passed|failed|通过|失败' | tail -1 | sed 's/^ *//')"
  if [ "$code" -eq 0 ] && [ "$n_err" -eq 0 ]; then
    passed=$((passed + 1))
    printf '  ✅ %-30s %s\n' "$name" "$summary"
  else
    failed=$((failed + 1))
    printf '  ❌ %-30s exit=%s 错误行=%s | %s\n' "$name" "$code" "$n_err" "$summary"
    printf '%s\n' "$out" | grep -E 'SCRIPT ERROR|Parse Error|❌ FAIL|^  FAIL' -A2 | head -12 | sed 's/^/       /'
  fi
done

echo "═══ 结果：$passed 项通过，$failed 项失败 ═══"
[ "$failed" -eq 0 ]
