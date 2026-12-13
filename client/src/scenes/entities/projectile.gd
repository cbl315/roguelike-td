## projectile.gd — 追踪式投射物（锁定目标，飞行到达才结算伤害）。
## 参考 quiver-td projectile/missile：持有 target 引用，每帧追向 target 当前位置，
## 到达时对原目标造成伤害（不会误伤途中经过的其他敌人）。
## #3: 带拖尾特效（程序化绘制，零美术依赖）。
extends Node2D
class_name Projectile

signal hit_target(target: Node, damage: float, is_crit: bool)

@export var speed: float = 1200.0
@export var radius: float = 6.0
@export var arrive_dist: float = 14.0   # 距目标多近视为"到达"

var _target: Node2D = null
var _damage: float = 0.0
var _crit: bool = false
var _life: float = 0.0
const MAX_LIFE := 2.0
var _from: Vector2 = Vector2.ZERO   # 发射点（命中击退方向 = 发射点 → 敌人）

# ── 齐射外扩（多重射的额外弹）：先向外甩再收回目标 → 扇形齐射观感 ──
var _spread_vel: Vector2 = Vector2.ZERO
const SPREAD_DECAY := 2200.0   # px/s²，线性衰减归零

# ── 敌方直线弹道（可躲避）：发射瞬间锁定方向，飞行中不再追踪英雄 ──
var _enemy_linear := false
var _hero: Node2D = null
var _vel_dir: Vector2 = Vector2.ZERO
const ENEMY_MAX_LIFE := 3.0      # 超时消失（飞出有效范围）
const HERO_HIT_DIST := 40.0      # 弹心-英雄中心命中判定（radius 32 + 弹体余量）

## #3: 拖尾历史位置（最近 6 帧）
var _trail: Array = []
const TRAIL_LEN := 6

# ── 联动生效中：弹道转青（战斗里的视觉签名；game_manager._spawn_volley 开火时置位）──
var energy: bool = false
const COL_SYNERGY := Color(0.45, 0.95, 1.0)


func _ready() -> void:
	z_index = 50   # 置于顶层，不被路径/敌人体遮挡
	# Additive 混合：黑色=透明、亮色=发光，天然消除特效贴图的抠图残留背景
	var mat := CanvasItemMaterial.new()
	mat.blend_mode = CanvasItemMaterial.BLEND_MODE_ADD
	material = mat
	_juice.play_spawn()
	_juice.spawn_time = 0.08   # 弹道弹出比角色快


## from=发射点, target=锁定目标, damage=到达时结算的伤害, crit=是否暴击（伤害数字用）
## spread_vel=齐射外扩初速（多重射的额外弹用；默认零 = 直线追踪）
func setup(from: Vector2, target: Node2D, damage: float, crit: bool = false, spread_vel: Vector2 = Vector2.ZERO) -> void:
	global_position = from
	_target = target
	_damage = damage
	_crit = crit
	_from = from
	_spread_vel = spread_vel


## 敌方弹道（可躲避）：直线飞行 + 碰撞命中。方向在发射瞬间锁定，
## 英雄走位可躲开（飞过头即落空）；命中才结算伤害。
func setup_enemy(from: Vector2, hero: Node2D, damage: float, spd: float) -> void:
	global_position = from
	_hero = hero
	_damage = damage
	speed = spd
	_enemy_linear = true
	_vel_dir = (hero.global_position - from).normalized()   # 只取发射瞬间的方向


func _process(delta: float) -> void:
	if _enemy_linear:
		_process_enemy_linear(delta)
		return
	# 目标已失效（死亡/释放）→ 弹道直接消失（伤害不结算）
	if _target == null or not is_instance_valid(_target):
		queue_free()
		return
	var dir: Vector2 = _target.global_position - global_position
	var dist: float = dir.length()
	if dist < arrive_dist:
		# 到达：对锁定的原目标结算伤害（不会误伤途中敌人）
		# 敌人走 take_damage_from（击退 + 受击僵直）；其它目标退回普通扣血
		var enemy := _target as Enemy
		if enemy != null:
			enemy.take_damage_from(_damage, _from, _crit)
		else:
			_target.take_damage(_damage)
		hit_target.emit(_target, _damage, _crit)
		queue_free()
		return
	global_position += dir.normalized() * speed * delta
	if _spread_vel != Vector2.ZERO:
		global_position += _spread_vel * delta
		_spread_vel = _spread_vel.move_toward(Vector2.ZERO, SPREAD_DECAY * delta)
	# #3: 记录拖尾位置（local 坐标，相对于 projectile 自身）
	_trail.push_front(Vector2.ZERO)   # 当前位置就是局部原点
	if _trail.size() > TRAIL_LEN:
		_trail.pop_back()
	_life += delta
	if _life > MAX_LIFE:
		queue_free()
	_juice.tick(delta, true, 1.0)   # 飞行中持续拉伸
	queue_redraw()                  # juice 变换需要每帧重绘


## 敌方直线弹道：直线飞行 → 碰撞命中 / 超时消失（可躲避的核心）
func _process_enemy_linear(delta: float) -> void:
	if _hero == null or not is_instance_valid(_hero):
		queue_free()   # 英雄失效（重开等）→ 弹道清场
		return
	global_position += _vel_dir * speed * delta
	_life += delta
	# 命中判定：弹心与英雄中心足够近才结算（走位躲开 = 落空）
	if global_position.distance_to(_hero.global_position) <= HERO_HIT_DIST:
		_hero.take_damage(_damage)
		queue_free()
		return
	if _life > ENEMY_MAX_LIFE:
		queue_free()
		return
	_trail.push_front(Vector2.ZERO)
	if _trail.size() > TRAIL_LEN:
		_trail.pop_back()
	_juice.tick(delta, true, 1.0)
	queue_redraw()


## 多重射的额外弹选靶：主目标 radius 内的其它敌人，按离主目标的距离近者优先，最多 k 个。
## 静态纯函数（只依赖入参）——client/tests/test_multishot.gd 直接验证。
static func pick_scatter_targets(primary: Node2D, enemies: Array, k: int, radius: float) -> Array:
	if k <= 0 or primary == null or not is_instance_valid(primary):
		return []
	var ppos: Vector2 = primary.global_position
	var cands: Array = []
	for e in enemies:
		if e == primary or not is_instance_valid(e) or not (e is Node2D):
			continue
		var en: Node2D = e as Node2D
		if en.global_position.distance_to(ppos) <= radius:
			cands.append(en)
	# 金币挑战怪是补刀目标（TargetPriority.regulars_first 同口径）：普通怪候选不足时，额外弹才落到挑战怪身上
	var regulars: Array = []
	for en in cands:
		if en.get("is_challenge") != true:
			regulars.append(en)
	if not regulars.is_empty():
		cands = regulars
	cands.sort_custom(func(a: Node2D, b: Node2D) -> bool:
		return a.global_position.distance_squared_to(ppos) < b.global_position.distance_squared_to(ppos))
	return cands.slice(0, k)


## 齐射计划：下标 0 是主目标，之后每个是「这一根额外弹要打的别的敌人」（一只怪最多吃一根）。
## 候选不足时不补主目标——多重射只管 AoE，周围没有别的怪就不多发，单体伤害不随弹数增加
## （2026-12-13 改；此前不足的部分叠回主目标，满配 19 根弹全打在一只怪身上）。
## 静态纯函数——client/tests/test_multishot.gd 直接验证。
static func plan_volley(primary: Node2D, enemies: Array, count: int, radius: float) -> Array:
	var plan: Array = [primary]
	plan.append_array(pick_scatter_targets(primary, enemies, count - 1, radius))
	return plan


var _sprite_tex: Texture2D = null
var _juice := Juice.new()


## 加载弹道贴图
func set_sprite(tex: Texture2D) -> void:
	_sprite_tex = tex


func _draw() -> void:
	# 拖尾（贴图/色块通用）；联动生效中从金黄转青
	var k: float = 1.0 if energy else 0.0
	var ts: Vector2 = _sprite_tex.get_size() if _sprite_tex != null else Vector2.ZERO
	for i in range(_trail.size()):
		var t: float = 1.0 - float(i) / float(TRAIL_LEN)
		var alpha: float = t * 0.5
		var r: float = radius * (0.3 + t * 0.7)
		draw_circle(_trail[i], r, Color(1.0, 0.9, 0.3, alpha).lerp(Color(COL_SYNERGY.r, COL_SYNERGY.g, COL_SYNERGY.b, alpha), k))
	# 本体：应用 juice 变换（生成弹出）
	draw_set_transform(_juice.offset, _juice.rotation, _juice.scale)
	if energy:
		# 青色光晕垫底：弹道贴图偏金，乘法染色染不青，靠这圈光晕认「联动弹」
		draw_circle(Vector2.ZERO, maxf(radius + 7.0, ts.y * 0.85), Color(COL_SYNERGY.r, COL_SYNERGY.g, COL_SYNERGY.b, 0.5))
	if _sprite_tex:
		draw_texture(_sprite_tex, -ts / 2, Color(0.75, 0.97, 1.0) if energy else Color.WHITE)
	else:
		# 发光 + 色块本体
		draw_circle(Vector2.ZERO, radius + 3, Color(1.0, 0.9, 0.3, 0.4).lerp(Color(COL_SYNERGY.r, COL_SYNERGY.g, COL_SYNERGY.b, 0.6), k))
		draw_circle(Vector2.ZERO, radius, Color(1.0, 0.95, 0.4).lerp(Color(0.8, 1.0, 1.0), k))
	draw_set_transform(Vector2.ZERO, 0, Vector2.ONE)
