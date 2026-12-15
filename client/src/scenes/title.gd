## title.gd — 标题画面（入口场景）：开始游戏 / 设置（主音量、音乐音量、音效开关）/ 操作说明
## 入口在 project.godot 的 run/main_scene；「开始游戏」切到 src/scenes/main.tscn。
## main.tscn 自身不依赖本场景：headless 单测 / 工具直接加载 main.tscn 时照旧自动开第 1 波。
extends Control

signal start_requested()

var _starting: bool = false
var _settings_open: bool = false
var _settings_dim: ColorRect = null
var _settings_root: Control = null
var _settings_box: SettingsBox = null
var _settings_back_btn: Button = null

@onready var _title_label: Label = $Content/TitleLabel


func _ready() -> void:
	theme = GameTheme.build_theme()
	GameTheme.make_bold(_title_label)
	# 恢复上次设置的全屏状态（桌面 / 移动端；headless 无窗口忽略）
	var cfg := ConfigFile.new()
	if cfg.load("user://settings.cfg") == OK and bool(cfg.get_value("display", "fullscreen", false)):
		if DisplayServer.get_name() != "headless":
			DisplayServer.window_set_mode(DisplayServer.WINDOW_MODE_FULLSCREEN)
	$Content/StartButton.pressed.connect(_on_start_pressed)
	$Content/SettingsButton.pressed.connect(open_settings)


func _ensure_settings_ui() -> void:
	if _settings_root != null and is_instance_valid(_settings_root):
		return
	_settings_dim = ColorRect.new()
	_settings_dim.color = Color(0.02, 0.02, 0.05, 0.82)
	_settings_dim.set_anchors_preset(Control.PRESET_FULL_RECT)
	_settings_dim.mouse_filter = Control.MOUSE_FILTER_STOP
	add_child(_settings_dim)
	_settings_root = CenterContainer.new()
	_settings_root.set_anchors_preset(Control.PRESET_FULL_RECT)
	_settings_root.mouse_filter = Control.MOUSE_FILTER_IGNORE
	add_child(_settings_root)
	var panel := PanelContainer.new()
	panel.custom_minimum_size = Vector2(640, 0)
	panel.add_theme_stylebox_override("panel", GameTheme.panel_style())
	_settings_root.add_child(panel)
	var margin := MarginContainer.new()
	margin.add_theme_constant_override("margin_left", 30)
	margin.add_theme_constant_override("margin_right", 30)
	margin.add_theme_constant_override("margin_top", 24)
	margin.add_theme_constant_override("margin_bottom", 24)
	panel.add_child(margin)
	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 16)
	margin.add_child(vbox)
	var head := Label.new()
	head.text = "设置"
	head.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	head.add_theme_font_size_override("font_size", GameTheme.FS_TITLE)
	head.add_theme_color_override("font_color", GameTheme.ACCENT)
	GameTheme.make_bold(head)
	vbox.add_child(head)
	_settings_box = SettingsBox.new()
	vbox.add_child(_settings_box)
	_settings_box.ensure_built()
	_settings_back_btn = Button.new()
	_settings_back_btn.text = "返回"
	_settings_back_btn.custom_minimum_size = Vector2(320, 56)
	_settings_back_btn.size_flags_horizontal = Control.SIZE_SHRINK_CENTER
	_settings_back_btn.add_theme_font_size_override("font_size", GameTheme.FS_XL)
	_settings_back_btn.focus_mode = Control.FOCUS_NONE
	_settings_back_btn.pressed.connect(close_settings)
	vbox.add_child(_settings_back_btn)
	_settings_root.visible = false
	_settings_dim.visible = false


func open_settings() -> void:
	if _starting:
		return
	_ensure_settings_ui()
	_settings_box.refresh()
	_settings_open = true
	_settings_dim.visible = true
	_settings_root.visible = true


func close_settings() -> void:
	_settings_open = false
	if _settings_root != null:
		_settings_root.visible = false
	if _settings_dim != null:
		_settings_dim.visible = false


func is_settings_open() -> bool:
	return _settings_open


func _unhandled_input(event: InputEvent) -> void:
	if not (event is InputEventKey and event.pressed):
		return
	if event.keycode == KEY_ESCAPE and _settings_open:
		close_settings()
		get_viewport().set_input_as_handled()
	elif (event.keycode == KEY_ENTER or event.keycode == KEY_KP_ENTER) and not _settings_open:
		_on_start_pressed()
		get_viewport().set_input_as_handled()


func _on_start_pressed() -> void:
	if _starting:
		return
	_starting = true
	start_requested.emit()
	var sm: Node = get_node_or_null("/root/SoundManager")
	if sm != null:
		sm.play("ui_click", -6.0)
	get_tree().change_scene_to_file("res://src/scenes/main.tscn")
