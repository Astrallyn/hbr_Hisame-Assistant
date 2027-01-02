"""梦幻螺旋潜能库的数据入口、排序与筛选。"""

from functools import lru_cache
from unicodedata import normalize

from .catalog import ROOT, read_json

RANKS = ("SSR", "SR", "R")
_RANK_ORDER = {rank: index for index, rank in enumerate(RANKS)}


def folded(text):
    return normalize("NFKC", text).casefold()


@lru_cache(maxsize=1)
def _source():
    data = read_json(ROOT / "data" / "spiral" / "spiral.json")
    rows = data.get("latent")
    if not isinstance(rows, list) or not rows:
        raise ValueError("潜能库为空或格式错误")
    fallback = data.get("cn", {}).get("latent_fallback_ids", [])
    if not isinstance(fallback, list):
        raise ValueError("潜能参考列表格式错误")
    return tuple(rows), frozenset(fallback)


@lru_cache(maxsize=1)
def abilities():
    return {row["id"]: row for row in _source()[0]}


@lru_cache(maxsize=1)
def fallback_ids():
    return _source()[1]


def search(query="", rank=None, unique=None):
    terms = folded(query).split()
    rows = []
    for row in abilities().values():
        if rank is not None and row.get("rank") != rank:
            continue
        if unique is not None and row.get("unique") is not unique:
            continue
        text = folded(
            " ".join(
                (
                    row.get("name", ""),
                    row.get("effect_cn", ""),
                    row.get("character_cn") or "",
                    row.get("rank", ""),
                    "专属" if row.get("unique") else "通用",
                )
            )
        )
        if all(term in text for term in terms):
            rows.append(row)
    return sorted(
        rows,
        key=lambda row: (_RANK_ORDER.get(row.get("rank"), len(RANKS)), row["id"]),
    )
