"""一次演习依次经过四场战斗、四次选卡、第五场撤退及难度页。"""

from dataclasses import dataclass
from time import monotonic
from .settings import BY_TIME
from .skirmish import prepare

# 第五场直接撤退，仅前四场计入战斗次数。
BATTLES_PER_CYCLE = 4


class EarlyReturn(Exception):
    """战斗提前结束，必须等到难度页稳定后才能结算。"""


def check_return(screen):
    if screen.get("drill_defeat") is not None or (
        screen.get("difficulty_page") is not None and screen.get("blocked") is None
    ):
        raise EarlyReturn


@dataclass
class RoundScore:
    """战斗页证明前面的场次已打赢，选卡页证明当前场也已打赢。"""

    phase: int = 0
    wins: int = 0

    def observe(self, n, *, won=False):
        self.phase = max(self.phase, n)
        self.wins = max(self.wins, min(BATTLES_PER_CYCLE, n if won else n - 1))

    def reward(self):
        self.observe(self.phase, won=True)


@dataclass(frozen=True)
class AutoCards:
    label: str = "AUTO · 前四场自动战斗，第四场战术卡页关闭 AUTO"
    battle: bool = True


def cycle(cfg, skills, hooks, index):
    from .flow import Step, END

    prefix = f"第 {index} 轮"
    if cfg.strategy == "AUTO":
        state = yield AutoCards()
        if state == "cards_4":
            yield Step(
                f"{prefix} · 第四场手选第一张战术卡",
                ("first_card",),
                ("first_card",),
                ("cards_4", "card_auto_off"),
                battle=True,
            )
        elif state != "phase_5":
            raise RuntimeError("未确认第四场选卡状态，停止操作")
    else:
        for n in range(1, BATTLES_PER_CYCLE + 1):
            label = f"{prefix} · 第 {n} 场"
            yield Step(
                f"{label} · 核对 Phase {n:02}",
                (f"phase_{n}",),
                guards=("drill_battle",),
                battle=True,
            )
            seen = yield from hooks.fight(cfg, skills)
            if seen not in END:
                raise RuntimeError(f"{label} 尚未确认战斗结束")
            yield Step(
                f"{label} · 推进战斗奖励",
                ("cards", "drill_reward"),
                ("drill_reward",),
                battle=True,
            )
            yield Step(
                f"{label} · 核对选卡页 AUTO OFF",
                ("card_auto_on", "card_auto_off"),
                ("card_auto_on",),
                (f"cards_{n}",),
                battle=True,
            )
            yield Step(
                f"{label} · 选择第一张战术卡",
                ("first_card",),
                ("first_card",),
                (f"cards_{n}", "card_auto_off"),
                battle=True,
            )

    # 所有战斗方式在第五场都只允许退出。两个确认框不能互相代替。
    yield Step(
        f"{prefix} · 第五场不行动，打开退出菜单",
        ("exit_fifth",),
        ("exit_fifth",),
        ("phase_5", "auto_off"),
        battle=True,
    )
    for key, label in (
        ("retreat_button", "点击撤退"),
        ("retreat_ok", "确认撤出战斗并等待难度页"),
    ):
        yield Step(
            f"{prefix} · {label}",
            (key,),
            (key,),
            battle=True,
            absent=("wrong_retreat_phase",),
        )


def cycles(cfg, skills, hooks, progress, completed, elapsed=None, finish_due=None):
    start = monotonic()

    def expired():
        if cfg.loop_mode != BY_TIME:
            return False
        seconds = elapsed() if elapsed is not None else monotonic() - start
        return seconds >= cfg.duration_minutes * 60

    first = True
    while cfg.rounds is None or completed < cfg.rounds:
        if expired() or (finish_due and finish_due()):
            break
        if first:
            yield from hooks.skirmish_start(cfg)
            first = False
        else:
            yield from prepare(cfg)
        yield from cycle(cfg, skills, hooks, completed + 1)
        completed += 1
        progress(completed, cfg.rounds)
