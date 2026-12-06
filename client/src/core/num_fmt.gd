## num_fmt.gd — 大数缩写：伤害飘字 / 结算 / 角色面板 / 大厅 DPS 共用一套口径。
## 进位单位每 1e4 一级（万 → 亿 → 万亿 → 京）；UI 字体子集里没有「垓」及更高级的单位，
## 再往上落到科学计数法。阈值以下四舍五入按整数原样显示。
## 用法：const NumFmt := preload("res://src/core/num_fmt.gd")，NumFmt.short(v)
extends RefCounted

const _UNITS: Array = [["", 1.0], ["万", 1e4], ["亿", 1e8], ["万亿", 1e12], ["京", 1e16]]


## threshold：低于它的数按整数原样显示（飘字 10000——四位数还读得过来；面板 / 结算 1000）
static func short(v: float, threshold: float = 10000.0) -> String:
	var a: float = absf(v)
	if a < threshold or a < 1.0:
		return "%d" % roundi(v)
	var idx: int = 0
	while idx + 1 < _UNITS.size() and a >= float(_UNITS[idx + 1][1]):
		idx += 1
	var m: float = a / float(_UNITS[idx][1])
	var s: String = _mantissa(m)
	if s == "10000":   # 9999.6万 这类四舍五入进位到下一级；已是最高级（≥1e20）→ 科学计数法
		if idx + 1 >= _UNITS.size():
			return "%s%.0f×10^%d" % ["-" if v < 0.0 else "", m / 10000.0, (idx + 1) * 4]
		idx += 1
		s = "1"
	return ("-" if v < 0.0 else "") + s + String(_UNITS[idx][0])


## 尾数：≥1000 取整、≥10 一位小数、其余两位，去掉末尾的 0（1.50 → 1.5，2.00 → 2）
static func _mantissa(m: float) -> String:
	var s: String
	if m >= 1000.0:
		s = "%.0f" % m
	elif m >= 10.0:
		s = "%.1f" % m
	else:
		s = "%.2f" % m
	if s.contains("."):
		while s.ends_with("0"):
			s = s.left(s.length() - 1)
		if s.ends_with("."):
			s = s.left(s.length() - 1)
	return s
