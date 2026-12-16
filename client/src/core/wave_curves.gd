## wave_curves.gd — 敌人曲线（移植自 balance/td_balance/curves.py）
## 从 data/waves.json 读曲线参数，算每波的 hp/count/duration。
## SSOT 是 balance/data/waves.yaml（Python），这里只读导出的 JSON。
extends RefCounted
class_name WaveCurves

const _DATA_PATH := "res://data/waves.json"

# 缓存曲线参数（懒加载）
static var _params: Dictionary = {}

## 当前波数（由 spawner/game_manager 写入，供 enemy 等 setData 驱动用）
static var _current_wave: int = 1


static func _ensure_loaded() -> void:
	if not _params.is_empty():
		return
	var f := FileAccess.open(_DATA_PATH, FileAccess.READ)
	if f == null:
		push_error("wave_curves: 无法读取 %s" % _DATA_PATH)
		return
	var parsed: Variant = JSON.parse_string(f.get_as_text())
	f.close()
	if parsed is Dictionary:
		_params = parsed


## 单怪血量 = base × growth^(wave-1) × 后段倍率（逐波放大 + 逐波表）
static func enemy_hp(wave: int) -> float:
	_ensure_loaded()
	var hp: Dictionary = _params.get("enemy_hp", {})
	return float(hp.get("base", 100.0)) * pow(float(hp.get("growth", 1.05)), wave - 1) * late_hp_multiplier(wave)


## 后段对 base × growth^(wave-1) 的额外倍率（与 Python curves.late_hp_mult 同式，参数见 waves.json 的 enemy_hp.late）。
## 相邻两波的血量系数：
##   wave ≤ from_wave        → growth
##   from_wave < wave ≤ peak → growth × accel^(wave − from_wave)   逐波放大（追玩家的滚雪球）
##   wave > peak             → growth_table[wave]                  逐波表（后 10 波，2026-12-06 重做）
## 表里缺的波按 growth 兜底；没有 late 段 = 1.0（纯指数）。
static func late_hp_multiplier(wave: int) -> float:
	var hp: Dictionary = _params.get("enemy_hp", {})
	var late: Dictionary = hp.get("late", {})
	if late.is_empty():
		return 1.0
	var from_wave: int = int(late.get("from_wave", 0))
	if wave <= from_wave:
		return 1.0
	var accel: float = float(late.get("accel", 1.0))
	var peak: int = int(late.get("peak_wave", 0))
	var has_peak: bool = peak > from_wave
	var k: int = mini(wave, peak) if has_peak else wave
	var m: int = k - from_wave
	var mult: float = pow(accel, float(m * (m + 1)) / 2.0) if m > 0 else 1.0
	if has_peak and wave > peak:
		var growth: float = float(hp.get("growth", 1.05))
		var table: Dictionary = late.get("growth_table", {})
		for w in range(peak + 1, wave + 1):   # JSON 的键是字符串
			mult *= float(table.get(str(w), growth)) / growth
	return mult


## 这一波敌人伤害的额外倍率（waves.json 的 enemy_damage：前 20 波 early.mult，其后 late.mult_table；与 Python curves.enemy_damage_mult 同式）。
## 贴身伤害 (30 + 5×波次) / 精英 / Boss 再乘它；远程吐弹、Boss 弹幕、召唤物都按贴身伤害折算。表里没有的波 = 1.0。
## 2026-12-14 之前没有这张表：后期减伤 68%、一下贴身只占最大生命 0.9%，会躲的玩家在后 10 波死不了。
static func enemy_damage_mult(wave: int) -> float:
	_ensure_loaded()
	var ed: Dictionary = _params.get("enemy_damage", {})
	var early: Dictionary = ed.get("early", {})
	if wave <= int(early.get("until_wave", 0)):
		return float(early.get("mult", 1.0))
	var late: Dictionary = ed.get("late", {})
	return float((late.get("mult_table", {}) as Dictionary).get(str(wave), 1.0))   # JSON 的键是字符串


## 怪物数量 = round(base + per_wave × wave)
## 取整对齐 Python（SSOT 端 curves.enemy_count 用的 round 是"半数取偶"）：per_wave=1.5 时奇数波
## 恰为 .5，roundi 的"半数进位"会多刷 1 只（w3/7/11/15/19/23/27），与模拟/GDD §3.3 对不上。
static func enemy_count(wave: int) -> int:
	_ensure_loaded()
	var c: Dictionary = _params.get("enemy_count", {})
	return _round_half_even(float(c.get("base", 8)) + float(c.get("per_wave", 1.5)) * wave)


## Python round() 同款：半数取偶。per_wave 取 0.5 的倍数时 .5 可精确判定
static func _round_half_even(x: float) -> int:
	var f := floorf(x)
	var r := x - f
	if r < 0.5:
		return int(f)
	if r > 0.5:
		return int(f) + 1
	return int(f) if int(f) % 2 == 0 else int(f) + 1


## 该波时长（秒）= base + per_wave × wave
static func wave_duration(wave: int) -> float:
	_ensure_loaded()
	var d: Dictionary = _params.get("wave_duration", {})
	return float(d.get("base_seconds", 25)) + float(d.get("per_wave_seconds", 1)) * wave


## 该波总血量 = enemy_hp × enemy_count
static func wave_total_hp(wave: int) -> float:
	return enemy_hp(wave) * enemy_count(wave)


## 该波所需 DPS = 总血量 / 时长
static func required_dps(wave: int) -> float:
	## 通关该波所需 DPS = 波总血量 / 时长（与 Python curves.required_dps 同式）
	return wave_total_hp(wave) / maxf(wave_duration(wave), 1.0)


static func is_boss_wave(wave: int) -> bool:
	_ensure_loaded()
	var n: int = int(_params.get("boss", {}).get("every_n_waves", 10))
	return n > 0 and wave % n == 0


## 是否精英波（非 Boss）
static func is_elite_wave(wave: int) -> bool:
	_ensure_loaded()
	var n: int = int(_params.get("elite", {}).get("every_n_waves", 5))
	return n > 0 and wave % n == 0 and not is_boss_wave(wave)


## 主线波数（30）
static func main_quest_waves() -> int:
	_ensure_loaded()
	return int(_params.get("main_quest", {}).get("waves", 30))


## Boss 在该波总血量中的占比（仅 UI 血条分配用）
static func boss_share() -> float:
	_ensure_loaded()
	return float(_params.get("boss", {}).get("total_hp_share", 0.4))
