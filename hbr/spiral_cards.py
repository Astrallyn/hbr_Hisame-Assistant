"""梦幻螺旋增益卡。配置使用稳定的 API ID，界面展示较短的卡号。"""

from dataclasses import dataclass
from functools import lru_cache
from unicodedata import normalize

from .catalog import ROOT, read_json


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

    @classmethod
    def parse(cls, row):
        effect, condition = row["effect_cn"], row["condition_cn"]
        keywords = folded(
            " ".join(
                (
                    effect,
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


def validate_priority(ids):
    if not isinstance(ids, list) or any(type(i) is not int for i in ids):
        raise ValueError("增益卡优先级需要按顺序保存卡片 ID")
    if len(ids) != len(set(ids)):
        raise ValueError("优先列表中存在重复的增益卡")
    if ids and not set(ids).issubset(catalog()):
        raise ValueError("优先列表中有失效的增益卡，请移除后重新选择")


def preferred_card(priority, available):
    """从本次可选 ID 中返回优先级最高者，未命中时由后续探索流程处理。"""
    choices = set(available)
    return next((i for i in priority if i in choices), None)
