"""自定义路线按列表逐局执行，常规路线按每局总场数结算。"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Leg:
    before: int = 15
    boss: bool = True
    after: int = 4
    multiplier: str = "1"

    @property
    def total(self):
        return self.before + int(self.boss) + self.after

    def path(self):
        path = f"{self.before} 小怪"
        if self.boss:
            path += f" → BOSS → {self.after} 小怪"
        return path

    def missing(self, floor, done):
        target = {54: self.before, 59: self.total}.get(floor, 0)
        return max(0, target - done)

    def check_entry(self, floor, done):
        """有额外楼层限制的路线可在进入时核对累计场数。"""

    def describe(self):
        return f"{self.path()} · ×{self.multiplier}"

    def validate(self):
        if (
            type(self.boss) is not bool
            or type(self.before) is not int
            or type(self.after) is not int
            or min(self.before, self.after) < 0
        ):
            raise ValueError("小怪场数须为非负整数")
        if not self.boss and self.after:
            raise ValueError("不打 BOSS 时不能安排后续小怪")
        if not 1 <= self.total <= 99:
            raise ValueError("每局须安排 1–99 场，含 BOSS")
        if self.multiplier not in ("1", "2", "3", "4", "5", "max"):
            raise ValueError("请选择 1–5 倍或 max")


@dataclass
class Route:
    enabled: bool = False
    repeats: int = 1
    infinite: bool = False
    legs: list[Leg] = field(default_factory=lambda: [Leg()])
    battles: int = 20

    @classmethod
    def load(cls, data):
        data = dict(data)
        if "legs" in data:
            data["legs"] = [Leg(**row) for row in data["legs"]]
        return cls(**data)

    def validate(self):
        if type(self.enabled) is not bool or type(self.infinite) is not bool:
            raise ValueError("请检查路线循环方式")
        if type(self.repeats) is not int or not 1 <= self.repeats <= 9999:
            raise ValueError("常规循环局数须为 1–9999")
        if type(self.battles) is not int or not 1 <= self.battles <= 99:
            raise ValueError("常规每局须安排 1–99 场，含 BOSS")
        if self.enabled and not self.legs:
            raise ValueError("请至少添加一局路线")
        for i, leg in enumerate(self.legs, 1):
            try:
                leg.validate()
            except ValueError as exc:
                raise ValueError(f"第 {i} 局 · {exc}") from exc

    @property
    def count(self):
        if self.enabled:
            return len(self.legs)
        return None if self.infinite else self.repeats

    def description(self):
        if not self.enabled:
            cycles = "无限循环" if self.infinite else f"共 {self.repeats} 局"
            return f"常规路线 · 每局 {self.battles} 战（含 BOSS）· {cycles}"
        cost = sum(
            5 if leg.multiplier == "max" else int(leg.multiplier) for leg in self.legs
        )
        limit = "最多" if any(leg.multiplier == "max" for leg in self.legs) else ""
        return f"自定义 {len(self.legs)} 局 · {limit}消耗 {cost} 份 · 列表完成后停止"
