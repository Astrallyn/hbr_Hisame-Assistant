"""梦幻螺旋增益卡。配置使用稳定的 API ID，界面展示较短的卡号。"""

from dataclasses import dataclass
from functools import lru_cache
import re
from unicodedata import normalize

from .catalog import ROOT, read_json

CN_ALIASES = {
    25: "根据信念数量提升技能攻击力（最大500%）",
    156: "连击数（特大伤害）持续提升1次[单独发动]",
    157: "连击数（特大伤害）持续提升2次[单独发动]",
}


def folded(text):
    return normalize("NFKC", text).casefold()


@dataclass(frozen=True)
class Card:
    id: int
    number: int
    category: str
    rarity: int
    effect: str
    condition: str
    keywords: str
    single_use: bool = False
    verified_cn: bool = False
    immediate: bool = False

    @property
    def match_threshold(self):
        return 0.79 if self.verified_cn else 0.72

    @classmethod
    def parse(cls, row):
        effect, condition = row["effect_cn"], row["condition_cn"]
        keywords = folded(
            " ".join(
                (
                    effect,
                    CN_ALIASES.get(row["cardIndex"], ""),
                    row.get("reference_cn", ""),
                    condition,
                    row["category_cn"],
                    *row["description"].values(),
                    *row["conditionText"].values(),
                )
            )
        )
        return cls(
            row["id"],
            row["cardIndex"],
            row["category_cn"],
            row["rarity"],
            effect,
            condition,
            keywords,
            row.get("durationBattleCount") == 1 or "immediate" in row.get("tags", ()),
            bool(row.get("cn_evidence")),
            "immediate" in row.get("tags", ()) or any(
                t in effect for t in ("立刻发动", "立即发动")
            ),
        )

    def matches(self, term):
        if term.startswith("#"):
            return term[1:] in (str(self.id), str(self.number), f"{self.number:03}")
        return term in self.keywords


@lru_cache(maxsize=1)
def catalog():
    try:
        rows = read_json(ROOT / "data" / "spiral" / "spiral.json")["buffs"]
        cards = {row["id"]: Card.parse(row) for row in rows}
        if not cards or len(cards) != len(rows):
            raise ValueError("卡库为空或卡片 ID 重复")
        return cards
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError(
            f"无法读取梦幻螺旋卡库 data/spiral/spiral.json，{exc}"
        ) from exc


def search(query="", category=None, rarity=None):
    terms = folded(query).split()
    # 单独输入数字按卡号查找；“SP 10”等组合搜索中的数字属于效果文本。
    if len(terms) == 1 and terms[0].isdecimal():
        terms[0] = "#" + terms[0]
    return [
        card
        for card in catalog().values()
        if (category is None or card.category == category)
        and (rarity is None or card.rarity == rarity)
        and all(card.matches(term) for term in terms)
    ]


def priority_groups(priority):
    """兼容旧设置中的单个 ID，同级卡按一组保存。"""
    return [list(v) if isinstance(v, list) else [v] for v in priority]


def ranks(priority):
    return {
        key: n for n, group in enumerate(priority_groups(priority), 1) for key in group
    }


def validate_priority(priority):
    if not isinstance(priority, list):
        raise ValueError("增益卡优先级需要按顺序保存")
    groups = priority_groups(priority)
    ids = [i for group in groups for i in group]
    if not all(groups) or any(type(i) is not int for i in ids):
        raise ValueError("增益卡优先级需要按顺序保存卡片 ID")
    if len(ids) != len(set(ids)):
        raise ValueError("优先列表中存在重复的增益卡")
    if ids and not set(ids).issubset(catalog()):
        raise ValueError("优先列表中有失效的增益卡，请移除后重新选择")


# 直接加技能攻击力的卡只比较卡面数值。取攻击力之后的百分比，
# 避免把 OD 消耗当加成，也不混入提高增益效果量的卡。
@lru_cache(maxsize=256)
def attack_percent(card):
    _, found, tail = folded(card.effect).partition("技能攻击力")
    if not found or "效果量" in tail:
        return None
    match = re.search(r"(?:\+|最多|最大)(\d+)%", tail)
    return int(match[1]) if match else None


# 其他卡按国服卡号中明确的升级链比较。
UPGRADES = (
    *((i, i + 5) for i in range(1, 6)),
    *((i, i + 3) for i in range(11, 14)),
    (18, 19),
    (69, 70),
    (87, 88),
    (149, 150),
    (156, 157),
    *((i, i + 1) for i in range(160, 192, 2)),
)
LOWER = {v: frozenset(chain[:n]) for chain in UPGRADES for n, v in enumerate(chain)}


def superior(upper, lower):
    cards = catalog()
    a, b = attack_percent(cards[upper]), attack_percent(cards[lower])
    if a is not None and b is not None:
        return a > b
    return cards[lower].number in LOWER.get(cards[upper].number, ())


def preferred_card(priority, available):
    """先按等级，再排除同级中被完全覆盖的卡，其他并列按画面从左到右。"""
    for group in priority_groups(priority):
        choices = [i for i in available if i in group]
        for i in choices:
            if not any(superior(other, i) for other in choices):
                return i
    return None


def is_drop(key):
    card = catalog().get(key)
    return card is not None and card.category in ("有色结晶掉落", "潜能因子掉落")


def boss_swap(priority, active, reserve):
    """返回要发动的储备卡下标及被替换的槽位。未知卡始终保留。"""
    cards = catalog()
    levels = ranks(priority)
    drops = [n for n, key in enumerate(active) if is_drop(key)]
    if not drops:
        return None
    candidates = [
        key for key in reserve
        if key in cards and cards[key].category == "战斗被动"
        and not cards[key].immediate
        and not (key in active and "不可重复" in cards[key].effect)
    ]
    if not candidates:
        return None
    # 只在战斗卡内部比较原有优先级，未设置的卡排在最后。
    chosen = preferred_card(priority, candidates) or candidates[0]
    slot = weaker_crystal_slot(levels, active, chosen)
    if slot is None:
        slot = max(drops, key=lambda i: (levels.get(active[i], len(priority) + 1), i))
    return reserve.index(chosen), slot


@lru_cache(maxsize=256)
def crystal_bonus(key):
    """同一稀有度可有不同增幅，按单色卡的效果文字分档。"""
    card = catalog()[key]
    if card.category != "有色结晶掉落":
        return None
    match = re.search(r"有色结晶\(([红蓝青黄灰紫])\)掉落率(中幅|大幅|特大)提升", folded(card.effect))
    if not match:  # #090 全色卡可独立生效
        return None
    color = "蓝" if match[1] == "青" else match[1]
    return color, ("中幅", "大幅", "特大").index(match[2])


def crystal_delta(incoming, old):
    """仅同色单色卡互斥。返回新卡相对旧卡提升的档数。"""
    new = crystal_bonus(incoming)
    if new:
        current = crystal_bonus(old)
        if current and current[0] == new[0]:
            return new[1] - current[1]
    return None


def weaker_crystal_slot(levels, active, incoming):
    """仅本次满卡替换时让被同色强卡覆盖的槽位让位，不改用户优先列表。"""
    if incoming not in levels or len(active) != 4 or any(k not in catalog() for k in active):
        return None
    weaker = [
        slot for slot, old in enumerate(active)
        if any((crystal_delta(other, old) or 0) > 0 for other in active)
    ]
    # 多组同色卡同时重复时，先弃原优先级较低的弱卡。
    return max(weaker, key=lambda i: (levels.get(active[i], len(levels) + 1), i), default=None)


def discard_slot(priority, active, incoming):
    """满卡先核对同色结晶，其余按优先级和上、下位关系选择。"""
    if len(active) != 4 or any(i not in catalog() for i in (*active, incoming)):
        raise ValueError("无法确认新卡或四张已发动卡，请手动处理")
    order = ranks(priority)
    same_color = [
        (delta, slot) for slot, old in enumerate(active)
        if (delta := crystal_delta(incoming, old)) is not None
    ]
    if same_color:
        # 已有同档或更强卡时不能用新卡挤掉其他卡。只为优先列表中的新卡升级。
        if incoming not in order or min(same_color)[0] <= 0:
            return None
        return max(same_color)[1]

    covered = weaker_crystal_slot(order, active, incoming)
    if covered is not None:
        return covered

    def rank(i):
        return order.get(i, len(priority) + 1)

    def score(slot):
        old = active[slot]
        return (
            rank(old),
            superior(incoming, old),
            any(superior(i, old) for i in active),
            slot,
        )

    worst = max(range(4), key=score)
    if attack_percent(catalog()[active[worst]]) is not None:
        # 同等替换条件下，先腾出加成最小的攻击力卡位。
        tied = [i for i in range(4) if score(i)[:-1] == score(worst)[:-1]
                and attack_percent(catalog()[active[i]]) is not None]
        worst = min(tied, key=lambda i: (attack_percent(catalog()[active[i]]), -i))
    old = active[worst]
    if rank(incoming) < rank(old) or (
        rank(incoming) == rank(old) and superior(incoming, old)
    ):
        return worst
    return None


def reserve_discard_slot(priority, reserve, incoming):
    """储备已满时，仅当新卡强于最弱储备卡才返回要弃置的储备卡下标。"""
    if len(reserve) != 4 or any(i not in catalog() for i in (*reserve, incoming)):
        raise ValueError("无法确认新卡或四张储备卡，请手动处理")
    order = ranks(priority)
    missing_rank = len(order) + 1

    def rank(key):
        return order.get(key, missing_rank)

    worst_rank = max(rank(key) for key in reserve)
    incoming_rank = rank(incoming)
    if incoming_rank > worst_rank:
        return None
    slots = [
        slot for slot, old in enumerate(reserve)
        if rank(old) == worst_rank
    ]
    if incoming_rank == worst_rank:
        slots = [slot for slot in slots if superior(incoming, reserve[slot])]
        if not slots:
            return None
    # 同级储备卡中优先弃置已被另一张储备卡覆盖的下位卡，其余取最右侧。
    return max(
        slots,
        key=lambda slot: (
            any(
                other != slot and superior(reserve[other], reserve[slot])
                for other in range(4)
            ),
            slot,
        ),
    )
