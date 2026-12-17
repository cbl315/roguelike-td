## enemy.gd — 敌人：房间内自主移动，追击英雄，有 HP。
## 土豆兄弟式：直接朝英雄移动 + 房间边界约束。
## 4 种行为（Kind）：CHASER 追击 / RANGED 风筝吐弹 / SPLITTER 死亡分裂 / HEALER 治疗光环。
extends Node2D
class_name Enemy

signal reached_core(enemy, leak_damage: float)
signal died(enemy)
## Boss 召唤出的小怪：由刷怪器登记（索敌 / 大招 / 击杀奖励 / 清场判定都要数到它）
signal minion_spawned(mini: Enemy)

enum Kind { CHASER, RANGED, SPLITTER, HEALER }

@export var max_hp: float = 100.0
@export var is_boss: bool = false
@export var is_elite: bool = false
@export var radius: float = 18.0
## 行为类型（决定移动/攻击模式，血条颜色区分）
var kind: int = Kind.CHASER
## 分裂怪的小体（不再分裂、更小更快）
var is_mini: bool = false
## 金币挑战怪（2026-12-12「击杀即得 + 挑战」；数值见 balance/data/economy.yaml challenge 段，由 WaveSpawner 设置）。
## 不掉金币的加成目标：英雄先打普通怪，射程内没有普通怪时才打它。玩家手动开启（E 键 / HUD 按钮）后才登场，
## 登场后飘在英雄射程里朝英雄扔金币弹（直线、可躲）。计时结束前把本波的挑战怪全部击杀才有挑战奖励；
## 超时没杀完的逃跑（begin_flee）。
var is_challenge: bool = false
var focused: bool = false                  # 玩家集火目标：画准星环（GameManager 设置）
var _fleeing: bool = false                 # 超时逃跑中：不再挨打，跑出房间后消失
var _flee_dir: Vector2 = Vector2.RIGHT
var _t_fleeing: float = 0.0                # 已逃跑时长（淡出用）
var _challenge_hold_dist: float = 315.0    # 停在离英雄这个距离（英雄射程内）
var _challenge_fire_cd: float = 1.2        # 下一发金币弹的倒计时（首发延迟）
const CHALLENGE_FLEE_SPEED := 420.0
const CHALLENGE_FLEE_TIME := 1.2
const CHALLENGE_FIRE_CD := 2.6             # 金币弹间隔（秒）
const CHALLENGE_FIRE_RANGE := 1.3          # 离英雄不超过停驻距离的这个倍数才开火
const CHALLENGE_PROJ_SPEED := 420.0        # 金币弹：直线飞行、可躲（和远程怪的吐弹同款）
const CHALLENGE_PROJ_DMG_MULT := 0.8       # 单发 = leak_damage（WaveSpawner 按精英同式给）× 这个
## 击杀奖励金币（数据驱动）
@export var kill_reward: float = 2.0
## 接触英雄造成的伤害（数据驱动）
@export var leak_damage: float = 30.0
## 移动速度（像素/秒）
@export var move_speed: float = 120.0
## 接触英雄的距离（触发 leak_damage）
@export var contact_dist: float = 40.0
## 接触后重新攻击的冷却（秒）
@export var contact_cooldown: float = 1.0
## Boss 回春之核：每 5s 回血比例（% max hp，0 = 无回血）
var regen_pct_per_5s: float = 0.0
var _regen_timer: float = 0.0

# RANGED：风筝距离区间 + 吐弹
const RANGED_KEEP_MIN := 220.0    # 近于此距离后撤
const RANGED_KEEP_MAX := 330.0    # 远于此距离靠近
const RANGED_FIRE_CD := 2.8       # 吐弹间隔（秒）
const RANGED_PROJ_SPEED := 480.0
var _ranged_cd: float = 1.2       # 首发延迟
# ── Boss 专属 AI（2026-11 Boss 设计轮）──
var _boss_phase2: bool = false          # 血<50% 狂暴阶段
var _boss_summon_cd: float = 6.0        # 召唤小怪间隔
var _boss_barrage_cd: float = 4.0       # 环形弹幕间隔
var _slow_timer: float = 0.0   # 减速状态剩余（善恶花王·控制）
# ── 击退 + 受击僵直（Brotato 式打击感；弹道命中经 take_damage_from 触发）──
var _knockback_vel: Vector2 = Vector2.ZERO   # 击退速度（线性衰减）
var _stun_timer: float = 0.0                 # 僵直剩余（>0 不能移动/攻击）
var _stagger_cd: float = 0.0                 # 硬直内置冷却剩余（多重射/多宠物高频命中 → 不会永久定身）
const KNOCKBACK_DECAY := 600.0               # 击退衰减速率（px/s²；位移 ≈ v²/2a）
const KNOCKBACK_BASE := 110.0                # 普通受击击退初速（≈10px）
const KNOCKBACK_CRIT := 160.0                # 暴击击退初速（≈21px）
const STUN_BASE := 0.12                      # 基础僵直时长
const STUN_CRIT := 0.22                      # 暴击僵直更长
const STAGGER_CD := 0.4                      # 同一敌人两次硬直的最小间隔（秒）
var _slow_pct: float = 0.0     # 减速幅度
var cc_immune: bool = false    # 不动如山（Boss Debuff）：免疫全部控制——受击僵直 / 减速（击退随僵直一起）


## 控制魂宠（善恶花王）攻击附带减速
func apply_slow(pct: float, duration: float) -> void:
	if cc_immune:
		return
	_slow_pct = maxf(_slow_pct, pct)
	_slow_timer = maxf(_slow_timer, duration)
# HEALER：治疗光环
const HEAL_RADIUS := 220.0
const HEAL_CD := 3.0
const HEAL_PCT := 0.08            # 每次治疗量（% 目标 max hp）
var _heal_cd: float = 1.5
var _heal_pulse: float = -1.0     # 治疗脉冲视觉计时（>=0 播放）

var current_hp: float = 100.0:
	set = set_current_hp
var armor: float = 20.0
var _hero: Node2D = null
var _dead: bool = false
var _contact_cd: float = 0.0   # 接触冷却剩余
var _burst_timer: float = -1.0  # #3: 死亡爆裂动画（>=0 时播放，0.2s 后 queue_free）
var _juice := Juice.new()
var _skel = preload("res://src/core/skeletal_juice.gd").new()   # 多部件骨骼动画（VFX 批次五）
var _prev_pos: Vector2 = Vector2.ZERO

## 房间边界（由 spawner 设置）
var _room_rect: Rect2 = GameConst.ROOM_RECT


func _ready() -> void:
	current_hp = max_hp
	z_index = 20
	_fire_rng.randomize()
	add_to_group("enemies")   # healer 光环检索 / 后续 AOE 查询用


## 血量 setter：归零自动触发死亡 + 爆裂动画（参考 quiver-td set_health 模式）
func set_current_hp(value: float) -> void:
	current_hp = maxf(0.0, value)
	# Boss 阶段转换：血 <50% → 狂暴（受击/回血必经此路径，判定稳定）
	if is_boss and not _boss_phase2 and current_hp < max_hp * 0.5:
		_enter_boss_phase2()
	# #3: 受击闪白（非致命伤害）——闪白叠在立绘的不透明像素上（SkeletalJuice._draw_flash），
	# 不再换「受击帧 / 死亡帧」：AI 出的状态帧和本体不是一个角色，换上去像贴了张别人的图。
	if current_hp > 0.0:
		_skel.play_hit()   # 骨骼受击反馈（闪白 + 压扁回弹）
		_juice.play_flash()
	queue_redraw()
	if current_hp <= 0.0 and not _dead:
		_dead = true
		died.emit(self)
		# #3: 不立即 queue_free，播放死亡动画
		_burst_timer = 0.0
		_juice.play_death()


func setup(hp: float, boss: bool, elite: bool, hero: Node2D, room_rect: Rect2) -> void:
	max_hp = hp
	current_hp = max_hp
	is_boss = boss
	is_elite = elite
	_hero = hero
	_room_rect = room_rect
	armor = 20.0
	radius = 30.0 if boss else (24.0 if elite else 18.0)
	# 移动速度：boss 慢、精英中、普通快（像素/秒）
	move_speed = 60.0 if boss else (90.0 if elite else 120.0)
	# 击杀奖励/接触伤害随类型递增（与 balance/data/economy.yaml 同步：普通 5.70 / 精英 7.45 / Boss 11.45。
	# 2026-12-12 击杀即得：原清波奖励摊进击杀金币，2.25 / 4 / 8 各 +3.45）
	kill_reward = 11.45 if boss else (7.45 if elite else 5.70)
	# 接触伤害 = (30 + 5×波次)，精英 / Boss 另算；前 20 波 ×0.35（2026-12-17 校准），第 21 波起再乘这一波的 late 伤害倍率（2026-12-14）。
	# 吐弹 / 弹幕 / 召唤物都按 leak_damage 折算，所以这里乘一处全乘（WaveCurves.enemy_damage_mult 统一给 early / late）。
	leak_damage = ((60.0 + 10.0 * WaveCurves._current_wave) if boss else (40.0 + 5.0 * WaveCurves._current_wave) if elite else (30.0 + 5.0 * WaveCurves._current_wave)) * WaveCurves.enemy_damage_mult(WaveCurves._current_wave)
	contact_dist = 36.0 if boss else (32.0 if elite else 28.0)
	_juice.play_spawn()   # 生成弹出动画
	_prev_pos = global_position


func _process(delta: float) -> void:
	# #3: 死亡动画播放中 → 不再移动，只播动画
	if _burst_timer >= 0.0:
		_burst_timer += delta
		_juice.tick(delta, false, 0.0)
		queue_redraw()
		if _burst_timer > 0.2:
			queue_free()
		return
	# 超时逃跑的挑战怪：背对英雄跑出房间，边跑边淡出（不依赖英雄是否还在）
	if _fleeing:
		_flee(delta)
		return
	if _hero == null or not is_instance_valid(_hero):
		return
	# Boss 回春之核：每 5s 回血
	if regen_pct_per_5s > 0.0:
		_regen_timer += delta
		if _regen_timer >= 5.0:
			_regen_timer = 0.0
			current_hp = minf(max_hp, current_hp + max_hp * regen_pct_per_5s)
	# 治疗脉冲视觉计时
	if _heal_pulse >= 0.0:
		_heal_pulse += delta
		if _heal_pulse > 0.5:
			_heal_pulse = -1.0
	if _stagger_cd > 0.0:
		_stagger_cd -= delta
	# 击退位移（不受僵直影响——击退期间仍在飞）
	if _knockback_vel.length() > 1.0:
		global_position += _knockback_vel * delta
		_knockback_vel = _knockback_vel.move_toward(Vector2.ZERO, KNOCKBACK_DECAY * delta)
		_clamp_to_room()   # 击退也受边界约束（僵直分支提前 return，走不到下面的常规约束）
	# 僵直：不能移动/攻击，但受击动画播放
	if _stun_timer > 0.0:
		_stun_timer -= delta
		_prev_pos = global_position   # 同步位移基准，避免僵直结束首帧 squeeze 跳变
		queue_redraw()
		return   # 跳过 AI/移动（击退已施加在上面）
	# 朝英雄移动（按行为分派）
	var dir: Vector2 = (_hero.global_position - global_position)
	var dist: float = dir.length()
	if _slow_timer > 0.0:
		_slow_timer -= delta
		if _slow_timer <= 0.0:
			_slow_pct = 0.0
	if is_challenge:
		_challenge_ai(delta, dir, dist)   # 金币挑战怪：飘在射程内扔金币弹
	elif is_boss:
		_boss_ai(delta, dir, dist)   # Boss 专属行为（含移动/阶段/召唤/弹幕）
		_ultimo_boss_hp_notify()
	else:
		match kind:
			Kind.RANGED:
				_move_ranged(delta, dir, dist)
			Kind.HEALER:
				_move_healer(delta, dir, dist)
			_:
				_move_chaser(delta, dir, dist)
	# 接触英雄：造成伤害 + 进冷却（HEALER 不近身输出，半径外游走；挑战怪只扔弹、不接触伤害）
	_contact_cd -= delta
	if kind != Kind.HEALER and not is_challenge and dist <= contact_dist and _contact_cd <= 0.0:
		_contact_cd = contact_cooldown
		reached_core.emit(self, leak_damage)
	# 房间边界约束
	_clamp_to_room()
	# Juice：移动挤压
	var moved: float = global_position.distance_to(_prev_pos)
	var speed_ratio: float = clampf(moved / (move_speed * delta + 1.0), 0.0, 1.0)
	_juice.tick(delta, moved > 0.5, speed_ratio)
	_skel.tick(delta, global_position - _prev_pos, speed_ratio)
	_prev_pos = global_position
	queue_redraw()


## 房间边界约束（常规移动与击退位移共用）
func _clamp_to_room() -> void:
	global_position.x = clampf(global_position.x, _room_rect.position.x, _room_rect.position.x + _room_rect.size.x)
	global_position.y = clampf(global_position.y, _room_rect.position.y, _room_rect.position.y + _room_rect.size.y)


## ── 金币挑战怪 ──

## 飘在英雄射程里（_challenge_hold_dist）：远了走近、太近了后退，同时按间隔朝英雄扔金币弹。
## 方向向量先归一化再用：2026-12-12 的「瞬移」就是绕圈分支拿了没归一化的 dir（长度 ≈ 330），
## 每帧位移 145px（实测），看着像在英雄周围闪现。这里每一支位移都是 move_speed × delta 的量级。
func _challenge_ai(delta: float, dir: Vector2, dist: float) -> void:
	var d: Vector2 = dir / dist if dist > 0.01 else Vector2.RIGHT
	if dist > _challenge_hold_dist:
		global_position += d * minf(move_speed * delta, dist - _challenge_hold_dist)
	elif dist < _challenge_hold_dist * 0.75 and dist > 1.0:
		global_position -= d * move_speed * 0.6 * delta
	_challenge_fire_cd -= delta
	if _challenge_fire_cd <= 0.0 and dist <= _challenge_hold_dist * CHALLENGE_FIRE_RANGE:
		_challenge_fire_cd = CHALLENGE_FIRE_CD
		_spit_coin()


## 金币弹：复用敌方直线弹道（发射瞬间锁定方向，英雄走位可躲）；金色 tint 区分
func _spit_coin() -> void:
	if get_parent() == null or _hero == null or not is_instance_valid(_hero):
		return
	var proj := Projectile.new()
	get_parent().add_child(proj)
	proj.setup_enemy(global_position, _hero, leak_damage * CHALLENGE_PROJ_DMG_MULT, CHALLENGE_PROJ_SPEED)
	proj.modulate = Color(1.0, 0.86, 0.35)


## 超时：挑战失败，逃跑离场。刷怪器已把它移出活跃表（不算场上敌人）；逃跑中不再挨打。
func begin_flee() -> void:
	if _fleeing or _dead:
		return
	_fleeing = true
	if _hero != null and is_instance_valid(_hero):
		_flee_dir = (global_position - _hero.global_position).normalized()
	if _flee_dir.length() < 0.5:
		_flee_dir = Vector2.RIGHT


func _flee(delta: float) -> void:
	global_position += _flee_dir * CHALLENGE_FLEE_SPEED * delta
	modulate.a = maxf(0.0, 1.0 - _t_fleeing / CHALLENGE_FLEE_TIME)
	_t_fleeing += delta
	if _t_fleeing >= CHALLENGE_FLEE_TIME:
		queue_free()


func take_damage(amount: float) -> void:
	if _fleeing:
		return   # 逃跑中的挑战怪不再挨打（在途弹道作废）
	current_hp -= amount   # 走 setter，归零自动触发 died


## 带击退+僵直的受击（英雄/宠物弹道命中调用——Brotato 式打击感）。
## Boss 免疫硬直（受击反馈走闪白/骨骼抖动，不打乱 Boss 波节奏）；
## 其余敌人受 STAGGER_CD 内置冷却约束：多重射/多宠物的高频命中不会把敌人永久定身。
## 不动如山（Boss Debuff，Enemy.cc_immune）：波内全部敌人免疫——伤害照扣，不击退不僵直。
## 金币挑战怪同理（它飘在射程边缘，被击退出射程就得再走回来）。
func take_damage_from(amount: float, source_pos: Vector2, is_crit: bool = false) -> void:
	take_damage(amount)
	if _dead or is_boss or is_challenge or _stagger_cd > 0.0 or cc_immune:
		return
	_stagger_cd = STAGGER_CD
	# 击退：从攻击源方向推开（精英 ×0.7）
	var kb_mult: float = 0.7 if is_elite else 1.0
	var dir: Vector2 = (global_position - source_pos).normalized()
	if dir.length() < 0.01:
		dir = Vector2.RIGHT
	_knockback_vel = dir * (KNOCKBACK_CRIT if is_crit else KNOCKBACK_BASE) * kb_mult
	# 僵直
	_stun_timer = STUN_CRIT if is_crit else STUN_BASE


# ── 行为实现 ──

## Boss 狂暴阶段：移速+40%、接触伤+50%、变红 + 红色冲击波（视觉/数值双反馈）
func _enter_boss_phase2() -> void:
	_boss_phase2 = true
	move_speed *= 1.4   # 基准移速（speed_now 会再乘减速）
	leak_damage *= 1.5
	modulate = Color(1.0, 0.45, 0.35)
	var sw := Shockwave.new()
	sw.global_position = global_position
	sw.ring_color = Color(1.0, 0.35, 0.25)
	if get_parent() != null:
		get_parent().add_child(sw)


## ── Boss AI：缓速逼近 + 血<50% 狂暴 + 周期召唤 + 环形弹幕 ──
const BOSS_SUMMON_INTERVAL := 8.0
const BOSS_BARRAGE_INTERVAL := 5.0
const BOSS_BARRAGE_COUNT := 8
const BOSS_BARRAGE_SPEED := 260.0

func _boss_ai(delta: float, dir: Vector2, dist: float) -> void:
	# 阶段转换：血 <50% → 狂暴（移速+40%、接触伤+50%、变红）
	# 阶段转换在 set_current_hp（受击/回血必经）判定——_process 帧内条件读数
	# 曾现异常（1283 帧不触发、手动同方法即触发），受击路径更稳定可靠
	# 缓速逼近（Boss 威压感：比普通怪慢但稳定压迫）
	if dist > contact_dist:
		global_position += dir.normalized() * move_speed * (1.0 - _slow_pct) * delta
	# 周期召唤：2 只普通追击小怪（30% 常规血量）
	_boss_summon_cd -= delta
	if _boss_summon_cd <= 0.0:
		_boss_summon_cd = BOSS_SUMMON_INTERVAL
		_boss_summon_minions()
	# 环形弹幕：8 向直线弹（慢速可躲避——复用敌方直线弹道）
	_boss_barrage_cd -= delta
	if _boss_barrage_cd <= 0.0:
		_boss_barrage_cd = BOSS_BARRAGE_INTERVAL if not _boss_phase2 else BOSS_BARRAGE_INTERVAL * 0.7
		_boss_fire_barrage()


func _boss_summon_minions() -> void:
	if get_parent() == null or _hero == null:
		return
	for i in range(2):
		var mini := Enemy.new()
		get_parent().add_child(mini)
		mini.setup(max_hp * 0.02, false, false, _hero, _room_rect)
		mini.global_position = global_position + Vector2(60, 0).rotated(PI * i)
		mini.leak_damage = leak_damage * 0.25
		mini.kill_reward = 3.0
		minion_spawned.emit(mini)   # 不登记 = 打不到、不给钱、永不清场（2026-12 修复）


func _boss_fire_barrage() -> void:
	if get_parent() == null or _hero == null:
		return
	for i in range(BOSS_BARRAGE_COUNT):
		var proj := Projectile.new()
		get_parent().add_child(proj)
		var angle := TAU * i / BOSS_BARRAGE_COUNT
		proj.setup_enemy(global_position, _hero, leak_damage * 0.35, BOSS_BARRAGE_SPEED)
		# 覆盖方向为环形（setup_enemy 默认朝英雄——Boss 弹幕要全向）
		proj._vel_dir = Vector2.RIGHT.rotated(angle)
		proj.modulate = Color(1.0, 0.4, 0.3)


## Boss 大血条通知（自带信号——实体不引 EventBus autoload，保持 headless -s 可测；
## game_manager 订阅后桥接到 EventBus）
signal boss_hp_changed(hp: float, max_hp: float)

func _ultimo_boss_hp_notify() -> void:
	boss_hp_changed.emit(current_hp, max_hp)


## 默认：直追英雄
func _move_chaser(delta: float, dir: Vector2, dist: float) -> void:
	if dist > contact_dist:
		var step: float = move_speed * (1.0 - _slow_pct) * delta
		if dist > step:
			global_position += dir.normalized() * step
		else:
			global_position = _hero.global_position


## 远程怪：保持 [220, 330] 风筝区间 + 周期吐弹（弹道复用 Projectile，红 tint，不挂玩家钩子）
func _move_ranged(delta: float, dir: Vector2, dist: float) -> void:
	if dist > RANGED_KEEP_MAX:
		global_position += dir.normalized() * move_speed * 0.8 * delta
	elif dist < RANGED_KEEP_MIN:
		global_position -= dir.normalized() * move_speed * 0.7 * delta   # 后撤
	_ranged_cd -= delta
	if _ranged_cd <= 0.0 and dist <= RANGED_KEEP_MAX + 60.0:
		_ranged_cd = RANGED_FIRE_CD
		_spit_projectile()


func _spit_projectile() -> void:
	if get_parent() == null:
		return
	var proj := Projectile.new()
	get_parent().add_child(proj)
	# 敌方弹道 = 直线飞行 + 碰撞命中（可躲避）：方向在吐弹瞬间锁定，
	# 英雄走位可躲开（原来复用 setup 追踪弹道导致必中，难度过高）。
	proj.setup_enemy(global_position, _hero, leak_damage * 0.8, RANGED_PROJ_SPEED)
	proj.modulate = Color(1.0, 0.5, 0.45)   # 红色 tint 区分敌方弹
	# 运行时取 SpriteAtlas（--script 独立测试模式无 autoload，跳过贴图）
	var atlas := get_node_or_null("/root/SpriteAtlas")
	if atlas != null:
		var tex: Texture2D = atlas.get_projectile_tex(_fire_rng)
		if tex:
			proj.set_sprite(tex)


## 奶妈：慢速追随 + 每 3s 治疗半径内其他怪（8% max hp）+ 绿色脉冲
func _move_healer(delta: float, dir: Vector2, dist: float) -> void:
	if dist > contact_dist * 2.5:
		global_position += dir.normalized() * move_speed * 0.65 * delta
	_heal_cd -= delta
	if _heal_cd <= 0.0:
		_heal_cd = HEAL_CD
		var healed := 0
		for node in get_tree().get_nodes_in_group("enemies"):
			var other := node as Enemy
			if other == null or other == self or not is_instance_valid(other) or other.is_challenge:
				continue   # 不给挑战怪奶：否则它成了打不动的目标
			if other.global_position.distance_to(global_position) <= HEAL_RADIUS:
				other.current_hp = minf(other.max_hp, other.current_hp + other.max_hp * HEAL_PCT)
				healed += 1
		if healed > 0:
			_heal_pulse = 0.0


var _fire_rng := RandomNumberGenerator.new()


var _sprite_tex: Texture2D = null


## 加载精灵贴图
func set_sprite(tex: Texture2D) -> void:
	_sprite_tex = tex
	queue_redraw()


func _draw() -> void:
	# 死亡爆裂动画（贴图/色块通用）
	if _burst_timer >= 0.0:
		var t: float = _burst_timer / 0.2
		var burst_r: float = radius + t * 40.0
		var burst_a: float = 1.0 - t
		# 先画本体（带 juice 死亡变换：放大+旋转+淡出）
		if _sprite_tex and _skel != null:
			_skel.draw_split(_sprite_tex, self)
		draw_set_transform(Vector2.ZERO, 0, Vector2.ONE)
		# 爆裂环
		draw_circle(Vector2.ZERO, burst_r, Color(1.0, 0.8, 0.3, burst_a * 0.6))
		draw_arc(Vector2.ZERO, burst_r, 0, TAU, 32, Color(1.0, 0.9, 0.4, burst_a), 3.0)
		return
	var hp_ratio := clampf(current_hp / max_hp, 0.0, 1.0)
	# 本体：应用 juice 变换（idle呼吸 + 移动挤压 + 攻击/受击反馈）
	# 骨骼拆分渲染 + 受击闪白（白色剪影，只盖立绘的不透明像素）
	if _sprite_tex and _skel != null:
		_skel.draw_split(_sprite_tex, self, _juice.get_flash())
	else:
		var col := Color(1.0, 0.25 + 0.4 * (1.0 - hp_ratio), 0.3 + 0.3 * (1.0 - hp_ratio))
		if is_boss:
			col = Color(1.0, 0.4, 0.8)
		elif is_elite:
			col = Color(1.0, 0.6, 0.3)
		if _juice.get_flash() > 0.0:
			col = col.lerp(Color.WHITE, _juice.get_flash())
		draw_circle(Vector2.ZERO, radius + 6, Color(col.r, col.g, col.b, 0.25))
		draw_circle(Vector2.ZERO, radius, col)
	# 重置变换
	draw_set_transform(Vector2.ZERO, 0, Vector2.ONE)
	# 治疗脉冲（healer 施法时绿色扩散环）
	if _heal_pulse >= 0.0:
		var t: float = _heal_pulse / 0.5
		draw_arc(Vector2.ZERO, radius + t * HEAL_RADIUS * 0.4, 0, TAU, 40,
			Color(0.4, 1.0, 0.5, (1.0 - t) * 0.7), 3.0)
	# 血条（贴图/色块通用，叠加在上方；颜色按行为区分）
	var bar_col := Color(0.9, 0.2, 0.3)          # chaser 红
	if is_challenge:
		bar_col = Color(1.0, 0.82, 0.25)         # 金币挑战：金
	elif kind == Kind.RANGED:
		bar_col = Color(0.75, 0.4, 1.0)          # 远程紫
	elif kind == Kind.SPLITTER:
		bar_col = Color(0.3, 0.85, 0.9)          # 分裂青
	elif kind == Kind.HEALER:
		bar_col = Color(0.4, 0.95, 0.5)          # 奶妈绿
	# 血条：暗框 + 槽 + 血 + 顶部高光（精英略粗）
	var bar_w := radius * 1.6
	var bar_h := 6.0 if is_elite else 5.0
	var bar := Rect2(-bar_w / 2, -radius - 13, bar_w, bar_h)
	draw_rect(bar.grow(1.0), Color(0.03, 0.04, 0.07, 0.92), true)
	draw_rect(bar, Color(0.13, 0.14, 0.20, 0.92), true)
	draw_rect(Rect2(bar.position, Vector2(bar_w * hp_ratio, bar_h)), bar_col, true)
	draw_rect(Rect2(bar.position, Vector2(bar_w * hp_ratio, 2.0)), Color(1, 1, 1, 0.3), true)
	# 金币挑战怪：金色光环 + 头顶金币（一眼认出「打它有奖励」）
	if is_challenge:
		var pulse: float = 0.5 + 0.5 * sin(Time.get_ticks_msec() * 0.005)
		draw_arc(Vector2.ZERO, radius + 9.0 + pulse * 3.0, 0.0, TAU, 40,
			Color(1.0, 0.84, 0.3, 0.45 + 0.35 * pulse), 2.5)
		var cy: float = bar.position.y - 14.0 - pulse * 3.0
		draw_circle(Vector2(0.0, cy), 8.0, Color(1.0, 0.84, 0.25))
		draw_arc(Vector2(0.0, cy), 8.0, 0.0, TAU, 20, Color(0.72, 0.48, 0.1), 2.0)
		draw_rect(Rect2(-1.5, cy - 4.5, 3.0, 9.0), Color(0.72, 0.48, 0.1), true)
	# 集火准星：青色脉动环 + 四个刻度（在挑战怪金环外面，选中挑战怪时两圈都看得见）
	if focused:
		var fp: float = 0.5 + 0.5 * sin(Time.get_ticks_msec() * 0.008)
		var fr: float = radius + 17.0 + fp * 3.0
		draw_arc(Vector2.ZERO, fr, 0.0, TAU, 40, Color(0.45, 0.95, 1.0, 0.9), 3.0)
		for i in 4:
			var d: Vector2 = Vector2.RIGHT.rotated(PI * 0.25 + i * PI * 0.5)
			draw_line(d * (fr - 5.0), d * (fr + 6.0), Color(0.85, 0.98, 1.0, 0.95), 3.0)
