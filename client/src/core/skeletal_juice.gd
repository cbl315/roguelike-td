## skeletal_juice.gd — 多部件骨骼动画状态机（Spine 风格，纯代码驱动）。
## 在 Juice 基础上升级：不再把角色当"一张贴图"变换，
## 而是拆为 头/躯干/左臂/右臂/腿部 五个"虚拟骨骼"分层动画。
##
## 每个部件有独立的 offset/rotation/scale，_draw() 按 layer 顺序绘制：
##   腿(后) → 左臂(后) → 躯干 → 头 → 右臂(前)
class_name SkeletalJuice
extends RefCounted

# ── 部件变换（一个"骨骼节点"）──
class Bone:
	var offset: Vector2 = Vector2.ZERO
	var rotation: float = 0.0
	var scale: Vector2 = Vector2.ONE
	var z: int = 0     # 绘制顺序

# ── 动画状态 ──
var _time: float = 0.0
var _move_dir: Vector2 = Vector2.RIGHT
var _move_speed: float = 0.0
var _attack_t: float = -1.0
var _hit_t: float = -1.0
var _death_t: float = -1.0
var _spawn_t: float = -1.0
var _flash: float = 0.0

# ── 可调参数（Brotato 风格默认，按角色覆盖）──
var breathe_amp: float = 0.02
var breathe_freq: float = 2.0
var head_sway_amp: float = 1.5
var walk_bob_freq: float = 8.0
var walk_bob_amp: float = 3.0
var leg_swing_amp: float = 0.25
var arm_swing_amp: float = 0.18
var lean_angle: float = 0.08
var attack_windup: float = 0.06
var attack_lunge: float = 0.10
var attack_recoil: float = 0.12
var attack_total: float = 0.28
var lunge_dist: float = 12.0
var hit_dur: float = 0.15
var hit_stagger: float = 8.0
var hit_tilt: float = 0.15
var hit_squash := Vector2(0.75, 1.25)   # 受击瞬间压扁（X压缩 Y拉伸）→ 弹性回弹
var death_dur: float = 0.40
var spawn_dur: float = 0.30

var _bones: Dictionary = {}


func _init() -> void:
	_time = randf() * 10.0
	for part in ["legs", "arm_l", "torso", "head", "arm_r"]:
		_bones[part] = Bone.new()
		match part:
			"legs": _bones[part].z = 0
			"arm_l": _bones[part].z = 1
			"torso": _bones[part].z = 2
			"head": _bones[part].z = 3
			"arm_r": _bones[part].z = 4


## 每帧调用
func tick(delta: float, move_dir: Vector2 = Vector2.ZERO, move_speed: float = 0.0) -> void:
	_time += delta
	_move_dir = move_dir.normalized() if move_dir.length() > 0.01 else Vector2.RIGHT
	_move_speed = clampf(move_speed, 0.0, 1.0)
	if _attack_t >= 0.0:
		_attack_t += delta
		if _attack_t >= attack_total:
			_attack_t = -1.0
	if _hit_t >= 0.0:
		_hit_t += delta
		if _hit_t >= hit_dur:
			_hit_t = -1.0
	if _death_t >= 0.0:
		_death_t += delta
	if _spawn_t >= 0.0:
		_spawn_t += delta
		if _spawn_t >= spawn_dur:
			_spawn_t = -1.0
	if _flash > 0.0:
		_flash = maxf(0.0, _flash - delta / 0.12)
	_compute()


func _compute() -> void:
	var t := _time
	var moving := _move_speed > 0.05
	var legs: Bone = _bones["legs"]
	legs.offset = Vector2.ZERO
	legs.rotation = sin(t * walk_bob_freq * TAU) * leg_swing_amp * _move_speed if moving else 0.0
	legs.scale = Vector2.ONE

	var torso: Bone = _bones["torso"]
	var breathe: float = sin(t * breathe_freq * TAU)
	torso.scale = Vector2(1.0 + breathe * breathe_amp, 1.0 - breathe * breathe_amp)
	var bob: float = absf(sin(t * walk_bob_freq * TAU)) * walk_bob_amp * _move_speed if moving else 0.0
	torso.offset = Vector2(0, -bob)
	var lean: float = lean_angle * _move_speed
	torso.rotation = lean if _move_dir.x >= 0 else -lean

	var head: Bone = _bones["head"]
	head.offset = Vector2(sin(t * breathe_freq * TAU * 0.7) * head_sway_amp, torso.offset.y * 0.5)
	head.rotation = -torso.rotation * 0.5
	head.scale = Vector2.ONE

	var swing: float = sin(t * walk_bob_freq * TAU) * arm_swing_amp * _move_speed if moving else 0.0
	var arm_l: Bone = _bones["arm_l"]
	arm_l.rotation = -swing
	arm_l.offset = Vector2.ZERO
	arm_l.scale = Vector2.ONE
	var arm_r: Bone = _bones["arm_r"]
	arm_r.rotation = swing
	arm_r.offset = Vector2.ZERO
	arm_r.scale = Vector2.ONE

	if _attack_t >= 0.0:
		var at: float = _attack_t
		if at < attack_windup:
			var p: float = at / attack_windup
			var pull: float = lunge_dist * 0.4 * p
			_apply_all(Vector2(-pull, 0) * _move_dir, 0.0, Vector2.ONE * (1.0 - 0.05 * p))
		elif at < attack_windup + attack_lunge:
			var p: float = (at - attack_windup) / attack_lunge
			var push: float = lunge_dist * _ease_out_quad(p)
			_apply_all(Vector2(push, 0) * _move_dir, 0.0, Vector2(1.0 + 0.12 * (1.0 - p), 1.0 - 0.08 * (1.0 - p)))
			_bones["arm_r"].offset += _move_dir * push * 0.5
			_bones["arm_r"].rotation += 0.3
		else:
			var p: float = (at - attack_windup - attack_lunge) / attack_recoil
			var rec: float = lunge_dist * 0.3 * (1.0 - _ease_out_elastic(p))
			_apply_all(Vector2(-rec, 0) * _move_dir, 0.0, Vector2.ONE)

	if _hit_t >= 0.0:
		var p: float = _hit_t / hit_dur
		var back: float = hit_stagger * (1.0 - _ease_out_quad(p))
		# 弹性 squash：受击瞬间压扁 → ease-out-elastic 弹回（过冲）
		var bounce: float = _ease_out_elastic(p)
		var sq: Vector2 = Vector2(
			lerpf(hit_squash.x, 1.0, bounce),
			lerpf(hit_squash.y, 1.0, bounce)
		)
		_apply_all(Vector2(-back, 0) * _move_dir, hit_tilt * (1.0 - p), sq)
		_bones["head"].rotation += hit_tilt * 1.5 * (1.0 - p)

	if _death_t >= 0.0:
		var p: float = clampf(_death_t / death_dur, 0.0, 1.0)
		_apply_all(Vector2(0, p * 20.0), p * PI * 0.4, Vector2.ONE * (1.0 + p * 0.3))
		_bones["head"].offset += Vector2(randf_range(-30, 30), -p * 40)
		_bones["arm_l"].offset += Vector2(-p * 25, p * 15)
		_bones["arm_r"].offset += Vector2(p * 25, p * 15)
		_bones["legs"].offset += Vector2(0, p * 10)

	if _spawn_t >= 0.0:
		var p: float = clampf(_spawn_t / spawn_dur, 0.0, 1.0)
		var pop: float = _ease_out_back(p)
		_apply_all(Vector2.ZERO, 0.0, Vector2(pop, pop))


func _apply_all(off: Vector2, rot: float, scl: Vector2) -> void:
	for part in _bones.keys():
		var b: Bone = _bones[part]
		b.offset += off
		b.rotation += rot
		b.scale *= scl

## 按 z 排序的骨骼层列表（_draw 遍历用）
func get_layers() -> Array:
	return [_bones["legs"], _bones["arm_l"], _bones["torso"], _bones["head"], _bones["arm_r"]]

## 简化接口（兼容单贴图渲染）
func get_root_offset() -> Vector2:
	return _bones["torso"].offset

func get_root_rotation() -> float:
	return _bones["torso"].rotation

func get_root_scale() -> Vector2:
	return _bones["torso"].scale

func get_alpha() -> float:
	if _death_t < 0.0:
		return 1.0
	return 1.0 - clampf(_death_t / death_dur, 0.0, 1.0)

func get_flash() -> float:
	return _flash

func is_dying() -> bool:
	return _death_t >= 0.0

func death_progress() -> float:
	if _death_t < 0.0:
		return 0.0
	return clampf(_death_t / death_dur, 0.0, 1.0)

func play_attack() -> void:
	_attack_t = 0.0

func play_hit() -> void:
	_hit_t = 0.0
	_flash = 1.0

func play_death() -> void:
	_death_t = 0.0

func play_spawn() -> void:
	_spawn_t = 0.0

static func _ease_out_quad(t: float) -> float:
	return 1.0 - (1.0 - t) * (1.0 - t)

static func _ease_out_back(t: float, s: float = 1.70158) -> float:
	t -= 1.0
	return 1.0 + (s + 1.0) * t * t * t + s * t * t

static func _ease_out_elastic(t: float) -> float:
	if t <= 0.0:
		return 0.0
	if t >= 1.0:
		return 1.0
	var p: float = 0.35
	return pow(2.0, -10.0 * t) * sin((t - p / 4.0) * (TAU / p)) + 1.0


## ═══ 贴图拆分渲染（剪纸动画模式）═══
## 把单张贴图按水平条带拆为 head/torso/legs 三个区域，
## 各自用对应骨骼的 transform 独立绘制——头会独立摇摆、
## 躯干弹跳时腿留在地面，形成"多部件"视觉。
##
## band 参数：[top_ratio, height_ratio] 占贴图比例
const BAND_HEAD  := Vector2(0.0, 0.30)    # 头部：顶部 30%
const BAND_TORSO := Vector2(0.28, 0.40)   # 躯干：28%-68%（与头/腿各重叠 2%）
const BAND_LEGS  := Vector2(0.66, 0.34)   # 腿部：66%-100%


## 拆分绘制：预创建 AtlasTexture 部件 → draw_texture 简单绘制
## 每个部件是独立的 AtlasTexture（贴图裁剪），draw 时只设 transform + draw_texture
var _parts: Dictionary = {}   # "head"/"torso"/"legs" → AtlasTexture
var _parts_tex: Texture2D = null   # _parts 是从哪张贴图拆的：进化换装 / 狂暴换了贴图，部件要跟着重拆


## 预拆贴图为三个 AtlasTexture（头/躯干/腿）——set_sprite 后调用一次
func split_texture(tex: Texture2D) -> void:
	if tex == null:
		return
	_parts.clear()
	_parts_tex = tex
	var tw: int = tex.get_width()
	var th: int = tex.get_height()
	# 头：顶部 30%
	_parts["head"] = AtlasTexture.new()
	(_parts["head"] as AtlasTexture).atlas = tex
	(_parts["head"] as AtlasTexture).region = Rect2(0, 0, tw, int(th * 0.32))
	# 躯干：30%-68%
	_parts["torso"] = AtlasTexture.new()
	(_parts["torso"] as AtlasTexture).atlas = tex
	(_parts["torso"] as AtlasTexture).region = Rect2(0, int(th * 0.30), tw, int(th * 0.40))
	# 腿：66%-100%
	_parts["legs"] = AtlasTexture.new()
	(_parts["legs"] as AtlasTexture).atlas = tex
	(_parts["legs"] as AtlasTexture).region = Rect2(0, int(th * 0.66), tw, int(th * 0.34))


## 拆分绘制（在 _draw() 里调用，替代单次 draw_texture）。flash > 0 时叠受击闪白（见 _draw_flash）。
func draw_split(tex: Texture2D, canvas: CanvasItem, flash: float = 0.0) -> void:
	if tex == null:
		return
	if _parts.is_empty() or tex != _parts_tex:
		split_texture(tex)
	var th: float = tex.get_height()
	var tw: float = tex.get_width()

	# 各部件在"居中贴图坐标系"中的中心 Y 位置（贴图中心 = 原点 0,0）
	# head 区间 [0, 0.32th] → 中心在 -th/2 + 0.16th = -0.34th
	# torso 区间 [0.30th, 0.68th] → 中心在 -th/2 + 0.49th = -0.01th ≈ 0
	# legs 区间 [0.66th, th] → 中心在 -th/2 + 0.83th = +0.33th
	var head_pivot := Vector2(0, -th * 0.34)
	var torso_pivot := Vector2(0, -th * 0.01)
	var legs_pivot := Vector2(0, th * 0.33)

	# ── 腿（底层）──
	var legs_b: Bone = _bones["legs"]
	var legs_t: AtlasTexture = _parts.get("legs")
	if legs_t:
		var ls: Vector2 = legs_t.get_size()
		canvas.draw_set_transform(
			legs_pivot + legs_b.offset, legs_b.rotation, legs_b.scale
		)
		canvas.draw_texture(legs_t, -ls / 2)

	# ── 躯干（中层）──
	var torso_b: Bone = _bones["torso"]
	var torso_t: AtlasTexture = _parts.get("torso")
	if torso_t:
		var tss: Vector2 = torso_t.get_size()
		canvas.draw_set_transform(
			torso_pivot + torso_b.offset, torso_b.rotation, torso_b.scale
		)
		canvas.draw_texture(torso_t, -tss / 2)

	# ── 头（前层）──
	var head_b: Bone = _bones["head"]
	var head_t: AtlasTexture = _parts.get("head")
	if head_t:
		var hs: Vector2 = head_t.get_size()
		canvas.draw_set_transform(
			head_pivot + head_b.offset, head_b.rotation, head_b.scale
		)
		canvas.draw_texture(head_t, -hs / 2)

	if flash > 0.0:
		_draw_flash(tex, canvas, flash)

	# 重置
	canvas.draw_set_transform(Vector2.ZERO, 0, Vector2.ONE)


var _sil: Dictionary = {}   # 贴图 instance_id → 白色剪影（SpriteAtlas.get_flash_tex 生成；值可为 null）


## 受击闪白：在立绘上叠一层「白色剪影」——只有不透明的像素变白。
## 原先是往贴图矩形上盖一块半透明白，带透明通道的立绘一受击就闪成方块。
## 没有 SpriteAtlas（--script 单测）时退回老行为（盖白块），保证画得出东西。
func _draw_flash(tex: Texture2D, canvas: CanvasItem, flash: float) -> void:
	var key: int = tex.get_instance_id()
	if not _sil.has(key):
		var atlas: Node = canvas.get_node_or_null("/root/SpriteAtlas")
		_sil[key] = atlas.get_flash_tex(tex) if atlas != null else null
	var sil: Texture2D = _sil[key]
	if sil != null:
		canvas.draw_set_transform(Vector2.ZERO, 0, Vector2.ONE)
		canvas.draw_texture(sil, -sil.get_size() / 2, Color(1, 1, 1, flash * 0.85))
	else:
		var tsf: Vector2 = tex.get_size()
		canvas.draw_rect(Rect2(-tsf / 2, tsf), Color(1, 1, 1, flash * 0.7), true)


## 验证用：返回各部件当前的中心坐标（相对于实体原点）
func debug_part_positions(tex: Texture2D) -> Dictionary:
	if tex == null:
		return {}
	var th: float = tex.get_height()
	return {
		"head_center": str(Vector2(0, -th * 0.34) + _bones["head"].offset),
		"torso_center": str(Vector2(0, -th * 0.01) + _bones["torso"].offset),
		"legs_center": str(Vector2(0, th * 0.33) + _bones["legs"].offset),
		"tex_size": str(Vector2(tex.get_width(), tex.get_height())),
		"head_region": str(Rect2(0, 0, tex.get_width(), int(th * 0.32))),
		"torso_region": str(Rect2(0, int(th * 0.30), tex.get_width(), int(th * 0.40))),
		"legs_region": str(Rect2(0, int(th * 0.66), tex.get_width(), int(th * 0.34))),
	}
