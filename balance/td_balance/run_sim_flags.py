"""run_sim_flags.py — run_sim 特征开关（报告脚本消融对比用）。"""
from __future__ import annotations

ENABLE_DEBUFF: bool = True   # Boss Debuff 建模（波 10/20/30 抽 3）
ENABLE_ULT: bool = True      # 大招建模（清屏 AOE ×8，随波次充能 20→35s）
# 诊断：每波再跑一遍"同一构筑、不放招"的对照，量大招对清波时间的贡献（GDD §11 验收）。模拟耗时约 ×2
DIAG_ULT_REFERENCE: bool = False
# 模拟器里的英雄走不走位：True = 按「会躲的玩家」走位（wave_sim.Hero.kite）——默认。实机是房间生存，玩家会躲；
# 站桩不躲没人打得过第 5–8 波。这两种打法都在 Godot MCP 上和客户端对过数（GDD §14.18）。
# False = 站桩，掉血上限的对照。
HERO_KITE: bool = True
