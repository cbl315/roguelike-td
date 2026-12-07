## floor_renderer.gd — 房间地板。
## 石板贴图（tools/gen_proc_art.py floor 生成：1024² 无缝，按世界坐标 1:1 平铺——不拉伸，所以不糊）
## + 淡网格线（距离参照）+ 边框微光 + 屏幕暗角。
## 普通波 = dungeon 蓝黑板岩 / Boss 波 = arena 余烬裂缝 / w20+ = heaven 紫玉金脉，切换时交叉淡入。
## bg/bg_*.png 那三张整幅场景插画不再使用（带水印和 UI，铺 3000×2000 要么糊要么抢主体，见 5a847d4）。
extends Node2D
class_name FloorRenderer

var room_rect := GameConst.ROOM_RECT
const GRID_SIZE := 80.0

const COL_FLOOR_B := Color("0C1220")   # 兜底底色（贴图没生成时整块地板就是这个色）
const MODES := {
	"dungeon": {
		"tile": "res://src/assets/bg/floor_dungeon.png",
		"grid": Color(0.26, 0.36, 0.56, 0.10), "glow": Color(0.25, 0.35, 0.6, 0.18),
	},
	"arena": {
		"tile": "res://src/assets/bg/floor_arena.png",
		"grid": Color(1.0, 0.55, 0.3, 0.06), "glow": Color(0.95, 0.4, 0.2, 0.24),
	},
	"heaven": {
		"tile": "res://src/assets/bg/floor_heaven.png",
		"grid": Color(1.0, 0.85, 0.5, 0.07), "glow": Color(1.0, 0.84, 0.45, 0.22),
	},
}
const VIGNETTE := "res://src/assets/ui/vignette.png"

var _mode: String = "dungeon"
var _prev_mode: String = ""   # 切换中：正在淡出的上一种
var _blend: float = 1.0       # 当前贴图的不透明度（0 → 1 交叉淡入）
var _tiles: Dictionary = {}


func _ready() -> void:
	# 原先 z_index = -1：排在 Background 底色矩形下面，整块地板一直被盖着没显示出来。默认层在它之后绘制。
	texture_filter = CanvasItem.TEXTURE_FILTER_LINEAR   # 石板有细颗粒：最近邻在非整数缩放下会闪成噪点
	for key in MODES:
		var path: String = MODES[key]["tile"]
		_tiles[key] = load(path) if ResourceLoader.exists(path) else null
	# 屏幕暗角：夹在战场（层 0）和 HUD（层 10）之间
	var vig: Texture2D = load(VIGNETTE) if ResourceLoader.exists(VIGNETTE) else null
	if vig:
		var layer := CanvasLayer.new()
		layer.name = "Vignette"
		layer.layer = 5
		var tr := TextureRect.new()
		tr.texture = vig
		tr.set_anchors_preset(Control.PRESET_FULL_RECT)
		tr.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
		tr.stretch_mode = TextureRect.STRETCH_SCALE
		tr.mouse_filter = Control.MOUSE_FILTER_IGNORE
		layer.add_child(tr)
		add_child(layer)


func _draw() -> void:
	var pos := room_rect.position
	var sz := room_rect.size
	var rect := Rect2(pos, sz)
	draw_rect(rect, COL_FLOOR_B)
	var tile: Texture2D = _tiles.get(_mode)
	if tile != null and _blend < 1.0 and _prev_mode != "":
		var prev: Texture2D = _tiles.get(_prev_mode)
		if prev != null:
			draw_texture_rect(prev, rect, true)
	if tile != null:
		draw_texture_rect(tile, rect, true, Color(1.0, 1.0, 1.0, _blend))
	# 淡网格线：石板是不规则拼接的，靠这层 80px 网格给玩家距离感
	var cols: int = ceili(sz.x / GRID_SIZE)
	var rows: int = ceili(sz.y / GRID_SIZE)
	var grid: Color = MODES[_mode]["grid"]
	for gx in range(cols + 1):
		var x := pos.x + gx * GRID_SIZE
		draw_line(Vector2(x, pos.y), Vector2(x, pos.y + sz.y), grid, 1.0)
	for gy in range(rows + 1):
		var y := pos.y + gy * GRID_SIZE
		draw_line(Vector2(pos.x, y), Vector2(pos.x + sz.x, y), grid, 1.0)
	# 边框微光（4 层递减）
	var glow: Color = MODES[_mode]["glow"]
	for i in range(4):
		var r2 := rect.grow((i + 1) * 6.0)
		var a: float = glow.a * (1.0 - float(i) / 4.0)
		draw_rect(r2, Color(glow.r, glow.g, glow.b, a), false, 2.0)


## gm 每波开头调用。"none" / "dungeon" = 普通波，"boss" / "arena" = Boss 波，"final" / "heaven" = w20+。
func set_bg_mode(mode: String) -> void:
	var next: String = mode
	match mode:
		"none":
			next = "dungeon"
		"boss":
			next = "arena"
		"final":
			next = "heaven"
	if next == _mode or not MODES.has(next):
		return
	_prev_mode = _mode
	_mode = next
	_blend = 0.0
	queue_redraw()
	var tw := create_tween()
	tw.tween_method(_set_blend, 0.0, 1.0, 0.6)


func _set_blend(v: float) -> void:
	_blend = v
	queue_redraw()
	if v >= 1.0:
		_prev_mode = ""
