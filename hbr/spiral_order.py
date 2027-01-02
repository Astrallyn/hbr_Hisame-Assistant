"""螺旋每趟独立的战斗顺序。保存轴副本，避免运行中随文件变化。"""

from dataclasses import dataclass, field

from .spiral_bosses import BOSSES
from .spiral_cards import catalog

GROUPS = {"opening": "启动轴", "loop": "循环轴", "boss": "BOSS 轴"}


@dataclass
class SpiralOrder:
    enabled: bool = False
    opening: list = field(default_factory=list)
    loop: list = field(default_factory=list)
    boss: list = field(default_factory=list)
    rules: list = field(default_factory=list)
    special: dict = field(default_factory=dict)
    boss_advanced: bool = False
    boss_axes: dict = field(default_factory=dict)

    @property
    def has_mob(self):
        return bool(self.opening or self.loop or any(r.get("kind") == "mob" for r in self.rules))

    def count(self, group):
        return sum(row["count"] for row in getattr(self, group))

    def description(self):
        advanced = (
            f" · BOSS 专用 {len(self.boss_axes)}"
            if self.boss_advanced and self.boss_axes
            else ""
        )
        return (
            " · ".join(f"{name} {self.count(k)} 场" for k, name in GROUPS.items())
            + f" · 切轴 {len(self.rules)} 条"
            + advanced
        )

    def boss_axis_for(self, key):
        """高级设置开启且该 BOSS 已指定轴时返回副本，否则沿用原判断。"""
        if not self.boss_advanced:
            return None
        return self.boss_axes.get(key)

    def validate(self, skills):
        from .axis_store import executable

        if type(self.boss_advanced) is not bool or not isinstance(self.boss_axes, dict):
            raise ValueError("BOSS 轴高级设置格式无效")
        for key, doc in self.boss_axes.items():
            spec = BOSSES.get(key)
            if spec is None:
                raise ValueError("BOSS 轴高级设置中有未知的 BOSS")
            if not isinstance(doc, dict) or bool(doc.get("dual")) != spec["dual"]:
                kind = "双体" if spec["dual"] else "单体"
                raise ValueError(f"{spec['name']} 必须使用{kind}战斗轴")
            executable(doc, skills)
        for key, doc in self.special.items():
            if key not in ("dual", "gold") or bool(doc.get("dual")) != (key == "dual"):
                raise ValueError("请核对双体 BOSS / 黄金跳虫专用轴")
            executable(doc, skills)
        if not self.enabled:
            return
        if not any((self.opening, self.loop, self.boss, self.rules, self.special)):
            raise ValueError("请添加至少一条战斗轴或切轴规则，或关闭战斗顺序。")
        for key, title in {**GROUPS, "rules": "增益卡切轴"}.items():
            for i, row in enumerate(getattr(self, key), 1):
                try:
                    if key == "rules":
                        if (
                            row["kind"] not in ("mob", "boss")
                            or row["card"] not in catalog()
                        ):
                            raise ValueError("战斗类型或增益卡已失效")
                    elif type(row["count"]) is not int or not 1 <= row["count"] <= 9999:
                        raise ValueError("连续场数必须为 1 至 9999")
                    executable(row["axis"], skills)
                    if row["axis"].get("dual"):
                        raise ValueError("双体轴请在双体 BOSS 专用栏选择")
                except (KeyError, TypeError, ValueError) as exc:
                    raise ValueError(f"{title} 第 {i} 项 · {exc}") from exc


class Rotation:
    def __init__(self, order):
        self.order = order
        self.index = {"mob": 0, "boss": 0}

    def next_axis(self, kind, active, log):
        order = self.order
        if not order.enabled:
            return None
        for rule in order.rules:
            if rule["kind"] == kind and rule["card"] in active:
                doc = rule["axis"]
                log(
                    f"增益卡 #{catalog()[rule['card']].number:03} 生效 · 切换至「{doc['name']}」· 原顺序暂停"
                )
                return doc
        n = self.index[kind]
        group = "boss"
        if kind == "mob":
            opening = order.count("opening")
            if n < opening:
                group = "opening"
            else:
                n -= opening
                group = "loop"
        count = order.count(group)
        if not count:
            return None
        pos = n % count
        for row in getattr(order, group):
            if pos < row["count"]:
                self.index[kind] += 1
                log(f"{GROUPS[group]} {n % count + 1}/{count} · {row['axis']['name']}")
                return row["axis"]
            pos -= row["count"]
