## settings_box.gd — 设置块（主音量 / 音乐音量滑条 + 音效开关）
## 标题画面与暂停面板共用；直接读写 SoundManager（/root/SoundManager），持久化在 user://settings.cfg。
class_name SettingsBox
extends VBoxContainer

var _sm: Node = null
var _built: bool = false
var master_slider: HSlider = null
var bgm_slider: HSlider = null
var mute_btn: Button = null
var fullscreen_btn: Button = null
var _master_val: Label = null
var _bgm_val: Label = null


func _ready() -> void:
	ensure_built()


## 可重复调用：构建控件并刷新为当前 SoundManager 的值。父容器 add_child 之后可直接取 mute_btn / *_slider。
func ensure_built() -> void:
	if _built:
		return
	_built = true
	_sm = get_node_or_null("/root/SoundManager")
	add_theme_constant_override("separation", 10)
	var m: Array = _add_slider_row("主音量")
	master_slider = m[0]
	_master_val = m[1]
	master_slider.value_changed.connect(func(v: float):
		_master_val.text = "%d%%" % int(round(v))
		if _sm != null:
			_sm.set_master_volume(v / 100.0))
	var b: Array = _add_slider_row("音乐音量")
	bgm_slider = b[0]
	_bgm_val = b[1]
	bgm_slider.value_changed.connect(func(v: float):
		_bgm_val.text = "%d%%" % int(round(v))
		if _sm != null:
			_sm.set_bgm_volume(v / 100.0))
	mute_btn = Button.new()
	mute_btn.custom_minimum_size = Vector2(0, 52)
	mute_btn.add_theme_font_size_override("font_size", GameTheme.FS_LG)
	mute_btn.focus_mode = Control.FOCUS_NONE
	mute_btn.pressed.connect(_on_mute_pressed)
	add_child(mute_btn)
	fullscreen_btn = Button.new()
	fullscreen_btn.custom_minimum_size = Vector2(0, 52)
	fullscreen_btn.add_theme_font_size_override("font_size", GameTheme.FS_LG)
	fullscreen_btn.focus_mode = Control.FOCUS_NONE
	fullscreen_btn.pressed.connect(_on_fullscreen_pressed)
	add_child(fullscreen_btn)
	refresh()


func _add_slider_row(title_text: String) -> Array:
	var row := HBoxContainer.new()
	row.add_theme_constant_override("separation", 12)
	var name_l := Label.new()
	name_l.text = title_text
	name_l.custom_minimum_size = Vector2(110, 0)
	name_l.add_theme_font_size_override("font_size", GameTheme.FS_MD)
	name_l.add_theme_color_override("font_color", GameTheme.TEXT_MAIN)
	row.add_child(name_l)
	var sl := HSlider.new()
	sl.min_value = 0.0
	sl.max_value = 100.0
	sl.step = 5.0
	sl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	sl.custom_minimum_size = Vector2(0, 32)
	sl.focus_mode = Control.FOCUS_NONE
	# 暗色轨道 + 金色进度（默认 HSlider 是亮灰主题，在暗底上很突兀）
	var track := StyleBoxFlat.new()
	track.bg_color = Color(0.06, 0.08, 0.13, 0.95)
	track.border_color = Color(0.55, 0.62, 0.78, 0.35)
	track.set_border_width_all(1)
	track.set_corner_radius_all(4)
	track.content_margin_top = 5
	track.content_margin_bottom = 5
	sl.add_theme_stylebox_override("slider", track)
	var fill := StyleBoxFlat.new()
	fill.bg_color = GameTheme.ACCENT
	fill.set_corner_radius_all(4)
	fill.content_margin_top = 5
	fill.content_margin_bottom = 5
	sl.add_theme_stylebox_override("grabber_area", fill)
	sl.add_theme_stylebox_override("grabber_area_highlight", fill)
	row.add_child(sl)
	var val := Label.new()
	val.custom_minimum_size = Vector2(64, 0)
	val.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
	val.add_theme_font_size_override("font_size", GameTheme.FS_BODY)
	val.add_theme_color_override("font_color", GameTheme.TEXT_DIM)
	row.add_child(val)
	add_child(row)
	return [sl, val]


func refresh() -> void:
	ensure_built()
	var mv: float = 1.0
	var bv: float = 0.25
	var mu: bool = false
	if _sm != null:
		mv = float(_sm.master_volume)
		bv = float(_sm.bgm_volume)
		mu = bool(_sm.muted)
	master_slider.set_value_no_signal(round(mv * 100.0))
	_master_val.text = "%d%%" % int(round(mv * 100.0))
	bgm_slider.set_value_no_signal(round(bv * 100.0))
	_bgm_val.text = "%d%%" % int(round(bv * 100.0))
	mute_btn.text = "音效：%s" % ("关" if mu else "开")
	if fullscreen_btn != null:
		var fs: bool = DisplayServer.window_get_mode() == DisplayServer.WINDOW_MODE_FULLSCREEN
		fullscreen_btn.text = "全屏：%s" % ("开" if fs else "关")


func _on_fullscreen_pressed() -> void:
	var is_fs: bool = DisplayServer.window_get_mode() == DisplayServer.WINDOW_MODE_FULLSCREEN
	if is_fs:
		DisplayServer.window_set_mode(DisplayServer.WINDOW_MODE_WINDOWED)
	else:
		DisplayServer.window_set_mode(DisplayServer.WINDOW_MODE_FULLSCREEN)
	var cfg := ConfigFile.new()
	cfg.load("user://settings.cfg")
	cfg.set_value("display", "fullscreen", not is_fs)
	cfg.save("user://settings.cfg")
	refresh()


func _on_mute_pressed() -> void:
	if _sm == null:
		return
	_sm.set_muted(not _sm.muted)
	if not _sm.muted:
		_sm.play("ui_click", -6.0)
	refresh()
