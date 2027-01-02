"""串行执行。每次开始固定配置快照。暂停、停止、定时与识别驱动解耦。"""

from datetime import datetime, timedelta
from threading import Event
from time import monotonic
from typing import Protocol
from .flow import BasicAttack, AutoCards, plan, Step, Hooks
from .vision import Detector, required, Screen
from .axis_plan import AxisStep
from .skirmish_cycle import BATTLES_PER_CYCLE, EarlyReturn, RoundScore, check_return
from .settings import MODES
from .spiral_team import ReadTraits, SpiralFight, SpiralTeam
from .entry_timing import EntryFrame, ENTRY_KEYS, POLL_SECONDS, after_click
from .feedback import (
    Loading,
    Recover,
    ClickAttempts,
    MAX_RESTARTS,
    MAX_ESCAPES,
    result,
    multiplier_values,
)


class InputPort(Protocol):
    def capture(self): ...
    def click(self, xy, *, hold: float = ..., verify=None): ...
    def pickup(self): ...
    def escape(self): ...


class VisionPort(Protocol):
    def scan(self, frame) -> Screen: ...


class Stopped(Exception):
    pass


class Control:
    def __init__(self):
        self.stop, self.pause = Event(), Event()
        self.version = 0
        self.started = self.paused_at = None
        self.paused_seconds = 0.0
        self.battle_count = 0
        self.ticket_multiplier = None
        self.round_score = RoundScore()
        self.shutdown_after = None

    def shutdown_due(self):
        limit = self.shutdown_after
        return limit is not None and self.elapsed() >= limit

    def elapsed(self):
        if self.started is None:
            return 0.0
        return max(0.0, self.active_time() - self.started)

    def active_time(self):
        """战斗轴单独测试时也可用的计时基准，扣除暂停时间。"""
        end = self.paused_at if self.paused_at is not None else monotonic()
        return end - self.paused_seconds

    def toggle(self):
        self.version += 1
        if self.pause.is_set():
            if self.paused_at is not None:
                self.paused_seconds += monotonic() - self.paused_at
                self.paused_at = None
            self.pause.clear()
        else:
            self.paused_at = monotonic()
            self.pause.set()
        return self.pause.is_set()

    def wait(self, seconds=0):
        """返回暂停耗时，暂停期间冻结步骤超时。"""
        frozen = 0
        deadline = monotonic() + seconds
        while True:
            if self.stop.is_set():
                raise Stopped
            if self.pause.is_set():
                start = monotonic()
                while self.pause.is_set():
                    if self.stop.wait(0.07):
                        raise Stopped
                delta = monotonic() - start
                frozen += delta
                deadline += delta
            remaining = deadline - monotonic()
            if remaining <= 0:
                return frozen
            self.stop.wait(min(remaining, 0.08))


def next_time(value, now):
    hm = datetime.strptime(value, "%H:%M")
    start = now.replace(hour=hm.hour, minute=hm.minute, second=0, microsecond=0)
    return start if start > now else start + timedelta(days=1)


class Live:
    def __init__(
        self,
        cfg,
        skills,
        control,
        log,
        window: InputPort = None,
        detector: VisionPort = None,
    ):
        self.cfg, self.control, self.log = cfg, control, log
        if window is None:
            if cfg.keyboard_only or cfg.guarded_clicks:

                def interrupted():
                    if control.stop.is_set():
                        raise Stopped
                    return control.pause.is_set()

                use_foreground = not cfg.foreground_keys if cfg.keyboard_only else cfg.use_mouse
                if use_foreground:
                    from .foreground import ForegroundWindow

                    window = ForegroundWindow(cfg.title, interrupted)
                    window.await_focus(log)
                else:
                    from .background import BackgroundWindow

                    window = BackgroundWindow(
                        cfg.title, interrupted,
                        restore=cfg.foreground_keys if cfg.keyboard_only else cfg.restore_cursor,
                    )
                    mode = cfg.axis_input if cfg.keyboard_only else cfg.input_mode
                    log(f"已绑定 {cfg.title} · {mode} · 禁止回退到桌面点击")
            else:
                from .window import GameWindow

                window = GameWindow(cfg.title)
        self.window = window
        self.entry_frame = None
        self.detector = detector or Detector(cfg, skills)
        if not cfg.is_spiral and cfg.strategy == "战斗轴" and cfg.axis_doc:
            from .axis_live import AxisLive

            self.axis_driver = AxisLive(self)
        if detector is None:
            missing = [k for k in required(cfg) if k not in self.detector.templates]
            if missing:
                raise ValueError("需在「识别校准」框选模板 " + "、".join(missing))

    def execute(self, step):
        confirmed, self.entry_frame = self.entry_frame, None
        if isinstance(step, AxisStep):
            return self.axis_driver.execute(step)
        if isinstance(step, AutoCards):
            from .skirmish_auto import watch

            return watch(self)
        if isinstance(step, BasicAttack):
            from .basic_attack import fight

            return fight(self)
        entry = (
            (self.cfg.mode == MODES[0] or self.cfg.is_skirmish)
            and not step.battle
            and bool(ENTRY_KEYS.intersection(step.clicks))
        )
        if not (entry and self.cfg.guarded_clicks):
            confirmed = None
        previous = None
        reference = None
        clicks = ClickAttempts()
        loading = Loading(self.log)
        deadline = monotonic() + (
            self.cfg.battle_timeout if step.battle else self.cfg.timeout
        )
        while True:
            deadline += self.control.wait()
            version = self.control.version
            # 上一步成功的截图只供首次核对，发送操作前始终重新截图。
            cached = confirmed
            confirmed = None
            if cached and cached.current(version) and step.match(cached.screen):
                frame, screen = cached.captured, cached.screen
            else:
                cached = None
                frame = loading.read(self.window.capture)
                if frame is None:
                    previous = reference = None
                    if monotonic() >= deadline:
                        raise RuntimeError(f"加载超时 · {step.label}，画面持续空白")
                    deadline += self.control.wait(0.25)
                    continue
                if reference and reference.unchanged(version, frame):
                    screen = reference.screen
                else:
                    screen = self.detector.scan(frame)
            deadline += self.control.wait()
            if version != self.control.version:
                previous = reference = None
                continue  # 暂停前的帧不可用于输入
            if self.cfg.is_skirmish and step.battle:
                check_return(screen)
            if screen.get("no_tickets") is not None:
                raise RuntimeError("遭遇战入场券为 0，停止进场")
            if screen.get("blocked") is not None:
                raise RuntimeError(
                    screen.warning or "检测到资源不足、购买、失败或网络提示，已停止"
                )
            if (
                not self.cfg.is_spiral
                and self.cfg.strategy == "战斗轴"
                and step.battle
                and screen.get("auto_on") is not None
            ):
                raise RuntimeError("战斗轴要求游戏 AUTO 已关闭，请手动关闭后再开始")
            if (
                screen.get("wrong_retreat_phase")
                and "wrong_retreat_phase" in step.absent
            ):
                raise RuntimeError("撤退弹窗背景不是第五场，未确认撤退")
            key = step.match(screen)
            reference = None
            if (self.cfg.guarded_clicks or self.cfg.is_skirmish) and key in step.clicks:
                # 前台和增强后台点击需通过两次连续的画面确认，暂停前的检测不能复用。
                xy = screen.get(key)
                if key in ("home", "orb_menu", "boss", "orb", "orb_left", "orb_right"):
                    from .orb_page import valid_page

                    if not valid_page(screen, key):
                        key = None
                if key:
                    stable = (
                        previous is not None
                        and previous[:2] == (version, key)
                        and max(abs(v - w) for v, w in zip(previous[2], xy)) <= 6
                        and (
                            key != "ticket_ok"
                            or (
                                screen.ticket_multiplier is not None
                                and screen.ticket_multiplier == previous[3]
                            )
                        )
                    )
                    previous = (
                        version,
                        key,
                        xy,
                        screen.ticket_multiplier if key == "ticket_ok" else None,
                    )
                    if not stable:
                        if entry:
                            reference = cached or EntryFrame.remember(
                                version, frame, screen
                            )
                        key = None
                else:
                    previous = None
            else:
                previous = None
            if key:
                if self.cfg.is_skirmish and step.battle:
                    if key.startswith("phase_"):
                        self.control.round_score.observe(int(key[6:]))
                    elif key in ("drill_reward", "cards", "first_card"):
                        self.control.round_score.reward()
                if key in step.clicks:
                    xy = screen.get(key)
                    if not clicks.send(self.window, xy, self.log):
                        previous = None
                        if monotonic() >= deadline:
                            raise RuntimeError("等待鼠标定位超时，未点击")
                        deadline += self.control.wait(0.08)
                        continue
                    if self.cfg.max_multiplier and "cost_checked" in step.guards:
                        values = multiplier_values(screen)
                        if len(values) == 1:
                            self.log(
                                f"本场最大倍率 ×{values[0][1:]} · {self.cfg.item}消耗已核对"
                            )
                    self.log(f"点击 {key}  ·  {xy[0]}, {xy[1]}")
                    delay = after_click(key) if entry else 0.75
                    self.control.wait(delay)
                    self.confirm(step, key, screen, clicks, entry=entry, delay=delay)
                    if key == "ticket_ok":
                        self.control.ticket_multiplier = screen.ticket_multiplier
                        self.log(f"本轮遭遇战倍率 ×{screen.ticket_multiplier}")
                elif entry and self.cfg.guarded_clicks:
                    # 道具已选、倍率已满足均为只读步骤，沿用原识别时间。
                    self.entry_frame = cached or EntryFrame.remember(
                        version, frame, screen
                    )
                return key
            if monotonic() >= deadline:
                if step.recoverable:
                    raise Recover(f"导航超时 · {step.label}")
                raise RuntimeError(
                    f"超时 · {step.label}。请检查 {', '.join(step.expect + step.guards)}，未重复确认"
                )
            deadline += self.control.wait(POLL_SECONDS if entry else 0.32)

    def confirm(self, step, key, before, clicks, *, entry=False, delay=0.75):
        """每次输入后只在原页连续命中时重试。整个加载过程不重新计时。"""
        loading = Loading(self.log)
        battle = step.battle or key in ("deploy", "again", "skirmish", "drill_deploy")
        limit = self.cfg.battle_timeout if battle else self.cfg.timeout
        deadline = monotonic() + limit
        same = 0
        last_ticket_info = None
        while True:
            deadline += self.control.wait()
            version = self.control.version
            frame = loading.read(self.window.capture)
            state = None
            if frame is not None:
                screen = self.detector.scan(frame)
                deadline += self.control.wait()
                if version != self.control.version:
                    same = 0
                    continue
                if (
                    self.cfg.is_skirmish
                    and key != "retreat_ok"
                    and (step.battle or key == "drill_deploy")
                ):
                    check_return(screen)
                if screen.get("blocked") is not None:
                    raise RuntimeError(
                        screen.warning or "检测到资源不足、购买、失败或网络提示"
                    )
                if key in ("drill_start", "ticket_max") and screen.ticket_info:
                    if screen.ticket_info != last_ticket_info:
                        self.log(f"票券核对 · {screen.ticket_info}")
                        last_ticket_info = screen.ticket_info
                state = result(step, key, before, screen)
                if not state and (
                    key == "drill_deploy"
                    or (
                        key == "deploy"
                        and not self.cfg.is_spiral
                        and self.cfg.axis_doc
                        and self.cfg.strategy == "战斗轴"
                    )
                ):
                    from .party_read import command_page

                    if getattr(frame, "shape", None) == (720, 1280, 3) and command_page(
                        frame
                    ):
                        state = True
                if state is True:
                    if (
                        entry
                        and self.cfg.guarded_clicks
                        and key not in ("deploy", "drill_deploy")
                    ):
                        self.entry_frame = EntryFrame.remember(version, frame, screen)
                    self.log(f"已确认 · {step.label}")
                    return
            if monotonic() >= deadline:
                if frame is None:
                    raise RuntimeError(
                        f"加载超时 · {step.label}，画面持续空白，未重复点击"
                    )
                if state is False and clicks.exhausted:
                    raise Recover(f"{step.label} 重试后未生效")
                if step.recoverable:
                    raise Recover(f"导航后未确认目标 · {step.label}")
                raise RuntimeError(f"操作结果未确认 · {step.label}，请检查当前页面")
            same = same + 1 if state is False else 0
            if same >= 2:
                if clicks.exhausted:
                    raise Recover(f"{step.label} 连续 {clicks.sent} 次未生效")
                deadline += self.control.wait()
                if version != self.control.version:
                    same = 0
                    continue
                same = 0
                if not clicks.send(self.window, screen.get(key), self.log):
                    deadline += self.control.wait(0.08)
                    continue
                self.log(
                    f"仍在原页面，重试 {clicks.sent}/{clicks.limit} · {step.label}"
                )
                self.control.wait(delay)
                deadline = monotonic() + limit
            else:
                # 提前开始识别不代表提前补点。原页未消失时保留原有重试间隔。
                pause = (1.05 - delay if same else POLL_SECONDS) if entry else 0.30
                deadline += self.control.wait(pause)

    def confirm_early_return(self):
        """战败提示和加载均不点击。连续两帧确认演习页后，才允许结算。"""
        self.entry_frame = None
        loading = Loading(self.log)
        deadline = monotonic() + self.cfg.battle_timeout
        previous = None
        self.log("遭遇战提前结束，等待确认演习难度页")
        while monotonic() < deadline:
            deadline += self.control.wait(0.16)
            version = self.control.version
            frame = loading.read(self.window.capture)
            screen = self.detector.scan(frame) if frame is not None else None
            deadline += self.control.wait()
            if (
                screen is None
                or version != self.control.version
                or screen.get("drill_defeat") is not None
            ):
                previous = None
                continue
            if screen.get("blocked") is not None:
                raise RuntimeError(screen.warning or "等待演习难度页时检测到异常提示")
            if screen.get("difficulty_page") is None:
                previous = None
                continue
            if previous == version:
                return
            previous = version
        raise RuntimeError("未确认自动返回演习难度页，本轮未计数")

    def recover(self):
        """逐层回退。每次按键前重新识别，绝不确认撤退、购买或放弃。"""
        self.entry_frame = None
        loading = Loading(self.log)
        deadline = monotonic() + self.cfg.battle_timeout
        presses = 0
        while True:
            deadline += self.control.wait()
            if monotonic() >= deadline:
                raise RuntimeError("等待主界面超时，已停止回退")
            version = self.control.version
            frame = loading.read(self.window.capture)
            if frame is None:
                deadline += self.control.wait(0.3)
                continue
            screen = self.detector.scan(frame)
            deadline += self.control.wait()
            if version != self.control.version:
                continue
            if screen.get("blocked") is not None or any(
                any(
                    w in t
                    for w in ("撤退", "退出战斗", "放弃战斗", "是否退出", "确认购买")
                )
                for t, _, score in screen.words
                if score >= 0.8
            ):
                raise RuntimeError(
                    screen.warning or "出现撤退、退出或风险提示，停止回退，未确认"
                )
            if screen.get("home") is not None and not any(
                screen.get(k) is not None
                for k in (
                    "ok",
                    "prompt",
                    "deploy",
                    "orb_menu",
                    "challenge",
                    "item_page",
                    "multiplier_page",
                    "attack",
                    "result",
                    "auto_on",
                    "auto_off",
                )
            ):
                self.log("已确认主界面")
                return
            if presses >= MAX_ESCAPES:
                raise RuntimeError(f"Esc 已发送 {presses} 次，未确认主界面，已停止")
            presses += 1
            self.log(f"返回主界面 · Esc {presses}/{MAX_ESCAPES}")
            self.window.escape()
            deadline += self.control.wait(1)


class Rehearsal:
    """用合成标记验证同一流程，不连接窗口。"""

    def __init__(self, control):
        self.control = control

    def execute(self, step: Step):
        self.control.wait(0.16)
        if isinstance(step, AxisStep):
            return step.kind
        if isinstance(step, AutoCards):
            return "cards_4"
        if isinstance(step, BasicAttack):
            return "result"
        key = {
            "检查 AUTO 状态": "auto_off",
            "等待战斗结束": "result",
            "推进结算画面": "prompt",
        }.get(step.label, step.expect[-1])
        frame = Screen([], {k: (1, 1) for k in (key, *step.guards)})
        if step.match(frame) != key:
            raise ValueError("演练步骤不完整")
        return key


def spiral_fight(cfg, kind, skills, control, log, hooks, driver, members, override=None):
    """每场重新绑定对应轴，保留同一个游戏窗口和暂停、停止信号。"""
    single = cfg.for_spiral_battle(kind, override)
    if isinstance(driver, Live):
        if single.axis_doc:
            from . import axis_store, party_data

            team = single.axis_doc["team"]
            if members and tuple(m["character"] for m in team["members"]) != members:
                raise ValueError("战斗轴与梦幻螺旋扫描编队不一致")
            if not axis_store.same_team(team, party_data.current(spiral=True)):
                raise ValueError("战斗轴与最近读取的角色或技能不一致")
        driver = Live(single, skills, control, log, window=driver.window)
    actions = hooks.fight(single, skills)
    answer = None
    while True:
        control.wait()
        try:
            action = actions.send(answer)
        except StopIteration as end:
            return end.value
        log(action.label)
        answer = driver.execute(action)


def run(
    cfg,
    skills,
    control,
    log,
    progress,
    live=False,
    hooks=Hooks(),
    *,
    spiral_members=(),
    on_traits=None,
):
    cfg.validate(skills)
    hooks.ensure_ready(cfg)
    tracker = (
        SpiralTeam(cfg.title, spiral_members)
        if live and cfg.is_spiral and spiral_members
        else None
    )
    if live and cfg.schedule:
        start = next_time(cfg.schedule, datetime.now())
        log("已预约 " + start.strftime("%m-%d %H:%M") + "，请保持程序运行")
        while datetime.now() < start:
            control.wait(0.3)
        control.wait()
        if (datetime.now() - start).total_seconds() > 60:
            raise RuntimeError("已错过预约时间，未补执行")
    driver = Live(cfg, skills, control, log) if live else Rehearsal(control)
    control.wait()
    control.started = monotonic()
    control.paused_seconds = 0.0
    control.battle_count = 0
    completed = 0
    rotation = None

    def record(index, total, *, early=False):
        nonlocal completed, rotation
        rotation = None
        completed = index
        if cfg.is_skirmish:
            note = f"已返回演习难度页 · 完成第 {index} 轮"
            if live:
                # 撤退和战败均在返回难度页后，按本轮实际倍率结算一次。
                multiplier = control.ticket_multiplier
                if not multiplier:
                    raise RuntimeError("本轮票券倍率未确认，无法统计战斗次数")
                wins = control.round_score.wins if early else BATTLES_PER_CYCLE
                if early:
                    note += f" · 战斗提前结束，已确认胜利 {wins} 场"
                gained = multiplier * wins
                control.battle_count += gained
                control.ticket_multiplier = None
                control.round_score = RoundScore()
                note += (
                    f" · 本轮 {multiplier} × {wins} = {gained} 次"
                    f" · 已刷取战斗次数 {control.battle_count}"
                )
            log(note)
        progress(index, total)

    attempt = 0
    while True:
        control.ticket_multiplier = None
        control.round_score = RoundScore()
        steps = plan(
            cfg,
            skills,
            record,
            hooks,
            completed=completed,
            elapsed=control.elapsed,
            finish_due=control.shutdown_due
            if live and control.shutdown_after
            else None,
        )
        answer = None
        try:
            while True:
                control.wait()
                try:
                    step = steps.send(answer)
                except StopIteration:
                    return completed
                log(step.label)
                if cfg.is_spiral and isinstance(step, SpiralFight):
                    from .spiral_order import Rotation
                    if rotation is None:
                        rotation = Rotation(cfg.active_order)
                    answer = spiral_fight(
                        cfg,
                        step.kind,
                        skills,
                        control,
                        log,
                        hooks,
                        driver,
                        tracker.members if tracker else (),
                        rotation.next_axis(step.kind, step.active_cards, log),
                    )
                elif cfg.is_spiral and isinstance(step, ReadTraits):
                    answer = ()
                    if tracker and hooks.spiral_read_traits:
                        pairs = hooks.spiral_read_traits(
                            driver.window.capture(), tracker.members
                        )
                        gains = tracker.record(completed + 1, pairs)
                        answer = tuple((slot, aid) for _, slot, aid in gains)
                        if answer and on_traits:
                            on_traits((completed + 1, answer))
                else:
                    answer = driver.execute(step)
        except EarlyReturn:
            if not (live and cfg.is_skirmish and control.ticket_multiplier):
                raise RuntimeError("未确认遭遇战进场，本轮未计数") from None
            steps.close()
            driver.confirm_early_return()
            record(completed + 1, cfg.rounds, early=True)
            # 直接从难度页继续，沿用任务时钟和完成轮数，不消耗导航重试次数。
        except Recover as error:
            if not live:
                raise
            if cfg.is_skirmish and step.battle:
                raise RuntimeError(f"{error}，战斗中止，未重新消耗票券") from error
            log(f"{error}，开始返回主界面")
            if control.shutdown_due():
                raise RuntimeError("关机时长已到但本轮未正常结束，取消关机") from error
            driver.recover()
            if control.shutdown_due():
                raise RuntimeError("任务恢复时达到关机时长，取消关机") from error
            if cfg.rounds is not None and completed >= cfg.rounds:
                return completed
            if cfg.mode != MODES[0] and not cfg.is_skirmish:
                raise RuntimeError(
                    "已回到主界面，该模式需要手动进入战斗才能继续"
                ) from error
            if attempt >= MAX_RESTARTS:
                raise RuntimeError("已回到主界面，达到自动重启上限") from error
            attempt += 1
            log(f"从主界面重新开始 {attempt}/{MAX_RESTARTS} · 已完成 {completed} 次")
