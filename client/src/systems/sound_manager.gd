## sound_manager.gd — 音效管理单例（autoload "SoundManager"）。
## Kenney CC0 音效（client/src/assets/audio/）。
## 特性：多变体随机 + 音高抖动（Brotato 式防疲劳）+ 50ms 节流（高攻速不叠噪）
##       + 播放器池复用 + M 键静音（user:// 持久化）。
## 用法：SoundManager.play("kill") / play("fire", -6.0, 0.08)
extends Node

const AUDIO_DIR := "res://src/assets/audio"

## sound_id → 变体文件名列表（播放时随机挑一个）
const _SOUND_TABLE := {
	"fire":         ["fire1", "fire2", "fire3", "fire4"],          # 攻击（激光/剑气）
	"hit":          ["hit1", "hit2", "hit3"],                      # 弹道命中（劈砍）
	"kill":         ["kill0", "kill1", "kill2"],                   # 击杀普通怪
	"boss_kill":    ["boss_kill1", "boss_kill2"],                  # 击杀 Boss
	"hero_hurt":    ["hero_hurt1", "hero_hurt2", "hero_hurt3"],    # 英雄受击（金属闷响）
	"hero_die":     ["hero_die1", "hero_die2"],                    # 英雄死亡（下滑音）
	"wave_start":   ["wave_start1", "wave_start2"],                # 波次开始
	"wave_clear":   ["wave_clear1", "wave_clear2"],                # 波次清空
	"breakthrough": ["breakthrough1", "breakthrough2"],            # 突破境界
	"ui_click":     ["ui_click1", "ui_click2", "ui_click3"],       # 按钮点击
	"card_pick":    ["card_pick1", "card_pick2", "card_pick3"],    # 选卡
	"error":        ["error1", "error2"],                          # 金币不足等
}

const PLAYER_POOL_SIZE := 16        # 复用播放器数量
const THROTTLE_MS := 50             # 同 id 两声之间的最小间隔
const SETTINGS_PATH := "user://settings.cfg"

var _streams: Dictionary = {}       # 文件名 → AudioStream（懒加载缓存）
var _players: Array[AudioStreamPlayer] = []
# ── BGM 系统（VFX 批次八）──
var _bgm_player: AudioStreamPlayer = null
var _bgm_current: String = ""

const BGM_VOLUME := -12.0   # 旧常量：默认 BGM 约 −12 dB = 线性 0.25（现在走 bgm_volume 线性音量）
var _next_player: int = 0
var _last_play_msec: Dictionary = {}   # sound_id → 上次播放时刻（节流）
var muted: bool = false
var master_volume: float = 1.0    # 主音量 0..1（设置界面滑条 / audio/master）
var bgm_volume: float = 0.25      # 音乐音量 0..1（默认 0.25 ≈ −12 dB；audio/bgm）


func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS   # 大厅暂停时 UI 音效照常
	for i in PLAYER_POOL_SIZE:
		var p := AudioStreamPlayer.new()
		p.bus = "Master"
		add_child(p)
		_players.append(p)
	_load_audio_settings()
	# 订阅 EventBus：这些音效零侵入（不改任何现有代码）
	EventBus.enemy_killed.connect(_on_enemy_killed)
	EventBus.wave_started.connect(func(_w): play("wave_start"))
	EventBus.wave_cleared.connect(func(_w): play("wave_clear"))
	EventBus.bond_devoured.connect(func(_p, _r, _n): play("breakthrough"))
	EventBus.run_lost.connect(func(_w): play("hero_die"))
	EventBus.run_won.connect(func(): play("breakthrough", -3.0))


## 播放一个音效。volume_db 衰减（负值更轻）；pitch_jitter 音高随机幅度（防疲劳）；
## pitch 基准音高（把现有效果音升调当另一种音效用，不新增音频资源）。
## 节流：同一 id 在 THROTTLE_MS 内只响一次（连锁弹射/高攻速不会叠成噪音）。
## ── BGM 控制 ──

## 播放 BGM（bgm_normal / bgm_boss / bgm_lobby）——自动循环
func play_bgm(bgm_id: String, fade_time: float = 1.0) -> void:
	if bgm_id == _bgm_current:
		return
	_bgm_current = bgm_id
	if _bgm_player == null:
		_bgm_player = AudioStreamPlayer.new()
		_bgm_player.bus = "Master"
		add_child(_bgm_player)
	var path := "%s/%s.wav" % [AUDIO_DIR, bgm_id]
	if not ResourceLoader.exists(path):
		push_warning("BGM 不存在: %s" % path)
		return
	var stream := load(path) as AudioStreamWAV
	if stream:
		stream.loop_mode = AudioStreamWAV.LOOP_FORWARD
		stream.loop_begin = 0
		stream.loop_end = stream.data.size() / 2  # 16bit mono
		_bgm_player.stream = stream
		_bgm_player.volume_db = linear_to_db(maxf(bgm_volume, 0.0001))
		_bgm_player.play()

## 停止 BGM
func stop_bgm() -> void:
	if _bgm_player != null:
		_bgm_player.stop()
		_bgm_current = ""

## BGM 音量调节（线性 0..1，持久化到 audio/bgm）
func set_bgm_volume(v: float) -> void:
	bgm_volume = clampf(v, 0.0, 1.0)
	_apply_volumes()
	_save_audio("bgm", bgm_volume)


## 主音量调节（线性 0..1，持久化到 audio/master；静音由 muted / Master bus mute 单独负责）
func set_master_volume(v: float) -> void:
	master_volume = clampf(v, 0.0, 1.0)
	_apply_volumes()
	_save_audio("master", master_volume)


func _apply_volumes() -> void:
	var idx: int = AudioServer.get_bus_index("Master")
	if idx >= 0:
		AudioServer.set_bus_volume_db(idx, linear_to_db(maxf(master_volume, 0.0001)))
	if _bgm_player != null:
		_bgm_player.volume_db = linear_to_db(maxf(bgm_volume, 0.0001))


func play(sound_id: String, volume_db: float = 0.0, pitch_jitter: float = 0.06, pitch: float = 1.0) -> void:
	if muted:
		return
	var variants: Array = _SOUND_TABLE.get(sound_id, [])
	if variants.is_empty():
		push_warning("SoundManager: 未知音效 id '%s'" % sound_id)
		return
	# 节流
	var now := Time.get_ticks_msec()
	if now - int(_last_play_msec.get(sound_id, 0)) < THROTTLE_MS:
		return
	_last_play_msec[sound_id] = now
	# 取流（懒加载 + 缓存）
	var fname: String = variants[randi() % variants.size()]
	var stream: AudioStream = _get_stream(fname)
	if stream == null:
		return
	# 池里找空闲播放器（全忙则抢占最旧的 = 轮转）
	var p: AudioStreamPlayer = _players[_next_player]
	_next_player = (_next_player + 1) % _players.size()
	p.stream = stream
	p.volume_db = volume_db
	p.pitch_scale = pitch * (1.0 + randf_range(-pitch_jitter, pitch_jitter))
	p.play()


## 联动触发：上行双音（低 → 高，「成了！」的感觉）。第二声隔 90ms，避开同 id 节流。
func play_synergy(volume_db: float = -4.0) -> void:
	play("card_pick", volume_db, 0.02, 1.2)
	get_tree().create_timer(0.09).timeout.connect(func() -> void: play("card_pick", volume_db, 0.02, 1.6))


## 金币入账：两声短促的高音「叮叮」（金币挑战达成）。第二声隔 70ms，避开同 id 节流。
func play_coin(volume_db: float = -4.0) -> void:
	play("ui_click", volume_db, 0.03, 1.7)
	get_tree().create_timer(0.07).timeout.connect(func() -> void: play("ui_click", volume_db - 2.0, 0.03, 2.1))


func _get_stream(fname: String) -> AudioStream:
	if _streams.has(fname):
		return _streams[fname]
	var path := "%s/%s.ogg" % [AUDIO_DIR, fname]
	if not ResourceLoader.exists(path):
		push_warning("SoundManager: 音效文件不存在 %s" % path)
		return null
	var s: AudioStream = load(path)
	_streams[fname] = s
	return s


func _on_enemy_killed(enemy: Node) -> void:
	var e = enemy as Enemy
	if e != null and e.is_boss:
		play("boss_kill", -3.0)
	else:
		play("kill", -6.0)


# ── M 键静音（持久化到 user://settings.cfg）──

func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed and event.keycode == KEY_M:
		set_muted(not muted)
		get_viewport().set_input_as_handled()


func set_muted(value: bool) -> void:
	muted = value
	AudioServer.set_bus_mute(AudioServer.get_bus_index("Master"), muted)
	_save_audio("muted", muted)


func _save_audio(key: String, value: Variant) -> void:
	# 先读再写：只改一个 key，不把同一段的 master / bgm / muted 覆盖掉
	var cfg := ConfigFile.new()
	cfg.load(SETTINGS_PATH)
	cfg.set_value("audio", key, value)
	cfg.save(SETTINGS_PATH)


func _load_audio_settings() -> void:
	var cfg := ConfigFile.new()
	if cfg.load(SETTINGS_PATH) == OK:
		muted = bool(cfg.get_value("audio", "muted", false))
		master_volume = clampf(float(cfg.get_value("audio", "master", 1.0)), 0.0, 1.0)
		bgm_volume = clampf(float(cfg.get_value("audio", "bgm", 0.25)), 0.0, 1.0)
		if muted:
			AudioServer.set_bus_mute(AudioServer.get_bus_index("Master"), true)
	_apply_volumes()
