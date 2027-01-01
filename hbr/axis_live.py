"""实机战斗轴。核对原操作是否生效，后置预约独立高速检测。"""

import re
from time import monotonic, sleep
from concurrent.futures import ThreadPoolExecutor
import cv2
from .axis_plan import swaps
from .axis_capture import frames
from .foreground import ForegroundWindow
from .background import BackgroundWindow
from .axis_screen import BattleImages, Reservation, bar_light, usable
from .party_read import SLOTS, panel, command_page, target_page, template, similarity
from .party_pages import skill_key, scan_focus, switch_icon, title_strip
from .axis_paging import locate, moved
from .axis_special import (
    SIDE_POINT, KAREN_FORMS, change_preview, change_visible,
    changes_portrait, form_point, ghost_turns, is_tezuka, side_button,
    LIMITER_POINT, limiter_state, skill_offset,
)
from .overdrive import ENTRY, read_menu, selection_point, badge
from .vision import recognize, recognize_line, canonical
from .window import foreground
from .flow import END
from .skirmish_cycle import check_return
from .feedback import ClickAttempts, Loading, Recover, MAX_ATTEMPTS
from .catalog import ROOT
from .cn_layout import turn_digits, turn_from_crop

# 选档后旧指令页可能短暂重现。等待进场动画，再逐帧校验站位。
OD_ENTRY_DELAY = 1.2
PARTY_CHECK_LIMIT = 48
FIRST_TURN_TIMEOUT = 6.0
FIRST_TURN_MAX_WAIT = 18.0


def manual_command(frame):
    return command_page(frame) and not panel(frame) and read_menu(frame) is None


def unchanged_digits(before, after, threshold):
    # 纯色模板的归一化相关系数可能为 1，遮挡或丢帧时不能据此补点。
    a = cv2.cvtColor(before, cv2.COLOR_BGR2GRAY)
    b = cv2.cvtColor(after, cv2.COLOR_BGR2GRAY)
    return min(a.std(), b.std()) >= 5 and similarity(a, b) >= threshold


def same_front_sp(before, after):
    for x, _ in SLOTS[:3]:
        area = slice(527, 563), slice(x + 17, x + 66)
        if not unchanged_digits(before[area], after[area], 0.90):
            return False
    return True


def ally_prompt(screen):
    # 指令页底部常驻「选择攻击目标」，不能当作技能的友方选人提示。
    for word, _, score in screen.words:
        text = canonical(word)
        if score <= 0.84 or any(s in text for s in ("攻击目标", "敌方", "敌人")):
            continue
        if re.search(
            r"选择(?:要|技能|使用|施放|施加|生效|的|一个|一名)*(?:对象|目标|友方|我方|角色|队员|队友)",
            text,
        ):
            return True
    return False


class ActionTimeout(RuntimeError):
    def __init__(self, message, *, can_retry=False):
        super().__init__(message)
        self.can_retry = can_retry


class EndOfBattle(Exception):
    pass


def filtered_first_turn(frame):
    """单字与整行冲突时，抑制浅色立绘，保留回合数字的细笔画。"""
    gray = cv2.cvtColor(frame[446:479, 88:201], cv2.COLOR_BGR2GRAY)

    def read(region, gain):
        contrast = cv2.convertScaleAbs(region, alpha=gain)
        large = cv2.resize(contrast, None, fx=3, fy=3)
        return recognize_line(cv2.cvtColor(large, cv2.COLOR_GRAY2BGR))

    # 宽行覆盖第二位数字，不能只截取第一个 1 来判断首回合。
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    strokes = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, kernel)
    text, score = read(strokes[2:28, 2:106], 3)
    if turn_digits(text) != "1" or score < 0.95:
        return False
    # 独立复核数字与周边背景的亮度差，去掉右侧服装边缘。
    detail = cv2.subtract(gray, cv2.blur(gray, (7, 7)))
    digit, score = read(detail[2:28, 63:86], 5)
    return digit == "1" and score >= 0.90


def verify_separated_turn(frame, expected):
    # 背景亮线可能被认作短横线。额外取宽数字区，覆盖第 11 回合的第二个 1。
    region = cv2.resize(frame[446:476, 145:195], None, fx=3, fy=3)
    digits, score = recognize_line(region)
    return int(expected) if digits == expected and score >= 0.95 else None


def single_turn_one(frame):
    """国服 720p 的单个 1。角色手部可能紧贴数字，不能直接截掉第二位。"""
    # 同时核对 1 的斜头、竖笔，以及第二位所在区域。零星的武器反光
    # 可以出现在右侧，但多行亮笔画可能是 T10～T19，交回完整读数流程。
    if (frame[454, 157:160].min(1) >= 205).sum() < 2:
        return False
    if (frame[455:468, 161:163].min((1, 2)) >= 205).sum() < 12:
        return False
    right = frame[452:469, 165:194].min(2) >= 200
    if right.any(1).sum() >= 10:
        return False

    line = cv2.resize(frame[448:474, 90:168], None, fx=3, fy=3)
    text, score = recognize_line(line)
    if text != "turn1" or score < 0.95:
        return False
    digit, score = recognize_line(line[:, (150 - 90) * 3:])
    return digit == "1" and score >= 0.95


def ocr_turn(frame):
    # 角色可能遮住 TURN 左半边，整行与数字独立读到同一结果才直接采用。
    line = cv2.resize(frame[448:474, 90:180], None, fx=3, fy=3)
    text, confidence = recognize_line(line)
    if confidence >= 0.90 and re.fullmatch(r"turn1[a-z]?", text) and single_turn_one(frame):
        return 1
    expected = turn_digits(text)
    if expected and confidence >= 0.90:
        digits, score = recognize_line(line[:, 171:])
        if "-" in text:
            if digits.isdecimal() and digits != expected and score >= 0.90:
                return None
            return verify_separated_turn(frame, expected)
        if expected == "1" and digits != "1":
            if digits.isdecimal() and score >= 0.90:
                return None
            if confidence >= 0.92 and filtered_first_turn(frame):
                return 1
        if digits == expected:
            if score >= 0.95:
                return int(digits)
            # 待机动作可能与数字相叠，换一个取景范围再次核对。
            wider = cv2.resize(frame[446:476, 148:181], None, fx=3, fy=3)
            second, confidence = recognize_line(wider)
            if second == digits and min(score, confidence) >= 0.90:
                return int(digits)
            # 白色武器和数字重叠时，单字置信度偏低。两种整行取景都要
            # 与首读及单字一致，较宽的一次还需覆盖可能存在的第二位数字。
            if not (second.isdecimal() and second != digits):
                for region in (frame[447:476, 93:190], frame[446:477, 90:178]):
                    value, certainty = recognize_line(cv2.resize(region, None, fx=3, fy=3))
                    if turn_digits(value) != expected or certainty < 0.95:
                        break
                else:
                    return int(digits)
    crop = cv2.resize(frame[446:477, 90:178], None, fx=3, fy=3)
    words = "".join(
        w
        for w, _, s in sorted(recognize(crop), key=lambda item: item[1][0])
        if s >= 0.88
    )
    text = canonical(words)
    expected = turn_digits(text)
    if expected and "-" in text:
        return verify_separated_turn(frame, expected)
    return int(expected) if expected else None


def save_turn_failure(frame, log, *, spiral=False):
    path = ROOT / "diagnostics" / ("last_spiral_turn.png" if spiral else "last_axis_turn.png")
    try:
        path.parent.mkdir(exist_ok=True)
        # 仅保存战斗 AUTO 和回合数字附近的画面。
        regions = cv2.vconcat([frame[0:90, 130:370], frame[415:505, 20:260]])
        ok, data = cv2.imencode(".png", regions)
        if not ok:
            raise ValueError("无法编码回合截图")
        path.write_bytes(data.tobytes())
        log(f"回合诊断图 · {path}")
    except (OSError, ValueError, cv2.error) as exc:
        log(f"未能保存回合诊断图 · {exc}")


class FirstTurnCheck:
    """螺旋接管和战斗轴首行共用。每次只读取一帧，不发送操作。"""

    def __init__(self):
        self.previous = None
        self.version = None
        self.readings = []

    def confirm(self, frame, control, version, log):
        if self.version != version:
            self.version = version
            self.previous = None
            self.readings.clear()
            self.started = control.elapsed()
        turn = ocr_turn(frame)
        if turn is None:
            # TURN 被立绘遮住时，用两种取景及识别方式交叉核对数字。
            number = turn_from_crop(frame, recognize)
            if number is not None:
                digits, score = recognize_line(
                    cv2.resize(frame[446:476, 148:181], None, fx=3, fy=3)
                )
                if digits == str(number) and score >= 0.95:
                    turn = number
        control.wait()
        if version != control.version:
            self.previous = None
            return False
        self.readings.append(f"T{turn}" if turn else "未读清")
        elapsed = control.elapsed() - self.started
        if turn is not None and turn == self.previous:
            if turn == 1:
                if len(self.readings) > 2:
                    log(f"已连续确认 T1 · 共核对 {len(self.readings)} 帧")
                return True
            reason = f"连续两帧确认当前为 T{turn}，无法从 T1 开始"
        # 首次加载识别模型较慢时，给第二帧和一次重读留出时间，仍需连续两帧一致。
        elif elapsed >= FIRST_TURN_MAX_WAIT or (
            elapsed >= FIRST_TURN_TIMEOUT and len(self.readings) >= 3
        ):
            reason = "首回合识别超时，未能连续确认回合数"
        else:
            if turn != 1 and self.previous in (None, 1) and len(self.readings) <= 2:
                log(f"首回合核对 · {self.readings[-1]}，等待画面稳定")
            self.previous = turn
            return False

        log(f"{reason} · 最近识别结果 {' / '.join(self.readings[-6:])}")
        save_turn_failure(frame, log, spiral=True)
        raise RuntimeError(f"{reason}，停止执行战斗轴")


def outcome(screen, watch_enemy=False):
    check_return(screen)
    if screen.get("blocked") is not None:
        raise RuntimeError(screen.warning or "战斗出现异常或失败提示")
    for key in END:
        if screen.get(key) is not None:
            raise EndOfBattle(key)
    if screen.get("auto_on") is not None:
        raise RuntimeError("战斗轴要求游戏 AUTO 已关闭")
    if watch_enemy and any(
        canonical(w) in ("敌方行动", "敌方回合", "敌方攻击", "enemyturn", "enemyphase")
        for w, _, s in screen.words
        if s >= 0.85
    ):
        raise RuntimeError("已进入敌方行动，停止后置 OD 预约")


class AxisLive:
    def __init__(self, driver):
        self.cfg = driver.cfg
        self.doc = self.cfg.axis_doc
        self.window = driver.window
        self.detector = driver.detector
        self.control = driver.control
        self.log = driver.log
        self.images = BattleImages(self.doc["team"])
        self.order = None
        self.pre_retry = None
        self.spiral_return = None

    def check_outcome(self, screen, watch_enemy=False):
        if self.spiral_return and self.spiral_return(screen):
            raise EndOfBattle("result")
        outcome(screen, watch_enemy)

    def wait(self, seconds=0):
        self.control.wait(seconds)
        if self.control.active_time() >= self.deadline:
            raise RuntimeError(f"超时 · {self.step.label}，未重复提交行动")

    def capture(self, source=None):
        self.wait()
        version = self.control.version
        f = (source or self.window.capture)()
        self.wait()
        if version != self.control.version:
            return self.capture(source)
        self.version = version
        return f

    def click(self, xy, clicks, *, hold=None):
        self.wait()
        if self.version != self.control.version:
            raise RuntimeError("暂停前的画面已失效，取消点击")
        return clicks.send(self.window, xy, self.log, hold=hold)

    def click_checked(self, point, unchanged, *, hold=None):
        """持续核对原控件，至少两帧保持原状才补点。"""
        clicks = ClickAttempts()
        self.click(point, clicks, hold=hold)
        sent = monotonic()
        version = self.version
        matches = 0

        def check(frame):
            nonlocal sent, matches
            if (
                frame is None
                or self.version != version
                or monotonic() - sent < (0.9 if clicks.sent else 0.08)
            ):
                matches = 0
                return
            matches = matches + 1 if unchanged(frame) else 0
            if matches < 2:
                return
            if clicks.exhausted:
                raise Recover(f"{self.step.label} · {clicks.sent} 次点击后仍停在原页面")
            if self.click(point, clicks, hold=hold):
                self.log(f"核对后点击 {clicks.sent}/{clicks.limit} · {self.step.label}")
            sent = monotonic()
            matches = 0

        return check

    def execute(self, step):
        self.step = step
        self.deadline = self.control.active_time() + self.cfg.battle_timeout
        try:
            methods = {
                "pre": self.pre,
                "choose": self.choose,
                "ready": self.ready,
                "change": self.change_form,
                "side": self.side_skill,
                "skill": self.skill,
                "default": self.default_action,
                "attack": self.attack,
            }
            methods[step.kind](step)
            return step.kind
        except EndOfBattle as end:
            return end.args[0]

    def wait_frame(
        self,
        predicate,
        timeout=None,
        timeout_error=None,
        retry=None,
        identity=None,
        source=None,
        loading=None,
    ):
        """同一控制版本下，连续两帧的页面和可选识别结果均须匹配。"""
        end = self.control.active_time() + timeout if timeout else None
        loading = loading or Loading(self.log)
        uncertain = False
        last_check = monotonic()
        previous = None
        while True:
            f = loading.read(lambda: self.capture(source))
            if f is None:
                uncertain = True
                previous = None
                if retry:
                    retry(None)
                self.wait(0.25)
                continue
            matched = predicate(f)
            if matched:
                uncertain = True
                if retry:
                    retry(None)
                value = identity(f) if identity else True
                stamp = (self.version, value) if value is not None else None
                if stamp is not None and previous == stamp:
                    return f
                previous = stamp
            else:
                previous = None
                if retry:
                    retry(f)
            if not matched and monotonic() - last_check > (0.55 if self.spiral_return else 1.5):
                self.check_outcome(self.detector.scan(f))
                last_check = monotonic()
            # 临近截止时首次命中，留出确认第二帧的时间。
            if end is not None and self.control.active_time() >= end + (0.35 if previous else 0):
                if timeout_error and not uncertain:
                    raise timeout_error()
                raise RuntimeError("未等到预期画面 · " + self.step.label)
            self.wait(0.09)

    def wait_party(self, page, expected=None, *, retry=None, timeout=None, source=None):
        """页面已出现但头像仍在变化时只重读，不重复之前的点击。"""
        samples = 0
        last = None
        issue = ""

        def identify(frame):
            nonlocal samples, last, issue
            samples += 1
            order, reason = self.images.identify(frame, expected)
            if order is not None and last is not None and order != last:
                reason = f"六人顺序变化 {last} → {order}"
            stable = order is not None and last == order
            last = order
            if reason:
                if not issue:
                    self.log(f"等待头像稳定 · {reason}")
                issue = reason
            if not stable and samples >= PARTY_CHECK_LIMIT:
                detail = issue or "未连续确认六人站位"
                self.save_party_failure(frame, detail)
                raise RuntimeError(
                    f"连续核对 {samples} 帧仍未确认头像 · {detail}，未执行下一步"
                )
            return order

        frame = self.wait_frame(
            page, timeout=timeout, retry=retry, identity=identify, source=source
        )
        if issue:
            self.log(f"头像已稳定 · 共核对 {samples} 帧，六人顺序 {last}")
        self.order = last
        return frame

    def save_party_failure(self, frame, detail):
        # 仅覆盖最近一次的六人头像区域，不保存桌面或完整游戏截图。
        path = ROOT / "diagnostics" / "last_party.png"
        try:
            path.parent.mkdir(exist_ok=True)
            ok, data = cv2.imencode(".png", frame[519:666, 22:1080])
            if not ok:
                raise ValueError("无法编码头像图")
            path.write_bytes(data.tobytes())
            self.log(f"头像检查失败 · {detail} · 截图 {path}")
        except (OSError, ValueError, cv2.error) as exc:
            self.log(f"未能保存头像诊断图 · {exc}")

    def command(self, turn=0, expected=None, retry=None):
        if turn == 1 and self.spiral_return:
            check = FirstTurnCheck()
            f = self.wait_frame(manual_command, retry=retry)
            retry = None
            while not check.confirm(f, self.control, self.version, self.log):
                self.wait(0.12)
                f = self.wait_frame(manual_command)
        elif turn:
            f = self.wait_frame(command_page, retry=retry)
            retry = None
            actual = ocr_turn(f)
            for _ in range(2):
                if actual is not None:
                    break
                self.log(f"T{turn} 回合数字未读清，重新取帧核对")
                self.wait(0.12)
                f = self.wait_frame(command_page)
                actual = ocr_turn(f)
            if actual is None:
                screen = self.detector.scan(f)
                self.check_outcome(screen)
                actual = next(
                    (i for i in range(1, 100) if screen.get(f"turn_{i}")), None
                )
            if actual != turn:
                save_turn_failure(f, self.log)
                raise RuntimeError(
                    f"应为 T{turn}，当前回合 {actual or '未确认'}，停止推进"
                )
        return self.wait_party(manual_command, expected, retry=retry)

    def pre(self, step):
        f = self.command(step.turn)
        status = badge(f)
        if not status or status.queued or status.level < step.level:
            raise RuntimeError(f"前置 OD{step.level} 不可用或入口未确认，未开始行动")
        self.pre_retry = self.click_checked(
            ENTRY,
            lambda img: (
                command_page(img)
                and read_menu(img) is None
                and self.images.order(img) == self.order
                and badge(img) == status
            ),
        )

    def choose(self, step):
        retry, self.pre_retry = self.pre_retry, None
        previous = None
        last_check = monotonic()
        loading = Loading(self.log)
        while True:
            f = loading.read(self.capture)
            if f is None:
                previous = None
                if retry:
                    retry(None)
                self.wait(0.15)
                continue
            menu = read_menu(f)
            if retry:
                retry(f if menu is None else None)
            if menu and menu.consistent:
                if previous is not None and read_menu(previous) == menu:
                    point = selection_point(previous, f, step.level)
                    selected = self.click_checked(
                        point, lambda img: read_menu(img) == menu
                    )
                    self.wait_frame(
                        lambda img: read_menu(img) is None, 8, retry=selected
                    )
                    self.log(f"OD{step.level} 选档菜单已关闭，等待进场画面稳定")
                    self.wait(OD_ENTRY_DELAY)
                    return
                previous = f
            else:
                previous = None
                if monotonic() - last_check > 1.5:
                    self.check_outcome(self.detector.scan(f), True)
                    last_check = monotonic()
            self.wait(0.12)

    def open_panel(self, slot):
        self.command(expected=self.order)
        retry = self.click_checked(
            SLOTS[slot],
            lambda img: (
                command_page(img)
                and not panel(img)
                and read_menu(img) is None
                and self.images.order(img) == self.order
            ),
            hold=0.10,
        )
        self.wait(0.38)
        return self.wait_party(panel, self.order, timeout=8, retry=retry)

    def ready(self, step):
        self.command(step.turn)
        for a, b, after in swaps(self.order, step.front):
            self.log(f"调整站位 {a + 1} ↔ {b + 1}")
            original = self.open_panel(a)
            retry = self.click_checked(
                SLOTS[b],
                lambda img: (
                    panel(img)
                    and self.images.order(img) == self.order
                    and similarity(original[85:345, 15:310], img[85:345, 15:310]) > 0.82
                ),
            )
            self.wait(0.45)
            self.command(expected=after, retry=retry)
        if self.order[:3] != step.front:
            raise RuntimeError("前排未就位")

    def special_click(self, locate_button):
        # 仅在按下消息尚未发送时重试，防止切回或多消耗次数。
        clicks = ClickAttempts()
        while True:
            frame = self.capture()
            point = locate_button(frame)
            if point is None or self.images.order(frame) != self.order:
                raise RuntimeError(f"{self.step.label} · 按钮或队伍已变化，未点击")
            if self.click(point, clicks):
                return frame
            self.wait(0.18)

    def change_form(self, step):
        if self.order[:3] != step.front or step.actor not in step.front:
            raise RuntimeError("切换形态前队伍已变化")
        slot = self.order.index(step.actor)
        person = self.doc["team"]["members"][step.actor - 1]
        target = step.form_target
        if changes_portrait(person) and not target:
            raise RuntimeError("请为可怜选择目标头像或保持")
        if target:
            def identify(frame):
                if self.images.order(frame) == self.order:
                    return self.images.current_form(frame, slot, step.actor)

            ready = self.wait_frame(manual_command, timeout=6, identity=identify)
            if identify(ready) == target:
                self.log(f"{step.label} · 当前头像已匹配，跳过 CHANGE")
                return
        ref = self.open_panel(slot)
        if is_tezuka(person):
            return self.tezuka_form(step, person, ref)

        def button(f):
            if not panel(f):
                return None
            if target and self.images.current_form(f, slot, step.actor) != 3 - target:
                return None
            return form_point(f, person)

        self.wait_frame(
            button, timeout=5,
            timeout_error=lambda: RuntimeError(f"{step.label} · 未识别到可用按钮，未点击"),
        )
        self.special_click(button)
        self.wait(0.50)

        def changed(f):
            return manual_command(f) and (
                not target or self.images.current_form(f, slot, step.actor) == target
            )

        self.wait_party(changed, self.order, timeout=8)
        self.log(f"{step.label} · 已核对形态和队伍")

    def tezuka_form(self, step, person, ref):
        # 鬼神化不改变头像，按当前面板决定是否发动，不按轴行数推算持续时间。
        def same_panel(f):
            return panel(f) and similarity(ref[85:345, 15:310], f[85:345, 15:310]) >= 0.82

        remaining = None

        def read(f):
            nonlocal remaining
            remaining = ghost_turns(f) if self.images.order(f) == self.order else None
            return remaining

        self.wait_frame(same_panel, 5, identity=read)
        if remaining == 0:
            self.special_click(lambda f: form_point(f, person) if same_panel(f) else None)
            self.wait(0.50)

            def confirmed(f):
                if manual_command(f):
                    return "command" if self.images.order(f) == self.order else None
                return read(f) or None

            frame = self.wait_frame(lambda f: manual_command(f) or same_panel(f), 8, identity=confirmed)
            if manual_command(frame):
                self.log(f"{step.label} · 已点击鬼神化并返回指令页")
                return
        else:
            self.log(f"{step.label} · 鬼神化剩余 {remaining} 回合，跳过重复发动")

        # 部分画面仍停留在技能页。只在同一角色的倒计时仍显示时取消一次。
        fresh = self.capture()
        if manual_command(fresh):
            self.wait_party(manual_command, self.order, timeout=6)
            return
        if not same_panel(fresh) or not read(fresh):
            raise RuntimeError(f"{step.label} · 鬼神化倒计时未确认，未发送取消键")
        self.panel_key(cancel=True)
        self.wait_party(manual_command, self.order, timeout=6)
        self.log(f"{step.label} · 已确认鬼神化剩余 {remaining} 回合，继续战斗轴")

    def side_skill(self, step):
        if self.order[:3] != step.front:
            raise RuntimeError("右侧技能使用前队伍已变化")
        self.command(expected=self.order)
        count = None

        def ready(f):
            # Alt 发动时图标仍亮，快捷键文字暂时隐藏；暗屏期间不能判定
            # 按钮已消失。先确认「开始行动」恢复正常亮度。
            return cv2.mean(f[550:626, 1120:1215])[2] > 150 and manual_command(f)

        def button(f):
            nonlocal count
            if ready(f):
                present, count = side_button(f)
                if present and count != 0:
                    return SIDE_POINT
            return None

        self.wait_frame(
            button, timeout=5,
            timeout_error=lambda: RuntimeError(f"{step.label} · 未识别到可用的 Alt 按钮"),
        )
        self.special_click(button)
        self.wait(0.55)

        def used(f):
            if not ready(f):
                return False
            present, remaining = side_button(f)
            return not present or (
                count is not None and remaining is not None and remaining < count
            )

        self.wait_party(used, self.order, timeout=8)
        self.log("已确认右侧技能按钮消失或次数减少")

    def panel_key(self, *, cancel=False):
        self.wait()
        if self.control.version != self.version:
            raise RuntimeError("技能页按键前画面已失效")
        if self.cfg.use_mouse or (
            self.cfg.restore_cursor and foreground() == self.window.hwnd
        ):
            self.window.check()
            if foreground() != self.window.hwnd:
                raise RuntimeError("前台游戏失焦，未发送技能页按键")
            skill_key(False, cancel=cancel)
            try:
                # 暂停也必须先释放按键，避免持续按住而跳过整页。
                sleep(0.065)
            finally:
                skill_key(True, cancel=cancel)
        else:
            if self.cfg.enhanced:
                self.window.ready()
                self.window.activate()
                self.window.ready()
            self.window.check()
            vk, flags = (0x08, 0x000E0001) if cancel else (0x28, 0x01500001)
            self.window.post(0x100, vk, flags)
            try:
                sleep(0.065)
            finally:
                self.window.check()
                self.window.post(0x101, vk, flags | 0xC0000000)

    def down(self):
        self.panel_key()
        self.wait(0.45)
        return self.wait_frame(panel, 4)

    def focus_for_paging(self):
        if self.window.focus_for_paging():
            self.log("后台方向键未生效，已请求从助手切回游戏翻页")
        if foreground() != self.window.hwnd:
            self.log("请切回游戏 · 后台方向键未生效，等待游戏前台后继续翻页")
            for _ in range(180):
                self.wait(0.25)
                self.window.check()
                if foreground() == self.window.hwnd:
                    break
            else:
                raise RuntimeError("等待游戏前台超时，未继续翻页")
        self.wait(0.25)
        fresh = self.wait_party(panel, self.order, timeout=4)
        if foreground() != self.window.hwnd:
            raise RuntimeError("游戏失去焦点，未继续翻页")
        self.log("已确认游戏前台和队伍，继续核对技能列表")
        return fresh

    def save_paging_failure(self, before, after, index):
        # 上下分别为本次翻页尝试前后，仅保留技能列表。
        path = ROOT / "diagnostics" / "last_skill_paging.png"
        try:
            path.parent.mkdir(exist_ok=True)
            pair = cv2.vconcat([f[130:510, 350:1260] for f in (before, after)])
            ok, data = cv2.imencode(".png", pair)
            if not ok:
                raise ValueError("无法编码技能列表截图")
            path.write_bytes(data.tobytes())
            self.log(
                f"第 {index} 项翻页失败 · 选中行 {scan_focus(before)} → "
                f"{scan_focus(after)} · 翻页前后截图 {path}"
            )
        except (OSError, ValueError, cv2.error) as exc:
            self.log(f"未能保存翻页诊断图 · {exc}")

    def scroll_skill(self, previous, index):
        initial = previous
        for attempt in range(1, MAX_ATTEMPTS + 1):
            background = self.cfg.restore_cursor and foreground() != self.window.hwnd
            frame = self.down()
            if self.images.order(frame) != self.order:
                raise RuntimeError("技能翻页后队伍不匹配")
            if similarity(previous[85:345, 15:310], frame[85:345, 15:310]) < 0.82:
                raise RuntimeError("技能翻页时角色面板已变化")
            if moved(previous, frame):
                return frame
            if attempt < MAX_ATTEMPTS:
                if background:
                    # 切换焦点期间列表可能已移动，重新识别后再决定是否发键。
                    fresh = self.focus_for_paging()
                    if (
                        similarity(previous[85:345, 15:310], fresh[85:345, 15:310])
                        < 0.82
                    ):
                        raise RuntimeError("切回游戏后角色面板已变化")
                    if moved(previous, fresh):
                        return fresh
                    frame = fresh
                self.log(
                    f"第 {index} 项技能尚未定位，重试翻页 {attempt + 1}/{MAX_ATTEMPTS}"
                )
            previous = frame
        self.save_paging_failure(initial, frame, index)
        if not self.cfg.use_mouse and not self.cfg.restore_cursor:
            raise RuntimeError(
                "窗口按键消息未能翻页，请改用「后台点击复位」或「前台鼠标」"
            )
        raise Recover(f"技能列表多次翻页未生效 · 第 {index} 项 · {self.cfg.input_mode}")

    def action_panel(self, step):
        if self.order[:3] != step.front or step.actor not in step.front:
            raise RuntimeError("选择技能前排顺序不匹配")
        ref = self.open_panel(self.order.index(step.actor))
        want = step.limiter
        if want is None:
            return ref
        initial = limiter_state(ref)
        if initial is None:
            self.log(f"{step.label} · 未识别到伤害限制器，跳过开关")
            return ref
        label = "ON" if want else "OFF"
        if initial == want:
            self.log(f"{step.label} · 伤害限制器已是 {label}")
            return ref

        def matches(frame, state):
            return (
                panel(frame)
                and similarity(ref[85:345, 15:310], frame[85:345, 15:310]) >= 0.82
                and limiter_state(frame) is state
            )

        # 只在当前角色的开关仍为原状态时点击。动画期间不重复切换。
        self.special_click(lambda frame: LIMITER_POINT if matches(frame, initial) else None)
        self.wait(0.30)
        updated = self.wait_party(lambda frame: matches(frame, want), self.order, timeout=6)
        self.log(f"{step.label} · 已确认伤害限制器 {label}")
        return updated

    def skill(self, step):
        person = self.doc["team"]["members"][step.actor - 1]
        item = next(v for v in person["skills"] if v["skill"] == step.skill)
        ref = self.action_panel(step)
        # 两个专属技能由游戏自动切形态。旧队伍没有预览时也能在选技能前补录。
        if changes_portrait(person) and step.name in KAREN_FORMS and change_visible(ref):
            self.images.add_change_portrait(step.actor, change_preview(ref))
            self.log(f"「{step.name}」由游戏自动切至{KAREN_FORMS[step.name]}形态")
        index = item["index"]
        f = ref
        for count in range(len(person["skills"]) + 2):
            if similarity(ref[85:345, 15:310], f[85:345, 15:310]) < 0.82:
                raise RuntimeError("翻页时角色面板已改变")
            found = locate(self.images, f, person, item)
            if found:
                line, current = found
                if count or index > 3:
                    self.log(f"已定位「{current}」· 第 {index} 项 · 屏幕第 {line} 行")
                break
            if count == 0:
                channel = (
                    "前台方向键"
                    if self.cfg.use_mouse
                    or (self.cfg.restore_cursor and foreground() == self.window.hwnd)
                    else "窗口按键消息"
                )
                self.log(
                    f"查找「{step.name}」· 第 {index} 项 · {self.cfg.input_mode} · {channel}"
                )
            if count == len(person["skills"]) + 1:
                raise RuntimeError(f"遍历后未找到「{step.name}」，请检查角色技能列表")
            f = self.scroll_skill(f, index)
        names = [form["name"] for form in item["forms"]]
        if current != step.name:
            score, point = switch_icon(f, line, template("switch"))
            if score < 0.81:
                raise RuntimeError("技能形态不符，未找到切换按钮")
            retry = self.click_checked(
                point,
                lambda img: (
                    panel(img)
                    and self.images.order(img) == self.order
                    and self.images.visible_name(img, step.actor, line, names)
                    == current
                    and switch_icon(img, line, template("switch"))[0] >= 0.81
                ),
            )
            self.wait(0.80)
            f = self.wait_frame(
                lambda img: (
                    panel(img)
                    and self.images.visible_name(img, step.actor, line, names)
                    == step.name
                ),
                8,
                retry=retry,
            )
        now = self.capture()

        def same_form(image):
            return (
                not any(form.get("element") for form in item["forms"])
                or self.images.visible_name(image, step.actor, line, names) == step.name
            )

        def same_skill(img):
            return (
                panel(img)
                and self.images.order(img) == self.order
                and skill_offset(img) == skill_offset(f)
                and same_form(img)
                and similarity(ref[85:345, 15:310], img[85:345, 15:310]) >= 0.82
                and similarity(title_strip(f, line), title_strip(img, line)) >= 0.87
            )

        if not same_skill(now):
            raise RuntimeError("技能选择画面已变化")
        if not usable(now, line):
            self.wait(0.15)
            now = self.capture()
            if not same_skill(now):
                raise RuntimeError("复核灰色技能时画面已变化")
            if not usable(now, line):
                self.log(f"{step.label} · 技能为灰色，改用普攻")
                return self.choose_default(step, now)
        x, y = ((710, 194), (690, 317), (669, 441))[line - 1]
        retry = self.click_checked(
            (x, y + skill_offset(now)),
            lambda img: same_skill(img) and usable(img, line),
        )
        self.wait(0.42)
        if step.target:
            retry, closed = self.target(step.target, retry)
            # 选人遮罩下也可能看得见「开始行动」。提示消失且站位稳定才算完成。
            self.wait_party(closed, self.order, retry=retry)
        else:
            current = self.command(expected=self.order, retry=retry)
            if step.enemy:
                self.select_enemy(step.enemy, current)

    def default_action(self, step):
        self.choose_default(step, self.action_panel(step))

    def choose_default(self, step, ref):
        # 原技能的友方选人提示不适用于普攻，双体敌方目标仍然保留。
        retry = self.click_checked(
            (158, 438),
            lambda f: panel(f) and self.images.order(f) == self.order
            and similarity(ref[85:345, 15:310], f[85:345, 15:310]) >= 0.82,
        )
        self.wait(0.42)
        current = self.command(expected=self.order, retry=retry)
        if step.enemy:
            self.select_enemy(step.enemy, current)

    def select_enemy(self, number, frame):
        from .spiral_enemies import enemy_bars, marked

        bars = enemy_bars(frame)
        if len(bars) < 2:
            # 等待特效消失，防止单帧遮挡让目标误切到另一只。
            self.wait(0.16)
            frame = self.command(expected=self.order)
            bars = enemy_bars(frame)
        if not bars:
            raise RuntimeError("未核对到双体敌方血条，未点击目标")
        if number not in bars:
            number = next(iter(bars))
            self.log(f"指定目标已不在场，改为攻击剩余的 {number} 号")
        x, y = bars[number]
        retry = self.click_checked(
            (x, y+49), lambda f: manual_command(f) and number in enemy_bars(f)
            and not marked(f, number)
        )
        self.wait(0.2)
        self.wait_frame(lambda f: manual_command(f) and marked(f, number),
                        timeout=6, retry=retry)
        self.log(f"已确认攻击目标 · {number} 号")

    def target_closed(self, frame):
        if not manual_command(frame):
            return False
        screen = self.detector.scan(frame)
        self.check_outcome(screen)
        return not ally_prompt(screen)

    def target(self, actor, retry=None):
        slot = self.order.index(actor)
        key = f"target_{slot + 1}"
        name = self.images.names[actor]
        point = SLOTS[slot]

        def selectable(frame):
            if target_page(frame):
                return self.images.matches_slot(frame, slot, actor)
            screen = self.detector.scan(frame)
            self.check_outcome(screen)
            if ally_prompt(screen):
                return self.images.matches_slot(frame, slot, actor)
            # 旧版校准模板只在非指令、非技能页面使用，避免普通头像误命中。
            if not screen.get(key) or command_page(frame) or panel(frame):
                return False
            x, y = screen.get(key)
            return abs(x - point[0]) <= 60 and abs(y - point[1]) <= 60

        confirmed = self.wait_frame(
            selectable,
            timeout=10,
            retry=retry,
            timeout_error=lambda: RuntimeError(
                f"未确认友方目标「{name}」的第 {slot + 1} 位头像，请检查选人提示或校准目标页"
            ),
        )
        self.log(f"选择友方目标 · {name} · 当前第 {slot + 1} 位头像")
        verify = self.click_checked(point, selectable)
        self.wait(0.4)
        # 局部识别命中时，command_page 已排除选人页，不必每帧全屏 OCR。
        return verify, manual_command if target_page(confirmed) else self.target_closed

    def action_timeout(self, before, frame, *, can_retry):
        def regions(image):
            return cv2.vconcat([
                image[0:96, 130:350], image[410:506, 20:240],
                image[0:96, -220:], image[544:640, -220:],
            ])

        path = ROOT / "diagnostics" / "last_axis_action.png"
        try:
            path.parent.mkdir(exist_ok=True)
            comparison = cv2.hconcat([regions(before), regions(frame)])
            ok, data = cv2.imencode(".png", comparison)
            if not ok:
                raise ValueError("无法编码截图")
            path.write_bytes(data.tobytes())
            self.log(f"开始行动待复核 · {self.step.label} · 左侧点击前，右侧等待后 · {path}")
        except (OSError, ValueError, cv2.error) as exc:
            self.log(f"无法保存行动诊断图 · {exc}")
        if self.cfg.use_mouse:
            hint = "请检查游戏是否在前台且无遮挡。"
        elif self.cfg.restore_cursor:
            hint = "请检查游戏与助手权限、窗口位置，或改用「前台鼠标」。"
        else:
            hint = "本机此前的后台消息未能触发操作，建议改用「后台点击复位」。"
        return ActionTimeout(
            f"已用「{self.cfg.input_mode}」发送「开始行动」，6 秒后无法确认是否生效，停止补点。{hint}",
            can_retry=can_retry,
        )

    def attack(self, step):
        f = self.command(expected=self.order)
        if self.order[:3] != step.front:
            raise RuntimeError("开始行动前队伍已变化")
        clicks = ClickAttempts()
        while not clicks.exhausted:
            sent_version = self.version
            try:
                return self.submit(step, f, clicks)
            except ActionTimeout as error:
                if sent_version != self.version or f[448:474, 90:180].std() < 2:
                    raise
                turn = ocr_turn(f)
                if not turn:
                    self.log("无法确认提交前的 TURN，不补点")
                    raise

                current = None
                stable = error.can_retry

                def check_page(image):
                    nonlocal stable
                    matched = manual_command(image)
                    stable = stable and matched
                    return matched

                def identify(image):
                    nonlocal current, stable
                    current = ocr_turn(image) if self.images.order(image) == self.order else None
                    stable = stable and current == turn
                    return current

                loading = Loading(self.log)
                latest = self.wait_frame(check_page, 5, identity=identify, loading=loading)
                self.wait()
                if self.control.version != sent_version:
                    raise
                if not step.level and current == turn + 1 == step.advance_to:
                    self.log(f"连续两帧确认 T{turn} → T{current}，开始行动已生效，不补点")
                    return
                if not stable or loading.reported:
                    self.log(f"行动复核 T{turn} → T{current}，未能确认一直停留在原指令页，不补点")
                    raise
                # OCR 期间游戏可能已响应。补点前重新取帧，并核对前排 SP 区域。
                fresh = self.capture()
                original = badge(f)
                if (
                    self.version != sent_version
                    or not manual_command(fresh)
                    or self.images.order(fresh) != self.order
                    or original is None or original.queued
                    or badge(latest) != original or badge(fresh) != original
                    or not unchanged_digits(latest[448:474, 147:180], fresh[448:474, 147:180], 0.85)
                    or not same_front_sp(f, fresh)
                ):
                    self.log(f"T{turn} 指令页、站位、OD 或前排 SP 未通过一致性检查，不补点")
                    raise
                if clicks.exhausted:
                    raise Recover(f"开始行动 {clicks.sent} 次仍在 T{turn} 指令页")
                self.log(
                    f"确认仍在 T{turn}，重试开始行动 {clicks.sent + 1}/{clicks.limit}"
                )
                f = fresh

    def start_action(self, before, clicks):
        # 定位被打断时未发按下消息。重新核实当前画面后才允许提交。
        waiting = False
        while True:
            if isinstance(self.window, BackgroundWindow) and not self.window.cursor_idle():
                if not waiting:
                    self.log("开始行动前检测到手动输入，等待鼠标稳定后重新确认指令页")
                    waiting = True
            elif self.click((1175, 590), clicks, hold=0.09):
                return
            self.wait(0.08)
            current = self.command(expected=self.order)
            if (
                panel(current)
                or read_menu(current)
                or badge(current) != badge(before)
                or not unchanged_digits(before[445:480, 90:180], current[445:480, 90:180], 0.80)
                or not same_front_sp(before, current)
            ):
                raise RuntimeError("重新定位期间指令页已变化，未开始行动")

    def submit(self, step, f, clicks):
        if step.level:
            # 决策窗口可能只有一帧。首次模板加载放在提交行动前。
            from .overdrive import digits

            for level in (1, 2, 3):
                digits(level)
            read_menu(f)
            badge(f)
            with frames(self.window) as grab:
                # 在提交行动前检查高速取帧接口，避免在动画中途才发现窗口不可读。
                sample = grab()
                if (
                    not manual_command(sample)
                    or self.images.order(sample) != self.order
                ):
                    self.log("高速截图尚未确认头像，重新核对指令页")
                    f = self.wait_party(
                        manual_command, self.order, timeout=8, source=grab
                    ).copy()
                self.start_action(f, clicks)
                self.reserve(f, step.level, grab)
        else:
            self.start_action(f, clicks)
            self.wait_departure(f)

    def wait_departure(self, before):
        # 高频局部检测，不在短动画中做全屏 OCR。丢帧后只允许确认推进，禁止补点。
        end = self.control.active_time() + 6
        loading = Loading(self.log)
        last = before
        previous = None
        uninterrupted = True
        while self.control.active_time() < end + (0.35 if previous is not None else 0):
            image = loading.read(self.capture)
            if image is not None:
                last = image
            if image is None or not command_page(image):
                uninterrupted = False
                if image is not None and not (panel(image) or target_page(image) or read_menu(image)):
                    if previous == self.version:
                        return
                    previous = self.version
                    self.wait(0.045)
                    continue
            previous = None
            self.wait(0.045)
        raise self.action_timeout(before, last, can_retry=uninterrupted)

    def reserve(self, before, level, grab=None):
        tracker = Reservation(bar_light(before))
        od_clicks = ClickAttempts()
        start = monotonic()
        version = self.version
        departed = False
        returned_since = None
        return_frames = 0
        sent_at = None
        reported_return = False
        # 前台模式事先将光标定位至入口。出现亮色后不再执行常规点击的移动等待。
        prepared = (
            self.window.prepare_click(ENTRY)
            if isinstance(self.window, ForegroundWindow)
            else None
        )
        worker = ThreadPoolExecutor(max_workers=1)
        pending = None
        checked = start
        try:
            while True:
                f = self.capture(grab)
                if version != self.version:
                    raise RuntimeError("后置 OD 预约期间暂停，窗口时机已改变，停止补点")
                if read_menu(f):
                    self.log("已进入 OD 选择菜单")
                    return
                if pending is not None and pending.done():
                    self.check_outcome(pending.result(), True)
                    pending = None
                now = monotonic()
                if command_page(f):
                    if departed:
                        # 行动切换时按钮可能短暂重现。此时只核对预约暗标和选档菜单。
                        if sent_at is not None:
                            tracker.update(f, now, level, allow_click=False)
                            if tracker.queued:
                                self.log(f"已确认后置 OD{level} 预约，等待选档菜单")
                                return
                        if returned_since is None:
                            returned_since = now
                        return_frames += 1
                        if not reported_return:
                            self.log(f"后置 OD{level} · 提交后 {now - start:.3f} 秒再次看到指令按钮，继续核对")
                            reported_return = True
                        if (
                            return_frames >= 3
                            and now - returned_since >= 0.65
                            and now - start >= 1.5
                            and (sent_at is None or now - sent_at >= 1.2)
                            and not tracker.dark_frames
                            and manual_command(f)
                            and self.images.order(f) is not None
                        ):
                            raise RuntimeError(
                                f"指令页持续显示 {now - returned_since:.1f} 秒，未确认后置 OD{level} "
                                f"预约或选档菜单，已点击 {tracker.attempts} 次，未重复提交行动"
                            )
                    elif now - start >= 6.0:
                        raise self.action_timeout(before, f, can_retry=True)
                    # 仍在起始页时不点 OD。给客户端留出处理按键的时间。
                    self.wait(0.01)
                else:
                    departed = True
                    returned_since = None
                    return_frames = 0
                    # 以实际发送完成时间为准，给画面留出反馈时间，避免连续点击取消预约。
                    can_send = sent_at is None or now - sent_at >= 0.20
                    if tracker.update(f, now, level, allow_click=can_send):
                        if prepared is None:
                            if not self.click(ENTRY, od_clicks):
                                tracker.attempts -= 1
                                tracker.last_try = -100.0
                                continue
                        else:
                            self.wait()
                            if self.control.version != version:
                                raise RuntimeError("预约已暂停")
                            self.window.click_prepared(ENTRY, prepared)
                        sent_at = monotonic()
                        if tracker.attempts == 1:
                            self.log(
                                f"后置 OD{level} · 行动提交后 {now - start:.3f} 秒首次尝试预约"
                            )
                    if pending is None and now - checked > 0.40:
                        pending = worker.submit(self.detector.scan, f.copy())
                        checked = now
                    if tracker.queued:
                        self.log(
                            f"已确认 OD 预约，累计点击 {tracker.attempts} 次，等待我方行动结束"
                        )
                        return
                # 持续取帧，不在两帧间固定睡眠。
                self.wait()
        finally:
            worker.shutdown(wait=False, cancel_futures=True)
