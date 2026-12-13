## test_num_fmt.gd — 大数缩写（headless）
## 飘字 / 结算 / 面板 / 大厅共用一套口径：万 → 亿 → 万亿 → 京，阈值以下整数原样。
## 运行：godot --headless --path client -s tests/test_num_fmt.gd
extends SceneTree

var _frames := 0


func _process(_delta: float) -> bool:
	_frames += 1
	if _frames == 3:
		_run()
	return false


func _run() -> void:
	print("========================================")
	print("  大数缩写 NumFmt")
	print("========================================")
	var NumFmt: GDScript = load("res://src/core/num_fmt.gd")
	var passed := 0
	var failed := 0
	# [输入, 阈值, 期望]
	var cases: Array = [
		# 飘字口径（阈值 10000）：四位数原样
		[0.0, 10000.0, "0"], [1.0, 10000.0, "1"], [999.0, 10000.0, "999"], [9999.0, 10000.0, "9999"],
		[123.0, 10000.0, "123"],
		# 万 / 亿 / 万亿 / 京：尾数 ≥1000 取整、≥10 一位、其余两位，去掉末尾 0
		[10000.0, 10000.0, "1万"], [15000.0, 10000.0, "1.5万"], [12345.0, 10000.0, "1.23万"],
		[123456.0, 10000.0, "12.3万"], [1234567.0, 10000.0, "123.5万"], [12345678.0, 10000.0, "1235万"],
		[1.0e8, 10000.0, "1亿"], [1.23456789e8, 10000.0, "1.23亿"], [1.7e12, 10000.0, "1.7万亿"],
		[3.6e13, 10000.0, "36万亿"], [1.0e16, 10000.0, "1京"], [7.0e11, 10000.0, "7000亿"],
		# 四舍五入进位：9999.6万 → 1亿；1.996 亿 → 2亿
		[99996000.0, 10000.0, "1亿"], [199600000.0, 10000.0, "2亿"],
		# 实战量级：第 30 波 Boss 3.6e13 血吃 15% 大招；1.3e12 的 DPS
		[3.6e13 * 0.15, 1000.0, "5.4万亿"], [1.3e12, 1000.0, "1.3万亿"],
		# 面板 / 结算口径（阈值 1000）
		[999.0, 1000.0, "999"], [1000.0, 1000.0, "1000"], [1500.0, 1000.0, "1500"], [12345.0, 1000.0, "1.23万"],
		# 负数
		[-15000.0, 10000.0, "-1.5万"], [-999.0, 10000.0, "-999"],
	]
	for c in cases:
		var got: String = NumFmt.short(float(c[0]), float(c[1]))
		if got == String(c[2]):
			passed += 1
		else:
			failed += 1
			print("  ❌ FAIL: short(%s, %s) = \"%s\"（期望 \"%s\"）" % [c[0], c[1], got, c[2]])
	if failed == 0:
		print("  ✅ PASS: %d 个用例全部一致（整数 / 万 / 亿 / 万亿 / 京 / 进位 / 负数）" % passed)
	# 大数不再出现十几位整数：飘字文本宽度有上限
	var longest: int = 0
	for e in range(0, 20):
		longest = maxi(longest, NumFmt.short(pow(10.0, e) * 1.234567).length())
	if longest <= 7:
		print("  ✅ PASS: 10^0–10^19 的缩写最长 %d 个字符" % longest)
		passed += 1
	else:
		print("  ❌ FAIL: 缩写最长 %d 个字符" % longest)
		failed += 1
	# 飘字绘制宽度：draw_string 会把超出 width 的字符从末尾直接裁掉。原先文本框写死「两个字宽」，
	# 「1.1万」的「万」被裁掉（玩家只看到「1.1」），四位数也丢掉最后一位。现在按字体实测宽度。
	var width_failed := 0
	var FloatingText: GDScript = load("res://src/scenes/entities/floating_text.gd")
	var font: Font = load("res://src/assets/fonts/NotoSansSC-subset.otf")
	if font == null or FloatingText == null:
		print("  ❌ FAIL: 飘字宽度用例加载字体 / 脚本失败")
		width_failed += 1
	else:
		for sample in ["9999", "1.1万", "1235万", "5.4万亿", "1.3万亿"]:
			for fs in [24, 32, 40]:
				var need: float = font.get_string_size(sample, HORIZONTAL_ALIGNMENT_LEFT, -1, fs).x
				var old_box: float = fs * 2.0
				var got: float = FloatingText.text_width(sample, fs)
				if need <= old_box:
					print("  ❌ FAIL: \"%s\"（%d 号）实测宽 %.1f 没有超过旧的两字宽 %.1f——这条用例失去意义" % [sample, fs, need, old_box])
					width_failed += 1
				elif got < need:
					print("  ❌ FAIL: \"%s\"（%d 号）绘制宽 %.1f < 实测宽 %.1f，会被裁字" % [sample, fs, got, need])
					width_failed += 1
		if width_failed == 0:
			print("  ✅ PASS: 四位数 / 带单位的飘字宽度都按实测给足（旧的两字宽框会裁掉末尾字符）")
			passed += 1
		else:
			failed += width_failed

	print("\n========================================")
	print("  结果: %d passed, %d failed" % [passed, failed])
	if failed == 0:
		print("  🎉 全部通过！")
	print("========================================")
	quit(1 if failed > 0 else 0)
