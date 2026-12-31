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


def discard_slot(priority, active, incoming):
    """先比较用户等级，末位并列时优先换掉新卡的下位，其次是已被覆盖的卡。"""
    if len(active) != 4 or any(i not in catalog() for i in (*active, incoming)):
        raise ValueError("无法确认新卡或四张已发动卡，请手动处理")
    order = ranks(priority)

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
