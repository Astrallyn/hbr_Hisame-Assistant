"""流程只描述所需画面和动作。驱动层决定如何识别、点击和计时。"""

from dataclasses import dataclass
from itertools import groupby
from typing import Callable, Generator
from .settings import BASIC, MODES, ORBS
from .skirmish import entry as skirmish_entry
from .skirmish_cycle import AutoCards, cycles
from .spiral_team import ReadTraits, SpiralFight

END = ("prompt", "result")


@dataclass(frozen=True)
class Step:
    label: str
    expect: tuple[str, ...]
    clicks: tuple[str, ...] = ()
    guards: tuple[str, ...] = ()
    battle: bool = False
    recoverable: bool = False
    absent: tuple[str, ...] = ()

    def match(self, screen):
        if any(screen.get(k) is not None for k in self.absent):
            return None
        for key in self.expect:
            if screen.get(key) is not None:
                if key in END or all(screen.get(k) is not None for k in self.guards):
                    return key
        return None


def tap(label, key, *guards, retry=False):
    return Step(label, (key,), (key,), guards, recoverable=retry)


def enter_orb(cfg):
    yield tap("进入强化 / 养成", "home", retry=True)
    yield tap("打开光球 BOSS", "orb_menu", retry=True)
    yield tap("选择光球 BOSS " + ORBS[cfg.orb], "boss", retry=True)
    for _ in range(5):
        action = yield Step(
            "选择" + cfg.orb,
            ("orb_left", "orb_right", "orb"),
            ("orb_left", "orb_right", "orb"),
            recoverable=True,
        )
        if action in ("orb", None):
            break
    else:
        raise RuntimeError("光球列表翻页后仍未找到目标，已停止")
    yield tap("核对光球并发起挑战", "challenge", "orb_detail", retry=True)
    yield tap("确认挑战", "ok", "challenge_notice")


def consume(cfg):
    yield Step("选择" + cfg.item, ("item_selected", "item"), ("item",), ("item_page",))
    yield tap("核对道具选中标记并确认", "ok", "item_selected", "item_page")
    if cfg.max_multiplier:
        yield Step(
            "核对当前最大倍率，未到上限时点击 >>",
            ("maximize", "multiplier_selected"),
            ("maximize",),
            ("multiplier_page",),
        )
    else:
        for _ in range(12):
            state = yield Step(
                f"调整奖励倍率至 ×{cfg.multiplier}",
                ("increase", "decrease", "multiplier_selected"),
                ("increase", "decrease"),
                ("multiplier_page",),
            )
            if state in ("multiplier_selected", None):
                break
        else:
            raise RuntimeError("倍率连续调整未到达设定值，已停止")
    yield tap("核对消耗、持有数和倍率并确认", "ok", "multiplier_selected", "cost_checked")
    yield tap("核对队伍页并出击", "deploy", "team_screen")


def combat(label, key, *guards, click=True):
    return Step(label, END + (key,), (key,) if click else (), guards, battle=True)


@dataclass(frozen=True)
class BasicAttack:
    label: str = "全程普攻 · 每次进入我方指令页只点击开始行动"
    battle: bool = True


def battle(cfg, skills):
    if cfg.strategy == "AUTO":
        seen = yield Step("检查 AUTO 状态", END + ("auto_on", "auto_off"), ("auto_off",), battle=True)
        if seen in END:
            return seen
        if seen == "auto_off":
            seen = yield combat("确认 AUTO 已开启", "auto_on", click=False)
            if seen in END:
                return seen
    elif cfg.strategy == BASIC:
        seen = yield Step(
            "全程普攻 · 检查并关闭游戏 AUTO",
            END + ("auto_on", "auto_off"),
            ("auto_on",),
            battle=True,
        )
        if seen in END:
            return seen
        return (yield BasicAttack())
    elif cfg.axis_doc is not None:
        from .axis_store import executable
        for step in executable(cfg.axis_doc,skills):
            seen=yield step
            if seen in END:
                return seen
    else:
        for turn, actions in groupby(cfg.axis, key=lambda a: a.turn):
            marker = f"turn_{turn}"
            for a in actions:
                if not a.slot:
                    continue
                sequence = [
                    combat(
                        f"T{turn} · 选择前排 {a.slot}", f"slot_{a.slot}", marker, "attack", "auto_off"
                    ),
                    combat(f"T{turn} · {skills[a.skill]['name']}", "skill_" + a.skill),
                ]
                if a.target:
                    sequence.append(combat(f"指定友方 {a.target}", f"target_{a.target}"))
                for step in sequence:
                    seen = yield step
                    if seen in END:
                        return seen
            seen = yield combat(f"执行第 {turn} 回合", "attack", marker, "auto_off")
            if seen in END:
                return seen
    return (yield Step("等待战斗结束", END, battle=True))


def settlement(mode, seen):
    if seen == "prompt":
        return seen
    if mode == MODES[2]:
        return "result"
    for _ in range(12):
        options = ("prompt", "next")
        if mode == MODES[1]:
            options += ("attack", "auto_off", "auto_on")
        seen = yield Step("推进结算画面", options, ("next",), battle=mode == MODES[1])
        if seen != "next":
            return seen
    raise RuntimeError("结算页连续推进超过限制，已停止")


def orb_round(cfg):
    yield from consume(cfg)


def encounter_entry(cfg):
    """默认从已进入的遭遇战接管。扩展可在此 yield 导航步骤。"""
    yield from ()


def encounter_repeat(cfg):
    """默认复用再次挑战按钮。非弹窗连战由 settlement 接管。"""
    yield tap("再次挑战遭遇战", "again", "prompt")


@dataclass(frozen=True)
class Hooks:
    encounter_start: Callable = encounter_entry
    encounter_continue: Callable = encounter_repeat
    fight: Callable = battle
    orb_enter: Callable = enter_orb
    orb_prepare: Callable = orb_round
    skirmish_start: Callable = skirmish_entry
    # 生成器签名为 (cfg, skills, index)，仅在确认本轮结算后正常返回。
    spiral_round: Callable | None = None
    spiral_scan_team: Callable[[str], tuple[str, ...]] | None = None
    spiral_read_traits: Callable[[object, tuple[str, ...]], list[tuple[int, int]]] | None = None

    def ensure_ready(self, cfg):
        if cfg.is_spiral and self.spiral_round is None:
            raise RuntimeError("梦幻螺旋整轮探索尚未接入，请在梦幻螺旋设置中进入选层页或开启道中辅助")


def plan(
    cfg, skills, progress, hooks=Hooks(), *, completed=0, elapsed=None, finish_due=None
) -> Generator[Step | BasicAttack | AutoCards | SpiralFight | ReadTraits, object, None]:
    if cfg.is_spiral:
        hooks.ensure_ready(cfg)
        for index in range(completed + 1, cfg.rounds + 1):
            if finish_due and finish_due():
                break
            yield from hooks.spiral_round(cfg, skills, index)
            progress(index, cfg.rounds)
        return
    if cfg.is_skirmish:
        yield from cycles(cfg, skills, hooks, progress, completed, elapsed, finish_due)
        return
    orb = cfg.mode == MODES[0]
    if orb:
        yield from hooks.orb_enter(cfg)
    elif cfg.mode == MODES[1]:
        yield from hooks.encounter_start(cfg)
    for index in range(completed + 1, cfg.rounds + 1):
        if orb:
            yield from hooks.orb_prepare(cfg)
        if cfg.mode == MODES[1]:
            # 旧结算框可能仍在显示，必须看到全新的战斗画面才允许加一。
            yield Step(
                "确认遭遇战已进入",
                ("attack", "auto_on", "auto_off"),
                battle=True,
                absent=("prompt", "result", "again", "next"),
            )
        seen = yield from hooks.fight(cfg, skills)
        # 最后一场遭遇战在识别到结算时即停止，避免为计数而开启下一场。
        if cfg.mode == MODES[1] and seen == "result" and (
            index == cfg.rounds or (finish_due and finish_due())
        ):
            progress(index, cfg.rounds)
            return
        finish = yield from settlement(cfg.mode, seen)
        progress(index, cfg.rounds)
        last = index == cfg.rounds or (finish_due and finish_due())
        if finish != "prompt" or cfg.mode == MODES[2]:
            if last:
                return
            continue
        if last:
            yield tap("完成本轮，选择放弃", "quit", "prompt")
            return
        if orb:
            yield tap("再次挑战，返回消耗选择", "again", "prompt")
        else:
            yield from hooks.encounter_continue(cfg)
