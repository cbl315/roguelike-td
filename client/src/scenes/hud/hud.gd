## hud.gd — 战斗 HUD：波次/核心血条/敌人数/结算 + 羁绊/装备触发按钮 + Tab 角色面板
extends Control
class_name HUD

signal bond_picker_requested()
signal char_panel_toggled()
signal equipment_picker_requested()   # M3: 装备升级
signal restart_requested()            # 结算画面按 R 重开
signal ult_requested()                # 大招按钮（Q 键等价，移动端入口）
signal boss_debuff_reroll_requested() # 应对道具：换（GDD §13）
signal boss_debuff_remove_requested() # 应对道具：删

var _char_panel: Control = null   # #6: Tab 角色面板（动态创建）

# ── Boss 波 UI（2026-11 Boss 设计轮）：大血条 + 出场横幅 + 击杀大字 + 背景色调 ──
var _boss_bar: ProgressBar = null
var _boss_name_label: Label = null
var _boss_effect_label: Label = null   # Boss 名下方：本波 debuff 效果说明（整波常驻）
var _active_debuff_desc: String = ""   # 本波 debuff 的效果说明（show_boss_debuff_banner 写入）
var _boss_dim: ColorRect = null
var _boss_banner_label: Label = null
var _boss_portrait: TextureRect = null
var _boss_portrait_idx: int = -1
var _forecast_icon: TextureRect = null
var _boss_banner_timer: float = 0.0
const POS_BOSS_BAR := Vector2(660, 26)     # 顶部中央大血条




func _setup_boss_ui() -> void:
	# Boss 波红色氛围层（战斗区之上、HUD 之下）
	_boss_dim = ColorRect.new()
	_boss_dim.color = Color(0.25, 0.05, 0.05, 0.0)   # 默认全透明
	_boss_dim.set_anchors_preset(Control.PRESET_FULL_RECT)
	_boss_dim.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_boss_dim.z_index = -1
	add_child(_boss_dim)
	# 大血条 + Boss 名
	_boss_bar = ProgressBar.new()
	_boss_bar.position = POS_BOSS_BAR
	_boss_bar.size = Vector2(600, 22)
	_boss_bar.min_value = 0.0
	_boss_bar.max_value = 1.0
	_boss_bar.show_percentage = false
	_boss_bar.modulate = Color(0.95, 0.3, 0.25)
	_boss_bar.visible = false
	add_child(_boss_bar)
	_boss_name_label = Label.new()
	_boss_name_label.position = POS_BOSS_BAR + Vector2(0, 24)
	_boss_name_label.size = Vector2(600, 24)
	# Boss 立绘（大血条左侧，出场/狂暴切换——VFX 资源批次）
	_boss_portrait = TextureRect.new()
	_boss_portrait.position = POS_BOSS_BAR + Vector2(-92, -32)
	_boss_portrait.size = Vector2(88, 88)
	_boss_portrait.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	_boss_portrait.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
	_boss_portrait.visible = false
	add_child(_boss_portrait)
	_boss_name_label.horizontal_alignment = 1
	_boss_name_label.add_theme_font_size_override("font_size", 18)
	_boss_name_label.add_theme_color_override("font_color", Color(1.0, 0.6, 0.5))
	_boss_name_label.visible = false
	add_child(_boss_name_label)
	# Boss 名下方常驻一行 debuff 效果说明（整波都在：打的时候看得见它到底在削什么）
	_boss_effect_label = Label.new()
	_boss_effect_label.position = POS_BOSS_BAR + Vector2(0, 48)
	_boss_effect_label.size = Vector2(600, 22)
	_boss_effect_label.horizontal_alignment = 1
	_boss_effect_label.add_theme_font_size_override("font_size", 15)
	_boss_effect_label.add_theme_color_override("font_color", Color(1.0, 0.78, 0.6))
	_boss_effect_label.visible = false
	add_child(_boss_effect_label)
	# 出场横幅（复用突破演出层样式：红色大字）
	_boss_banner_label = Label.new()
	_boss_banner_label.position = Vector2(260, 380)
	_boss_banner_label.size = Vector2(1400, 120)
	_boss_banner_label.horizontal_alignment = 1
	_boss_banner_label.add_theme_font_size_override("font_size", 52)
	_boss_banner_label.add_theme_color_override("font_color", Color(1.0, 0.4, 0.3))
	_boss_banner_label.visible = false
	_breakthrough_layer.add_child(_boss_banner_label)


func _on_boss_spawned(boss_name: String, max_hp: float) -> void:
	# 氛围 + 血条 + 横幅 + 立绘（按当前波次 %3 与 spawner 选图一致）
	if _boss_dim:
		_boss_dim.color = Color(0.25, 0.05, 0.05, 0.18)
	if _boss_portrait:
		_boss_portrait_idx = Engine.get_process_frames()   # 兜底，gm 会用准确波次覆盖
		var wv: int = get_tree().current_scene.get("current_wave") if get_tree().current_scene and "current_wave" in get_tree().current_scene else 0
		_boss_portrait_idx = int(wv) % 3
		var pt: Texture2D = SpriteAtlas.get_boss_portrait_tex(_boss_portrait_idx, false)
		if pt:
			_boss_portrait.texture = pt
			_boss_portrait.visible = true
	if _boss_bar:
		_boss_bar.visible = true
		_boss_bar.max_value = max_hp
		_boss_bar.value = max_hp
	if _boss_name_label:
		_boss_name_label.text = "⚔ BOSS · %s ⚔" % boss_name
		_boss_name_label.visible = true
	if _boss_effect_label:
		# 效果说明取自本波开场横幅（show_boss_debuff_banner 先于 Boss 出场 1 秒）
		var has_desc: bool = _active_debuff_desc != ""
		_boss_effect_label.text = _active_debuff_desc
		_boss_effect_label.visible = has_desc
	if _boss_banner_label:
		_boss_banner_label.text = "⚠ BOSS 降临 · %s ⚠" % boss_name
		_boss_banner_label.modulate.a = 1.0
		_boss_banner_label.scale = Vector2(1.5, 1.5)
		_boss_banner_label.visible = true
		_boss_banner_timer = 2.6
	# 这里原有一条 Toast「⚔ 第 %d 波 BOSS」——波次号取的是 Engine.get_process_frames() % 30 + 1（帧数当波次），
	# 且出场时会把 1 秒前刚弹出的 debuff 预告（带效果说明）盖掉。横幅 + 血条已是出场反馈，Toast 删掉。


func _on_boss_hp(hp: float, max_hp: float) -> void:
	if _boss_bar and _boss_bar.visible:
		_boss_bar.value = hp
		# 血 <50% → 狂暴立绘（与 Boss AI 阶段转换同步）
		if _boss_portrait and _boss_portrait.visible and max_hp > 0 and hp < max_hp * 0.5:
			var et: Texture2D = SpriteAtlas.get_boss_portrait_tex(_boss_portrait_idx, true)
			if et and _boss_portrait.texture != et:
				_boss_portrait.texture = et


func _on_boss_defeated(_boss_name: String) -> void:
	_hide_boss_ui()


## Boss 击杀大字（金色，复用横幅样式）
func show_boss_defeated_banner() -> void:
	if _boss_banner_label:
		_boss_banner_label.text = "★ BOSS 击杀 ★"
		_boss_banner_label.add_theme_color_override("font_color", Color(1.0, 0.85, 0.3))
		_boss_banner_label.modulate.a = 1.0
		_boss_banner_label.scale = Vector2(1.3, 1.3)
		_boss_banner_label.visible = true
		_boss_banner_timer = 1.8
	# 恢复横幅红色默认（下次 Boss 出场）
		_boss_banner_label.add_theme_color_override("font_color", Color(1.0, 0.4, 0.3))


func hide_boss_ui() -> void:
	_hide_boss_ui()


func _hide_boss_ui() -> void:
	if _boss_portrait:
		_boss_portrait.visible = false
	if _boss_dim:
		_boss_dim.color = Color(0.25, 0.05, 0.05, 0.0)
	if _boss_bar:
		_boss_bar.visible = false
	if _boss_name_label:
		_boss_name_label.visible = false
	if _boss_effect_label:
		_boss_effect_label.visible = false
	_active_debuff_desc = ""


# ── 布局常量区（UI 场景化前的集中管理；P2-⑥ 债务缓解）──
const POS_TOP_RIGHT := Vector2(1500, 0)      # 右上信息区原点（核心血条/能量条/预告条）
const POS_FORECAST_BTNS := Vector2(1500, 128)  # Boss 预告换/删按钮
const POS_RESULT := Vector2(560, 400)        # 结算面板文字区
var _toast_label: Label = null    # 居中临时提示（突破境界）
var _toast_timer: float = 0.0     # Toast 剩余显示时间
var _result_shown: bool = false   # 结算画面显示中（R 键重开用）
var _result_dim: ColorRect = null # 结算画面的压暗背板
var _ult_bar: ProgressBar = null  # 大招能量条
var _forecast_label: Label = null # 下一个 Boss debuff 预告
var _forecast_desc: Label = null  # 预告条下方：debuff 效果说明
const NumFmt := preload("res://src/core/num_fmt.gd")   # 大数缩写（结算 / 面板共用口径）
var _forecast_reroll: Button = null
var _forecast_remove: Button = null
var _forecast_cache: Dictionary = {}   # 最近一次预告数据（金币变化时刷新按钮态）
var _breakthrough_layer: CanvasLayer = null   # 突破演出层（大厅遮罩之上）
var _breakthrough_label: Label = null
var _breakthrough_timer: float = 0.0
var _big_banner_queue: Array = []   # 等待中的大字演出 [[text, color, 带金闪顿帧], …]——同屏只挂一条
var _fb_breakthrough: FeedbackPlayerLite = null   # 金闪+顿帧

@onready var _wave_label: Label = $WaveLabel
@onready var _timer_label: Label = $TimerLabel
@onready var _enemy_label: Label = $EnemyLabel
@onready var _gold_label: Label = $GoldLabel
@onready var _hp_bar: ProgressBar = $CoreHPBar
@onready var _hp_label: Label = $CoreHPLabel
@onready var _result_label: Label = $ResultLabel
@onready var _bond_btn: Button = $SideButtons/BondButton
@onready var _equip_btn: Button = $SideButtons/EquipButton
@onready var _char_btn: Button = $SideButtons/CharButton


func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS   # 暂停（大厅）时 _process 也跑，Toast 能淡出
	_result_label.visible = false
	_bond_btn.pressed.connect(_on_bond_btn)
	_equip_btn.pressed.connect(_on_equip_btn)
	_char_btn.pressed.connect(_on_char_btn)
	# 创建 Toast 提示（突破境界）
	_toast_label = Label.new()
	_toast_label.set_anchors_preset(Control.PRESET_CENTER_TOP)
	_toast_label.offset_top = 120
	_toast_label.add_theme_font_size_override("font_size", 32)
	_toast_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_toast_label.visible = false
	add_child(_toast_label)
	# 连接信号
	EventBus.bond_devoured.connect(_on_bond_devoured)
	EventBus.ult_energy_changed.connect(update_ult_energy)
	EventBus.boss_spawned.connect(_on_boss_spawned)
	EventBus.boss_hp_changed.connect(_on_boss_hp)
	EventBus.boss_defeated.connect(_on_boss_defeated)
	# 方案 A：暗色魔幻主题（全 HUD 控件统一样式）
	theme = GameTheme.build_theme()
	_setup_ult_ui()
	_setup_breakthrough_ui()
	_setup_boss_ui()   # Boss UI（依赖 _breakthrough_layer，须在其后）
	_setup_forecast_ui()


func _process(delta: float) -> void:
	# Toast 倒计时 + 淡出（process_mode=ALWAYS 保证暂停时也运行）
	if _toast_timer > 0:
		_toast_timer -= delta
		if _toast_timer <= 0:
			_toast_label.visible = false
		elif _toast_timer < 0.5:
			_toast_label.modulate.a = _toast_timer / 0.5
	# 突破演出：大字弹入（1.6→1.0）+ 尾段淡出
	# 回归（2026-12-06 MCP 实测）：这段原先嵌在下面 Boss 横幅的 if 里——不在 Boss 横幅期间，计时走完
	# 也不隐藏，第一次吞噬升境后金字就一直以 1.6 倍盖在英雄位置。
	if _breakthrough_timer > 0.0:
		_breakthrough_timer -= delta
		if _breakthrough_timer <= 0.0:
			_breakthrough_label.visible = false
		else:
			var s: float = maxf(1.0, 1.0 + 0.6 * _breakthrough_timer / 2.2)   # 前 ~0.8s 从 1.6 收到 1.0
			_breakthrough_label.scale = Vector2(s, s)
			_breakthrough_label.modulate.a = 1.0 if _breakthrough_timer >= 0.5 else _breakthrough_timer / 0.5
	# 当前一条演完 → 接下排队的（升境 + 联动同时触发时依次出，不互相顶掉）
	if _breakthrough_timer <= 0.0 and not _big_banner_queue.is_empty():
		_play_big_banner(_big_banner_queue.pop_front())
	if _boss_banner_timer > 0:
		_boss_banner_timer -= delta
		if _boss_banner_timer <= 0 and _boss_banner_label:
			_boss_banner_label.visible = false
		else:
			# 横幅弹出缩放动画（1.5→1.0）
			var t: float = clampf(_boss_banner_timer / 2.6, 0.0, 1.0)
			_boss_banner_label.scale = Vector2.ONE.lerp(Vector2(1.5, 1.5), t * 0.4)
	# 波次开始大字（回归 2026-12-06：这个 tick 从未被调用 → 「⚡ WAVE n ⚡」整波挂在屏幕上）
	_tick_wave_banner(delta)


var _kill_streak_label: Label = null
var _wave_banner_label: Label = null
var _wave_banner_timer: float = 0.0


## 波次开始大字（VFX 批次六）
func show_wave_start(wave: int, is_boss: bool) -> void:
	if _wave_banner_label == null:
		_wave_banner_label = Label.new()
		_wave_banner_label.position = Vector2(360, 200)
		_wave_banner_label.size = Vector2(1200, 80)
		_wave_banner_label.pivot_offset = Vector2(600, 40)   # 缩放以中心为轴（默认左上角，放大时会往右下偏）
		_wave_banner_label.horizontal_alignment = 1
		_wave_banner_label.add_theme_font_size_override("font_size", 42)
		add_child(_wave_banner_label)
	var txt := "⚡ WAVE %d ⚡" % wave
	if is_boss:
		txt = "⚠ BOSS WAVE %d ⚠" % wave
		_wave_banner_label.add_theme_color_override("font_color", Color(1.0, 0.4, 0.3))
	else:
		_wave_banner_label.add_theme_color_override("font_color", Color(0.8, 0.9, 1.0))
	_wave_banner_label.text = txt
	_wave_banner_label.modulate.a = 1.0
	_wave_banner_label.scale = Vector2(1.5, 1.5)
	_wave_banner_label.visible = true
	_wave_banner_timer = 1.8


func _tick_wave_banner(delta: float) -> void:
	if _wave_banner_timer > 0.0:
		_wave_banner_timer -= delta
		var t: float = clampf(_wave_banner_timer / 1.8, 0.0, 1.0)
		_wave_banner_label.scale = Vector2.ONE.lerp(Vector2(1.5, 1.5), t)   # 1.5 → 1.0
		_wave_banner_label.modulate.a = 1.0 if t > 0.25 else t / 0.25        # 末 0.45s 淡出
		if _wave_banner_timer <= 0.0:
			_wave_banner_label.visible = false
		else:
			_wave_banner_label.modulate.a = minf(1.0, t * 3.0)


## 连杀显示（VFX 批次六）
func update_kill_streak(count: int) -> void:
	if _kill_streak_label == null:
		_kill_streak_label = Label.new()
		_kill_streak_label.position = Vector2(1600, 500)
		_kill_streak_label.add_theme_font_size_override("font_size", 28)
		_kill_streak_label.add_theme_color_override("font_color", Color(1.0, 0.7, 0.3))
		add_child(_kill_streak_label)
	if count >= 3:
		_kill_streak_label.text = "🔥 %d 连杀!" % count
		_kill_streak_label.visible = true
		_kill_streak_label.modulate.a = 1.0
		_kill_streak_label.scale = Vector2(1.3, 1.3)
		var tw := get_tree().create_tween()
		tw.tween_property(_kill_streak_label, "scale", Vector2.ONE, 0.2).set_ease(Tween.EASE_OUT).set_trans(Tween.TRANS_BACK)
	else:
		if _kill_streak_label.visible:
			var tw2 := get_tree().create_tween()
			tw2.tween_property(_kill_streak_label, "modulate:a", 0.0, 0.3)
			tw2.tween_callback(func(): _kill_streak_label.visible = false)


## 公开 toast（game_manager 突破怪等流程用）
func show_toast(text: String, color: Color = Color(0.95, 0.85, 0.55), duration: float = 3.0) -> void:
	_show_toast(text, color, duration)


func _show_toast(text: String, color: Color, duration: float = 3.0) -> void:
	_toast_label.text = text
	_toast_label.add_theme_color_override("font_color", color)
	_toast_label.modulate.a = 1.0
	_toast_label.visible = true
	_toast_timer = duration


## Boss Debuff 横幅预告（Boss 波开始时，比普通 Toast 更醒目）：名字 + 效果说明。
## desc 同时留给 Boss 出场后的血条下方常驻（_on_boss_spawned）。
func show_boss_debuff_banner(debuff_name: String, wave: int, desc: String = "") -> void:
	SoundManager.play("wave_start", -3.0)
	_active_debuff_desc = desc
	var text: String = "⚠ 第 %d 波 BOSS · %s" % [wave, debuff_name]
	if desc != "":
		text += "\n" + desc
	_show_toast(text, Color(1.0, 0.45, 0.35), 4.5)


## 大字演出入口（升境 / 吞噬 / 联动共用突破层）。正在演的那条没结束就排队——
## 同一次选卡可能同时触发升境 + 联动，原先谁后到谁把前一条顶掉。最多排 4 条（再多没人看得过来）。
func _queue_big_banner(text: String, color: Color, with_fx: bool) -> void:
	if _breakthrough_timer > 0.0:
		if _big_banner_queue.size() < 4:
			_big_banner_queue.append([text, color, with_fx])
		return
	_play_big_banner([text, color, with_fx])


func _play_big_banner(item: Array) -> void:
	_breakthrough_label.text = str(item[0])
	_breakthrough_label.add_theme_color_override("font_color", item[1])
	_breakthrough_label.modulate.a = 1.0   # 上一次演出淡出后 alpha 停在 0，要复位
	_breakthrough_label.visible = true
	_breakthrough_label.scale = Vector2(1.6, 1.6)   # 大字从 1.6 弹到 1.0
	_breakthrough_timer = 2.2
	if item[2] and _fb_breakthrough != null:
		_fb_breakthrough.play()


## 联动首次生效（game_manager 转发 BuildState.synergy_triggered）：青色大字 + 效果说明。
## 此前联动只默默进属性，玩家不知道自己触发了什么。不顿帧——仪式感留给升境。
## eff_desc（效果说明文字）由 game_manager 用 RoguePools 现算传入：HUD 不持有 pools。
func show_synergy_banner(syn: Dictionary, eff_desc: String = "") -> void:
	var title: String = "⚡ 联动触发 ⚡\n【%s】%s" % [str(syn.get("rarity", "")), str(syn.get("name", ""))]
	_queue_big_banner(title, Color(0.55, 0.95, 1.0), false)
	if eff_desc != "":
		show_toast("联动「%s」：%s" % [str(syn.get("name", "")), eff_desc], Color(0.6, 0.95, 1.0), 4.5)


## 吞噬召唤单位演出（白魇魔→半魔）：暗紫大字 + 顿帧（复用突破层）
func show_summon_devoured(unit_name: String) -> void:
	_queue_big_banner("🌑 %s 被吞噬 · 半魔觉醒 🌑\n（加成并入本体）" % unit_name, Color(0.75, 0.5, 0.95), true)


func _on_bond_devoured(path_id: String, realm_idx: int, realm_name: String) -> void:
	# 突破演出（GDD 情感爽点）：金光闪屏 + 境界大字 + 顿帧（音效 SoundManager 已接）
	# 体系名（HUD 不持有 pools；与 bonds.yaml 的 path name 对应——符文三系缺省会显示原始 id）
	var name_map := {"zhutian": "遮天", "xingchenbian": "星辰变", "chongmei": "宠魅", "doupo": "斗破",
		"generic_phys": "符文·战魂", "generic_magic": "符文·奥术", "generic_summon": "符文·灵契"}
	var pname: String = name_map.get(path_id, path_id)
	_queue_big_banner("⚡ %s · %s 圆满 ⚡\n（%d 境）" % [pname, realm_name, realm_idx], Color(1.0, 0.9, 0.5), true)


func _setup_ult_ui() -> void:
	# 能量条（核心血条正下方，金色）
	_ult_bar = ProgressBar.new()
	_ult_bar.position = POS_TOP_RIGHT + Vector2(0, 68)
	_ult_bar.size = Vector2(390, 14)
	_ult_bar.min_value = 0.0
	_ult_bar.max_value = 1.0
	_ult_bar.value = 0.0
	_ult_bar.show_percentage = false
	_ult_bar.modulate = Color(1.0, 0.85, 0.45)
	add_child(_ult_bar)
	# 能量条本身可点击释放（与 Q 键等价；原左下大招按钮与右上条重复，已删——
	# 移动端入口也由本条承担）
	_ult_bar.custom_minimum_size = Vector2(390, 18)   # 加高命中区
	_ult_bar.mouse_filter = Control.MOUSE_FILTER_STOP
	_ult_bar.gui_input.connect(func(ev: InputEvent):
		if ev is InputEventMouseButton and ev.pressed and _ult_bar.value >= 1.0:
			ult_requested.emit())
	_ult_bar.tooltip_text = "大招能量（满后点击或按 Q 释放）"


func _setup_breakthrough_ui() -> void:
	# 演出层在大厅遮罩之上（UILayer=10 → 15）
	_breakthrough_layer = CanvasLayer.new()
	_breakthrough_layer.layer = 15
	add_child(_breakthrough_layer)
	_breakthrough_label = Label.new()
	# 固定居中区域（anchors CENTER 会得 0 尺寸 Label）
	_breakthrough_label.position = Vector2(360, 380)
	_breakthrough_label.size = Vector2(1200, 200)
	_breakthrough_label.pivot_offset = Vector2(600, 100)   # 中心为缩放轴
	_breakthrough_label.add_theme_font_size_override("font_size", 52)
	_breakthrough_label.add_theme_color_override("font_color", Color(1.0, 0.88, 0.4))
	_breakthrough_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_breakthrough_label.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	_breakthrough_label.visible = false
	_breakthrough_layer.add_child(_breakthrough_label)
	# 突破反馈：金光闪屏 + 顿帧
	_fb_breakthrough = FeedbackPlayerLite.new()
	var flash := FeedbackScreenFlash2DLite.new()
	flash.flash_color = Color(1.0, 0.92, 0.6)
	flash.flash_intensity = 0.5
	flash.fade_out_duration_ms = 400.0
	var pause := FeedbackHitPauseLite.new()
	pause.duration_ms = 150.0
	pause.time_scale_during_pause = 0.05
	_fb_breakthrough.feedbacks = [flash, pause]
	add_child(_fb_breakthrough)


func update_ult_energy(ratio: float) -> void:
	if _ult_bar != null:
		_ult_bar.value = ratio
		# 满能量视觉：金条变亮 + tooltip 提示（点击/Q 释放）
		_ult_bar.modulate = Color(1.0, 0.95, 0.55) if ratio >= 1.0 else Color(1.0, 0.85, 0.45)
		_ult_bar.tooltip_text = "⚡ 大招就绪！点击或按 Q 释放" if ratio >= 1.0 else "大招能量（满后点击或按 Q 释放）"


## 下一个 Boss debuff 预告 + 换/删道具（GDD §13，game_manager 波间刷新）
func _setup_forecast_ui() -> void:
	_forecast_label = Label.new()
	_forecast_label.position = POS_TOP_RIGHT + Vector2(0, 100)
	_forecast_label.size = Vector2(390, 26)
	_forecast_label.add_theme_font_size_override("font_size", 17)
	_forecast_label.add_theme_color_override("font_color", Color(0.95, 0.7, 0.55))
	add_child(_forecast_label)
	_forecast_reroll = Button.new()
	_forecast_reroll.position = POS_FORECAST_BTNS
	_forecast_reroll.size = Vector2(130, 34)
	_forecast_reroll.add_theme_font_size_override("font_size", 15)
	_forecast_reroll.focus_mode = Control.FOCUS_NONE
	_forecast_reroll.pressed.connect(func(): boss_debuff_reroll_requested.emit())
	add_child(_forecast_reroll)
	_forecast_remove = Button.new()
	_forecast_remove.position = POS_FORECAST_BTNS + Vector2(140, 0)
	_forecast_remove.size = Vector2(130, 34)
	_forecast_remove.add_theme_font_size_override("font_size", 15)
	_forecast_remove.focus_mode = Control.FOCUS_NONE
	_forecast_remove.pressed.connect(func(): boss_debuff_remove_requested.emit())
	add_child(_forecast_remove)
	_forecast_label.visible = false
	_forecast_reroll.visible = false
	_forecast_remove.visible = false


func update_boss_forecast(nb: Dictionary, gold: float) -> void:
	# VFX 批次三：预告条挂 debuff 图标（按 debuff id 检索）
	if _forecast_icon == null:
		_forecast_icon = TextureRect.new()
		_forecast_icon.position = POS_TOP_RIGHT + Vector2(-40, 92)
		_forecast_icon.size = Vector2(32, 32)
		_forecast_icon.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
		_forecast_icon.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
		add_child(_forecast_icon)
	if _forecast_icon != null:
		var icon_db: String = str(nb.get("id", ""))
		var ic: Texture2D = SpriteAtlas.get_debuff_icon(icon_db) if icon_db != "" else null
		_forecast_icon.texture = ic
		_forecast_icon.visible = ic != null and not nb.get("removed", false)
	_forecast_cache = {"nb": nb, "gold": gold}
	# 效果说明：预告条下方一行（只有名字和图标，玩家不知道它到底削什么——2026-12-06 补）
	if _forecast_desc == null:
		_forecast_desc = Label.new()
		_forecast_desc.position = POS_FORECAST_BTNS + Vector2(0, 38)
		_forecast_desc.size = Vector2(390, 48)
		_forecast_desc.add_theme_font_size_override("font_size", 14)
		_forecast_desc.add_theme_color_override("font_color", Color(0.9, 0.84, 0.74))
		_forecast_desc.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		add_child(_forecast_desc)
	var desc: String = str(nb.get("desc", ""))
	_forecast_desc.visible = not nb.is_empty() and not nb.get("removed", false) and desc != ""
	_forecast_desc.text = "效果：%s" % desc
	_forecast_label.tooltip_text = desc
	var show: bool = not nb.is_empty()
	_forecast_label.visible = show
	_forecast_reroll.visible = show
	_forecast_remove.visible = show
	if not show:
		return
	var removed: bool = nb.get("removed", false)
	if removed:
		_forecast_label.text = "下一 BOSS（第 %d 波）：✅ debuff 已消除" % int(nb["wave"])
	else:
		_forecast_label.text = "下一 BOSS（第 %d 波）：%s" % [int(nb["wave"]), nb.get("name", "?")]
	_forecast_reroll.text = "换 40金"
	_forecast_remove.text = "删 120金"
	_forecast_reroll.disabled = removed or gold < 40.0
	_forecast_remove.disabled = removed or gold < 120.0


func update_gold(g: float) -> void:
	_gold_label.text = "金币: %d" % int(g)
	# 金币变化联动预告按钮禁用态（缓存数据重算）
	if not _forecast_cache.is_empty():
		update_boss_forecast(_forecast_cache.get("nb", {}), g)


func on_ult_ready() -> void:
	SoundManager.play("wave_clear", -4.0)   # 就绪提示音


func _on_bond_btn() -> void:
	SoundManager.play("ui_click", -6.0)
	bond_picker_requested.emit()


func _on_equip_btn() -> void:
	SoundManager.play("ui_click", -6.0)
	equipment_picker_requested.emit()


func _on_char_btn() -> void:
	SoundManager.play("ui_click", -6.0)
	char_panel_toggled.emit()


## 角色面板：Tab/C 键 或 ESC 关闭（也通过按钮触发，移动端友好）
## 结算画面：R 键重开（HUD 是 ALWAYS，暂停时也能收到）
func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed:
		if event.keycode == KEY_R and _result_shown:
			# 顺序关键：先标记已处理再 emit——emit 同步触发 reload_current_scene，
			# HUD 出树后 get_viewport() 会返回 null
			get_viewport().set_input_as_handled()
			restart_requested.emit()
			return
		if event.keycode == KEY_TAB or event.keycode == KEY_C:
			char_panel_toggled.emit()
			get_viewport().set_input_as_handled()
		elif event.keycode == KEY_ESCAPE:
			if is_char_panel_open():
				char_panel_toggled.emit()
				get_viewport().set_input_as_handled()


func update_wave(wave: int) -> void:
	_wave_label.text = "第 %d / %d 波" % [wave, WaveCurves.main_quest_waves()]


## 更新波次倒计时（秒）
func update_timer(seconds: float) -> void:
	if seconds < 0.0:
		_timer_label.text = ""
		return
	_timer_label.text = "⏱ %ds" % maxi(0, int(ceil(seconds)))


func update_enemy_count(n: int) -> void:
	_enemy_label.text = "敌人: %d" % n


func update_core_hp(hp: float, max_hp: float) -> void:
	_hp_bar.max_value = max_hp
	_hp_bar.value = hp
	_hp_label.text = "核心 %d / %d" % [int(hp), int(max_hp)]


## 更新羁绊按钮：显示当前抽取成本
func update_bond_cost(cost: float) -> void:
	_bond_btn.text = "羁绊 (%d金)" % int(cost)
	_bond_btn.disabled = false


## M3: 更新装备按钮：显示等级 + 升级成本
func update_equip_state(level: int, cost: float) -> void:
	_equip_btn.text = "装备 (+%d, %d金)" % [level, int(cost)]
	_equip_btn.disabled = false


func show_result(won: bool, wave: int = 1, stats: Dictionary = {}) -> void:
	_result_shown = true
	# 压暗背板：结算文字原先直接叠在战场和怪物身上（MCP 实测），读不清
	if _result_dim == null:
		_result_dim = ColorRect.new()
		_result_dim.color = Color(0.02, 0.02, 0.05, 0.72)
		_result_dim.set_anchors_preset(Control.PRESET_FULL_RECT)
		_result_dim.mouse_filter = Control.MOUSE_FILTER_IGNORE
		add_child(_result_dim)
		move_child(_result_dim, _result_label.get_index())   # 排在结算文字之前：盖住战场、不盖文字
	_result_dim.visible = true
	close_character_panel()   # 角色面板层级更高，开着会盖住结算
	_result_label.visible = true
	# 加高结算区域容纳统计块（原 120 高只够两行）
	_result_label.position = POS_RESULT
	_result_label.size = Vector2(800, 280)
	_result_label.add_theme_font_size_override("font_size", 30)
	var title := ""
	if won:
		title = "🎉 通关！英雄！守住全部 %d 波" % wave
	else:
		title = "💀 核心被毁，第 %d 波失败" % wave
	var body := ""
	if not stats.is_empty():
		body = "\n\n总伤害 %s   击杀 %d（Boss %d）\n突破 %d 境   羁绊 %d 张   获取金币 %s" % [
			_fmt_num(stats.get("damage", 0.0)), stats.get("kills", 0), stats.get("boss_kills", 0),
			stats.get("breakthroughs", 0), stats.get("bonds", 0), _fmt_num(stats.get("gold", 0.0))]
		# 差距诊断（GDD §48：差多少伤害 + 建议补什么——near-miss 驱动再来一局）
		var diag: Dictionary = stats.get("diagnosis", {})
		if not diag.is_empty() and not won:
			body += "\n\n── 差距诊断 ──"
			body += "\nDPS %s / 需求 %s（%s）" % [
				_fmt_num(diag.get("hero_dps", 0.0)), _fmt_num(diag.get("req_dps", 0.0)), _gap_text(diag)]
			for tip in diag.get("advice", []):
				body += "\n💡 " + str(tip)
	_result_label.text = title + body + "\n\n按 R 重新开始"


## 大数缩写（与飘字 / 面板共用 NumFmt；结算面板从千位起缩写）
func _fmt_num(v: float) -> String:
	return NumFmt.short(v, 1000.0)


## 差距诊断的那一句：伤害不够 →「差 N%」；已经超过需求 → 百分比会是巨大的负数，改说「是需求的 N 倍」
func _gap_text(diag: Dictionary) -> String:
	var gap: float = diag.get("gap_pct", 0.0)
	if gap >= 0.0:
		return "差 %.0f%%" % gap
	var ratio: float = diag.get("hero_dps", 0.0) / maxf(diag.get("req_dps", 1.0), 1.0)
	var rs: String = ("%.1f" % ratio).trim_suffix(".0") if ratio < 100.0 else _fmt_num(ratio)
	return "是需求的 %s 倍" % rs


# ── #6: Tab 角色面板 ──

## 切换角色面板（由 game_manager 的 Tab 键调用）
func toggle_character_panel(build: BuildState, pools: RoguePools) -> void:
	if _char_panel != null and is_instance_valid(_char_panel) and _char_panel.visible:
		close_character_panel()
	else:
		open_character_panel(build, pools)


func open_character_panel(build: BuildState, pools: RoguePools) -> void:
	if _char_panel == null or not is_instance_valid(_char_panel):
		_char_panel = _build_char_panel()
		add_child(_char_panel)
	_render_char_panel(build, pools)
	_char_panel.visible = true


func close_character_panel() -> void:
	if _char_panel != null and is_instance_valid(_char_panel):
		_char_panel.visible = false


func is_char_panel_open() -> bool:
	return _char_panel != null and is_instance_valid(_char_panel) and _char_panel.visible


func _build_char_panel() -> Control:
	var panel := Panel.new()
	panel.set_anchors_preset(Control.PRESET_FULL_RECT)
	panel.offset_left = 100; panel.offset_right = 1820
	panel.offset_top = 60; panel.offset_bottom = 1020
	panel.z_index = 90
	var style := StyleBoxFlat.new()
	style.bg_color = Color(0.1, 0.1, 0.15, 0.95)
	style.border_width_left = 2; style.border_width_right = 2
	style.border_width_top = 2; style.border_width_bottom = 2
	style.border_color = Color(0.5, 0.55, 0.7)
	panel.add_theme_stylebox_override("panel", style)
	var scroll := ScrollContainer.new()
	scroll.position = Vector2(20, 20)
	scroll.size = Vector2(1700 - 40, 960 - 40)   # 固定大小（panel 区域 100-1820 × 60-1020）
	scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	scroll.vertical_scroll_mode = ScrollContainer.SCROLL_MODE_AUTO
	panel.add_child(scroll)
	var vbox := VBoxContainer.new()
	vbox.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	vbox.custom_minimum_size = Vector2(1700 - 60, 0)   # 固定宽度，让内容撑高度
	vbox.add_theme_constant_override("separation", 6)
	scroll.add_child(vbox)
	vbox.set_meta("vbox", true)   # 标记，方便后续 find
	return panel


func _render_char_panel(build: BuildState, pools: RoguePools) -> void:
	if _char_panel == null:
		return
	var scroll: ScrollContainer = _char_panel.get_child(0)
	var vbox: VBoxContainer = scroll.get_child(0)
	# 清空旧内容
	for c in vbox.get_children():
		c.queue_free()
	# 标题
	var title := Label.new()
	title.text = "=== 角色面板 (Tab 关闭) ==="
	# VFX 批次三：吞噬进度环（标题旁视觉锚点）
	var atlas5 := get_node_or_null("/root/SpriteAtlas")
	if atlas5 != null and atlas5.get_devour_ring() != null:
		var ring := TextureRect.new()
		ring.texture = atlas5.get_devour_ring()
		ring.custom_minimum_size = Vector2(44, 44)
		ring.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
		ring.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
		var ring_wrap := HBoxContainer.new()
		ring_wrap.add_child(ring)
		var rw_lbl := Label.new()
		rw_lbl.text = "  修炼进程"
		rw_lbl.add_theme_font_size_override("font_size", 16)
		rw_lbl.add_theme_color_override("font_color", Color(0.95, 0.8, 0.4))
		ring_wrap.add_child(rw_lbl)
		vbox.add_child(ring_wrap)
	title.add_theme_font_size_override("font_size", 28)
	vbox.add_child(title)
	# 属性
	var stats: CombatStats = build.assemble_stats()
	var dps: float = stats.expected_dps(20.0)
	# 大数走 NumFmt（后中期攻击 / 生命 / DPS 都是十几位数字，原样读不出来）
	var stat_lines: Array = [
		"生命: %s" % NumFmt.short(stats.effective_max_hp(), 1000.0),
		"吸血: %.0f%%" % (stats.lifesteal_pct * 100.0),
		"减伤: %.0f%%" % (stats.damage_reduction * 100.0),
		"攻击力: %s" % NumFmt.short(stats.atk, 1000.0),
		"技能倍率: ×%.2f" % stats.atk_ratio,
		"暴击率: %.0f%%" % (stats.crit_rate * 100.0),
		"暴击伤害: ×%.2f" % stats.crit_dmg,
		"攻速: %.1f/s" % stats.attack_speed,
		"弹数: %d" % stats.projectile_count,
		"物理伤害: +%.0f%%" % (stats.physical_dmg_pct * 100.0),
		"法术伤害: +%.0f%%" % (stats.magic_dmg_pct * 100.0),
		"元素伤害: +%.0f%%" % (stats.elemental_pct * 100.0),
		"最终伤害: +%.0f%%" % ((CombatStats.final_mult(stats.final_dmg_mults) - 1.0) * 100.0),
		"护甲穿透: %.0f%%" % (stats.armor_pen * 100.0),
		"真伤占比: %.0f%%" % (stats.true_dmg_pct * 100.0),
		"--- 预期 DPS(20甲): %s ---" % NumFmt.short(dps, 1000.0),
	]
	for line in stat_lines:
		var l := Label.new()
		l.text = line
		l.add_theme_font_size_override("font_size", 20)
		vbox.add_child(l)
	# 宠物属性：只在实际有宠物时显示（非宠魅局/白魇魔已吞噬并入本体 → 整段隐藏）
	var pet_lines: Array = []
	if build.path_realm.has("chongmei"):
		# 莫邪：选宠魅种子即常驻
		var mx: CombatStats = build.assemble_pet_stats("moxie")
		pet_lines.append("莫邪：攻击 %s | 攻速 %.1f/s | 弹数 %d | DPS(20甲) %s" % [
			NumFmt.short(mx.atk, 1000.0), mx.attack_speed, mx.projectile_count, NumFmt.short(mx.expected_dps(20.0), 1000.0)])
		# 白魇魔：魂士境(1)降生 ~ 魂朽境(6)被吞噬；吞噬后并入本体不再单列
		var cmr := int(build.path_realm.get("chongmei", 0))
		if cmr >= 1 and not build.baiyanmeng_devoured():
			var bym: CombatStats = build.assemble_pet_stats("baiyanmeng")
			pet_lines.append("白魇魔：攻击 %s | 攻速 %.1f/s | 弹数 %d | DPS(20甲) %s" % [
				NumFmt.short(bym.atk, 1000.0), bym.attack_speed, bym.projectile_count, NumFmt.short(bym.expected_dps(20.0), 1000.0)])
	if not pet_lines.is_empty():
		var pet_header := Label.new()
		pet_header.text = "\n=== 宠物属性 ==="
		pet_header.add_theme_font_size_override("font_size", 22)
		pet_header.add_theme_color_override("font_color", Color(0.8, 0.55, 1.0))
		vbox.add_child(pet_header)
		for line in pet_lines:
			var l2 := Label.new()
			l2.text = line
			l2.add_theme_font_size_override("font_size", 20)
			l2.add_theme_color_override("font_color", Color(0.85, 0.75, 1.0))
			vbox.add_child(l2)
	# 羁绊列表
	var bond_header := Label.new()
	bond_header.text = "\n=== 已有羁绊 (%d / %d) ===" % [build.bond_pool.size(), build.bond_pool_capacity]
	bond_header.add_theme_font_size_override("font_size", 22)
	vbox.add_child(bond_header)
	for bid in build.bond_pool:
		var l := Label.new()
		l.text = "  • " + pools.find_bond_name(String(bid))
		l.add_theme_font_size_override("font_size", 18)
		vbox.add_child(l)
	if build.bond_pool.is_empty():
		var l := Label.new()
		l.text = "  （无）"
		vbox.add_child(l)
	# 已吞噬羁绊
	if build.devoured_bonds.size() > 0:
		var dev_header := Label.new()
		dev_header.text = "\n=== 已吞噬 (%d) ===" % build.devoured_bonds.size()
		dev_header.add_theme_font_size_override("font_size", 22)
		vbox.add_child(dev_header)
		for bid in build.devoured_bonds:
			var l := Label.new()
			l.text = "  ◆ " + pools.find_bond_name(String(bid))
			l.add_theme_font_size_override("font_size", 16)
			l.add_theme_color_override("font_color", Color(0.5, 0.5, 0.55))
			vbox.add_child(l)
	# 境界进度（显示境界名 + 当前境界羁绊进度）
	if not build.path_realm.is_empty():
		var realm_header := Label.new()
		realm_header.text = "\n=== ⚡ 修炼境界 ==="
		realm_header.add_theme_font_size_override("font_size", 22)
		vbox.add_child(realm_header)
		for pid in build.path_realm.keys():
			var idx: int = build.path_realm[pid]
			var maxr: int = pools.path_max_realm(pid)
			# 跳过 generic_fusion（不是修炼体系，不显示境界进度）
			if pid == "generic_fusion":
				continue
			var prog: Dictionary = pools.cultivation_progress_for(build.bond_pool, pid, idx)
			# 境界名（轮海/道宫/四极…），修满显示"圆满"
			var cur_name := pools.realm_name(pid, mini(idx, maxr - 1)) if idx < maxr else "圆满"
			var l := Label.new()
			if idx >= maxr:
				l.text = "  ★ %s: %s 圆满 (%d/%d)" % [pools.path_name(pid), cur_name, idx, maxr]
				l.add_theme_color_override("font_color", Color(1.0, 0.85, 0.3))
			else:
				var owned_n: int = int(prog.get("owned_count", 0))
				var total_n: int = int(prog.get("total_count", 0))
				l.text = "  ◆ %s · %s  羁绊 %d/%d  (%d/%d境)" % [
					pools.path_name(pid), cur_name, owned_n, total_n, idx, maxr]
			l.add_theme_font_size_override("font_size", 20)
			vbox.add_child(l)
			# 当前境界还缺哪些羁绊
			if idx < maxr:
				var missing_names: Array = prog.get("missing_names", [])
				if not missing_names.is_empty():
					var ml := Label.new()
					# 升境只要 3 张（RoguePools.REALM_REQUIRED）：境界里多出来的卡标「可选」，不是都必须拿到
					ml.text = ("      可选: " if prog.get("has_extra", false) else "      缺: ") + ", ".join(missing_names)
					ml.add_theme_color_override("font_color", Color(0.9, 0.6, 0.3))
					ml.add_theme_font_size_override("font_size", 16)
					vbox.add_child(ml)
	# M3: 装备信息
	var eq_header := Label.new()
	eq_header.text = "\n=== 装备 +%d / +%d ===" % [build.equip_level, pools.equip_max_level()]
	eq_header.add_theme_font_size_override("font_size", 22)
	vbox.add_child(eq_header)
	var eq_gps: float = build.gold_per_sec()
	var eq_pkb: float = build.per_kill_bonus()
	var eq_gm: float = build.gold_multiplier()
	var eq_info := Label.new()
	eq_info.text = "  每秒金币: +%.1f  击杀金币: +%.1f  金币倍率: ×%.2f" % [eq_gps, eq_pkb, eq_gm]
	eq_info.add_theme_font_size_override("font_size", 18)
	vbox.add_child(eq_info)
	if build.equip_affixes.size() > 0:
		for affix in build.equip_affixes:
			var polarity_tag := "🔴" if affix.get("polarity") == "curse" else "🟢"
			var al := Label.new()
			var affix_desc: String = pools._effect_to_text(affix.get("effect", {}))
			al.text = "  %s %s %s" % [polarity_tag, affix.get("name", ""), affix_desc]
			al.add_theme_font_size_override("font_size", 18)
			vbox.add_child(al)
	# 已触发联动
	if build.active_synergies.size() > 0:
		var syn_header := Label.new()
		syn_header.text = "\n=== ⚡ 已触发联动 (%d) ===" % build.active_synergies.size()
		syn_header.add_theme_font_size_override("font_size", 22)
		syn_header.add_theme_color_override("font_color", Color(1.0, 0.85, 0.2))
		vbox.add_child(syn_header)
		for syn in build.active_synergies:
			var rarity: String = syn.get("rarity", "")
			var tier_prefix := "★ " if rarity == "EX" else ""
			var l := Label.new()
			l.text = "  ⚡ %s%s" % [tier_prefix, syn.get("name", syn.get("id", ""))]
			l.add_theme_color_override("font_color", Color(1.0, 0.85, 0.2))
			l.add_theme_font_size_override("font_size", 18)
			vbox.add_child(l)
	else:
		var syn_empty := Label.new()
		syn_empty.text = "\n=== 联动 ===\n  （未触发——修满体系 + 搭配技能/装备可触发联动）"
		syn_empty.add_theme_font_size_override("font_size", 18)
		syn_empty.add_theme_color_override("font_color", Color(0.5, 0.5, 0.5))
		vbox.add_child(syn_empty)
