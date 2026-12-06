## test_font_coverage.gd — UI 字体字形覆盖（headless）
## 背景：界面字体 NotoSansSC-subset.otf 是按字裁过的子集，数据 / 界面文案里新写了子集外的字，
## 运行时就显示成方框（不会报错，只能靠肉眼发现）。
## 扫描范围：client/data/*.json 的全部字符串 + client/src/**/*.gd 的字符串字面量（注释不算）。
## 运行：godot --headless --path client -s tests/test_font_coverage.gd
extends SceneTree

const FONT_PATH := "res://src/assets/fonts/NotoSansSC-subset.otf"
const SRC_DIR := "res://src"
const DATA_DIR := "res://data"
## 已知缺字：bonds.json 里 7 个生僻字。子集字体里没有，由系统字体回退显示（导入配置
## allow_system_fallback=true；Mac / Windows / 移动端都有中文字体，不会方框，只是字形不是同一套）。
## 想补进字体：uv run tools/build_ui_font_subset.py（见脚本头注释）。
const KNOWN_FALLBACK := "岚崛沌湮焱薰迦"

var _frames := 0
var _missing: Dictionary = {}   # 字 → 首次出现的文件名
var _font: Font = null
var _n_strings: int = 0


func _process(_delta: float) -> bool:
	_frames += 1
	if _frames == 3:
		_run()
	return false


func _run() -> void:
	print("========================================")
	print("  UI 字体字形覆盖测试")
	print("========================================")
	_font = load(FONT_PATH)
	for f in DirAccess.get_files_at(DATA_DIR):
		if f.get_extension() == "json":
			_check_json("%s/%s" % [DATA_DIR, f])
	_scan_dir(SRC_DIR)
	var keys: Array = _missing.keys()
	keys.sort()
	if keys.is_empty():
		print("  ✅ PASS: %d 条字符串的非 ASCII 字符全部在字体子集里（数据 + src 脚本字面量）" % _n_strings)
		print("\n========================================")
		print("  结果: 1 passed, 0 failed")
		print("========================================")
		quit(0)
		return
	var sample: Array = []
	for k in keys:
		sample.append("「%s」U+%04X @ %s" % [k, String(k).unicode_at(0), _missing[k]])
	print("  ❌ FAIL: %d 个字符不在 UI 字体里（会显示成方框），共扫 %d 条字符串：" % [keys.size(), _n_strings])
	for s in sample.slice(0, 60):
		print("    " + s)
	print("\n  修法：换成熟字，或补进字体子集（uv run tools/build_ui_font_subset.py）")
	print("\n========================================")
	print("  结果: 0 passed, 1 failed")
	print("========================================")
	quit(1)


func _scan_dir(path: String) -> void:
	for f in DirAccess.get_files_at(path):
		if f.get_extension() == "gd":
			var fa := FileAccess.open("%s/%s" % [path, f], FileAccess.READ)
			if fa == null:
				continue
			var src: String = fa.get_as_text()
			fa.close()
			for lit in _string_literals(src):
				_check_string(lit, "%s/%s" % [path, f])
	for d in DirAccess.get_directories_at(path):
		if d.begins_with("."):
			continue
		_scan_dir("%s/%s" % [path, d])


func _check_json(path: String) -> void:
	var fa := FileAccess.open(path, FileAccess.READ)
	if fa == null:
		return
	var parsed: Variant = JSON.parse_string(fa.get_as_text())
	fa.close()
	_walk(parsed, path)


func _walk(v: Variant, path: String) -> void:
	if v is String:
		_check_string(v, path)
	elif v is Dictionary:
		for x in v.values():
			_walk(x, path)
	elif v is Array:
		for x in v:
			_walk(x, path)


func _check_string(s: String, path: String) -> void:
	_n_strings += 1
	for i in s.length():
		var code: int = s.unicode_at(i)
		# 只查非 ASCII。emoji / 符号（箭头、杂项符号、表情区）由系统字体回退，是设计如此，不要求子集里有；
		# 控制字符（换行 / 制表）也不算
		if code < 128 or code == 10 or code == 9:
			continue
		if (code >= 0x2190 and code <= 0x2BFF) or (code >= 0x1F000 and code <= 0x1FAFF) or code == 0xFE0F:
			continue
		if KNOWN_FALLBACK.contains(s[i]):
			continue
		if not _font.has_char(code) and not _missing.has(s[i]):
			_missing[s[i]] = path.get_file()


## 取出源码里的字符串字面量；注释（# 到行尾，字符串外）跳过，\ 转义不当作结束引号
func _string_literals(src: String) -> PackedStringArray:
	var out: PackedStringArray = []
	var i: int = 0
	var n: int = src.length()
	while i < n:
		var c: String = src[i]
		if c == "#":
			while i < n and src[i] != "\n":
				i += 1
		elif c == "\"":
			i += 1
			var start: int = i
			while i < n and src[i] != "\"":
				if src[i] == "\\":
					i += 1
				i += 1
			out.append(src.substr(start, i - start))
		i += 1
	return out
