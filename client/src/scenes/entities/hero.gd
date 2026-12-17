## hero.gd — 英雄 = 核心：玩家操控移动（WASD/方向键），自动攻击范围内敌人。
## 房间生存式（土豆兄弟）：英雄可自由移动，怪追击英雄，英雄自动开火。
extends Node2D
class_name Hero

signal target_priority_changed(mode)
signal focus_changed(target)   # 集火目标变化（null = 取消）
signal fired_projectile(target: Node, damage: float, is_crit: bool)
signal hp_changed(hp: float, max_hp: float)
signal destroyed()

@export var max_hp: float = 1000.0
@export var radius: float = 32.0
## 玩家移动速度（像素/秒）
@export var move_speed: float = 320.0
## 攻击范围（像素半径）
@export var attack_range: float = 450.0
## 当前生效的联动条数（game_manager 刷新）：> 0 时脚下出青金色旋转光环——战斗里看得出联动在生效
var synergy_count: int = 0

var current_hp: float = 1000.0
var target_priority: int = 0   # TargetPriority.Mode
var focus_target: Node2D = null   # 玩家手动选的集火目标（点击敌人设置；优先于 target_priority，挑战怪也能集火）
var _fire_timer: float = 0.0
var _all_enemies: Array = []   # 当前波全部敌人（由 game_manager 每帧推送）
var build: BuildState = null
var _stats: CombatStats = null
var _juice := Juice.new()
var _prev_pos: Vector2 = Vector2.ZERO   # 上一帧位置（计算移动速度比）
var _fire_rng := RandomNumberGenerator.new()   # 暴击掷骰专用（_ready 里 randomize）
var _dodge_rng := RandomNumberGenerator.new()  # 精炼「幻步」闪避掷骰（独立随机序列）

## 房间边界（由 game_manager 设置）
var room_rect: Rect2 = GameConst.ROOM_RECT

@onready var _priority_label: Label = $PriorityLabel


func _ready() -> void:
	# _load_animations()  # VFX 批次七：AI 帧生成不可用（CogView 无 img2img）——待程序帧方案
	current_hp = max_hp
	hp_changed.emit(current_hp, max_hp)
	_update_priority_label()
	_prev_pos = global_position
	_fire_rng.randomize()
	_dodge_rng.randomize()


func set_enemies(enemies: Array) -> void:
	_all_enemies = enemies


var _dmg_cooldown: float = 0.0   # 全局受伤间隔（0.3s 内只受一次伤）
const DMG_INTERVAL := 0.3


## ── 公开访问（game_manager 编排用；原 _stats/_dmg_cooldown/_juice 跨对象私有访问修复）──
func get_stats() -> CombatStats:
	return _stats


func is_vulnerable() -> bool:
	return _dmg_cooldown <= 0.0


func play_attack_fx() -> void:
	_juice.play_attack()


func take_damage(amount: float) -> void:
	if _dmg_cooldown > 0.0:
		return   # 全局无敌帧内，不受伤
	# 精炼「幻步」：按概率完全闪避一次受击（不消耗无敌帧，也不回血）
	if _stats != null and _stats.dodge_chance > 0.0 and _dodge_rng.randf() < _stats.dodge_chance:
		return
	current_hp = maxf(0.0, current_hp - _mitigated(amount))
	hp_changed.emit(current_hp, max_hp)
	_juice.play_flash()
	queue_redraw()
	_dmg_cooldown = DMG_INTERVAL   # 进入 0.3s 无敌
	if current_hp <= 0.0:
		destroyed.emit()


## 受伤结算：× (1 - 减伤) × (1 + 受伤倍率)。减伤可为负（诅咒「易碎」→ 受伤更多）。
## apply_raw_damage（反弹/生命流失）不走这里——与模拟端"无视减伤"一致。
func _mitigated(amount: float) -> float:
	if _stats == null:
		return amount
	return amount * (1.0 - _stats.damage_reduction) * (1.0 + _stats.dmg_taken_mult)


func _load_animations() -> void:
	## 加载帧动画（目录存在时才加载——无帧则用静态贴图+SkeletalJuice 兜底）
	var base := "res://src/assets/anim/hero"
	for state in ["idle", "walk", "attack", "hit", "death"]:
		var info: Array = {"idle": [4, 4.0], "walk": [6, 10.0], "attack": [4, 8.0], "hit": [2, 6.0], "death": [4, 6.0]}[state]
		var dir: String = base + "/" + state
		# 检查第 0 帧存在
		if ResourceLoader.exists(dir + "/" + state + "_00.png"):
			_anim.load_frames(dir, state, int(info[0]), info[1], state != "death")
			print("[hero] 动画加载: ", state)


func refresh_stats() -> void:
	if build != null:
		_stats = build.assemble_stats()
	else:
		_stats = CombatStats.new()
		_stats.apply_atk_bonus()
	# VFX 批次二：主体系光环（体系色圈 t1；高境界升级 t2/t3——按已修体系数）
	if build != null:
		var main_pid := ""
		var realms_done := 0
		for pid in build.path_realm.keys():
			if not pid.begins_with("generic_") and pid != "seed":
				main_pid = pid
				realms_done = maxi(realms_done, int(build.path_realm.get(pid, 0)))
		var atlas := get_node_or_null("/root/SpriteAtlas")
		if atlas != null:
			var tier: int = 1 if realms_done < 3 else (2 if realms_done < 6 else 3)
			_aura_tex = atlas.get_aura_hero(tier)
			if _aura_tex == null:
				_aura_tex = atlas.get_aura_circle(main_pid)
			_main_pid = main_pid   # 光环按体系色染色（_draw）
			queue_redraw()
	# 三伤害类型：主体系决定弹道类型（星辰变/斗破=法术，遮天/宠魅=物理）
	if _stats != null and build != null:
		for pid in build.path_realm.keys():
			if pid != "generic_fusion":
				_stats.damage_type = "magic" if pid in ["xingchenbian", "doupo"] else "physical"
				break
	# 从 CombatStats 更新 max_hp（hp_pct_delta 生效）
	var new_max: float = _stats.effective_max_hp() if _stats != null else 1000.0
	if new_max != max_hp:
		# 最大血量变化：差值直接加到当前血量（升 max 补满差值、降 max 同步扣掉），再夹到新上限。
		# 回归 1（2026-12 真实场景实测）：旧写法先把 max_hp 覆盖成 new_max 再算 (new_max - max_hp)，
		# 差值恒为 0 → 加生命的羁绊/词条从不补当前血量。
		# 回归 2（2026-12 MCP 实测）：降上限会把残血英雄直接扣到 0（100/1500 丢弃 +50% 生命的羁绊）
		# → 下限留 1 血，属性变化不致死。升降仍然对称，反复换同一张生命羁绊刷不出血量。
		var was_alive: bool = current_hp > 0.0
		var diff: float = new_max - max_hp
		max_hp = new_max
		current_hp = clampf(current_hp + diff, 0.0, max_hp)
		if current_hp <= 0.0 and was_alive:
			current_hp = 1.0
		hp_changed.emit(current_hp, max_hp)


## 直接扣血（绕过无敌帧；Boss Debuff 反弹伤害用）。仍触发信号与死亡判定。
func apply_raw_damage(amount: float) -> void:
	if amount <= 0.0:
		return
	current_hp = maxf(0.0, current_hp - amount)
	hp_changed.emit(current_hp, max_hp)
	queue_redraw()
	if current_hp <= 0.0:
		destroyed.emit()


## 回血（生命节拍 / 击杀回血；夹在最大生命）。调用方负责乘禁疗之印的倍率。
func heal(amount: float) -> void:
	if amount <= 0.0:
		return
	current_hp = minf(max_hp, current_hp + amount)
	hp_changed.emit(current_hp, max_hp)


func _process(delta: float) -> void:
	if _dmg_cooldown > 0.0:
		_dmg_cooldown -= delta
	_handle_movement(delta)
	if _stats == null:
		refresh_stats()
	# Juice：计算移动速度比并更新动画状态
	var moved: float = global_position.distance_to(_prev_pos)
	var speed_ratio: float = clampf(moved / (move_speed * delta + 1.0), 0.0, 1.0)
	_juice.tick(delta, moved > 1.0, speed_ratio)
	var vel: Vector2 = global_position - _prev_pos
	_skel.tick(delta, vel, speed_ratio)
	# 帧动画：优先于骨骼系统（有帧则播帧，无帧用骨骼兜底）
	if _anim.has_animation("idle"):
		var target_state := "idle"
		if speed_ratio > 0.1:
			target_state = "walk"
		_anim.play(target_state)
		_anim.tick(delta)
	_prev_pos = global_position
	queue_redraw()
	# 集火目标死亡 / 逃跑 / 被释放 → 自动取消，回到普通优先级
	if focus_target != null and not TargetPriority.is_focusable(focus_target):
		clear_focus_target()
	# 筛选攻击范围内的敌人
	var in_range: Array = []
	for e in _all_enemies:
		if is_instance_valid(e) and global_position.distance_to(e.global_position) <= attack_range:
			in_range.append(e)
	if in_range.is_empty():
		return
	var target: Node2D = TargetPriority.pick(in_range, target_priority, global_position, focus_target)
	if target == null:
		return
	_fire_timer += delta
	var interval: float = 1.0 / maxf(_stats.attack_speed, 0.1)   # 除零防御（与 summon_unit 一致）
	if _fire_timer >= interval:
		_fire_timer = 0.0
		_fire(target)


## 玩家操控移动：WASD / 方向键 / 移动端虚拟摇杆，房间边界约束
func _handle_movement(delta: float) -> void:
	var dir: Vector2 = Vector2.ZERO
	if Input.is_key_pressed(KEY_D) or Input.is_key_pressed(KEY_RIGHT):
		dir.x += 1.0
	if Input.is_key_pressed(KEY_A) or Input.is_key_pressed(KEY_LEFT):
		dir.x -= 1.0
	if Input.is_key_pressed(KEY_S) or Input.is_key_pressed(KEY_DOWN):
		dir.y += 1.0
	if Input.is_key_pressed(KEY_W) or Input.is_key_pressed(KEY_UP):
		dir.y -= 1.0
	# 移动端：键盘无输入时读虚拟摇杆方向
	if dir == Vector2.ZERO:
		dir = VirtualJoystick.dir
	if dir != Vector2.ZERO:
		global_position += dir.normalized() * move_speed * delta
		# 房间边界约束
		global_position.x = clampf(global_position.x, room_rect.position.x, room_rect.position.x + room_rect.size.x)
		global_position.y = clampf(global_position.y, room_rect.position.y, room_rect.position.y + room_rect.size.y)
		queue_redraw()


func _fire(target: Node2D) -> void:
	var enemy: Enemy = target as Enemy
	if enemy == null:
		return
	# 掷骰版伤害（暴击真实判定，均值 == expected；伤害数字需要区分暴击）
	var rolled: Dictionary = _stats.roll_hit_dmg(enemy.armor, _fire_rng)
	var dmg: float = rolled["dmg"]
	var is_crit: bool = rolled["crit"]
	_juice.play_attack()
	# 伤害由弹道到达目标时结算（锁定式，不会误伤途中敌人）
	fired_projectile.emit(target, dmg, is_crit)
	# 连锁弹射（联动 chain_extra_bounces）：命中后弹射到附近敌人
	if _stats.chain_extra_bounces > 0:
		_do_chain_bounce(target, dmg)


## 连锁弹射：从初始目标开始，找最近未命中敌人弹射，递减 0.7×/次
func _do_chain_bounce(initial_target: Node2D, base_dmg: float) -> void:
	var bounces: int = _stats.chain_extra_bounces
	var hit: Dictionary = {initial_target: true}
	var current_pos: Vector2 = initial_target.global_position
	var current_dmg: float = base_dmg * 0.7   # 第一弹射 0.7×
	for _i in bounces:
		# 找最近的未命中敌人（普通怪优先；没有普通怪可弹时才弹到金币挑战怪上）
		var nearest: Enemy = null
		var nearest_dist: float = 400.0   # 弹射最大距离
		for e in TargetPriority.regulars_first(_all_enemies):
			if is_instance_valid(e) and not hit.has(e):
				var d: float = current_pos.distance_to(e.global_position)
				if d < nearest_dist:
					nearest_dist = d
					nearest = e
		if nearest == null:
			break
		hit[nearest] = true
		if _anim.has_animation("attack"):
			_anim.play("attack")
		_skel.play_attack()
		fired_projectile.emit(nearest, current_dmg, false)
		current_pos = nearest.global_position
		current_dmg *= 0.7   # 每次递减


func cycle_priority() -> void:
	# 切换自动优先级时清掉集火目标（否则头顶还写着「集火:…」，玩家看不到新优先级）
	if focus_target != null:
		clear_focus_target()
	target_priority = TargetPriority.next_mode(target_priority)
	_update_priority_label()
	target_priority_changed.emit(target_priority)


func set_focus_target(target: Node2D) -> void:
	if focus_target == target:
		return
	focus_target = target
	_update_priority_label()
	focus_changed.emit(focus_target)


func clear_focus_target() -> void:
	if focus_target == null:
		return
	focus_target = null
	_update_priority_label()
	focus_changed.emit(null)


func _update_priority_label() -> void:
	if _priority_label == null:
		return
	if focus_target != null and TargetPriority.is_focusable(focus_target):
		_priority_label.text = "集火:" + TargetPriority.enemy_label(focus_target)
		_priority_label.add_theme_color_override("font_color", Color(1.0, 0.84, 0.3))
	else:
		_priority_label.text = "目标:" + TargetPriority.label(target_priority)
		_priority_label.remove_theme_color_override("font_color")


func _draw() -> void:
	var hp_ratio := clampf(current_hp / max_hp, 1e-05, 1.0)
	# 主体系光环（脚下椭圆，呼吸微缩放）：贴图是中性色，这里按体系色染色
	if _aura_tex:
		var bs: float = 1.0 + sin(Time.get_ticks_msec() * 0.003) * 0.04
		draw_set_transform(Vector2.ZERO, 0, Vector2(bs, bs))
		var as_: Vector2 = _aura_tex.get_size()
		var tint: Color = BondPoolBar.GROUP_COLORS.get(_main_pid, Color(0.82, 0.86, 1.0))
		draw_texture(_aura_tex, -as_ / 2 + Vector2(0, 26), Color(tint.r, tint.g, tint.b, 0.62))
		draw_set_transform(Vector2.ZERO, 0, Vector2.ONE)
	# 攻击范围圈（半透明，不参与 juice 变换）
	draw_circle(Vector2.ZERO, attack_range, Color(0.3, 0.4, 0.6, 0.02))   # 极淡填充（0.06→0.02 消除'白色一坨'感）
	draw_arc(Vector2.ZERO, attack_range, 0, TAU, 64, Color(0.3, 0.4, 0.6, 0.2), 1.5)
	# 本体：应用 juice 变换（idle呼吸 + 移动挤压 + 攻击反馈）
	# 骨骼动画：单贴图 + root transform（拆分渲染回退——几何验证通过后恢复）
	# 帧动画优先（AI 生成精灵序列——真实肢体运动感）
	# 无帧时回退到骨骼拆分（剪纸模式）→ 再无则色块
	var anim_tex: Texture2D = _anim.get_frame() if _anim.has_animation("idle") else null
	if anim_tex:
		# 帧动画：只应用 juice 的 squash/flash（不做骨骼拆分——帧本身就是动画）
		draw_set_transform(_juice.offset, _juice.rotation, _juice.scale)
		var ats: Vector2 = anim_tex.get_size()
		draw_texture(anim_tex, -ats / 2)
		if _juice.get_flash() > 0.0:
			draw_rect(Rect2(-ats / 2, ats), Color(1, 1, 1, _juice.get_flash() * 0.7), true)
	elif _sprite_tex and _skel != null:
		# 拆分渲染 + 受击闪白（白色剪影，只盖立绘的不透明像素）
		_skel.draw_split(_sprite_tex, self, _juice.get_flash())
	else:
		# 外发光
		draw_circle(Vector2.ZERO, radius + 8, Color(0.4, 0.6, 1.0, 0.25))
		# 色块本体（蓝，hp 越低越偏红）
		var col := Color(0.45, 0.65 * hp_ratio + 0.2, 1.0 * hp_ratio + 0.2)
		if _juice.get_flash() > 0.0:
			col = col.lerp(Color.WHITE, _juice.get_flash())
		draw_circle(Vector2.ZERO, radius, col)
	# 重置变换（HP环不受 juice 影响）
	draw_set_transform(Vector2.ZERO, 0, Vector2.ONE)
	# HP 环（始终叠加在贴图/色块上方）
	draw_arc(Vector2.ZERO, radius + 14, -TAU / 2, -TAU / 2 + TAU * hp_ratio, 48, Color(0.4, 1.0, 0.5), 4.0)
	# 联动光环（有联动生效时）：青金色旋转双弧 + 呼吸脉冲
	if synergy_count > 0:
		var t: float = Time.get_ticks_msec() * 0.001
		var pulse: float = 0.5 + 0.5 * sin(t * 4.0)
		var r: float = radius + 22.0 + pulse * 3.0
		for k in 2:
			var a0: float = t * 1.6 + k * PI
			draw_arc(Vector2.ZERO, r, a0, a0 + PI * 0.7, 24, Color(0.55, 0.95, 1.0, 0.55 + 0.3 * pulse), 3.0)
		draw_arc(Vector2.ZERO, r + 4.0, 0.0, TAU, 48, Color(1.0, 0.9, 0.4, 0.18 + 0.12 * pulse), 1.5)


## 加载精灵贴图（有贴图时替换色块）
func set_sprite(tex: Texture2D) -> void:
	_sprite_tex = tex
	queue_redraw()


var _sprite_tex: Texture2D = null
var _aura_tex: Texture2D = null   # 主体系光环（中性贴图，脚下椭圆；按 _main_pid 染体系色）
var _main_pid: String = ""        # 主体系 id（zhutian / xingchenbian / chongmei / doupo；未修炼为空）
var _skel = preload("res://src/core/skeletal_juice.gd").new()   # 骨骼动画（VFX 批次五）
var _anim = preload("res://src/core/frame_animator.gd").new()   # 帧动画（VFX 批次七）
