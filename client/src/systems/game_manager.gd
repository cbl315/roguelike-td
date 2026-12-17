## game_manager.gd — 波次状态机 + 英雄血量/金币管理（M2：英雄=核心）。
## 英雄既是防守目标又是输出。怪到英雄=扣英雄血；英雄血归零=失败。
extends Node2D
class_name GameManager

enum State { READY, WAVE_IN_PROGRESS, WAVE_CLEARED, RUN_WON, RUN_LOST }

@export var hero_hp: float = 1000.0
@export var wave_break: float = 1.5

var state: int = State.READY
var current_wave: int = 0

const NumFmt := preload("res://src/core/num_fmt.gd")   # 大数缩写（飘字 / 结算共用）

var _spawner: WaveSpawner
var _hero: Hero
var _hud: HUD
var _lobby: Lobby
var _break_timer: float = 0.0
var _wave_timer: float = 0.0   # #2: 波次倒计时剩余秒
var _gold_tick: float = 0.0   # M3: gold_per_sec 累积器
var _hp_tick: float = 0.0     # 词条生命节拍累积器（每 5s）
var _build: BuildState
var _pools: RoguePools
var _started: bool = false
var _rng := RandomNumberGenerator.new()

# 召唤单位（宠魅体系）
var _summon_units: Array = []   # Array[SummonUnit]
var _focused_enemy: Enemy = null   # 当前集火目标（画准星环；Hero.focus_target 同步）
var _breakthrough = null   # 突破守关者控制器（preload 实例化，避免新 class_name 缓存依赖）
var _bond_pool_bar = null   # 底部羁绊池条（preload 实例化，避免 class_name 缓存依赖）

# Sparkle Lite game feel：场景级反馈（震动/顿帧/闪屏）
var _fb_kill: FeedbackPlayerLite = null       # 击杀普通怪
var _fb_kill_boss: FeedbackPlayerLite = null  # 击杀 Boss（更强）
var _fb_crit: FeedbackPlayerLite = null      # 暴击微震（VFX 批次六）
var _fb_hit: FeedbackPlayerLite = null        # 英雄受击

# Boss Debuff 系统（GDD §12）
var _boss_debuffs := BossDebuffs.new()
var _lobby_reroll_delta: int = 0   # 封印之手：Boss 波后大厅刷新次数增减
# 镜面之甲：_wave_elapsed = 本波开打后的秒数（滑动窗口的时刻基准）；_mirror_window = 最近 1 秒的 [[时刻, 已扣], …]
var _wave_elapsed: float = 0.0
var _mirror_window: Array = []
# 精炼「嗜血」：最近 1 秒的吸血额度账本 [[时刻, 原始回血量], …]（每波清空）
var _lifesteal_window: Array = []

# 大招系统（GDD §11）—— 数值定稿（2026-10 数值轮，模拟胜率 ~54%）
const ULT_DMG_MULT := 8.0          # 倍率：expected_hit_dmg × 8（继承 build 乘区，前期全额生效）
const ULT_PER_ENEMY_FLOOR := 0.12  # 每怪保底 = max_hp×12%（2026-12-06 由 18% 下调：18% 是道悬崖，贪心通关率 61%→38%，见 GDD §14）
const ULT_PER_ENEMY_CAP := 0.36    # 每怪上限 = max_hp×36%（2026-12-15 校准：压低大招占比，原 45%）
const ULT_BOSS_CAP := 0.12         # Boss 固定扣 max_hp×12%（2026-12-15 校准：原 15%；不吃普通怪保底）
var _ult_energy: float = 0.0       # 0..1
var _fb_ult: FeedbackPlayerLite = null

# 局内统计（结算画面用）
var _stats_damage: float = 0.0
var _stats_kills: int = 0
var _kill_streak: int = 0
var _kill_streak_timer: float = 0.0
const KILL_STREAK_WINDOW := 2.0
var _stats_boss_kills: int = 0
var _stats_breakthroughs: int = 0
var _stats_gold_earned: float = 0.0
var _stats_challenge_wins: int = 0   # 金币挑战达成次数（每波最多 1 次）
var _challenge_just_failed: bool = false   # 本波挑战刚因超时失败（和「时间到」合成一条提示）
var _synergy_active: bool = false     # 当前有联动生效（弹道着色）


func _ready() -> void:
	_spawner = $WaveSpawner
	_hero = $Hero
	_hud = get_node("../UILayer/HUD")
	_lobby = get_node("../UILayer/Lobby")
	# 房间边界（与 main.tscn RoomBorder 一致：80,80 → 2920,1920）
	var room_rect := GameConst.ROOM_RECT
	_spawner.setup(_hero, room_rect)
	_hero.room_rect = room_rect
	_hero.max_hp = hero_hp
	_hero.current_hp = hero_hp
	# 美术：英雄贴图（SpriteAtlas 集中预加载）
	if SpriteAtlas.hero_tex:
		_hero.set_sprite(SpriteAtlas.hero_tex)
	_rng.randomize()
	# M2: build 系统
	var rng := RandomNumberGenerator.new()
	rng.randomize()
	_pools = RoguePools.new(rng)
	_build = BuildState.new()
	_build.setup(_pools, rng)
	_hero.build = _build
	_hero.refresh_stats()
	# 信号
	_spawner.wave_finished.connect(_on_wave_finished)
	_spawner.challenge_progress.connect(_on_challenge_progress)
	_spawner.challenge_completed.connect(_on_challenge_completed)
	_spawner.challenge_failed.connect(_on_challenge_failed)
	_spawner.challenge_started.connect(_on_challenge_started)
	# Boss 演出桥接（spawner/enemy 不引 EventBus autoload，headless 可测）
	_spawner.boss_spawned.connect(func(bname: String, bmax: float, benemy: Node):
		EventBus.boss_spawned.emit(bname, bmax)
		if benemy != null and benemy.has_signal("boss_hp_changed"):
			benemy.boss_hp_changed.connect(func(hp: float, mx: float): EventBus.boss_hp_changed.emit(hp, mx)))
	_hero.hp_changed.connect(_on_hero_hp_changed)
	_hero.destroyed.connect(_on_hero_destroyed)
	_hero.focus_changed.connect(_on_hero_focus_changed)
	EventBus.enemy_reached_core.connect(_on_enemy_reached_hero)
	EventBus.enemy_killed.connect(_on_enemy_killed)
	_hero.fired_projectile.connect(_on_hero_fired)
	# 召唤单位（宠魅体系）：build_state 通过信号通知生成/吞噬
	_build.summon_unit_requested.connect(_on_summon_requested)
	_build.summon_unit_devoured.connect(_on_summon_devoured)
	# 境界吞噬桥接（build_state 不引 EventBus autoload，保持 headless -s 可测）
	_build.realm_devoured.connect(func(p: String, r: int, n: String): EventBus.bond_devoured.emit(p, r, n))
	_build.realm_devoured.connect(func(_p, _r, _n): _refresh_evolutions())
	# 联动首次触发 → HUD 横幅（此前 EventBus.synergy_triggered 定义了却没人发：触发联动毫无反馈）
	_build.synergy_triggered.connect(_on_synergy_triggered)
	# 突破守关者（2026-11-03 改版）：装备里程碑(+5/10/15/20)考核——
	# 羁绊吞噬已恢复自动升境，守卫只看守装备词条
	_breakthrough = preload("res://src/systems/breakthrough_controller.gd").new()
	_breakthrough.setup(self)
	_build.equip_guard_required.connect(_breakthrough.on_equip_guard_required)
	_build.third_pet_required.connect(_on_third_pet_required)
	_lobby.third_pet_chosen.connect(choose_third_pet)
	_build.equip_guard_required.connect(func(m: int): _breakthrough.challenge())
	# 底部羁绊池展示条（按体系分组 + 体系色边框）
	_bond_pool_bar = preload("res://src/scenes/hud/bond_pool_bar.gd").new()
	add_child(_bond_pool_bar)
	_bond_pool_bar.setup(_build, _pools)
	_bond_pool_bar.hud_ref = _hud   # 触屏点迷你卡弹 Toast 用
	# 大厅打开时底部羁绊池条也收起来（它在 CanvasLayer 8，大厅遮罩是半透明的，照着能透出来）
	_lobby.visibility_changed.connect(func():
		if _bond_pool_bar: _bond_pool_bar.visible = not _lobby.visible)
	_lobby.confirmed.connect(_on_lobby_confirmed)
	_hud.bond_picker_requested.connect(open_bond_picker)
	_hud.char_panel_toggled.connect(toggle_char_panel)
	_hud.equipment_picker_requested.connect(open_equipment_picker)
	_hud.restart_requested.connect(_on_restart_requested)
	_hud.ult_requested.connect(_try_release_ult)
	_hud.challenge_requested.connect(_on_challenge_requested)   # HUD「金币挑战」按钮（E 键等价）
	_hud.boss_debuff_reroll_requested.connect(_on_reroll_debuff)
	_hud.boss_debuff_remove_requested.connect(_on_remove_debuff)
	EventBus.bond_devoured.connect(func(_p, _r, _n): _stats_breakthroughs += 1)   # 局内统计
	# 其他体系靠抽到种子卡解锁（种子始终在羁绊池里，已选的不重复出现）
	_lobby.set_build_ref(_build, _pools)
	# Boss Debuff：每局抽 3 个绑定 Boss 波
	_boss_debuffs.setup(_rng)
	_spawner.boss_debuffs = _boss_debuffs
	# Sparkle Lite：创建场景级反馈播放器
	_setup_feedbacks()
	# 种子机制（2026-12-06 确认为正式流程，模拟器同口径）：开局不选体系，直接开第 1 波。
	# 无体系时羁绊池里只有 4 张种子和初级符文，抽到种子才解锁对应体系（种子返 30 金，不加属性）。
	# 英雄全程 1.0 倍技能倍率——GDD 原写的"选体系获得起点技能"没有实现，文档已按实情改。
	_lobby.set_build_ref(_build, _pools)
	call_deferred("_start_next_wave")


## Sparkle Lite 反馈配置：3种预设（击杀普通/Boss/英雄受击）
func _setup_feedbacks() -> void:
	# 击杀普通怪：轻微震动 + 顿帧
	_fb_kill = FeedbackPlayerLite.new()
	_fb_kill.name = "FBKill"
	var kill_shake := FeedbackCameraShake2DLite.new()
	kill_shake.position_amplitude = Vector2(4, 4)
	kill_shake.rotation_amplitude = 1.0
	kill_shake.duration_ms = 120.0
	var kill_pause := FeedbackHitPauseLite.new()
	kill_pause.duration_ms = 40.0
	kill_pause.time_scale_during_pause = 0.1
	_fb_kill.feedbacks = [kill_shake, kill_pause]
	add_child(_fb_kill)

	# 击杀 Boss：强震动 + 顿帧 + 白闪
	_fb_kill_boss = FeedbackPlayerLite.new()
	_fb_kill_boss.name = "FBKillBoss"
	var boss_shake := FeedbackCameraShake2DLite.new()
	boss_shake.position_amplitude = Vector2(16, 16)
	boss_shake.rotation_amplitude = 4.0
	boss_shake.duration_ms = 400.0
	var boss_pause := FeedbackHitPauseLite.new()
	boss_pause.duration_ms = 120.0
	boss_pause.time_scale_during_pause = 0.03
	var boss_flash := FeedbackScreenFlash2DLite.new()
	boss_flash.flash_color = Color.WHITE
	boss_flash.flash_intensity = 0.5
	boss_flash.fade_out_duration_ms = 300.0
	_fb_kill_boss.feedbacks = [boss_shake, boss_pause, boss_flash]
	add_child(_fb_kill_boss)

	# 英雄受击：红色闪屏 + 微震动
	_fb_hit = FeedbackPlayerLite.new()
	_fb_hit.name = "FBHit"
	var hit_shake := FeedbackCameraShake2DLite.new()
	hit_shake.position_amplitude = Vector2(6, 6)
	hit_shake.duration_ms = 150.0
	var hit_flash := FeedbackScreenFlash2DLite.new()
	hit_flash.flash_color = Color(1.0, 0.2, 0.2)
	hit_flash.flash_intensity = 0.3
	hit_flash.fade_out_duration_ms = 200.0
	_fb_hit.feedbacks = [hit_shake, hit_flash]
	add_child(_fb_hit)

	# 暴击弹道发射：微震动（爽感放大器。震动对象是 RefCounted，必须挂在播放器里才生效）
	_fb_crit = FeedbackPlayerLite.new()
	_fb_crit.name = "FBCrit"
	var crit_shake := FeedbackCameraShake2DLite.new()
	crit_shake.position_amplitude = Vector2(2, 2)
	crit_shake.rotation_amplitude = 0.5
	crit_shake.duration_ms = 60.0
	_fb_crit.feedbacks = [crit_shake]
	add_child(_fb_crit)

	# 大招释放：金色强闪 + 强震动 + 顿帧
	_fb_ult = FeedbackPlayerLite.new()
	_fb_ult.name = "FBUlt"
	var ult_shake := FeedbackCameraShake2DLite.new()
	ult_shake.position_amplitude = Vector2(20, 20)
	ult_shake.rotation_amplitude = 5.0
	ult_shake.duration_ms = 450.0
	var ult_pause := FeedbackHitPauseLite.new()
	ult_pause.duration_ms = 150.0
	ult_pause.time_scale_during_pause = 0.05
	var ult_flash := FeedbackScreenFlash2DLite.new()
	ult_flash.flash_color = Color(1.0, 0.9, 0.55)
	ult_flash.flash_intensity = 0.55
	ult_flash.fade_out_duration_ms = 350.0
	_fb_ult.feedbacks = [ult_shake, ult_pause, ult_flash]
	add_child(_fb_ult)


func _process(delta: float) -> void:
	match state:
		State.WAVE_IN_PROGRESS:
			# 大招蓄能：基础时间充能（满槽 20s→35s 随波次；击杀/受击另加速）
			_charge_ult(delta)
			_hero.set_enemies(_spawner.active_enemies())
			# 集火目标死了 / 逃跑 / 被释放 → 取消（Hero._process 也会兜底清一次）
			if _hero.focus_target != null and not TargetPriority.is_focusable(_hero.focus_target):
				_hero.clear_focus_target()
			# 每帧给所有召唤单位推送敌人列表 + 集火目标（和给 hero 推送一样）
			var _active_enemies: Array = _spawner.active_enemies()
			for su in _summon_units:
				if is_instance_valid(su):
					su.set_enemies(_active_enemies)
					su.focus_target = _hero.focus_target
			_hud.update_enemy_count(_active_enemies.size())
			# #2: 波次倒计时 + 连杀窗口
			if _kill_streak_timer > 0.0:
				_kill_streak_timer -= delta
				if _kill_streak_timer <= 0.0:
					_kill_streak = 0
					if _hud:
						_hud.update_kill_streak(0)
			_wave_timer -= delta
			_wave_elapsed += delta
			_hud.update_timer(_wave_timer)
			if _hud:
				_update_challenge_hint(_wave_timer + wave_break)
			# M3: gold_per_sec 每秒结算（收入：吃金币乘区 + 双倍金币）
			_gold_tick += delta
			if _gold_tick >= 1.0:
				_gold_tick -= 1.0
				var gps: float = _build.gold_per_sec()
				if gps > 0.0:
					_build.earn(gps)
					_hud.update_gold(_build.gold)
			# 词条生命节拍（每 5s）：回复（生机核心）/ 流失（诅咒「焚天」）
			_hp_tick += delta
			if _hp_tick >= 5.0:
				_hp_tick -= 5.0
				_apply_hp_tick()
			if _wave_timer <= 0.0:
				if _spawner: _spawner.stop_spawning()
				_on_wave_finished(false)   # 计时器归零：场上还有怪就不算清场
		State.WAVE_CLEARED:
			if _hud:
				_update_challenge_hint(_break_timer)
			_break_timer -= delta
			if _break_timer <= 0.0:
				_start_next_wave()


func _start_next_wave() -> void:
	_started = true
	current_wave += 1
	if current_wave > WaveCurves.main_quest_waves():
		state = State.RUN_WON
		EventBus.run_won.emit()
		_show_result(true, current_wave - 1)
		return
	state = State.WAVE_IN_PROGRESS
	EventBus.wave_started.emit(current_wave)
	if _hud: _hud.update_wave(current_wave)
	_refresh_synergy_ui()
	if _hud: _hud.show_synergy_wave_hint()   # 新触发了联动 → 开波提醒一次（Boss Debuff 横幅在后面，优先级更高）
	# Boss Debuff：激活本波 debuff（若有）+ 横幅预告
	var deb: Dictionary = _boss_debuffs.on_wave_started(current_wave)
	if not deb.is_empty():
		EventBus.boss_debuff_revealed.emit(deb.get("id", ""), current_wave)
		if _hud: _hud.show_boss_debuff_banner(deb.get("name", ""), current_wave, str(deb.get("desc", "")))
	_refresh_boss_forecast()
	# #2: 设置波次倒计时
	_wave_timer = WaveCurves.wave_duration(current_wave)
	_wave_elapsed = 0.0
	_mirror_window.clear()   # 镜面之甲的滑动窗口不跨波
	_lifesteal_window.clear()   # 精炼吸血的每秒上限窗口不跨波
	_lobby.set_build_ref(_build, _pools)
	_lobby.on_wave_started()   # 上一波没拿卡的抽卡候选到此作废（见 lobby._locked_offers）
	_hud.update_gold(_build.gold)
	_refresh_bond_button()
	_hud.update_equip_state(_build.equip_level, _pools.equip_upgrade_cost(_build.equip_level))
	_hero.refresh_stats()   # debuff 属性类效果在此生效
	# BGM：普通波=normal / Boss 波=boss（VFX 批次八）
	if WaveCurves.is_boss_wave(current_wave):
		SoundManager.play_bgm("bgm_boss")
	else:
		SoundManager.play_bgm("bgm_normal")
	if _hud and not WaveCurves.is_boss_wave(current_wave):
		# Boss 波：开场只由「⚠ BOSS 降临」一条横幅 + 顶部血条承担（show_wave_start 的 Boss 分支不再叠一条）
		_hud.show_wave_start(current_wave, false)
	# VFX 批次二：背景切换（Boss 波=arena / w20+=heaven / 普通=程序地板）
	var floor_r := get_node_or_null("../GridLines") as Node   # floor_renderer.gd 挂 GridLines 节点
	if floor_r != null and floor_r.has_method("set_bg_mode"):
		var bgm := "none"
		if WaveCurves.is_boss_wave(current_wave):
			bgm = "boss" if current_wave < 20 else "final"
		floor_r.set_bg_mode(bgm)
	_boss_debuffs.modify_stats(_hero.get_stats())
	_refresh_summon_stats()
	if _spawner: _spawner.start_wave(current_wave)
	# 左上的金币挑战提示（每帧由 _update_challenge_hint 维护）
	if _hud:
		_update_challenge_hint(_wave_timer + wave_break)
	_announce_challenge_end()


## 主线最后一波到头了（_on_wave_finished）：Boss 被杀、活到计时结束，两种都算通关，剩下的怪散场。
## 散场的怪不结算击杀——不给金币、不算击杀；在途的敌方弹道一并清掉。
## 计时结束那一条原先不散场：怪留在结算画面后面接着打英雄，而 _on_hero_destroyed 不看状态，赢了还能被翻成失败
## （2026-12-14 Godot MCP 实测：通关后血量 676 → 640，HUD 敌人数停在 25）。
func _scatter_final_wave() -> void:
	if _spawner == null or not is_instance_valid(_spawner):
		return
	_spawner.stop_spawning()
	for e in _spawner.active_enemies().duplicate():
		if is_instance_valid(e) and not (e as Enemy)._dead:
			_spawner.unregister_enemy(e)
			e.queue_free()
	for c in _spawner.get_children():
		if c is Projectile and c._enemy_linear:
			c.queue_free()
	if _hud:
		_hud.update_enemy_count(0)   # 散场之后没人再每帧刷这个数（_process 只在波内刷）


## 主线最后一波杀掉 Boss（_on_enemy_killed）：这一波立刻结束 → 走正常的清场流程进结算
## （波间 1.5s 后 _start_next_wave 判通关）；场上剩的怪由 _on_wave_finished 散场。
func _finish_final_wave() -> void:
	_on_wave_finished(true)


## 波结束：全清（wave_finished 信号，无参）或计时器归零（game_manager 传 false）。
## 2026-12-12 起没有清波奖励 / 时间奖励——击杀即得：那份钱摊进了击杀金币，漏掉的怪以后补杀照常给钱；
## 额外收入改由金币挑战怪给（_on_challenge_completed）。起因：出生点在房间边缘、末只怪在计时结束前
## 2 秒才出生，按击杀比例折算的清波奖励永远差一点拿不满。
func _on_wave_finished(cleared: bool = true) -> void:
	if state != State.WAVE_IN_PROGRESS:
		return   # 防重复（超时 + 全清可能同时触发）
	if current_wave >= WaveCurves.main_quest_waves():
		_scatter_final_wave()   # 最后一波到头了：这一局就此结束，没有「带进下一波」
	state = State.WAVE_CLEARED
	_breakthrough.withdraw()   # 守关者活到波末 → 撤退（pending 保留）
	# 清场判定：场上没有活着的敌人。计时器归零那一瞬怪正好死光、或只剩被撤走的守关者，也算清场
	var leftovers: int = 0
	if _spawner != null and is_instance_valid(_spawner):
		for e in _spawner.active_enemies():
			if is_instance_valid(e) and not (e as Enemy)._dead:
				leftovers += 1
	cleared = cleared and leftovers == 0
	if _hud:
		_hud.hide_boss_ui()   # Boss 波结束：清氛围/血条
	if cleared:
		EventBus.wave_cleared.emit(current_wave)
	# Boss Debuff：波结束 → 停用效果；封印之手作用于之后的大厅
	var was_debuff_wave: bool = _boss_debuffs.is_active()
	_lobby_reroll_delta = _boss_debuffs.reroll_cap_delta() if was_debuff_wave else 0
	_boss_debuffs.on_wave_finished()
	_hero.refresh_stats()   # 恢复无 debuff 属性
	_wave_timer = 0.0
	if _hud: _hud.update_timer(-1.0)   # 隐藏倒计时
	# 进大厅 = 开新一轮抽卡额度：接下来买的卡属于下一波，本波的原价张数重新计（见 BuildState.begin_draw_cycle）
	_build.begin_draw_cycle(current_wave + 1)
	if not cleared and _hud:
		# 挑战失败一定发生在计时归零这一瞬（stop_spawning → _fail_challenge），合成一条提示，免得互相顶掉
		var msg: String = "时间到"
		if leftovers > 0:
			msg += " · 场上还有 %d 只" % leftovers
		if _challenge_just_failed:
			msg += "\n金币挑战失败 · 挑战怪逃走了"
		if leftovers > 0 or _challenge_just_failed:
			_hud.show_toast(msg, Color(1.0, 0.6, 0.35), 3.5)
	_challenge_just_failed = false
	# 没开的挑战到这儿算放弃；按钮不收——波间每一帧刷成「冷却 Ns」，下一波开波重新亮（_update_challenge_hint）
	_refresh_boss_forecast()   # 波间：更新下一个 Boss 预告（换/删道具入口）
	EventBus.gold_changed.emit(_build.gold)
	if _hud: _hud.update_gold(_build.gold)
	_refresh_bond_button()   # 新一轮的原价额度：按钮价格回到原价，额度提示归零
	_break_timer = wave_break


func _on_lobby_confirmed() -> void:
	_lobby_reroll_delta = 0   # 封印之手只作用于 Boss 波后的一次大厅会话
	_hud.update_gold(_build.gold)
	_refresh_bond_button()   # 大厅里抽过卡：价格和本轮原价额度都要更新
	_hud.update_equip_state(_build.equip_level, _pools.equip_upgrade_cost(_build.equip_level))
	_hero.refresh_stats()
	_boss_debuffs.modify_stats(_hero.get_stats())   # Boss 波内开大厅重选羁绊后仍保持 debuff
	_refresh_summon_stats()


## 左上「羁绊」按钮：下一次抽卡的价格 + 下面的小字（本轮原价额度 / 超出加价，GDD §14.8）
func _refresh_bond_button() -> void:
	if _hud == null:
		return
	_hud.update_bond_cost(_build.bond_draw_cost())
	_hud.update_bond_quota(_build.wave_bonds_drawn, _build.bond_wave_allowance(),
		_build.bond_wave_overdraw(), _build.BOND_WAVE_OVERAGE)


func open_bond_picker() -> void:
	if _run_over():
		return
	if _build.gold < _build.bond_draw_cost():
		SoundManager.play("error")
		return
	_close_char_panel_for_lobby()
	get_tree().paused = true
	_lobby.set_build_ref(_build, _pools)
	_lobby.reroll_delta = _lobby_reroll_delta   # 封印之手：Boss 波后大厅刷新 -1
	_lobby.open_bond()


## 开大厅前先把角色面板收掉。面板让开了左下角按钮（HUD.CHAR_PANEL_LEFT），开着面板也能点「羁绊 / 装备」；
## 不收的话大厅（z 100）压在面板（z 90）上面，大厅一关游戏恢复运行、面板却还挂着。
func _close_char_panel_for_lobby() -> void:
	if _hud != null and is_instance_valid(_hud) and _hud.is_char_panel_open():
		_hud.close_character_panel()


## M3: 装备升级入口
func open_equipment_picker() -> void:
	if _run_over():
		return
	if _build.equip_level >= _pools.equip_max_level():
		return
	var cost: float = _pools.equip_upgrade_cost(_build.equip_level)
	if _build.gold < cost:
		SoundManager.play("error")
		return
	_close_char_panel_for_lobby()
	get_tree().paused = true
	_lobby.set_build_ref(_build, _pools)
	_lobby.open_equipment()


func _on_hero_hp_changed(hp: float, max_hp: float) -> void:
	EventBus.core_hp_changed.emit(hp, max_hp)
	_hud.update_core_hp(hp, max_hp)


func _on_hero_destroyed() -> void:
	state = State.RUN_LOST
	get_tree().paused = true   # 暂停游戏，停止所有 _process
	_hud.process_mode = Node.PROCESS_MODE_ALWAYS   # HUD 仍可交互（显示结果/重开）
	EventBus.run_lost.emit(current_wave)
	_show_result(false, current_wave)


## 通关 / 失败：先把底部羁绊池条收掉再交给 HUD 出结算面板（它会隔着压暗层透出来）。
func _show_result(won: bool, wave: int) -> void:
	if _bond_pool_bar:
		_bond_pool_bar.visible = false
	if _hud:
		_hud.show_result(won, wave, _stats_snapshot())


## 结算画面按 R（或点「再来一局」按钮）→ 重载场景开新局（HUD 发信号，GameManager 执行）
func _on_restart_requested() -> void:
	get_tree().paused = false
	get_tree().reload_current_scene()


## 一局已结束（通关 / 失败结算画面中）：面板入口全部不再响应（HUD 侧按钮已收，这里是第二道闸）。
func _run_over() -> bool:
	return state == State.RUN_WON or state == State.RUN_LOST


func _stats_snapshot() -> Dictionary:
	var bonds: int = _build.bond_pool.size() + _build.devoured_bonds.size()
	return {
		"damage": _stats_damage, "kills": _stats_kills, "boss_kills": _stats_boss_kills,
		"breakthroughs": _stats_breakthroughs, "gold": _stats_gold_earned, "bonds": bonds,
		"challenges": _stats_challenge_wins,
		"diagnosis": _build_death_diagnosis(),
	}


## 结算差距诊断（GDD §48：差多少伤害 + 建议补什么乘区——驱动"再来一局"）
func _build_death_diagnosis() -> Dictionary:
	var st: CombatStats = _hero.get_stats() if is_instance_valid(_hero) and _hero.get_stats() != null else null
	if st == null:
		return {}
	# 口径与角色面板 / 大厅一致：敌人护甲恒定 20（enemy.gd，不随波次涨）。原先按 20 + 1.5×波次估甲，
	# 第 30 波按 65 甲算（减伤 39% vs 实际 17%），把玩家 DPS 低估约 27%、差距虚高。
	var hero_dps: float = st.expected_dps(20.0)
	var req_dps: float = WaveCurves.required_dps(current_wave)
	# Boss 波实际总血量 ≈ 曲线的 1.4 倍（首只是 Boss：曲线总血 ×boss_share，其余 count−1 只满血）
	if WaveCurves.is_boss_wave(current_wave):
		var n: int = WaveCurves.enemy_count(current_wave)
		req_dps *= WaveCurves.boss_share() + float(n - 1) / float(maxi(n, 1))
	var gap_pct: float = (req_dps - hero_dps) / maxf(req_dps, 1.0) * 100.0
	# 乘区短板：各项贡献 vs 健康基准（同波次应达水平），取最弱 2 项
	var advice: Array = []
	if st.projectile_count <= 1:
		advice.append("多重射只有 1——符文吞噬奖励（初级 +1 / 中级 +2 / 高级 +3）让每次开火多打几个目标，清场更快")
	if st.attack_speed < 1.2:
		advice.append("攻速仅 ×%.2f——迅捷/攻速类符文或体系攻速卡" % st.attack_speed)
	if st.crit_rate < 0.15:
		advice.append("暴击率仅 %.0f%%——暴击符文/暴击体系卡便宜量大" % (st.crit_rate * 100))
	if CombatStats.final_mult(st.final_dmg_mults) < 1.4:
		advice.append("最终伤害乘区薄（×%.2f）——吞噬升境拿 reward、UR+ 体系卡" % CombatStats.final_mult(st.final_dmg_mults))
	if st.atk < 80.0:
		advice.append("基础攻击 %.0f 偏低——多抽攻击加成羁绊" % st.atk)
	if _build.bond_pool.size() + _build.devoured_bonds.size() < 6 and current_wave >= 8:
		advice.append("羁绊仅 %d 张——金币优先抽羁绊而非囤积" % (_build.bond_pool.size() + _build.devoured_bonds.size()))
	return {
		"hero_dps": hero_dps, "req_dps": req_dps, "gap_pct": gap_pct,
		"advice": advice.slice(0, 2),   # 最多两条，避免信息过载
	}


# ── 应对道具（GDD §13：换 40 金 / 删 120 金，作用于下一个 Boss 波）──

const DEBUFF_REROLL_COST := 40.0
const DEBUFF_REMOVE_COST := 120.0


func _on_reroll_debuff() -> void:
	if _run_over():
		return
	var nb: Dictionary = _boss_debuffs.next_boss(current_wave)
	if nb.is_empty() or nb.get("removed", false):
		return
	if _build.gold < DEBUFF_REROLL_COST:
		SoundManager.play("error")
		return
	_build.spend(DEBUFF_REROLL_COST)
	_boss_debuffs.reroll_slot(int(nb["idx"]), _rng)
	SoundManager.play("card_pick")
	_hud.update_gold(_build.gold)
	_refresh_boss_forecast()


func _on_remove_debuff() -> void:
	if _run_over():
		return
	var nb: Dictionary = _boss_debuffs.next_boss(current_wave)
	if nb.is_empty() or nb.get("removed", false):
		return
	if _build.gold < DEBUFF_REMOVE_COST:
		SoundManager.play("error")
		return
	_build.spend(DEBUFF_REMOVE_COST)
	_boss_debuffs.remove_slot(int(nb["idx"]))
	SoundManager.play("breakthrough", -3.0)
	_hud.update_gold(_build.gold)
	_refresh_boss_forecast()


## 波间 Boss 预告条（HUD）：下一个 Boss 的 debuff + 换/删按钮状态
func _refresh_boss_forecast() -> void:
	if _hud == null:
		return
	var nb: Dictionary = _boss_debuffs.next_boss(current_wave)
	_hud.update_boss_forecast(nb, _build.gold)


## 怪走到英雄位置 → 扣英雄血（GDD：怪漏到核心）
## 伤害由 enemy.leak_damage 数据驱动传入（随波数/类型递增）
func _on_enemy_reached_hero(enemy: Node, dmg: float) -> void:
	# 受击音效只在实际掉血时响（无敌帧内不响）
	if _hero.is_vulnerable():
		SoundManager.play("hero_hurt", -4.0)
		_gain_ult(0.03)   # 受击加速充能 +3%
	_hero.take_damage(dmg)
	# Boss Debuff：反噬之力（受击额外掉核心血，绕过无敌帧）
	var extra: float = _boss_debuffs.extra_core_loss(_hero.max_hp)
	if extra > 0.0:
		_hero.apply_raw_damage(extra)
	# Sparkle Lite：英雄受击反馈（红闪 + 微震动）
	if _fb_hit != null:
		_fb_hit.play()


## 生命节拍（波内每 5s）：按最大血量比例回复 / 流失。
## 回复 = 英雄自带的基线（CombatStats.BASE_REGEN_PCT_PER_5S）+ 词条「生机核心」+ 原先给吸血的联动 / 吞噬奖励；
## 2026-12-14 取代吸血（GDD §14.19）：按最大生命算，有上限，吃禁疗之印。
## 流失走 apply_raw_damage（绕过无敌帧与减伤）——与模拟端"诅咒代价无视减伤"一致。
func _apply_hp_tick() -> void:
	if not is_instance_valid(_hero):
		return
	var st: CombatStats = _hero.get_stats()
	if st == null:
		return
	if st.regen_per_5s > 0.0:
		_hero.heal(_hero.max_hp * st.regen_per_5s * _boss_debuffs.healing_mult())   # 禁疗之印（2026-12-06：节拍回复也吃）
	if st.core_hp_loss_per_5s > 0.0:
		_hero.apply_raw_damage(_hero.max_hp * st.core_hp_loss_per_5s)


## 联动触发反馈（BuildState 首次发现某条联动生效时发信号）。
## v1（2026-12-12）：独立演出卡 + 输出前后对比 + 常驻联动条。联动全是属性乘区，此前只有一条排在
## 升境后面的青色大字，玩家「看不到联动的效果」。信号是在 assemble_stats 调用栈里发的，
## 这里再调 assemble_stats 是重入：_announced_synergies 已记下这条，不会再发一次。
## 同时发 EventBus.synergy_triggered（图鉴等后续系统从总线订阅）。
func _on_synergy_triggered(syn: Dictionary) -> void:
	EventBus.synergy_triggered.emit(str(syn.get("id", "")))
	if _hud:
		var rep: Dictionary = _build.synergy_output_report()
		_hud.show_synergy_trigger(syn, _pools._effect_to_text(syn.get("effect", {})) if _pools else "",
			float(rep["bonus"]), NumFmt.short(float(rep["before"])), NumFmt.short(float(rep["after"])))
		_hud.update_synergy_bar(_build.active_synergies, float(rep["bonus"]))
	_synergy_active = true
	_hero.synergy_count = _build.active_synergies.size()


## 常驻联动条 + 英雄光环按当前联动的数量 / 输出提升刷新（开波、进大厅时调用）
func _refresh_synergy_ui() -> void:
	_synergy_active = not _build.active_synergies.is_empty()
	if is_instance_valid(_hero):
		_hero.synergy_count = _build.active_synergies.size()
	if _hud:
		var rep: Dictionary = _build.synergy_output_report()
		_hud.update_synergy_bar(_build.active_synergies, float(rep["bonus"]))


## 击杀奖励：金额由 enemy.kill_reward 数据驱动 + 装备经济加成（M3）。
## 金币挑战怪自己不掉金币、不吃每击杀词条（奖励在全部击杀时一次发，见 _on_challenge_completed）；
## 击杀特效 / 回血 / 连杀 / 大招充能照常。
func _on_enemy_killed(enemy: Node) -> void:
	var e: Enemy = enemy as Enemy
	if e == null or not e.is_challenge:
		var reward: float = e.kill_reward if e != null else 5.70   # 兜底值与 enemy.gd 普通怪 kill_reward 一致
		# 装备经济词条：击杀金币加成 → Boss Debuff 金币修正 → 收入结算（金币乘区 + 双倍金币）
		reward += _build.per_kill_bonus()           # per_kill_gold_delta
		reward = _boss_debuffs.modify_gold(reward)  # Boss Debuff：贪婪之噬
		_build.earn(reward)
		EventBus.gold_changed.emit(_build.gold)
		_hud.update_gold(_build.gold)
		_stats_gold_earned += reward
	# 词条「圣泉」：击杀回血（占最大血量比例）
	var st: CombatStats = _hero.get_stats() if is_instance_valid(_hero) else null
	if st != null and st.heal_on_kill_pct > 0.0:
		_hero.heal(_hero.max_hp * st.heal_on_kill_pct * _boss_debuffs.healing_mult())   # 禁疗之印：击杀回血也吃
	# 击杀碎裂（有贴图=碎片飞散，无贴图=仅粒子）
	if e != null and e._sprite_tex != null:
		_spawn_kill_shatter(e.global_position, e._sprite_tex, e._skel.get_root_scale().x)
	_spawn_kill_particles(e.global_position if e != null else Vector2.ZERO)
	# Sparkle Lite：击杀反馈（Boss 强震动+顿帧+闪屏，普通怪轻震动）
	if _fb_kill_boss != null and e != null and e.is_boss:
		_fb_kill_boss.play()
		_stats_boss_kills += 1
		_boss_defeat_performance(e)
		# 主线最后一波杀掉 Boss：这一波立刻结束、直接通关（土豆兄弟的规则，GDD §14.18）。
		# 没杀掉、活到计时结束也算通关（_start_next_wave）。只认本波刷出来的那只——突破守关者也是 Boss 待遇。
		if (current_wave >= WaveCurves.main_quest_waves() and state == State.WAVE_IN_PROGRESS
				and _spawner != null and e == _spawner.wave_boss()):
			_finish_final_wave()
	elif _fb_kill != null:
		_fb_kill.play()
	_stats_kills += 1
	_kill_streak += 1
	_kill_streak_timer = KILL_STREAK_WINDOW
	if _kill_streak >= 3 and _hud:
		_hud.update_kill_streak(_kill_streak)
	_gain_ult(0.015)   # 击杀加速充能 +1.5%


# ── 金币挑战（WaveSpawner 发信号；规则见 wave_spawner.gd）──

## 开启本波的金币挑战（E 键 / HUD 按钮）：玩家自己挑时机——怪登场后会朝英雄扔金币弹。
## 波内、不在大厅里、剩余时间够（预告 + 至少打一会儿）才能开；每波一次；过了上限的波没有挑战（按钮已收掉，按 E 不开）。
const CHALLENGE_MIN_TIME_LEFT := 3.0


## 金币挑战到头的提示（只出一次）：进了上限之后的第一波，左上的按钮不再出现——说一声是为什么
func _announce_challenge_end() -> void:
	if _hud == null or _spawner == null or not is_instance_valid(_spawner):
		return
	if current_wave == _spawner.CHALLENGE_MAX_WAVE + 1:
		_hud.show_toast("¥ 金币挑战到此结束：本局只到第 %d 波" % _spawner.CHALLENGE_MAX_WAVE, Color(1.0, 0.84, 0.35), 3.5)


func _on_challenge_requested() -> void:
	if state != State.WAVE_IN_PROGRESS:
		return
	if (_lobby != null and _lobby.visible) or (_hud != null and _hud.is_char_panel_open()):
		return   # 暂停里的面板不算（按钮在暂停的大厅遮罩下面，E 键别误触）
	if _wave_timer <= CHALLENGE_MIN_TIME_LEFT:
		SoundManager.play("error")
		return
	if _spawner == null or not is_instance_valid(_spawner) or not _spawner.start_challenge():
		SoundManager.play("error")
		return
	if _hud: _hud.hide_challenge_offer()   # 预告的这 0.7s 里按钮已经按不动了，先收掉
	SoundManager.play("wave_start", -6.0, 0.02, 1.3)


## 每帧刷新左上的金币挑战提示（波内 + 波间），三选一：
##   能开 → 亮按钮；开着（预告中 / 挑战怪在场）→ 进度行的倒计时；
##   冷却 → 按钮置灰写「冷却 Ns」：这一波开过了、剩余时间不够开、或已经在波间。
## 本局的挑战到头了（过了上限那一波，见 WaveSpawner.challenge_ended）→ 按钮和进度行都收掉，不再数冷却。
## cooldown_left = 到下一波开波还有几秒（波内 = 剩余时间 + 波间间歇；波间 = 间歇计时）
func _update_challenge_hint(cooldown_left: float) -> void:
	if _hud == null or _spawner == null or not is_instance_valid(_spawner):
		return
	if _spawner.challenge_ended(current_wave, state != State.WAVE_IN_PROGRESS):
		_hud.hide_challenge_offer()
	elif state != State.WAVE_IN_PROGRESS:
		_hud.show_challenge_cooldown(ceili(cooldown_left))
	elif _spawner.challenge_active():
		_hud.update_challenge_clock(_wave_timer)
	elif _spawner.challenge_available() and _wave_timer > CHALLENGE_MIN_TIME_LEFT:
		_hud.show_challenge_offer(_spawner.challenge_count(current_wave), _spawner.challenge_bounty(current_wave))
	else:
		_hud.show_challenge_cooldown(ceili(cooldown_left))


## 挑战怪登场（预告结束）：提示这一波的只数和奖励
func _on_challenge_started(total: int, bounty: float) -> void:
	if _hud:
		_hud.hide_challenge_offer()
		_hud.show_toast("¥ 金币挑战开始 · %d 只 · 全部击杀 +%d 金币" % [total, int(bounty)], Color(1.0, 0.84, 0.35), 2.5)


func _on_challenge_progress(killed: int, total: int, bounty: float) -> void:
	if _hud:
		_hud.update_challenge(killed, total, bounty)


## 金币挑战达成：本波挑战怪全部击杀 → 挑战奖励。走收入结算（金币乘区 + 双倍金币），
## Boss Debuff 贪婪之噬同样削它（Boss 波里靠击杀拿的钱一起减；模拟端 run_sim._wave_income 同口径）。
func _on_challenge_completed(_wave: int, bounty: float) -> void:
	var reward: float = _boss_debuffs.modify_gold(bounty)
	_build.earn(reward)
	_stats_gold_earned += reward
	_stats_challenge_wins += 1
	EventBus.gold_changed.emit(_build.gold)
	_hud.update_gold(_build.gold)
	if _hud:
		_hud.show_challenge_result(true, reward)


## 金币挑战失败：计时结束还没杀完，剩下的挑战怪逃跑。提示并进紧接着的「时间到」（见 _on_wave_finished）
func _on_challenge_failed(_wave: int) -> void:
	_challenge_just_failed = true
	if _hud:
		_hud.show_challenge_result(false, 0.0)


# ── 大招系统（GDD §11）──

## 满槽所需基础时间：30s → 80s 随波次（后期约 1.1-1.5 波一发）；击杀/受击另加速
func _ult_full_time() -> float:
	return 30.0 + 50.0 * clampf(current_wave / 30.0, 0.0, 1.0)


func _charge_ult(delta: float) -> void:
	if _ult_energy >= 1.0:
		return
	_gain_ult(delta / _ult_full_time())


## 大招能量入账（被动 / 受击 / 击杀充能都走这里）。Boss Debuff「大招禁制」：获取倍率一并乘。
func _gain_ult(amount: float) -> void:
	if _ult_energy >= 1.0:
		return   # 满了就停（不溢出，也不重复发信号）
	_ult_energy = minf(1.0, _ult_energy + amount * _boss_debuffs.ult_energy_mult())
	EventBus.ult_energy_changed.emit(_ult_energy)
	if _ult_energy >= 1.0:
		_hud.on_ult_ready()   # 就绪提示（音效+按钮点亮）


## 释放大招：清屏 AOE（继承 build 乘区 expected×8）+ 冲击波演出
func _try_release_ult() -> void:
	if _ult_energy < 1.0 or state != State.WAVE_IN_PROGRESS:
		return
	if not is_instance_valid(_hero) or _hero.get_stats() == null:
		return
	_ult_energy = 0.0
	EventBus.ult_energy_changed.emit(0.0)
	EventBus.ult_activated.emit()
	# 演出：冲击波 + 金闪/强震/顿帧 + 音效
	var sw := Shockwave.new()
	sw.global_position = _hero.global_position
	sw.z_index = 55
	add_child(sw)
	if _fb_ult != null:
		_fb_ult.play()
	SoundManager.play("boss_kill", -3.0)
	_hero.play_attack_fx()
	# 四体系大招特效（VFX 资源批次）：全屏中央一闪渐隐
	var main_pid: String = ""
	for pid in _build.path_realm.keys():
		if pid != "generic_fusion" and not pid.begins_with("generic_") and not pid.begins_with("seed"):
			main_pid = pid
			break
	var ult_fx: Texture2D = SpriteAtlas.get_ult_fx_tex(main_pid)
	if ult_fx:
		# 程序化法阵贴图（透明底）：加法混合当「光」压在战场上，弹出 + 旋转 + 淡出
		var fx := TextureRect.new()
		fx.texture = ult_fx
		fx.position = _hero.global_position - ult_fx.get_size() * 0.5
		fx.pivot_offset = ult_fx.get_size() * 0.5
		fx.mouse_filter = Control.MOUSE_FILTER_IGNORE
		fx.z_index = 60
		fx.material = SpriteAtlas.add_blend_material()
		add_child(fx)
		fx.scale = Vector2(0.5, 0.5)
		var tw := get_tree().create_tween()
		tw.set_parallel(true)
		tw.tween_property(fx, "scale", Vector2(1.6, 1.6), 0.6).set_ease(Tween.EASE_OUT).set_trans(Tween.TRANS_CUBIC)
		tw.tween_property(fx, "rotation", TAU * 0.35, 0.6)
		tw.tween_property(fx, "modulate:a", 0.0, 0.6).set_ease(Tween.EASE_IN)
		tw.chain().tween_callback(fx.queue_free)
	# 结算：普通怪 clamp(expected×8, max_hp×12%, max_hp×45%)——
	# 前期 hit×8 主导（全额爽）；后期吃保底 12% 血。保底 2026-12-06 由 18% 下调：18% 是道悬崖
	# （贪心通关率 61% → 38%，通关率对大招的依赖 46% → 13%），见 GDD §14.6。
	# Boss 固定扣 max_hp×15%（模拟端 wave_sim.cast_ult 同式）。2026-12-06 修正：原先对 Boss 写的是
	# clampf(hit×8, 18%, 15%)，下限高于上限——Godot clampf 先判下限，hit×8 不到 18% 的弱构筑反而吃 18%，
	# 够到的强构筑只有 15%（越强打得越少）。上限就是上限：Boss 一律 15%，不吃保底。
	var killed := 0
	for e in _spawner.active_enemies().duplicate():
		if not is_instance_valid(e):
			continue
		var enemy: Enemy = e as Enemy
		var dmg: float
		if enemy.is_boss:
			dmg = enemy.max_hp * ULT_BOSS_CAP
		else:
			dmg = clampf(_hero.get_stats().expected_hit_dmg(enemy.armor) * ULT_DMG_MULT,
				enemy.max_hp * ULT_PER_ENEMY_FLOOR, enemy.max_hp * ULT_PER_ENEMY_CAP)
		_stats_damage += dmg
		FloatingText.spawn(self, enemy.global_position, NumFmt.short(dmg, 1000.0), false, true)
		enemy.take_damage(dmg)
		killed += 1


func _on_hero_fired(target: Node, dmg: float, is_crit: bool) -> void:
	SoundManager.play("fire", -10.0)
	# 暴击额外微震（普通击杀有 kill_shake，暴击开火时也震——爽感放大器）
	if is_crit and _fb_crit != null:
		_fb_crit.play()
	var ptex: Texture2D = SpriteAtlas.get_projectile_t2_tex(_rng) if is_crit else SpriteAtlas.get_projectile_tex(_rng)
	# 多重射齐射：弹数取英雄当前属性（符文吞噬奖励 / Boss Debuff 增减）
	var count: int = 1
	if _hero != null and is_instance_valid(_hero) and _hero.get_stats() != null:
		count = _hero.get_stats().projectile_count
	_spawn_volley(_hero.global_position, target as Node2D, dmg, is_crit, count, ptex)


# ── 多重射齐射 ──
const SCATTER_RADIUS := 320.0    # 额外弹：主目标此半径内的其它敌人可选为目标
const VOLLEY_GAP := 14.0         # 齐射发射点左右交替间距
const SPREAD_SPEED := 300.0      # 额外弹外扩初速（每圈；Projectile.SPREAD_DECAY 线性衰减）


## 多重射齐射 = 纯 AoE：1 发主弹打主目标（全额）+ 每根额外弹打一个**别的**敌人（各 ×MULTISHOT_PER_PROJ_DMG_MULT，
## 一只怪最多吃一根）。周围没有别的敌人就不多发——单体伤害不随弹数增加（2026-12-13 改；此前不足的部分
## 叠回主目标，满配 19 根弹全打在一只怪身上，单体伤害 ×16）。目标列表见 Projectile.plan_volley；
## 发射点左右交替错开 + 外扩初速 → 扇形齐射观感。
func _spawn_volley(from: Vector2, target: Node2D, dmg: float, is_crit: bool, count: int, ptex: Texture2D) -> void:
	if target == null or not is_instance_valid(target):
		return
	var plan: Array = Projectile.plan_volley(target, _live_enemies(), count, SCATTER_RADIUS)
	var aim: Vector2 = target.global_position - from
	var perp: Vector2 = Vector2(-aim.y, aim.x).normalized() if aim.length() > 0.01 else Vector2.UP
	for i in range(plan.size()):
		var t: Node2D = plan[i]
		var launch: Vector2 = from
		var spread: Vector2 = Vector2.ZERO
		var d: float = dmg
		if i > 0:
			d = dmg * CombatStats.MULTISHOT_PER_PROJ_DMG_MULT   # 每根额外弹 ×0.85
			var side: float = 1.0 if i % 2 == 1 else -1.0   # 左右交替外扩
			var ring: float = ceilf(i / 2.0)                 # i=1,2 → 第 1 圈；3,4 → 第 2 圈 …
			var reach: float = sqrt(ring)                    # 外扩幅度按圈数开方（横向摆幅 ≈ 20/41/61px）
			launch = from + perp * side * VOLLEY_GAP * ring
			spread = perp * side * SPREAD_SPEED * reach
		var proj := Projectile.new()
		add_child(proj)
		proj.setup(launch, t, d, is_crit, spread)
		if ptex:
			proj.set_sprite(ptex)
		if _synergy_active:
			proj.energy = true   # 联动生效中：弹道转青（战斗里的视觉签名）
		proj.hit_target.connect(_on_projectile_hit)


func _live_enemies() -> Array:
	if _spawner != null and is_instance_valid(_spawner):
		return _spawner.active_enemies()
	return []


func _on_projectile_hit(target: Node, damage: float, is_crit: bool) -> void:
	SoundManager.play("hit", -9.0)
	_stats_damage += damage
	# 伤害数字（普通白 / 暴击金大字）+ 命中火花
	if is_instance_valid(target):
		_spawn_hit_fx((target as Node2D).global_position, is_crit)
		FloatingText.spawn(self, (target as Node2D).global_position, NumFmt.short(damage), is_crit)
	if _hero == null or not is_instance_valid(_hero):
		return
	if _hero.build == null:
		return
	# 精炼「嗜血」：造成伤害的百分比转为生命，每秒上限（普通吸血 2026-12-14 删除，只有精炼可再获得）
	_apply_lifesteal(damage)
	# Boss Debuff：镜面之甲（按命中次数扣最大生命 %，任意 1 秒内合计封顶；绕过无敌帧直接扣血）
	if _boss_debuffs.is_active():
		_apply_mirror_drain()


## 精炼「嗜血」：按一次弹道命中的原始伤害回血；1 秒滑动窗口内最多回最大生命×lifesteal_cap_pct_per_sec。
## 回血吃 Boss Debuff 禁疗之印；窗口时刻用 _wave_elapsed（与镜面之甲同基准）。
func _apply_lifesteal(damage: float) -> void:
	if damage <= 0.0 or not is_instance_valid(_hero) or _hero.build == null:
		return
	var st: CombatStats = _hero.get_stats()
	if st == null or st.lifesteal_pct <= 0.0 or st.lifesteal_cap_pct_per_sec <= 0.0:
		return
	var t: float = _wave_elapsed
	while not _lifesteal_window.is_empty() and t - float(_lifesteal_window[0][0]) >= 1.0:
		_lifesteal_window.pop_front()
	var spent := 0.0
	for e in _lifesteal_window:
		spent += float(e[1])
	var budget: float = _hero.max_hp * st.lifesteal_cap_pct_per_sec - spent
	if budget <= 0.0:
		return
	var raw: float = minf(damage * st.lifesteal_pct, budget)
	if raw <= 0.0:
		return
	_lifesteal_window.append([t, raw])
	var heal_amt: float = raw * _boss_debuffs.healing_mult()
	if heal_amt > 0.0:
		_hero.heal(heal_amt)


## 镜面之甲：额度由 BossDebuffs.mirror_drain 按滑动窗口算（纯逻辑、可单测），这里只负责记账与扣血。
func _apply_mirror_drain() -> void:
	if not is_instance_valid(_hero) or _hero.build == null:
		return
	var per_hit: float = _boss_debuffs.reflect_per_hit(_hero.max_hp)
	if per_hit <= 0.0:
		return
	var drain: float = BossDebuffs.mirror_drain(_mirror_window, _wave_elapsed, per_hit,
		_boss_debuffs.reflect_cap_per_sec(_hero.max_hp))
	if drain > 0.0:
		_mirror_window.append([_wave_elapsed, drain])
		_hero.apply_raw_damage(drain)


# ── 召唤单位（宠魅体系）──

## 创建并挂载一个召唤单位到 self（和 hero 同层）。
func spawn_summon_unit(unit_id: String, unit_name: String, offset: Vector2) -> void:
	if not is_instance_valid(_hero):
		return
	# 已存在同 id 的召唤单位则不重复创建
	for su in _summon_units:
		if is_instance_valid(su) and su.unit_id == unit_id:
			return
	var summon := SummonUnit.new()
	add_child(summon)
	summon.setup(unit_name, unit_id, _hero, offset)
	# 美术：按 unit_id 装载贴图
	match unit_id:
		"moxie":
			if SpriteAtlas.summon_moxie_tex:
				summon.set_sprite(SpriteAtlas.summon_moxie_tex)
		"baiyanmeng":
			if SpriteAtlas.summon_baiyanmeng_tex:
				summon.set_sprite(SpriteAtlas.summon_baiyanmeng_tex)
		_:
			# 第三魂宠三选一（third_dragon/third_flower/third_wind）
			var tp_tex: Texture2D = SpriteAtlas.get_third_pet_tex(unit_id)
			if tp_tex:
				summon.set_sprite(tp_tex)
	# 初始位置 = 英雄位置 + 偏移（避免从原点飞过来）
	summon.global_position = _hero.global_position + offset
	# 绑定 source：信号自带 (target, dmg)，bind 把召唤单位追加在末尾 → (target, dmg, source)
	summon.fired_projectile.connect(_on_summon_fired.bind(summon))
	_summon_units.append(summon)


## build_state 请求生成召唤单位（unit_id 决定跟随偏移）。
func _on_summon_requested(unit_id: String, unit_name: String) -> void:
	# 莫邪在英雄右上方，白魇魔在英雄左上方
	var offset: Vector2
	match unit_id:
		"moxie":
			offset = Vector2(70, -70)
		"baiyanmeng":
			offset = Vector2(-70, -70)
		_:
			offset = Vector2(0, -100)
	spawn_summon_unit(unit_id, unit_name, offset)


## 白魇魔被吞噬 → 停用对应召唤单位。
## 击杀碎裂（VFX 批次六）：敌人贴图碎成碎片飞散——替代整体淡出
## 用 SkeletalJuice 的死亡散肢 + 额外碎片粒子（更戏剧化）
func _spawn_kill_shatter(pos: Vector2, tex: Texture2D, enemy_scale: float) -> void:
	if tex == null:
		return
	var atlas := get_node_or_null("/root/SpriteAtlas")
	# 4-6 块贴图碎片（AtlasTexture 裁剪随机区域 → 散飞旋转淡出）
	var frag_count: int = 5 + (_rng.randi() % 3)
	for i in range(frag_count):
		var frag := AtlasTexture.new()
		frag.atlas = tex
		var tw: int = tex.get_width()
		var th: int = tex.get_height()
		var fw: int = maxi(tw / 3, 8)
		var fh: int = maxi(th / 3, 8)
		var fx: int = _rng.randi() % maxi(tw - fw, 1)
		var fy: int = _rng.randi() % maxi(th - fh, 1)
		frag.region = Rect2(fx, fy, fw, fh)

		var frag_node := TextureRect.new()
		frag_node.texture = frag
		frag_node.position = pos + Vector2(fx - tw / 2.0, fy - th / 2.0) * enemy_scale
		frag_node.scale = Vector2(enemy_scale, enemy_scale)
		frag_node.z_index = 45
		frag_node.rotation = 0
		add_child(frag_node)

		# 随机方向飞散 + 旋转 + 淡出
		var ang: float = _rng.randf() * TAU
		var dist: float = 50.0 + _rng.randf() * 80.0
		var tw2 := get_tree().create_tween().set_parallel(true)
		tw2.tween_property(frag_node, "position",
			pos + Vector2.RIGHT.rotated(ang) * dist, 0.4 + _rng.randf() * 0.2
		).set_ease(Tween.EASE_OUT).set_trans(Tween.TRANS_CUBIC)
		tw2.tween_property(frag_node, "rotation",
			_rng.randf_range(-3.0, 3.0), 0.5
		).set_ease(Tween.EASE_OUT)
		tw2.tween_property(frag_node, "modulate:a", 0.0, 0.5).set_ease(Tween.EASE_IN)
		tw2.chain().tween_callback(frag_node.queue_free)


## 命中火花：弹道落点闪一下（普通小、暴击大）；加法混合，0.2s 放大淡出。
## 程序化星芒贴图（tools/gen_proc_art.py vfx）。
func _spawn_hit_fx(pos: Vector2, crit: bool) -> void:
	var tex: Texture2D = SpriteAtlas.hit_fx_texs.get("crit" if crit else "normal")
	if tex == null:
		return
	var fx := Sprite2D.new()
	fx.texture = tex
	fx.global_position = pos
	fx.rotation = _rng.randf() * TAU
	fx.z_index = 45
	fx.material = SpriteAtlas.add_blend_material()
	add_child(fx)
	fx.scale = Vector2(0.6, 0.6)
	var tw := get_tree().create_tween()
	tw.set_parallel(true)
	tw.tween_property(fx, "scale", Vector2(1.1, 1.1), 0.2).set_ease(Tween.EASE_OUT)
	tw.tween_property(fx, "modulate:a", 0.0, 0.2).set_ease(Tween.EASE_IN)
	tw.chain().tween_callback(fx.queue_free)


## 击杀粒子（VFX 批次三）：4-6 个随机粒子贴图散开淡出（0.5s）
func _spawn_kill_particles(pos: Vector2) -> void:
	var atlas := get_node_or_null("/root/SpriteAtlas")
	if atlas == null:
		return
	for i in range(4 + (_rng.randi() % 3)):
		var pt: Texture2D = atlas.get_particle_tex(_rng)
		if pt == null:
			return
		var tr := TextureRect.new()
		tr.texture = pt
		tr.position = pos
		tr.z_index = 40
		add_child(tr)
		var ang: float = _rng.randf() * TAU
		var dist: float = 30.0 + _rng.randf() * 40.0
		var tw := get_tree().create_tween()
		tw.tween_property(tr, "position", pos + Vector2.RIGHT.rotated(ang) * dist, 0.5)
		tw.parallel().tween_property(tr, "modulate:a", 0.0, 0.5)
		tw.tween_callback(tr.queue_free)


## ── 进化链换装（VFX 批次四）：境界吞噬后按宠媚境界刷新形态 ──
func _refresh_evolutions() -> void:
	if _build == null or not _build.path_realm.has("chongmei"):
		return
	var cmr: int = int(_build.path_realm.get("chongmei", 0))
	var atlas := get_node_or_null("/root/SpriteAtlas")
	if atlas == null:
		return
	for su in _summon_units:
		if not is_instance_valid(su) or not su.active:
			continue
		match su.unit_id:
			"moxie":
				var mt: Texture2D = atlas.get_moxie_form(cmr)
				if mt:
					su.set_sprite(mt)
			"baiyanmeng":
				var bt: Texture2D = atlas.get_baiyanmeng_form(cmr)
				if bt:
					su.set_sprite(bt)
	# 英雄：宠魅境6 白魇魔吞噬 → 半魔形态（最高优先）；否则通用 v2/v3（任一主体系境界）
	if is_instance_valid(_hero):
		var hero_tex: Texture2D = null
		if cmr >= 6:
			hero_tex = atlas.get_hero_form("banmo")
		else:
			var max_realm := 0
			for pid in _build.path_realm.keys():
				if not pid.begins_with("generic_"):
					max_realm = maxi(max_realm, int(_build.path_realm.get(pid, 0)))
			if max_realm >= 6:
				hero_tex = atlas.get_hero_form("v3")
			elif max_realm >= 3:
				hero_tex = atlas.get_hero_form("v2")
		if hero_tex:
			_hero.set_sprite(hero_tex)


## Boss 击杀演出：全局慢动作 0.45s + 双金色冲击波 + HUD 大字（Boss 波收尾记忆点）
func _boss_defeat_performance(e: Enemy) -> void:
	EventBus.boss_defeated.emit("boss")
	# 慢动作由 _fb_kill_boss（FeedbackHitPauseLite，自动恢复）承担——
	# SceneTree.time_scale 运行中不可赋值，自写 tween 曾每帧报错已删
	# 双金色冲击波（大 + 延迟小）
	for i in range(2):
		var sw := Shockwave.new()
		sw.global_position = e.global_position
		sw.ring_color = Color(1.0, 0.85, 0.3) if i == 0 else Color(1.0, 0.6, 0.2)
		sw.z_index = 56
		add_child(sw)
		if i == 1:
			sw.scale = Vector2(0.6, 0.6)
	SoundManager.play("boss_kill", -2.0)
	if _hud:
		_hud.show_boss_defeated_banner()


## 第三魂宠三选一（千年境）：小蛰龙(物理)/善恶花王(控制)/缚风灵(法术)
func _on_third_pet_required() -> void:
	SoundManager.play("breakthrough", -3.0)
	if _hud:
		_hud.show_toast("千年境！白魇魔之力空出一个召唤位——选择你的第三魂宠")
	if _lobby:
		_lobby.open_third_pet_select()


func choose_third_pet(pet_key: String) -> void:
	_build.choose_third_pet(pet_key)


## ── 突破守关者（委托 BreakthroughController，单一职责剥离）──

func challenge_breakthrough() -> void:
	_breakthrough.challenge()


func _on_summon_devoured(unit_id: String) -> void:
	for su in _summon_units:
		if is_instance_valid(su) and su.unit_id == unit_id:
			# 吞噬演出：白魇魔位置紫色冲击波 + HUD 大字（玩家此前完全无感）
			var sw := Shockwave.new()
			sw.global_position = su.global_position
			sw.z_index = 55
			sw.ring_color = Color(0.55, 0.3, 0.85)   # 暗紫（吞噬·半魔）
			add_child(sw)
			if _hud:
				_hud.show_summon_devoured(su.unit_name if "unit_name" in su else unit_id)
			su.deactivate()


## 刷新所有召唤单位的属性（用和英雄一样的 build stats）
func _refresh_summon_stats() -> void:
	if _build == null:
		return
	# 宠魅三区：召唤单位吃自己的 pet_scope 池（莫邪/白魇魔独立数值，
	# 基础 × SUMMON_BASE_ATK_RATIO），不再复用本体全套 stats
	var pet_stats: Dictionary = {}
	for su in _summon_units:
		if not is_instance_valid(su) or not su.active:
			continue
		var uid: String = su.unit_id
		if not pet_stats.has(uid):
			var ps: CombatStats = _build.assemble_pet_stats(uid)
			_boss_debuffs.modify_stats(ps)
			pet_stats[uid] = ps
		su.refresh_stats(pet_stats[uid])


## 召唤单位发射弹道（复用 _on_hero_fired 的逻辑）。
## 信号 fired_projectile 自带 (target, dmg, is_crit)；bind 追加 source → (target, dmg, is_crit, source)。
func _on_summon_fired(target: Node, dmg: float, is_crit: bool, source: Node) -> void:
	if not is_instance_valid(source):
		return
	# 善恶花王（控制系）：弹道命中附加减速 30%×1.5s
	if "unit_id" in source and str(source.unit_id) == "third_flower":
		var fl: Enemy = target as Enemy
		if fl != null:
			fl.apply_slow(0.30, 1.5)
	# 多重射齐射：弹数取该召唤单位的当前属性（与英雄同一模型）
	var count: int = 1
	if "stats" in source and source.stats != null:
		count = source.stats.projectile_count
	_spawn_volley(source.global_position, target as Node2D, dmg, is_crit, count, SpriteAtlas.get_projectile_tex(_rng))


## #6: 由 HUD 的 Tab 键回调，切换角色面板 + 暂停
func toggle_char_panel() -> void:
	if _run_over():
		return
	var open: bool = _hud.is_char_panel_open()
	if open:
		_hud.close_character_panel()
		get_tree().paused = false
	else:
		_hud.open_character_panel(_build, _pools)
		get_tree().paused = true


## 集火目标变化：给旧目标摘准星、新目标画准星（Enemy.focused 由 Enemy._draw 画青色环+刻度）。
func _on_hero_focus_changed(target) -> void:
	if _focused_enemy != null and is_instance_valid(_focused_enemy) and _focused_enemy != target:
		_focused_enemy.focused = false
		_focused_enemy.queue_redraw()
	_focused_enemy = target as Enemy
	if _focused_enemy != null and is_instance_valid(_focused_enemy):
		_focused_enemy.focused = true
		_focused_enemy.queue_redraw()


## 点敌人（世界坐标）→ 设为集火目标，再点同一个 / 点空白 → 取消；点英雄 → 切换自动索敌优先级。
## 返回是否消费了这次点击。挑战怪也在可选范围内（默认自动索敌仍按普通怪优先）。
func handle_world_click_world(world_pos: Vector2) -> bool:
	if _hero == null or not is_instance_valid(_hero):
		return false
	if world_pos.distance_to(_hero.global_position) <= _hero.radius + 16.0:
		_hero.cycle_priority()
		SoundManager.play("ui_click", -8.0)
		return true
	var hit: Enemy = _enemy_at_world(world_pos)
	if hit != null:
		if _hero.focus_target == hit:
			_hero.clear_focus_target()
		else:
			_hero.set_focus_target(hit)
			SoundManager.play("ui_click", -8.0)
		return true
	if _hero.focus_target != null:
		_hero.clear_focus_target()
		return true
	return false


## 点击命中的敌人：取中心最近且在点击半径内的（挑战怪 / 精英 46px，Boss 80px，普通 34px；不选逃跑 / 已死）。
func _enemy_at_world(world_pos: Vector2) -> Enemy:
	if _spawner == null:
		return null
	var best: Enemy = null
	var best_d: float = INF
	for e in _spawner.active_enemies():
		if e == null or not is_instance_valid(e) or not (e is Enemy):
			continue
		var en: Enemy = e as Enemy
		if not TargetPriority.is_focusable(en):
			continue
		var r: float = maxf(34.0, en.radius + 16.0)
		if en.is_boss:
			r = maxf(r, 80.0)
		elif en.is_elite or en.is_challenge:
			r = maxf(r, 46.0)
		var d: float = en.global_position.distance_to(world_pos)
		if d <= r and d < best_d:
			best_d = d
			best = en
	return best


## Tab/C 键 → 角色面板；Q → 大招；E → 开启金币挑战；鼠标点敌人 / 英雄 → 集火 / 切优先级
func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventMouseButton:
		if event.pressed and event.button_index == MOUSE_BUTTON_LEFT and state == State.WAVE_IN_PROGRESS:
			var world_pos: Vector2 = get_viewport().get_canvas_transform().affine_inverse() * event.position
			if handle_world_click_world(world_pos):
				get_viewport().set_input_as_handled()
		return
	if event is InputEventKey and event.pressed:
		if event.keycode == KEY_Q:
			_try_release_ult()
			get_viewport().set_input_as_handled()
		elif event.keycode == KEY_E:
			_on_challenge_requested()
			get_viewport().set_input_as_handled()
		elif event.keycode == KEY_TAB or event.keycode == KEY_C:
			if _lobby and not _lobby.visible:
				toggle_char_panel()
				get_viewport().set_input_as_handled()
		elif event.keycode == KEY_ESCAPE:
			if _hud and _hud.is_char_panel_open():
				toggle_char_panel()
				get_viewport().set_input_as_handled()



# 调试快捷键（G/B/N）已迁移至 DebugKeys autoload（发布自动失效）
