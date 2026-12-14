## game_theme.gd — 暗色魔幻 UI 主题（方案 A）
## 统一色板 + Panel/Button/Label 样式 → 替代 Godot 默认裸控件
##
## 色板：
##   底色   #0A0E1A（深蓝黑）
##   强调   #FFB830（金色）
##   正文   #E8E4F0（暖白）
##   危险   #C44030（暗红）
##   成功   #40C470（翠绿）
class_name GameTheme

const BG_DARK := Color("0A0E1A")
const BG_PANEL := Color("121626")
const BG_PANEL_HOVER := Color("1A1F35")
const ACCENT := Color("FFB830")
const TEXT_MAIN := Color("E8E4F0")
const TEXT_DIM := Color("8890A8")
const DANGER := Color("C44030")
const SUCCESS := Color("40C470")
const BORDER_GLOW := Color("FFB830")

# ── 字号阶梯（HUD / 大厅 / 角色面板共用；按 1920×1080 设计分辨率）──
# 原先三个界面文件里散着 15 种字号（11–52），这里收成十档；新增界面从这组里挑，别再写裸数字。
const FS_MICRO := 12
const FS_SMALL := 14
const FS_BODY := 16
const FS_MD := 18
const FS_LG := 20
const FS_XL := 22
const FS_H2 := 24
const FS_H1 := 28
const FS_TITLE := 32
const FS_DISPLAY := 40
const FS_BANNER := 52

# ── 语义色（高频文字色）──
const TEXT_GOLD := Color(1.0, 0.85, 0.2)
const TEXT_GOLD_WARM := Color(1.0, 0.85, 0.3)
const GOLD_BRIGHT := Color(1.0, 0.84, 0.35)
const TEXT_WARN := Color(1.0, 0.72, 0.4)
const TEXT_ORANGE := Color(1.0, 0.5, 0.3)
const DANGER_LIGHT := Color(1.0, 0.4, 0.3)
const TEXT_CYAN := Color(0.55, 0.95, 1.0)
const TEXT_SKY := Color(0.3, 0.8, 1.0)
const TEXT_GREEN := Color(0.5, 1.0, 0.65)
const TEXT_PURPLE := Color(0.8, 0.55, 1.0)
const TEXT_CREAM := Color(0.95, 0.85, 0.4)
const TEXT_WARM_DIM := Color(0.8, 0.76, 0.64)

# ── 字体：一个常规字重文件 + FontVariation 合成粗体（标题 / 横幅用）──
const FONT_PATH := "res://src/assets/fonts/NotoSansSC-subset.otf"
static var _font_cache: Dictionary = {}


## 常规 / 合成粗体（embolden = 0.55）。不用另找粗体字文件，宽度度量与常规一致。
static func font(bold: bool = false) -> Font:
	var key: String = "bold" if bold else "regular"
	if _font_cache.has(key):
		return _font_cache[key]
	var base: Font = load(FONT_PATH)
	var f: Font = base
	if bold:
		var fv := FontVariation.new()
		fv.base_font = base
		fv.variation_embolden = 0.55
		f = fv
	_font_cache[key] = f
	return f


## 把控件文字换成粗体（标题 / 卡片头 / 横幅 / 按钮等层级标题用）。
static func make_bold(c: Control) -> void:
	c.add_theme_font_override("font", font(true))

## 稀有度颜色
const RARITY := {
	"N":   Color("707890"),
	"SR":  Color("4488FF"),
	"SSR": Color("AA55FF"),
	"UR":  Color("FF8830"),
	"EX":  Color("FF4455"),
}


# ── 程序化贴图（tools/gen_proc_art.py 的 ui / cardart 生成）──
# 各构造函数在贴图没生成 / 没导入时退回 StyleBoxFlat：仓库里没有这些 PNG 时游戏照常能跑。
const UI_DIR := "res://src/assets/ui/"
const ART_DIR := "res://src/assets/bonds/art/"
static var _tex_cache: Dictionary = {}
static var _theme: Theme = null


static func _tex(path: String) -> Texture2D:
	if _tex_cache.has(path):
		return _tex_cache[path]
	var tex: Texture2D = load(path) if ResourceLoader.exists(path) else null
	_tex_cache[path] = tex
	return tex


## ui/ 目录下的贴图；缺失返回 null。
static func ui_texture(file: String) -> Texture2D:
	return _tex(UI_DIR + file)


## 贴图九宫格。贴图四周的 margin 圈（阴影 / 外发光 / 托角）用 expand_margin 画到控件矩形之外，
## 可见面板正好落在控件矩形上——内容边距、布局都和原来的 StyleBoxFlat 一致。
## content = (左, 上, 右, 下)；留 -1 表示沿用贴图边距。
static func make_texture_style(file: String, margin: int, border_w: float, content := Vector4(-1, -1, -1, -1),
		tint := Color.WHITE) -> StyleBoxTexture:
	var sb := StyleBoxTexture.new()
	sb.texture = ui_texture(file)
	sb.set_texture_margin_all(margin + border_w + 2)
	sb.set_expand_margin_all(margin)
	sb.modulate_color = tint
	if content.x >= 0.0:
		sb.content_margin_left = content.x
		sb.content_margin_top = content.y
		sb.content_margin_right = content.z
		sb.content_margin_bottom = content.w
	return sb


## 面板：渐变底 + 金边 + 外侧托角（HUD 底板 / 角色面板 / 大厅面板）
static func panel_style() -> StyleBox:
	if ui_texture("panel.png"):
		return make_texture_style("panel.png", 30, 2, Vector4(12, 8, 12, 8))
	return make_panel_style()


## 卡片边框：稀有度色；高亮 2 = 当前境界（金）、1 = 同体系（青）
static func card_frame_style(rarity: String, highlight: int) -> StyleBox:
	var file: String = "card_frame_%s.png" % (rarity if highlight <= 0 else ("gold" if highlight == 2 else "cyan"))
	if ui_texture(file):
		return make_texture_style(file, 34, 3)
	var s := rarity_glow(rarity)
	if highlight == 2:
		s.border_color = Color(1.0, 0.85, 0.2)
		s.set_border_width_all(4)
		s.shadow_color = Color(1.0, 0.85, 0.2, 0.5)
		s.shadow_size = 10
	elif highlight == 1:
		s.border_color = Color(0.3, 0.8, 1.0)
		s.set_border_width_all(3)
	return s


# 羁绊卡面：id 前缀 → 该体系的卡面（bonds/art/，由现有 22 张 AI 卡面裁出来）。
# 羁绊 170 个、卡面 22 张 → 同体系内按 id 哈希错开，同屏不重复由调用方传 exclude 保证。
const CARD_ART := {
	"seed_zhutian": ["zhutian_sage_fruit", "zhutian_mortal", "zhutian_heaven_emperor", "zhutian_sea_boat", "zhutian_bridge", "zhutian_cut_dao", "blackmyth_qitian"],
	"zt_": ["zhutian_sage_fruit", "zhutian_mortal", "zhutian_heaven_emperor", "zhutian_sea_boat", "zhutian_bridge", "zhutian_cut_dao", "blackmyth_qitian"],
	"seed_xingchenbian": ["xingyun_eye", "xingyun_meteor_hit", "xingchen_star_chain", "xingchen_moon", "xingchen_meteor", "cangyan_thunder_talon", "cangyan_cangyan", "fengyun_storm_combo"],
	"xc_": ["xingyun_eye", "xingyun_meteor_hit", "xingchen_star_chain", "xingchen_moon", "xingchen_meteor", "cangyan_thunder_talon", "cangyan_cangyan", "fengyun_storm_combo"],
	"seed_chongmei": ["shouhun_pack_alpha", "shouhun_primal_roar", "shouhun_pack_hunt", "third_dragon", "third_flower", "third_wind", "chongmei_ninetail"],
	"cm_": ["shouhun_pack_alpha", "shouhun_primal_roar", "shouhun_pack_hunt", "third_dragon", "third_flower", "third_wind", "chongmei_ninetail"],
	"third_dragon": ["third_dragon"],
	"third_flower": ["third_flower"],
	"third_wind": ["third_wind"],
	"seed_doupo": ["blackmyth_great_sage", "cangyan_flame_heart", "blackmyth_destiny", "doupo_qinglian", "doupo_bone", "doupo_lotus"],
	"dp_": ["blackmyth_great_sage", "cangyan_flame_heart", "blackmyth_destiny", "doupo_qinglian", "doupo_bone", "doupo_lotus"],
	"rw_p": ["tiebi_bulwark", "tiebi_thorns", "tiebi_unbreakable", "fengyun_wind_legs", "rune_blade", "rune_arcane"],
	"rw_m": ["cangyan_cangyan", "fengyun_storm_combo", "xingyun_eye", "rune_blade", "rune_arcane"],
	"rw_s": ["shouhun_pack_hunt", "shouhun_pack_alpha", "rune_blade", "rune_arcane"],
}
const CARD_ART_FALLBACK := ["taojin_hoarder", "taojin_midas", "taojin_golden_age"]   # 装备 / 里程碑词条等


## 选哪张卡面（纯逻辑，不碰贴图，可单测）：体系内从 id 哈希位置起逐个往后探，跳过 exclude 里已用过的。
## 逐个探，不能用固定步长——步长与张数不互质时会一直落在同一张上。
static func pick_card_art_stem(id: String, exclude: Array = []) -> String:
	var stems: Array = CARD_ART_FALLBACK
	for prefix in CARD_ART:
		if id.begins_with(prefix):
			stems = CARD_ART[prefix]
			break
	var h: int = absi(id.hash())
	var n: int = stems.size()
	for k in n:
		var stem: String = stems[(h + k) % n]
		if not exclude.has(stem):
			return stem
	return stems[h % n]   # 该体系的卡面全用过了（同屏卡多于卡面数）：宁可重复也不留空


## 取一张卡面：返回 [Texture2D 或 null, 用掉的 stem]。exclude 里的 stem 本轮已用过，跳过。
## 同一张图再按 id 选一档裁切（整图 / 放大 1.3 / 1.6，中心偏移不同）——同图的不同羁绊看起来不一样。
static func card_art(id: String, exclude: Array = []) -> Array:
	var stem: String = pick_card_art_stem(id, exclude)
	var tex: Texture2D = _tex(ART_DIR + stem + ".jpg")
	if tex == null:
		return [null, ""]
	var h: int = absi(id.hash())
	var zoom: float = [1.0, 1.3, 1.6][(h / 3) % 3]
	if zoom <= 1.0:
		return [tex, stem]
	var at := AtlasTexture.new()
	at.atlas = tex
	var w: float = tex.get_width() / zoom
	var hh: float = tex.get_height() / zoom
	at.region = Rect2((tex.get_width() - w) * (((h / 11) % 100) / 100.0), (tex.get_height() - hh) * (((h / 13) % 100) / 100.0), w, hh)
	return [at, stem]


static func make_panel_style(bg := BG_PANEL, border := ACCENT, border_w := 2, radius := 12) -> StyleBoxFlat:
	var s := StyleBoxFlat.new()
	s.bg_color = Color(bg.r, bg.g, bg.b, 0.92)
	s.border_color = border
	s.set_border_width_all(border_w)
	s.set_corner_radius_all(radius)
	s.content_margin_left = 12
	s.content_margin_right = 12
	s.content_margin_top = 8
	s.content_margin_bottom = 8
	s.shadow_color = Color(0, 0, 0, 0.5)
	s.shadow_size = 4
	return s


static func make_button_style(bg := BG_PANEL, border := ACCENT) -> Dictionary:
	if ui_texture("button_normal.png"):
		var c := Vector4(16, 6, 16, 6)
		return {
			"normal": make_texture_style("button_normal.png", 14, 1.5, c),
			"hover": make_texture_style("button_hover.png", 14, 2, c),
			"pressed": make_texture_style("button_pressed.png", 14, 1.5, c),
			"disabled": make_texture_style("button_disabled.png", 14, 1.5, c),
		}
	var normal := StyleBoxFlat.new()
	normal.bg_color = bg
	normal.border_color = Color(border.r, border.g, border.b, 0.5)
	normal.set_border_width_all(1)
	normal.set_corner_radius_all(8)
	normal.content_margin_left = 16
	normal.content_margin_right = 16
	normal.content_margin_top = 6
	normal.content_margin_bottom = 6

	var hover := normal.duplicate()
	hover.bg_color = BG_PANEL_HOVER
	hover.border_color = border
	hover.shadow_color = Color(border.r, border.g, border.b, 0.3)
	hover.shadow_size = 6

	var pressed := normal.duplicate()
	pressed.bg_color = Color(bg.r * 0.7, bg.g * 0.7, bg.b * 0.7, 0.95)

	var disabled := normal.duplicate()
	disabled.bg_color = Color(bg.r * 0.5, bg.g * 0.5, bg.b * 0.5, 0.5)
	disabled.border_color = Color(border.r, border.g, border.b, 0.2)

	return {"normal": normal, "hover": hover, "pressed": pressed, "disabled": disabled}


static func make_progress_style(fill := ACCENT, bg := BG_DARK) -> Dictionary:
	if ui_texture("bar_bg.png"):
		# 填充贴图是中性亮度渐变，乘上 fill 色（各血条再按 modulate 二次染色，与原色块写法一致）
		return {"background": make_texture_style("bar_bg.png", 5, 1), "fill": make_texture_style("bar_fill.png", 5, 0, Vector4(-1, -1, -1, -1), fill)}
	var bg_style := StyleBoxFlat.new()
	bg_style.bg_color = bg
	bg_style.set_corner_radius_all(4)
	bg_style.border_color = Color(ACCENT.r, ACCENT.g, ACCENT.b, 0.3)
	bg_style.set_border_width_all(1)

	var fill_style := StyleBoxFlat.new()
	fill_style.bg_color = fill
	fill_style.set_corner_radius_all(4)

	return {"background": bg_style, "fill": fill_style}


## 整套主题（HUD / 大厅共用同一个实例）
static func build_theme() -> Theme:
	if _theme != null:
		return _theme
	var t := Theme.new()

	# Panel
	t.set_stylebox("panel", "PanelContainer", panel_style())
	t.set_stylebox("panel", "Panel", panel_style())

	# Button
	var btn := make_button_style()
	t.set_stylebox("normal", "Button", btn["normal"])
	t.set_stylebox("hover", "Button", btn["hover"])
	t.set_stylebox("pressed", "Button", btn["pressed"])
	t.set_stylebox("disabled", "Button", btn["disabled"])
	t.set_color("font_color", "Button", TEXT_MAIN)
	t.set_color("font_hover_color", "Button", ACCENT)
	t.set_color("font_pressed_color", "Button", ACCENT)
	t.set_color("font_disabled_color", "Button", TEXT_DIM)
	t.set_font_size("font_size", "Button", 18)

	# Label 默认色（各处可覆盖）
	t.set_color("font_color", "Label", TEXT_MAIN)
	t.set_font_size("font_size", "Label", 17)

	# ProgressBar
	var pb := make_progress_style()
	t.set_stylebox("background", "ProgressBar", pb["background"])
	t.set_stylebox("fill", "ProgressBar", pb["fill"])

	# LineEdit
	var le_bg := make_panel_style(BG_PANEL, Color(ACCENT.r, ACCENT.g, ACCENT.b, 0.3), 1, 6)
	t.set_stylebox("normal", "LineEdit", le_bg)
	t.set_color("font_color", "LineEdit", TEXT_MAIN)

	# TabContainer
	t.set_stylebox("panel", "TabContainer", panel_style())
	t.set_color("font_color", "TabContainer", TEXT_MAIN)

	_theme = t
	return t


## HUD 底板样式（信息区叠在地板上时的半透明底）
static func make_hud_backdrop(width: float, height: float) -> PanelContainer:
	var p := PanelContainer.new()
	p.custom_minimum_size = Vector2(width, height)
	p.add_theme_stylebox_override("panel", make_panel_style(BG_PANEL, Color(ACCENT.r, ACCENT.g, ACCENT.b, 0.15), 1, 8))
	return p


## 卡片稀有度边框发光
static func rarity_glow(rarity: String) -> StyleBoxFlat:
	var col: Color = RARITY.get(rarity, RARITY["N"])
	var s := StyleBoxFlat.new()
	s.bg_color = Color(BG_PANEL.r, BG_PANEL.g, BG_PANEL.b, 0.94)
	s.border_color = col
	s.set_border_width_all(3)
	s.set_corner_radius_all(10)
	s.shadow_color = Color(col.r, col.g, col.b, 0.4)
	s.shadow_size = 8
	return s
