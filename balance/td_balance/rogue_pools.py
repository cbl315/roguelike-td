"""抽取池 — 羁绊 3 选 1，套系加权 + 重投/锁定 (GDD §4.3 / §6.1)。

设计：
  - draw_bond_offers   生成 3 个羁绊选项（体系羁绊 4 份 / 种子 2 份 / 通用 1 份加权，阶梯抽取；
                       不按稀有度加权——稀有度只是评价档）
  - 重投：新 3 个选项，成本递增（见 economy.reroll_cost）
  - 锁定：B-2 留接口（locked_ids 不随重投消失）

技能不走抽取（skills.yaml 只是体系入口的说明文案；客户端种子里没有"起点技能"加成），
故本模块不生成技能选项。体系靠抽到种子卡解锁（开局无体系）。

复用 rng（weighted_choice/sample）+ loader（skills/bonds/equipment）。
词条只有一个池：equipment.yaml 的装备里程碑词条（2026-12-06 删除了遗留的 affixes.yaml——
技能词条池，客户端早已不读，模拟端却还在按它建模护盾/反伤/变身/追击这些客户端没有的机制）。

返回的"选项"是纯数据（id/name/rarity/kind），不含战斗效果——B-2 只验证抽取分布。
"""
from __future__ import annotations

from dataclasses import dataclass

from .loader import (
    load_bonds, load_equipment, load_equipment_affixes, load_paths, load_sets, load_skills,
)
from .rng import RNG
from .schemas import EquipAffixDef

# 升境门槛：当前境界集齐这么多张即可吞噬升境（境界不足则全要）。与客户端 RoguePools.REALM_REQUIRED 同值。
# 2026-12-06：四体系每境界的羁绊张数不同（遮天 5–6、斗破 3–4、宠魅 3–4、星辰变 3），「集齐全部」
# 让同样的金币升境速度差一倍；统一成 3 张后升境所需抽数一致，多出来的卡是可选加成（升境后仍可抽到）。
REALM_REQUIRED = 3

# 抽取的"选项"种类
KIND_BOND = "bond"

# 「传说」档：词条 legendary_draw_chance_mult（诅咒「厄运契约」收益半边）的加权对象，与客户端一致
LEGENDARY_RARITIES = ("UR", "EX")


@dataclass
class Offer:
    """一个抽取选项。"""
    kind: str
    id: str
    name: str
    rarity: str            # N/SR/SSR/UR/EX


class RoguePools:
    """抽取池管理器。一次性加载内容数据，多次抽取复用。"""

    def __init__(self, rng: RNG) -> None:
        self.rng = rng
        self.skills = load_skills()
        self.equip_affixes = load_equipment_affixes()  # 装备里程碑 3 选 1 池 = 客户端 equipment.json 同池
        self.equipment = load_equipment()              # 升级曲线 / 里程碑 / 保底正面（客户端 RoguePools 同源）
        self.bonds = load_bonds()
        self.paths = load_paths()          # 修炼路径（境界树）
        # 羁绊 id → 所属套系/路径
        self._bond_to_set = {b.id: b.set for b in self.bonds}
        # 全部羁绊 id（含 generic）用于抽取池
        self._all_bond_ids = [b.id for b in self.bonds]
        # 路径 id → 该路径所有境界的羁绊 id 并集
        self._path_bond_ids: dict[str, list[str]] = {}
        for p in self.paths:
            ids: list[str] = []
            for r in p.realms:
                ids.extend(r.bonds)
            self._path_bond_ids[p.id] = ids
        # 种子羁绊查找表：seed_path → BondDef
        self._seeds: dict[str, "BondDef"] = {b.seed_path: b for b in self.bonds if b.is_seed}

    def get_seed(self, bond_id: str):
        """如果 bond_id 是种子，返回对应的 BondDef，否则 None。"""
        for b in self.bonds:
            if b.id == bond_id and b.is_seed:
                return b
        return None

    # ── 装备（equipment.yaml；与客户端 RoguePools 同口径）──

    def equip_upgrade_cost(self, level: int) -> float:
        return float(self.equipment["upgrade_curve"]["cost_base"]) + \
            float(self.equipment["upgrade_curve"]["cost_per_level"]) * level

    def equip_max_level(self) -> int:
        return int(self.equipment["upgrade_curve"]["max_level"])

    def equip_level_reward(self, level: int) -> dict:
        """该级的固定收入奖励（只保留 effect 键；level/milestone 等元字段滤掉）。"""
        incomes = self.equipment["upgrade_curve"].get("per_level_income", [])
        if level < 1 or level > len(incomes):
            return {}
        row = incomes[level - 1]
        return {k: v for k, v in row.items()
                if k not in ("level", "milestone", "milestone_guaranteed_positive")}

    def is_milestone_level(self, level: int) -> bool:
        return level in {int(m) for m in self.equipment["milestones"]}

    def is_guaranteed_positive(self, level: int) -> bool:
        return level >= int(self.equipment["milestone_guarantee_positive_at"])

    def draw_bond_offers(
        self,
        n: int = 3,
        path_realm: dict | None = None,
        owned_bond_ids: list[str] | None = None,
        prefer_ids: list[str] | None = None,
        legendary_mult: float = 0.0,
    ) -> list[Offer]:
        """生成 n 个羁绊选项（严格阶梯抽取）。

        阶梯规则（GDD §6.1，2026-12-06 修订；与客户端 rogue_pools.gd 同式）：
          - 开局无体系：只能抽 4 张种子 + 各系初级符文；抽到种子才解锁体系。
          - 已解锁体系：当前境界及之前境界里还没拿到的羁绊（升境只要 REALM_REQUIRED 张，
            多出来的卡是可选加成，升境后仍可抽到）。
          - 已拥有的羁绊不重复出现（owned_bond_ids 排除）。
          - 吞噬升境后 path_realm[id] +1，自动解锁下一境界。

        path_realm: {path_id: 当前境界索引}；None / 空 = 未解锁任何体系。
        owned_bond_ids: 玩家已拥有的羁绊 id（不重复抽）。
        prefer_ids: 兼容旧接口——若提供，作为加权偏好叠加在合法池上（不再绕过阶梯限制）。
        legendary_mult: 词条「厄运契约」——UR/EX 卡权重 ×(1+m)。
        """
        offers: list[Offer] = []
        bond_map = {b.id: b for b in self.bonds}
        owned = set(owned_bond_ids or [])

        # 构建合法池 = generic（按符文境界阶梯）+ 种子 + 已选体系当前境界的羁绊
        pr = path_realm or {}
        # 符文三系（战魂/奥术/灵契）各自按境界解锁：
        # 初级恒可抽；某系吞噬完初级(=realm≥1) → 该系中级可抽（当前境+0，无预览——
        # 严格"吞噬完初级才解锁后面"）；其余两系不受影响
        legal: list[str] = []
        generic_ids = {b.id for b in self.bonds if b.set == "generic"}
        for gp in self.paths:
            if not gp.id.startswith("generic_"):
                continue
            gr = pr.get(gp.id, 0)
            for ri, realm in enumerate(gp.realms):
                if ri == 0 or ri <= gr:   # 初级恒开；高级需吞噬推进
                    legal.extend(realm.bonds)
        legal = [bid for bid in legal if bid in generic_ids]
        # 种子卡：始终可见（不管选没选体系），但已选的不重复出现
        for b in self.bonds:
            if b.set == "seed" and b.seed_path not in pr:
                legal.append(b.id)
        # 已解锁体系：当前境界 + 之前境界里还没拿到的（升境只要 3 张，多出来的是可选加成）
        for p in self.paths:
            if p.id not in pr:
                continue
            idx = pr[p.id]
            for ri in range(min(idx + 1, len(p.realms))):
                legal.extend(p.realms[ri].bonds)
        # 去重 + 排除已拥有
        legal = [bid for bid in dict.fromkeys(legal) if bid not in owned and bid in bond_map]

        # 无可抽羁绊时（当前境界全凑齐但未突破）→ 只剩 generic 兜底
        pool = legal or [b.id for b in self.bonds if b.set == "generic" and b.id not in owned]
        if not pool:
            # 极端：generic 也全拥有了且当前境界全凑齐——返回空（玩家应去突破）
            return []

        # 加权池：体系羁绊权重高，generic 权重低（避免 generic 淹没体系羁绊）
        # 词条「厄运契约」：UR/EX 卡权重 ×(1 + legendary_mult)（与客户端同权重规则）
        weighted: list[tuple[str, float]] = []
        for bid in pool:
            bset = self._bond_to_set.get(bid, "")
            weight = 1.0  # generic 默认 1 份
            if bset not in ("generic", "seed", ""):
                weight = 4.0  # 体系羁绊 4 份（提高出现率）
            elif bset == "seed":
                weight = 2.0  # 种子 2 份
            if legendary_mult > 0.0 and bond_map[bid].rarity in LEGENDARY_RARITIES:
                weight *= 1.0 + legendary_mult
            weighted.append((bid, weight))
        # prefer_ids 额外加权（当前境界需要的羁绊再 ×3 → 合计 ×4）
        if prefer_ids:
            prefer_set = set(prefer_ids) & set(pool)
            weighted = [(bid, w * 4.0 if bid in prefer_set else w) for bid, w in weighted]

        picked: set[str] = set()
        # 实际可选项数 = min(n, 可选池去重后的大小)——与客户端一致
        for _ in range(min(n, len(pool))):
            bid = ""
            # 去重：已抽到的不重复
            tries = 0
            while tries < 8:
                bid = self.rng.weighted_choice([b for b, _ in weighted], [w for _, w in weighted])
                if bid not in picked:
                    break
                tries += 1
            picked.add(bid)
            b = bond_map[bid]
            offers.append(Offer(KIND_BOND, b.id, b.name, b.rarity))
        return offers

    # ── 装备里程碑词条 3 选 1（与客户端 RoguePools.draw_milestone_affix_options 同规则）──

    def draw_milestone_affix_options(self, guaranteed_positive: bool = False,
                                     n: int = 3) -> list[EquipAffixDef]:
        """每个候选 70% 正面 / 30% 诅咒（保底正面时全正面），池内去重（最多重试 10 次）。"""
        positives = [a for a in self.equip_affixes if a.polarity != "curse"]
        curses = [a for a in self.equip_affixes if a.polarity == "curse"]
        options: list[EquipAffixDef] = []
        picked: set[str] = set()
        for _ in range(n):
            use_positive = guaranteed_positive or self.rng.float() < 0.7
            pool = positives if use_positive else curses
            if not pool:
                pool = self.equip_affixes
            chosen = pool[self.rng.int(0, len(pool) - 1)]
            tries = 0
            while chosen.id in picked and tries < 10:
                chosen = pool[self.rng.int(0, len(pool) - 1)]
                tries += 1
            picked.add(chosen.id)
            options.append(chosen)
        return options

    def reroll(self, offers: list[Offer], draw_fn, locked_idx: set[int] | None = None) -> list[Offer]:
        """重投：保留 locked 的，其余重新生成。

        draw_fn: draw_bond_offers 的无参绑定。
        B-2: locked 留接口，默认不锁（重投全部）。
        """
        if not locked_idx:
            return draw_fn()
        new = draw_fn()
        # 把锁定的旧选项保留到对应位置（简化：锁定的放前面）
        kept = [offers[i] for i in sorted(locked_idx) if i < len(offers)]
        return kept + new[len(kept):]

    # ── 羁绊境界吞噬（scalable sink，GDD §6.1）──

    def current_realm_bonds(self, path_id: str, realm_idx: int) -> list[str]:
        """返回某路径某境界需要的羁绊 id 列表。越界返回空（已修满）。"""
        for p in self.paths:
            if p.id == path_id:
                if realm_idx < len(p.realms):
                    return list(p.realms[realm_idx].bonds)
                return []
        return []

    def realm_requirement(self, realm_size: int) -> int:
        """当前境界升境需要的张数 = min(REALM_REQUIRED, 该境界的张数)。"""
        return min(REALM_REQUIRED, realm_size)

    def bond_realm(self, bond_id: str) -> tuple[str, int] | None:
        """卡所在体系的境界 (path_id, realm_idx)；不在任何体系的境界里返回 None。"""
        for p in self.paths:
            if p.id.startswith("generic_"):
                continue
            for ri, realm in enumerate(p.realms):
                if bond_id in realm.bonds:
                    return (p.id, ri)
        return None

    def cleared_realm_of(self, bond_id: str, path_realm: dict) -> bool:
        """「补票卡」：卡所在体系已升过它所在的境界（升境只要 REALM_REQUIRED 张，当时没拿到）。
        拿到后直接进已吞噬池——永久生效、不占羁绊池位（客户端 BuildState.take_bond_offer 同式）。"""
        where = self.bond_realm(bond_id)
        return where is not None and path_realm.get(where[0], 0) > where[1]

    def find_devourable(self, bond_pool: list[str], path_realm: dict) -> tuple[str, int, list[str]] | None:
        """找一条可晋升的修炼路径：当前境界已持有的羁绊达到 realm_requirement 张。

        path_realm: {path_id: 当前境界索引}
        返回 (path_id, realm_idx, 池中属于该境界的那几张) 或 None——吞噬只消耗返回的这几张；
        境界里没拿到的卡留在抽取池里（可选加成，之后拿到直接永久生效）。
        """
        pool_set = set(bond_pool)
        for p in self.paths:
            idx = path_realm.get(p.id, 0)
            if idx >= len(p.realms):
                continue  # 已修满
            realm_bonds = p.realms[idx].bonds
            if not realm_bonds:
                continue
            owned_here = [b for b in realm_bonds if b in pool_set]
            if len(owned_here) >= self.realm_requirement(len(realm_bonds)):
                return (p.id, idx, owned_here)
        return None

    def devour(self, bond_pool: list[str], needed: list[str]) -> list[str]:
        """吞噬：从池中移除当前境界所需的羁绊（每种移除 1 个）。返回被移除的 id。"""
        removed: list[str] = []
        for bid in needed:
            if bid in bond_pool:
                bond_pool.remove(bid)
                removed.append(bid)
        return removed
