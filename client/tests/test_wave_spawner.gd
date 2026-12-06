## test_wave_spawner.gd — 刷怪调度回归（headless）
## 背景（2026-12 真实场景 60FPS 实测）：间隔 = 时长/数量 时，末只出生时刻 = 时长 − 时长/数量 + 1，
## w16+ 的余量仅 0.03–0.3s，小于计时器逐次重启的累计延迟（+0.4~0.6s）→ w20/w30 各少刷 1 只。
## 运行：godot --headless --path client -s tests/test_wave_spawner.gd
extends SceneTree

var _frames := 0


func _process(_delta: float) -> bool:
	_frames += 1
	if _frames == 3:
		_run()
	return false


## 突破守关者控制器的最小宿主（GameManager 的鸭子类型：只带 challenge / _on_guard_down 会碰到的成员）
class StubGM extends Node:
	var _build: BuildState
	var _hero: Node2D
	var _hud = null
	var _lobby = null
	var _spawner: Node
	var current_wave: int = 3


func _make_spawner() -> Node:
	## 单独构造刷怪器：补上 main.tscn 里的 SpawnTimer 子节点，再挂到树上（触发 @onready）
	var sp: Node = load("res://src/systems/wave_spawner.gd").new()
	var timer := Timer.new()
	timer.name = "SpawnTimer"
	timer.one_shot = true
	sp.add_child(timer)
	root.add_child(sp)
	sp.setup(Node2D.new(), GameConst.ROOM_RECT)
	return sp


func _run() -> void:
	print("========================================")
	print("  客户端刷怪调度测试")
	print("========================================")

	var passed := 0
	var failed := 0
	var sp: Node = _make_spawner()

	# ── 测试 1：全 30 波的刷怪计划都能在波次计时器归零前出完（留 ≥2s 余量）──
	print("\n[测试1] 全 30 波：末只出生时刻 ≤ 时长 − 2s")
	var bad: Array = []
	for w in range(1, WaveCurves.main_quest_waves() + 1):
		sp.start_wave(w)
		var n: int = sp._enemies_to_spawn
		var dur: float = WaveCurves.wave_duration(w)
		var last: float = sp._spawn_timer.wait_time + (n - 1) * sp.spawn_interval
		if n != WaveCurves.enemy_count(w) or sp.spawn_interval < 0.3 or last > dur - 2.0 + 0.0001:
			bad.append("w%d:n=%d last=%.2f/%.0f" % [w, n, last, dur])
		sp.stop_spawning()
	sp.start_wave(30)
	var iv30: float = sp.spawn_interval
	var last30: float = sp._spawn_timer.wait_time + (sp._enemies_to_spawn - 1) * iv30
	sp.stop_spawning()
	if bad.is_empty():
		print("  ✅ PASS: w30 %d 只、间隔 %.2fs，末只 %.1fs（时长 %ds）" % [
			WaveCurves.enemy_count(30), iv30, last30, int(WaveCurves.wave_duration(30))])
		passed += 1
	else:
		print("  ❌ FAIL: %s" % [", ".join(bad)])
		failed += 1

	# ── 测试 2：计划数量 == 曲线数量；首只延迟 1s；Boss 波首只为 Boss ──
	print("\n[测试2] 计划数量 / 首只延迟 / Boss 标记")
	sp.start_wave(3)
	var ok3: bool = sp._enemies_to_spawn == 12 and is_equal_approx(sp._spawn_timer.wait_time, 1.0) and not sp._boss_pending
	sp.start_wave(30)
	var ok30: bool = sp._enemies_to_spawn == 53 and sp._boss_pending
	sp.start_wave(15)
	var ok15: bool = sp._enemies_to_spawn == 30 and not sp._boss_pending
	sp.stop_spawning()
	if ok3 and ok30 and ok15:
		print("  ✅ PASS: w3=12, w15=30, w30=53（Boss 波），首只延迟 1.0s")
		passed += 1
	else:
		print("  ❌ FAIL: w3=%s w15=%s w30=%s" % [ok3, ok15, ok30])
		failed += 1

	# ── 测试 3：超时回调逐次驱动 → 恰好出 n 只后停（不多不少）──
	print("\n[测试3] 第 3 波：驱动 20 次超时回调")
	var spawned := [0]
	sp.enemy_spawned.connect(func(_e: Node) -> void: spawned[0] += 1)
	sp.start_wave(3)
	sp._spawn_timer.stop()   # 不走真实计时，手动驱动
	for i in 20:
		sp._on_spawn_timer_timeout()
		sp._spawn_timer.stop()
	var n_spawned: int = spawned[0]
	var done: bool = not sp._spawning and sp._enemies_to_spawn == 0
	var n_active: int = sp._active_enemies.size()
	for e in sp._active_enemies:
		e.free()
	sp._active_enemies.clear()
	if n_spawned == 12 and done and n_active == 12:
		print("  ✅ PASS: 出 12 只后停止（活跃 %d）" % n_active)
		passed += 1
	else:
		print("  ❌ FAIL: 出 %d 只（期望 12），spawning=%s，剩余 %d，活跃 %d" % [
			n_spawned, sp._spawning, sp._enemies_to_spawn, n_active])
		failed += 1

	sp.queue_free()

	# ── 测试 4：Boss 召唤物登记到活跃列表（索敌 / 大招 / 击杀奖励 / 清场判定都数它）──
	# 回归：原先 _boss_summon_minions 只 add_child 不登记 → 英雄与大招都打不到、击杀不给钱、永不清除。
	print("\n[测试4] Boss 召唤物：登记 + 击杀接线 + 清场判定")
	var sp2: Node = _make_spawner()
	sp2.start_wave(10)
	sp2._on_spawn_timer_timeout()   # Boss 波首只是 Boss
	sp2._spawn_timer.stop()
	sp2.stop_spawning()
	var active: Array = sp2.active_enemies()
	var boss: Enemy = active[0] as Enemy
	var n_before: int = active.size()
	boss._boss_summon_minions()
	active = sp2.active_enemies()
	var minis: Array = active.slice(n_before)
	var died_wired := true
	var reward_wired := true
	for m in minis:
		var e: Enemy = m as Enemy
		var conns: Array = e.died.get_connections()
		if not conns.any(func(c: Dictionary) -> bool: return c["callable"] == sp2._on_enemy_died):
			died_wired = false
		if not is_equal_approx(e.max_hp, boss.max_hp * 0.02) or not is_equal_approx(e.kill_reward, 3.0):
			reward_wired = false
	var registered: bool = minis.size() == 2 and boss.is_boss
	if registered and died_wired and reward_wired:
		print("  ✅ PASS: 召唤 2 只已登记（活跃 %d → %d），血 = Boss 血 ×2%%，奖励 3 金，死亡接刷怪器" % [
			n_before, active.size()])
		passed += 1
	else:
		print("  ❌ FAIL: 新登记 %d 只（期望 2），died 接线 %s，血/奖励 %s" % [
			minis.size(), died_wired, reward_wired])
		failed += 1

	# 召唤物被打死 → 从活跃列表移除；全部清空（含召唤物）→ 清场信号
	var finished := [false]
	sp2.wave_finished.connect(func() -> void: finished[0] = true)
	(minis[0] as Enemy).take_damage(1.0e12)
	var removed: bool = sp2.active_enemies().find(minis[0]) == -1
	for e in sp2.active_enemies().duplicate():
		(e as Enemy).take_damage(1.0e18)
	if removed and finished[0] and sp2.active_enemies().is_empty():
		print("  ✅ PASS: 召唤物可被击杀并移除；清空后发 wave_finished")
		passed += 1
	else:
		print("  ❌ FAIL: 移除 %s，wave_finished %s，剩余 %d" % [
			removed, finished[0], sp2.active_enemies().size()])
		failed += 1
	for e in sp2.active_enemies().duplicate():
		e.free()
	sp2._active_enemies.clear()
	sp2.queue_free()

	# ── 测试 5：突破守关者死亡走正常结算 ──
	# 回归（2026-12 MCP 实测）：守关者的 died 只接了"解锁里程碑"，没人移出活跃表 → 已释放的实例永久占位，
	# 之后每一波秒杀全场也不判清场（只能等计时器），60 金奖励从未发放。
	print("\n[测试5] 突破守关者：击杀 → 移出活跃表 + 清场信号 + 击杀奖励 + 解锁里程碑")
	var sp3: Node = _make_spawner()
	var gm := StubGM.new()
	gm._spawner = sp3
	gm._hero = Node2D.new()
	gm.add_child(gm._hero)
	gm._build = BuildState.new()
	gm._build.setup(RoguePools.new(RandomNumberGenerator.new()), RandomNumberGenerator.new())
	root.add_child(gm)
	# -s 模式下 class_name 全局在 autoload 注册之前编译，而控制器里直接引用了 SoundManager
	# （全局标识符 BreakthroughController 取到的是编译失败的脚本）→ 运行时按路径加载
	var btc_script: GDScript = load("res://src/systems/breakthrough_controller.gd")
	var btc = btc_script.new()
	btc.setup(gm)
	btc.current_milestone = 5
	btc.challenge()
	var guard: Enemy = sp3.active_enemies()[0] as Enemy
	var spawned_ok: bool = is_instance_valid(guard) and guard.is_boss \
			and is_equal_approx(guard.kill_reward, float(btc_script.KILL_REWARD))
	var paid := [0.0]
	var kills_evt := [0]
	var on_killed := func(e: Node) -> void:
		kills_evt[0] += 1
		paid[0] = (e as Enemy).kill_reward
	# -s 直跑的脚本里解析不到 autoload 标识符，按节点路径取（挂到树上的 autoload）
	var bus: Node = root.get_node("EventBus")
	bus.enemy_killed.connect(on_killed)
	var finished5 := [false]
	sp3.wave_finished.connect(func() -> void: finished5[0] = true)
	guard.take_damage(1.0e18)
	bus.enemy_killed.disconnect(on_killed)
	var cleared_list: bool = sp3.active_enemies().is_empty() and not sp3.is_active()
	if spawned_ok and cleared_list and finished5[0] and kills_evt[0] == 1 \
			and is_equal_approx(paid[0], 60.0) and gm._build.equip_guard_cleared == 5 and not btc.is_guard_alive():
		print("  ✅ PASS: 登记在场（奖励 60）→ 击杀后活跃表清空、发 wave_finished、enemy_killed ×1、里程碑 5 解锁")
		passed += 1
	else:
		print("  ❌ FAIL: 登记 %s，活跃表清空 %s，wave_finished %s，enemy_killed %d（奖励 %.0f），已解锁 %d" % [
			spawned_ok, cleared_list, finished5[0], kills_evt[0], paid[0], gm._build.equip_guard_cleared])
		failed += 1
	if is_instance_valid(guard):
		guard.free()
	gm.queue_free()
	sp3.queue_free()

	# ── 测试 6：超时清波奖励的击杀比例 = 已击杀 /（已击杀 + 场上剩余当前血量）──
	# 模拟端 wave_sim.wave_killed_ratio 同式。2026-12-06 起超时没清完清波奖励按它折算（拖时间不再白拿）。
	print("\n[测试6] 清波奖励击杀比例（wave_killed_ratio）")
	var sp4: Node = _make_spawner()
	sp4.start_wave(4)
	for _i in range(10):                 # 逐次驱动超时回调 → 10 只在场（w4 无分裂怪）
		sp4._spawn_timer.stop()
		sp4._on_spawn_timer_timeout()
	sp4._spawn_timer.stop()
	sp4.stop_spawning()
	var live: Array = sp4.active_enemies().duplicate()
	var killed_hp: float = 0.0
	for i in range(7):                   # 满血击杀 7 只
		var e: Enemy = live[i]
		killed_hp += e.max_hp
		e.take_damage(1.0e18)
	(live[7] as Enemy).take_damage((live[7] as Enemy).max_hp * 0.5)   # 剩下 3 只里 1 只半血
	var remaining_hp: float = (live[7] as Enemy).current_hp + (live[8] as Enemy).max_hp + (live[9] as Enemy).max_hp
	var expected: float = killed_hp / (killed_hp + remaining_hp)
	var ratio: float = sp4.wave_killed_ratio()
	if live.size() == 10 and is_equal_approx(ratio, expected) and ratio < 7.0 / 7.5:
		print("  ✅ PASS: 10 只打死 7 只、1 只半血 → 比例 %.3f = 已击杀 /（已击杀 + 剩余当前血量）" % ratio)
		passed += 1
	else:
		print("  ❌ FAIL: 在场 %d 只，比例 %.3f（期望 %.3f）" % [live.size(), ratio, expected])
		failed += 1
	for e in sp4.active_enemies().duplicate():
		e.free()
	sp4._active_enemies.clear()
	sp4.queue_free()

	# ── 总结 ──
	print("\n========================================")
	print("  结果: %d passed, %d failed" % [passed, failed])
	if failed == 0:
		print("  🎉 全部通过！")
	else:
		print("  ⚠️ 有 %d 个失败" % failed)
	print("========================================")
	quit(1 if failed > 0 else 0)
