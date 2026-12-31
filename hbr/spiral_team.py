"""梦幻螺旋的编队、潜能与流程接口。槽位始终按初始编队编号。"""

from dataclasses import dataclass, field
from functools import lru_cache

from .catalog import ROOT, read_json
from .settings import SPIRAL_BATTLES


@dataclass(frozen=True)
class SpiralFight:
    kind: str
    active_cards: tuple[int, ...] = ()

    @property
    def label(self):
        return "梦幻螺旋 · " + SPIRAL_BATTLES[self.kind]


@dataclass(frozen=True)
class ReadTraits:
    label: str = "梦幻螺旋 · 读取本次获得的潜能特性"


@lru_cache(maxsize=1)
def abilities():
    rows = read_json(ROOT / "data" / "spiral" / "spiral.json")["latent"]
    return {row["id"]: row for row in rows}


def roster(names):
    if (
        not isinstance(names, (list, tuple))
        or len(names) != 6
        or not all(isinstance(name, str) and name.strip() for name in names)
    ):
        raise ValueError("未能完整识别六位角色，原编队保持不变")
    return tuple(name.strip() for name in names)


@dataclass
class SpiralTeam:
    title: str
    members: tuple[str, ...]
    # 每轮、初始编队位置、潜能 ID。重复截图不会重复计入。
    gains: dict[tuple[int, int, int], None] = field(default_factory=dict, init=False)

    repeats: list[tuple[int, int, int]] = field(default_factory=list, init=False)

    def __post_init__(self):
        self.members = roster(self.members)

    def record(self, index, pairs):
        if type(index) is not int or index < 1:
            raise ValueError("无效的梦幻螺旋轮次")
        batch = {}
        for slot, ability_id in pairs:
            if type(slot) is not int or not 1 <= slot <= 6:
                raise ValueError("潜能特性需要对应初始编队的 1–6 号位")
            if type(ability_id) is not int or ability_id not in abilities():
                raise ValueError(f"未收录的潜能特性 ID · {ability_id}")
            key = (index, slot, ability_id)
            if not abilities()[ability_id]["unique"] and any(
                (pos, aid) == (slot, ability_id) for _, pos, aid in self.gains
            ):
                continue
            if key not in self.gains:
                batch[key] = None
        self.gains.update(batch)
        return tuple(batch)

    def by_member(self, slot):
        rows = [(index, abilities()[aid]) for index, pos, aid in self.gains if pos == slot]
        for index, pos, aid in self.repeats:
            if pos == slot:
                row = abilities()[aid]
                rows.append((index, dict(row, name=row["name"] + "（重复获得）")))
        return sorted(rows, key=lambda pair: pair[0])
