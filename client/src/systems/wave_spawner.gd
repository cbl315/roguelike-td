## wave_spawner.gd — 按 WaveCurves 生成敌人（房间生存式）。
## 敌人在房间边缘随机位置出生，追击英雄。参考 quiver-td Timer 节点驱动。
extends Node
class_name WaveSpawner

signal enemy_spawned(enemy)
signal boss_spawned(boss_name: String, max_hp: float, boss_enemy: Node)   # Boss 出场（gm 桥接 EventBus）
signal wave_finished()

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
var _wave_killed_hp: float = 0.0  # 本波已击杀血量：超时没清完时，清波奖励按击杀比例折算（wave_killed_ratio）

@onready var _spawn_timer: Timer = $SpawnTimer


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
	_wave_killed_hp = 0.0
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
		# 状态帧 key（受击/死亡帧检索；与贴图源同 key）
		if is_boss:
			pass   # Boss 用立绘/狂暴体系，不用小怪状态帧
		elif is_elite:
			enemy.set_kind_key("brute" if enemy.kind == Enemy.Kind.CHASER else "shaman")
		elif enemy.kind != Enemy.Kind.CHASER:
			enemy.set_kind_key("shaman" if enemy.kind == Enemy.Kind.RANGED else ("frost_wraith" if enemy.kind == Enemy.Kind.SPLITTER else "brute"))
		else:
			enemy.set_kind_key("grunt" if _rng.randf() < 0.5 else "runner")
	# 在房间边缘随机位置出生（离英雄有一定距离）
	enemy.global_position = _random_edge_pos()
	enemy.reached_core.connect(_on_enemy_reached_core)
	enemy.died.connect(_on_enemy_died)
	enemy.minion_spawned.connect(_register_minion)
	_active_enemies.append(enemy)
	enemy_spawned.emit(enemy)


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
func register_enemy(e: Node) -> void:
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
	_wave_killed_hp += enemy.max_hp
	_remove_enemy(enemy)
	EventBus.enemy_killed.emit(enemy)


## 本波已击杀血量占「已击杀 + 场上剩余血量」的比例（模拟端 wave_sim.wave_killed_ratio 同式）。
## 超时没清完时清波奖励按它折算：一只不杀拿 0（拖时间不再白拿），漏 1–2 只拿九成多。
func wave_killed_ratio() -> float:
	var remaining: float = 0.0
	for e in _active_enemies:
		if is_instance_valid(e) and not (e as Enemy)._dead:
			remaining += (e as Enemy).current_hp
	var total: float = _wave_killed_hp + remaining
	if total <= 0.0:
		return 1.0   # 没有怪要打
	return clampf(_wave_killed_hp / total, 0.0, 1.0)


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
	# 全清且不再生成 → 波结束
	if not _spawning and _active_enemies.is_empty():
		wave_finished.emit()


func active_enemies() -> Array:
	return _active_enemies


## 强制停止刷怪（波次超时时调用，剩余待刷的不刷了）
func stop_spawning() -> void:
	_spawning = false
	_enemies_to_spawn = 0
	_spawn_timer.stop()


func is_active() -> bool:
	return _spawning or not _active_enemies.is_empty()
