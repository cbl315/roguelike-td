## wave_spawner.gd — 按 WaveCurves 生成敌人（房间生存式）。
## 敌人在房间边缘随机位置出生，追击英雄。参考 quiver-td Timer 节点驱动。
## 另负责金币挑战怪（2026-12-12「击杀即得 + 挑战」，替代原来的清波奖励）：前 CHALLENGE_MAX_WAVE 波每波提供一个可选的挑战
## （过了上限的波不再有），玩家手动开启（start_challenge：E 键 / HUD 按钮）后挑战怪才登场，登场后朝英雄扔金币弹；
## 计时结束前全部击杀发挑战奖励，超时没杀完的逃跑，没开就结束的波算放弃。数值与 balance/data/economy.yaml challenge 段同值。
extends Node
class_name WaveSpawner

signal enemy_spawned(enemy)
signal boss_spawned(boss_name: String, max_hp: float, boss_enemy: Node)   # Boss 出场（gm 桥接 EventBus）
signal wave_finished()
signal challenge_started(total: int, bounty: float)    # 玩家开启挑战、挑战怪登场（预告结束）
signal challenge_progress(killed: int, total: int, bounty: float)   # 击杀进度（挑战怪登场时发 0/n）
signal challenge_completed(wave: int, bounty: float)    # 本波挑战怪全部击杀 → 挑战奖励（额度，未乘 Boss Debuff）
signal challenge_failed(wave: int)                      # 计时结束还没杀完 → 挑战失败

@export var spawn_interval: float = 0.8   # 每只怪间隔秒数

const FIRST_SPAWN_DELAY := 1.0   ## 首只延迟秒数（给"波次开始了"的缓冲）
const LAST_SPAWN_MARGIN := 2.0   ## 末只出生后距波次计时器归零的余量（吸收计时器逐次重启的累计延迟）

var _hero: Node2D = null
var _room_rect: Rect2 = GameConst.ROOM_RECT
var _enemies_to_spawn: int = 0
var _wave: int = 1
var _spawning: bool = false
var _active_enemies: Array = []   # 当前波活跃敌人
var _rng := RandomNumberGenerator.new()
## Boss Debuff 系统（game_manager 注入；急行之令/不灭之躯/回春之核作用于怪）
var boss_debuffs: BossDebuffs = null
var _boss_pending: bool = false   # Boss 波：待生成唯一大 Boss（第一只；其余为普通怪）
var _wave_boss: Enemy = null      # 本波刷出来的那只 Boss（主线最后一波杀掉它 = 通关；突破守关者不在此列）
# ── 金币挑战怪（模拟端 economy.py challenge_* / wave_sim 同式；balance/tests 校验两端同值）──
## 挑战怪总血量 = 本波曲线总血量 ×（BASE + PER_LEVEL × 挑战等级）；挑战等级 = 波次
const CHALLENGE_HP_SHARE_BASE := 0.08
const CHALLENGE_HP_SHARE_PER_LEVEL := 0.006
## 全部击杀的挑战奖励 = BASE + PER_LEVEL × 挑战等级
const CHALLENGE_REWARD_BASE := 8.0
const CHALLENGE_REWARD_PER_LEVEL := 3.0
## 每波几只：[起始波, 只数]，取起始波 ≤ 当前波次的最后一档
const CHALLENGE_COUNT_TIERS := [[1, 1], [6, 2], [13, 3]]
## 金币挑战只到第几波（2026-12-13）：过了这一波不再提供挑战。后期挑战怪的血量占比和只数照涨，
## 奖励（8 + 3×波次）却只占那一波其它收入的 5–7%，玩家的输出早就甩开了它——不再是挑战，只是固定补贴。
const CHALLENGE_MAX_WAVE := 20
## 出生点离英雄的距离区间（走到射程内停住；不出房间）
const CHALLENGE_SPAWN_MIN := 500.0
const CHALLENGE_SPAWN_MAX := 800.0
var _challenge_total: int = 0        # 本波挑战怪只数
var _challenge_killed: int = 0       # 已击杀
var _challenge_bounty: float = 0.0   # 全部击杀的奖励额度
var _challenge_offered: bool = false # 本波有挑战、还没开（可以按）
var _challenge_active: bool = false  # 已开启、进行中（预告中或怪在场）
var _challenge_on_field: bool = false # 挑战怪已经登场（区分「还在预告」）
var _challenge_resolved: bool = true # 已开启的挑战出了结果（达成 / 超时失败）
var _challenge_timer: Timer = null   # 按下之后到登场的预告时间
var _challenge_positions: Array = [] # 预告时定下的出生点（登场就用这几个点）
## 按下开启到挑战怪登场的预告时间（出生点上先亮金环）
const CHALLENGE_TELEGRAPH := 0.7

@onready var _spawn_timer: Timer = $SpawnTimer


func _ready() -> void:
	_challenge_timer = Timer.new()
	_challenge_timer.one_shot = true
	_challenge_timer.timeout.connect(_on_challenge_timer_timeout)
	add_child(_challenge_timer)


func setup(hero: Node2D, room_rect: Rect2) -> void:
	_hero = hero
	_room_rect = room_rect
	_rng.randomize()


func start_wave(wave: int) -> void:
	_wave = wave
	WaveCurves._current_wave = wave
	var count: int = WaveCurves.enemy_count(wave)
	_enemies_to_spawn = count
	_spawning = true
	_boss_pending = WaveCurves.is_boss_wave(wave)
	_wave_boss = null
	# 金币挑战怪：本波提供一个可选的挑战，等玩家手动开启（start_challenge）；过了上限的波只数为 0 = 没有挑战
	_challenge_total = challenge_count(wave)
	_challenge_killed = 0
	_challenge_bounty = challenge_bounty(wave)
	_challenge_offered = _challenge_total > 0
	_challenge_active = false
	_challenge_on_field = false
	_challenge_resolved = true
	_challenge_positions.clear()
	if _challenge_timer != null:
		_challenge_timer.stop()
	# #7: 渐进式刷怪 — 均匀铺满整波（波越大刷越快）。可用窗口 = 时长 − 首只延迟 − 末只余量。
	# 旧式 时长/数量 的末只落在 时长−时长/数量+1：w16+ 的余量仅 0.03–0.3s，小于计时器逐次
	# 重启的累计延迟（60FPS 实测 +0.4~0.6s）→ w20/w30 各少刷 1 只（被波次计时器截掉）。
	var dur: float = WaveCurves.wave_duration(wave)
	spawn_interval = maxf(0.3, (dur - FIRST_SPAWN_DELAY - LAST_SPAWN_MARGIN) / float(count))
	_spawn_timer.wait_time = FIRST_SPAWN_DELAY
	_spawn_timer.start()


func _on_spawn_timer_timeout() -> void:
	if not _spawning:
		return
	if _enemies_to_spawn > 0:
		_spawn_one()
		_enemies_to_spawn -= 1
	if _enemies_to_spawn > 0:
		_spawn_timer.wait_time = spawn_interval
		_spawn_timer.start()
	else:
		_spawning = false


func _spawn_one() -> void:
	var enemy: Enemy = Enemy.new()
	add_child(enemy)
	# Boss 波结构（对齐模拟模型）：唯一大 Boss（波总血×share）+ 其余普通怪
	var is_boss: bool = _boss_pending
	var is_elite: bool = not is_boss and WaveCurves.is_elite_wave(_wave)
	var hp: float
	if is_boss:
		var total: float = WaveCurves.wave_total_hp(_wave)
		hp = total * WaveCurves.boss_share()
		_boss_pending = false
	else:
		hp = WaveCurves.enemy_hp(_wave)
	enemy.setup(hp, is_boss, is_elite, _hero, _room_rect)
	if is_boss:
		_wave_boss = enemy
	# Boss Debuff：急行之令（全怪移速）/ 不灭之躯（Boss 血量）/ 回春之核（Boss 回血）
	if boss_debuffs != null:
		boss_debuffs.modify_enemy(enemy, is_boss)
	# 行为分配：普通怪按配比（Boss/精英保持追击强化）
	if not is_boss and not is_elite:
		var kind := _pick_kind()
		if kind != Enemy.Kind.CHASER:
			_apply_kind(enemy, kind, hp)
	# Boss 出场：演出信号（HUD 横幅/大血条/氛围）+ 出场冲击波
	if is_boss:
		var boss_name: String = boss_debuffs.active().get("name", "???") if boss_debuffs != null and boss_debuffs.is_active() else "BOSS"
		boss_spawned.emit(boss_name, enemy.max_hp, enemy)
		var sw := Shockwave.new()
		sw.global_position = enemy.global_position
		sw.ring_color = Color(0.95, 0.3, 0.25)
		add_child(sw)
	# 美术：按类型装载敌人贴图
	var tex: Texture2D = null
	if is_boss:
		tex = SpriteAtlas.get_boss_enemy_tex(_wave)
	elif is_elite:
		tex = SpriteAtlas.get_elite_enemy_tex(_rng)
	elif enemy.kind != Enemy.Kind.CHASER:
		tex = SpriteAtlas.get_enemy_tex_by_kind(enemy.kind)
	else:
		tex = SpriteAtlas.get_normal_enemy_tex(_rng)
	if tex:
		enemy.set_sprite(tex)
	# 在房间边缘随机位置出生（离英雄有一定距离）
	enemy.global_position = _random_edge_pos()
	enemy.reached_core.connect(_on_enemy_reached_core)
	enemy.died.connect(_on_enemy_died)
	enemy.minion_spawned.connect(_register_minion)
	_active_enemies.append(enemy)
	enemy_spawned.emit(enemy)


# ── 金币挑战怪 ──

## 这一波的挑战怪只数（取起始波 ≤ 波次的最后一档）；过了上限的波没有挑战
func challenge_count(wave: int) -> int:
	if wave > CHALLENGE_MAX_WAVE:
		return 0
	var n: int = 0
	for tier in CHALLENGE_COUNT_TIERS:
		if wave >= int(tier[0]):
			n = int(tier[1])
	return n


## 全部击杀的挑战奖励额度（未乘收入结算 / Boss Debuff）
func challenge_bounty(wave: int) -> float:
	return CHALLENGE_REWARD_BASE + CHALLENGE_REWARD_PER_LEVEL * wave


## 单只挑战怪血量（Boss 本体的额外血量不算在基数里）
func challenge_unit_hp(wave: int) -> float:
	var n: int = challenge_count(wave)
	if n <= 0:
		return 0.0
	var share: float = CHALLENGE_HP_SHARE_BASE + CHALLENGE_HP_SHARE_PER_LEVEL * wave
	return WaveCurves.wave_total_hp(wave) * share / float(n)


## 现在能不能开挑战：本波有挑战、还没开过
func challenge_available() -> bool:
	return _challenge_offered and not _challenge_active and _challenge_total > 0


## 已开启、还没出结果：预告中或挑战怪在场
func challenge_active() -> bool:
	return _challenge_active


## 本局的金币挑战是不是到头了：wave = 当前波次；wave_over = 这一波已经打完（在波间）。
## 过了上限那一波，或者正卡在「打完上限那一波的波间」——下一波开波就没有挑战了，按钮和冷却都不必再留
func challenge_ended(wave: int, wave_over: bool) -> bool:
	return wave > CHALLENGE_MAX_WAVE or (wave == CHALLENGE_MAX_WAVE and wave_over)


## 玩家开启本波的金币挑战：先在出生点亮 CHALLENGE_TELEGRAPH 秒预告，再让挑战怪登场。
## 每波只能开一次；没开就结束的波算放弃（不发失败）。返回 false = 现在开不了。
func start_challenge() -> bool:
	if not challenge_available():
		return false
	_challenge_offered = false
	_challenge_active = true
	_challenge_on_field = false
	_challenge_resolved = false
	_challenge_positions.clear()
	var base_angle: float = _rng.randf() * TAU
	for i in _challenge_total:
		var pos: Vector2 = _challenge_spawn_pos(i, _challenge_total, base_angle)
		_challenge_positions.append(pos)
		var ring := ChallengeTelegraph.new()
		ring.lifetime = CHALLENGE_TELEGRAPH
		ring.global_position = pos
		add_child(ring)
	if _challenge_timer != null:
		_challenge_timer.start(CHALLENGE_TELEGRAPH)
	return true


## 预告进行中（按下之后、登场之前）：清场判定要等它，否则压着清场瞬间开的挑战会落到下一波
func _challenge_pending() -> bool:
	return _challenge_active and not _challenge_on_field


func _on_challenge_timer_timeout() -> void:
	if _challenge_active:
		_spawn_challenge()


## 挑战怪登场：不掉金币，飘在英雄射程里朝英雄扔金币弹；索敌排在所有普通怪后面。
## 它们在活跃列表里 → 没杀完这一波不结束（清场判定数它）。
func _spawn_challenge() -> void:
	var wave: int = _wave
	var n: int = _challenge_total
	var hero_range: float = 450.0   # 英雄基础射程；拿不到就按它算
	if _hero != null and _hero.get("attack_range") != null:
		hero_range = float(_hero.attack_range)
	var base_angle: float = _rng.randf() * TAU
	for i in n:
		var e := Enemy.new()
		add_child(e)
		e.setup(challenge_unit_hp(wave), false, false, _hero, _room_rect)
		e.is_challenge = true
		e.kill_reward = 0.0
		e.leak_damage = 40.0 + 5.0 * wave   # 金币弹单发的基数：精英同式（enemy.gd 再乘 CHALLENGE_PROJ_DMG_MULT）
		e.radius = 24.0
		e.move_speed = 110.0
		e._challenge_hold_dist = hero_range * 0.7
		var tex: Texture2D = SpriteAtlas.get_elite_enemy_tex(_rng)
		if tex:
			e.set_sprite(tex)
		e.global_position = _challenge_positions[i] if i < _challenge_positions.size() else _challenge_spawn_pos(i, n, base_angle)
		e.reached_core.connect(_on_enemy_reached_core)
		e.died.connect(_on_enemy_died)
		_active_enemies.append(e)
	_challenge_on_field = true
	challenge_started.emit(n, _challenge_bounty)
	challenge_progress.emit(0, n, _challenge_bounty)


## 出生点：英雄周围均匀铺开（等分角度 + 随机起始角），夹在房间里。英雄贴着房间边时那个方向会被墙
## 夹到英雄脸上——离得太近就改朝房间内部出生。
func _challenge_spawn_pos(index: int, total: int, base_angle: float) -> Vector2:
	var center: Vector2 = _hero.global_position if _hero != null else _room_rect.get_center()
	var dist: float = _rng.randf_range(CHALLENGE_SPAWN_MIN, CHALLENGE_SPAWN_MAX)
	var angle: float = base_angle + TAU * float(index) / float(maxi(total, 1))
	var pos: Vector2 = _clamp_into_room(center + Vector2.RIGHT.rotated(angle) * dist)
	if pos.distance_to(center) < CHALLENGE_SPAWN_MIN * 0.6:
		var inward: Vector2 = (_room_rect.get_center() - center).normalized()
		if inward.length() < 0.5:
			inward = Vector2.RIGHT
		pos = _clamp_into_room(center + inward.rotated(0.9 if index % 2 == 0 else -0.9) * dist)
	return pos


func _clamp_into_room(pos: Vector2) -> Vector2:
	return Vector2(
		clampf(pos.x, _room_rect.position.x + 60.0, _room_rect.end.x - 60.0),
		clampf(pos.y, _room_rect.position.y + 60.0, _room_rect.end.y - 60.0))


## 挑战怪被击杀：全部击杀 → 达成（先于清场信号发出去）。
## 达成 = 挑战结束：_challenge_active 复位，之后到下一波开波之前是「冷却」（HUD 写「冷却 Ns」）。
## 2026-12-13：原先达成后 active 一直是 true，波末 _fail_challenge 靠 _challenge_resolved 才没误发失败。
func _on_challenge_killed() -> void:
	_challenge_killed += 1
	if _challenge_killed >= _challenge_total:
		_challenge_resolved = true
		_challenge_active = false
		challenge_progress.emit(_challenge_killed, _challenge_total, _challenge_bounty)
		challenge_completed.emit(_wave, _challenge_bounty)
	else:
		challenge_progress.emit(_challenge_killed, _challenge_total, _challenge_bounty)


## 计时结束：开着但没杀完 → 挑战怪逃跑（移出活跃表，不算场上敌人、不带进下一波）+ 本波挑战失败。
## 还在预告里（怪没登场）或本来就没开 → 什么都不发。
func _fail_challenge() -> void:
	if _challenge_timer != null:
		_challenge_timer.stop()
	_challenge_offered = false
	if not _challenge_active:
		return
	_challenge_active = false
	if _challenge_resolved or not _challenge_on_field:
		return
	_challenge_resolved = true
	for e in _active_enemies.duplicate():
		var enemy: Enemy = e as Enemy
		if enemy != null and is_instance_valid(enemy) and enemy.is_challenge and not enemy._dead:
			_active_enemies.erase(e)
			enemy.begin_flee()
	challenge_failed.emit(_wave)


## Boss 召唤的小怪：与分裂 mini 同样登记到活跃列表。
## 回归（2026-12）：原先只 add_child、没登记 → 英雄索敌和大招都打不到、击杀不给钱、
## 清场判定不数它，且永不清除地跨波残留。
func _register_minion(mini: Enemy) -> void:
	mini.reached_core.connect(_on_enemy_reached_core)
	mini.died.connect(_on_enemy_died)
	_active_enemies.append(mini)


# ── 行为配比（数值轮 2026-10：中等强度，模拟同步见 run_sim ENEMY_BEHAVIOR_*）──
const KIND_MIX := [
	{"kind": Enemy.Kind.RANGED, "from_wave": 5, "ratio": 0.15},
	{"kind": Enemy.Kind.SPLITTER, "from_wave": 8, "ratio": 0.12},
	{"kind": Enemy.Kind.HEALER, "from_wave": 12, "ratio": 0.07},
]


## 公开注册接口（突破守关者等外部实体加入战斗；原 _active_enemies 私有下钻修复）
## 外部实体登记（突破守关者）。它是 Boss 待遇、会召唤小怪——召唤物的登记和普通 Boss 走同一个信号。
## 回归（2026-12-13 试玩：守关者撤退后场上「留了一个小红点」）：此前这里只往活跃表里塞了一个引用，
## minion_spawned 没接 → 守关者召出来的小怪谁也不认：打不到、杀不死、永不清场，也没有贴图（红色小圆点）。
func register_enemy(e: Node) -> void:
	if e.has_signal("minion_spawned") and not e.minion_spawned.is_connected(_register_minion):
		e.minion_spawned.connect(_register_minion)
	_active_enemies.append(e)


func unregister_enemy(e: Node) -> void:
	_active_enemies.erase(e)


## 外部注册实体（突破守关者）死亡：与普通怪走同一条结算——移出活跃表（全场清空则触发清场）
## + 击杀信号（奖励 / 反馈 / 大招充能）。
## 回归（2026-12 MCP 实测）：守关者死后没人移出活跃表 → 已释放的实例永久占位，之后每一波都只能
## 等计时器归零（秒杀全场也不判清场、拿不到时间奖励），kill_reward 60 金也从未发放。
func on_external_died(enemy: Enemy) -> void:
	_remove_enemy(enemy)
	EventBus.enemy_killed.emit(enemy)


func _pick_kind() -> int:
	for m in KIND_MIX:
		if _wave >= m["from_wave"] and _rng.randf() < m["ratio"]:
			return m["kind"]
	return Enemy.Kind.CHASER


## 行为特化属性（基础 setup 之后的覆盖）
func _apply_kind(enemy: Enemy, kind: int, base_hp: float) -> void:
	enemy.kind = kind
	match kind:
		Enemy.Kind.RANGED:
			enemy.move_speed = 95.0          # 0.8×，风筝
		Enemy.Kind.SPLITTER:
			enemy.max_hp = base_hp * 1.15    # 大只耐打
			enemy.current_hp = enemy.max_hp
			enemy.radius = 22.0
		Enemy.Kind.HEALER:
			enemy.move_speed = 78.0          # 0.65×，慢随


## 分裂怪死亡 → 裂 2 只 mini（30% 血、更快、不再分裂）
func _on_enemy_died(enemy: Enemy) -> void:
	if enemy.kind == Enemy.Kind.SPLITTER and not enemy.is_mini and not enemy.is_boss:
		for i in 2:
			var mini := Enemy.new()
			add_child(mini)
			mini.setup(enemy.max_hp / 1.15 * 0.30, false, false, _hero, _room_rect)
			mini.is_mini = true
			mini.radius = 13.0
			mini.move_speed = enemy.move_speed * 1.35
			mini.kill_reward = enemy.kill_reward * 0.5
			if boss_debuffs != null:
				boss_debuffs.modify_enemy(mini, false)
			mini.global_position = enemy.global_position + Vector2(28 if i == 0 else -28, 12)
			mini.reached_core.connect(_on_enemy_reached_core)
			mini.died.connect(_on_enemy_died)
			_active_enemies.append(mini)
			var tex: Texture2D = SpriteAtlas.get_normal_enemy_tex(_rng)
			if tex:
				mini.set_sprite(tex)
	if enemy.is_challenge:
		_on_challenge_killed()   # 先记挑战进度（达成信号先于清场信号）
	_remove_enemy(enemy)
	EventBus.enemy_killed.emit(enemy)


## 在房间边缘随机选一个出生点（离英雄至少 300px，避免贴脸刷）
func _random_edge_pos() -> Vector2:
	var margin: float = 60.0
	var hero_pos: Vector2 = _hero.global_position if _hero != null else _room_rect.get_center()
	for _attempt in 10:
		var side: int = _rng.randi() % 4
		var pos: Vector2 = Vector2.ZERO
		match side:
			0: # 上边
				pos = Vector2(_rng.randf_range(_room_rect.position.x + margin, _room_rect.position.x + _room_rect.size.x - margin), _room_rect.position.y + margin)
			1: # 下边
				pos = Vector2(_rng.randf_range(_room_rect.position.x + margin, _room_rect.position.x + _room_rect.size.x - margin), _room_rect.position.y + _room_rect.size.y - margin)
			2: # 左边
				pos = Vector2(_room_rect.position.x + margin, _rng.randf_range(_room_rect.position.y + margin, _room_rect.position.y + _room_rect.size.y - margin))
			3: # 右边
				pos = Vector2(_room_rect.position.x + _room_rect.size.x - margin, _rng.randf_range(_room_rect.position.y + margin, _room_rect.position.y + _room_rect.size.y - margin))
		if pos.distance_to(hero_pos) >= 300.0:
			return pos
	return Vector2(_room_rect.position.x + margin, _room_rect.position.y + margin)


func _on_enemy_reached_core(enemy: Enemy, leak_damage: float) -> void:
	# 敌人接触英雄造成伤害，但不移除敌人（持续追击）
	EventBus.enemy_reached_core.emit(enemy, leak_damage)


func _remove_enemy(enemy: Enemy) -> void:
	_active_enemies.erase(enemy)
	# 全清且不再生成 → 波结束（挑战的登场预告还没结束时先等它）
	if not _spawning and _active_enemies.is_empty() and not _challenge_pending():
		wave_finished.emit()


func active_enemies() -> Array:
	return _active_enemies


## 本波刷出来的那只 Boss（没有 / 已释放 = null）。突破守关者虽然也是 Boss 待遇，但不是它。
func wave_boss() -> Enemy:
	return _wave_boss if is_instance_valid(_wave_boss) else null


## 强制停止刷怪（波次超时时调用，剩余待刷的不刷了）；开着的挑战同时结账（没杀完 → 逃跑 + 失败）
func stop_spawning() -> void:
	_spawning = false
	_enemies_to_spawn = 0
	_spawn_timer.stop()
	_fail_challenge()


func is_active() -> bool:
	return _spawning or not _active_enemies.is_empty() or _challenge_pending()


## 挑战怪登场预告：出生点上一圈由大收小的金环，到期自己释放
class ChallengeTelegraph extends Node2D:
	var lifetime: float = 0.7
	var _t: float = 0.0

	func _ready() -> void:
		z_index = 5   # 压在地板上、敌人下面

	func _process(delta: float) -> void:
		_t += delta
		if _t >= lifetime:
			queue_free()
			return
		queue_redraw()

	func _draw() -> void:
		var k: float = clampf(_t / lifetime, 0.0, 1.0)
		draw_circle(Vector2.ZERO, 30.0, Color(1.0, 0.84, 0.3, 0.10 + 0.20 * k))
		draw_arc(Vector2.ZERO, lerpf(80.0, 30.0, k), 0.0, TAU, 40, Color(1.0, 0.84, 0.3, 0.45 + 0.5 * k), 3.0)
