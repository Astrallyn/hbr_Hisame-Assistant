"""按本趟的发动提示和四张已发动卡校准。相同简称不同强度时不猜卡号。"""

from .spiral_cards import catalog
from .vision import canonical


def known_title(title):
    # 只使用能唯一定位的简称。技能攻击力提升等同名多档的卡要读效果页。
    names = {
        "暴击率暴击伤害大幅提升": 70,
        "根据信念数量提升技能攻击力": 25,
        "影分身2次": 155,
    }
    for n, suffix in enumerate(
        (
            "火",
            "冰",
            "雷",
            "光",
            "暗",
            "31a",
            "31b",
            "31c",
            "31d",
            "31e",
            "31f",
            "30g",
            "31x",
        ),
        73,
    ):
        names["每回合sp+4" + suffix] = n
    if not title:
        return None
    number = names.get(title)
    return next(
        (
            i
            for i, c in catalog().items()
            if c.number == number or canonical(c.effect) == title
        ),
        None,
    )


class ActiveCards:
    def __init__(self):
        self.entries = []
        self.pending = None
        self.last_banner = None
        self.previous = None
        self.inventory_verified = False

    def from_inventory(self, keys, titles):
        """换卡后以列表效果为准。恢复跑图时左侧卡名会暂时隐藏。"""
        self.entries = [(k, t) for k, t in zip(keys, titles) if k or t]
        self.previous = self.pending = self.last_banner = None
        self.inventory_verified = True

    @property
    def full(self):
        # 左侧四行可能含同名卡或无法辨别档位的卡，不能按 ID 去重计数。
        return len(self.entries) == 4 or len(self.previous or ()) == 4

    @property
    def ids(self):
        return {i for i, _ in self.entries if i is not None}

    def after_battle(self):
        self.inventory_verified = False
        self.entries = [
            (i, t) for i, t in self.entries if i is None or not catalog()[i].single_use
        ]
        self.previous = None

    def activate(self, key, title, slot):
        if slot is not None and slot < len(self.entries):
            self.entries.pop(slot)
        if key is not None and catalog()[key].immediate:
            return
        if len(self.entries) >= 4:
            # 没有看到弃置动作时，不能继续用可能已被换掉的旧卡触发规则。
            self.entries.clear()
        self.entries.append((key, title))

    def observe(self, scene, pickup):
        if self.inventory_verified and scene.kind == "field":
            return
        if scene.kind in ("cards", "confirm", "replace", "reserve_replace", "banner"):
            self.inventory_verified = False
        if scene.kind == "replace" and None not in scene.cards:
            self.entries = list(zip(scene.cards, scene.titles or ("",) * 4))
        if scene.kind == "confirm" and scene.cards[0]:
            self.pending = (scene.cards[0], scene.titles[0] if scene.titles else "")
        if scene.kind == "banner":
            if scene == self.last_banner:
                return
            self.last_banner = scene
            if scene.activated:
                title = scene.titles[0]
                key = pickup.selected if pickup.activation_requested else None
                if not key and self.pending and self.pending[1] == title:
                    key = self.pending[0]
                self.activate(key or known_title(title), title, pickup.replaced_slot)
            self.pending = None
            self.previous = None
            return
        if scene.kind != "field":
            if scene.kind == "cards":
                self.pending = None
                self.last_banner = None
            return
        titles = tuple(t for t in scene.titles if t)
        # 动画过短未捕获横幅时，必须在跑图界面看到对应名字才接受。
        if self.pending and self.pending[1] in titles and pickup.activation_requested:
            self.activate(*self.pending, pickup.replaced_slot)
        self.pending = None
        self.last_banner = None
        if titles == self.previous:
            remaining = self.entries.copy()
            refreshed = []
            for title in titles:
                old = next((pair for pair in remaining if pair[1] == title), None)
                if old:
                    refreshed.append(old)
                    remaining.remove(old)
                else:
                    refreshed.append((known_title(title), title))
            self.entries = refreshed
        self.previous = titles
