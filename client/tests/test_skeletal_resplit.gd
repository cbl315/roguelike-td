## test_skeletal_resplit.gd — 骨骼拆分绘制换贴图后重拆（headless）
## 规则：draw_split 发现传入的贴图和上次拆的不是同一张，就按新贴图重拆头 / 躯干 / 腿。
## 回归（2026-12 MCP 实测）：原先只在 _parts 为空时拆一次，进化换装后 _sprite_tex 换成了 v2 / v3 / 半魔化，
## 画出来的还是基础形态——三张法相立绘在游戏里从没显示过。
## 运行：godot --headless --path client -s tests/test_skeletal_resplit.gd
extends SceneTree

const SkeletalJuice := preload("res://src/core/skeletal_juice.gd")

var _frames := 0
var _passed := [0]
var _failed := [0]
var _juice = null
var _canvas: Node2D
var _tex_a: Texture2D
var _tex_b: Texture2D


## 只负责在 _draw 里按当前贴图调一次 draw_split 的画布
class DrawCanvas extends Node2D:
	var juice = null
	var tex: Texture2D = null

	func _draw() -> void:
		if tex != null:
			juice.draw_split(tex, self)


func _process(_delta: float) -> bool:
	_frames += 1
	if _frames == 2:
		_setup()
	elif _frames == 4:
		_paint(_tex_a)
	elif _frames == 6:
		_check(_parts_tex() == _tex_a, "首次绘制：拆的是当前贴图", str(_parts_tex()))
		_paint(_tex_b)
	elif _frames == 8:
		# 换成 12×12 的贴图：不只是换 atlas，部件的区域也要按新尺寸重算（头部占顶部 32% → 高 3）
		var head: AtlasTexture = _juice._parts.get("head")
		_check(_parts_tex() == _tex_b and head != null and head.get_size() == Vector2(12, 3),
			"换贴图重画：部件按新贴图重拆", "%s %s" % [_parts_tex(), head.get_size() if head != null else "无"])
		_paint(_tex_a)
	elif _frames == 10:
		_check(_parts_tex() == _tex_a, "换回原贴图：也重拆", str(_parts_tex()))
		_finish()
	elif _frames > 20:
		_finish()
	return false


func _setup() -> void:
	_juice = SkeletalJuice.new()
	_canvas = DrawCanvas.new()
	_canvas.juice = _juice
	root.add_child(_canvas)
	_tex_a = ImageTexture.create_from_image(Image.create(8, 8, false, Image.FORMAT_RGBA8))
	_tex_b = ImageTexture.create_from_image(Image.create(12, 12, false, Image.FORMAT_RGBA8))


## 换贴图并排队重画：_draw 在本帧消息队列 flush 时执行
func _paint(tex: Texture2D) -> void:
	_canvas.tex = tex
	_canvas.queue_redraw()


func _parts_tex() -> Texture2D:
	var head: AtlasTexture = _juice._parts.get("head")
	return head.atlas if head != null else null


func _finish() -> void:
	print("========================================")
	if _failed[0] == 0 and _passed[0] > 0:
		print("  🎉 全部通过！")
	else:
		print("  ⚠️ 有 %d 个失败" % _failed[0])
	print("========================================")
	quit(1 if _failed[0] > 0 or _passed[0] == 0 else 0)


func _check(cond: bool, title: String, detail: String) -> void:
	if cond:
		print("  ✅ PASS: %s" % title)
		_passed[0] += 1
	else:
		print("  ❌ FAIL: %s（%s）" % [title, detail])
		_failed[0] += 1
