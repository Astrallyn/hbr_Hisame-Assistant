"""截帧状态、操作后的页面核对及重试上限。"""

from .vision import canonical
from .skirmish import DESTINATIONS as SKIRMISH_DESTINATIONS

MAX_ATTEMPTS = 3
INTERRUPTED_ATTEMPTS = 6
SENT_WITH_INTERFERENCE = object()
MAX_ESCAPES = 10
MAX_RESTARTS = 2


class CursorMoved(RuntimeError):
    """光标被移走或用户正在操作，尚未向游戏发出按下消息。"""


class ClickAttempts:
    """只统计已发送的点击。重试前由各流程重新识别目标和操作结果。"""

    def __init__(self):
        self.sent = 0
        self.limit = MAX_ATTEMPTS
        self.waiting = False

    @property
    def exhausted(self):
        return self.sent >= self.limit

    def send(self, window, point, log, *, hold=None, verify=None):
        try:
            kwargs = {} if hold is None else {"hold": hold}
            if verify is not None:
                kwargs["verify"] = verify
            result = window.click(point, **kwargs)
            if verify is not None and result is False:
                log("按下前画面已变化，取消点击")
                return False
        except CursorMoved:
            self.limit = INTERRUPTED_ATTEMPTS
            if not self.waiting:
                log("鼠标移动或手动输入中，未发送点击，重新核对画面后尝试")
            self.waiting = True
            return False
        self.sent += 1
        self.waiting = False
        if result is SENT_WITH_INTERFERENCE:
            self.limit = INTERRUPTED_ATTEMPTS
            log("点击已发送时检测到鼠标干扰，先核对结果，未生效再重试")
        return True


def send_click(window, point, log):
    """兼容单次输入调用，连续重试时应复用同一个 ClickAttempts。"""
    return ClickAttempts().send(window, point, log)


class BlankFrame(RuntimeError):
    """窗口有效且截图成功，但像素暂时为空。"""


class Recover(RuntimeError):
    """经过多次核对仍停在原页面，可尝试返回主页。"""


def nonblank(image):
    if image.max() < 12 or image[::10, ::10].std() < 2:
        raise BlankFrame("截图黑屏或空白，等待游戏加载后重试")
    return image


class Loading:
    def __init__(self, log):
        self.log = log
        self.reported = False

    def read(self, capture):
        try:
            return capture()
        except BlankFrame:
            if not self.reported:
                self.log("当前画面空白，等待游戏加载，期间不发送操作")
                self.reported = True
            return None


def destinations(step, key):
    if key in SKIRMISH_DESTINATIONS:
        return SKIRMISH_DESTINATIONS[key]
    if key == "ok":
        if "challenge_notice" in step.guards:
            return ("item_page",)
        if "item_page" in step.guards:
            return ("multiplier_page",)
        if "cost_checked" in step.guards:
            return ("team_screen", "deploy")
    return {
        "home": ("orb_menu", "boss"),
        "orb_menu": ("boss", "orb", "orb_left", "orb_right"),
        "boss": ("orb", "orb_left", "orb_right"),
        "orb_left": ("orb", "orb_right"),
        "orb_right": ("orb", "orb_left"),
        "orb": ("orb_detail", "challenge"),
        "challenge": ("challenge_notice", "item_page"),
        "item": ("item_selected",),
        "maximize": ("multiplier_selected",),
        "increase": ("multiplier_selected", "decrease"),
        "decrease": ("multiplier_selected", "increase"),
        "deploy": ("attack", "auto_on", "auto_off", "result", "prompt"),
        "auto_off": ("auto_on", "result", "prompt"),
        "auto_on": ("auto_off", "result", "prompt"),
        "next": ("prompt", "again", "home", "attack", "auto_on", "auto_off"),
        "again": ("item_page", "team_screen", "attack", "auto_off", "auto_on"),
        "quit": ("home", "orb_detail", "boss", "orb_menu"),
    }.get(key, ())


def multiplier_values(screen):
    return tuple(
        canonical(t)
        for t, (x, y), p in screen.words
        if p >= 0.79
        and 650 <= x <= 804
        and 475 <= y <= 545
        and canonical(t).startswith("x")
    )


def page_value(screen, key):
    # 连续调倍率、翻页和推进结算可能保留原按钮，需对照页内内容。
    if key in ("increase", "decrease"):
        return multiplier_values(screen)
    if key in ("orb_left", "orb_right"):
        return tuple(
            canonical(t)
            for t, (_, y), p in screen.words
            if p >= 0.79 and 520 <= y <= 590 and "光球" in t
        )
    if key == "next":
        return tuple(canonical(t) for t, _, p in screen.words if p >= 0.85)
    return ()


def result(step, key, before, screen):
    """返回 True 表示已推进，False 表示原操作仍可执行，None 表示尚无结论。"""
    if any(screen.get(k) is not None for k in destinations(step, key)):
        return True
    if key in ("next", "orb_left", "orb_right", "increase", "decrease"):
        old, new = page_value(before, key), page_value(screen, key)
        if old and new and new != old:
            return True
    if key == "ticket_ok" and before.ticket_multiplier != screen.ticket_multiplier:
        return None  # 票数变化时不能按上一次确认的数量补点
    if step.match(screen) != key:
        if key.startswith(("skill_", "slot_", "target_")) or key == "attack":
            return True
        return None
    if max(abs(a - b) for a, b in zip(before.get(key), screen.get(key))) > 6:
        return None
    if key in ("home", "orb_menu", "boss", "orb", "orb_left", "orb_right"):
        from .orb_page import valid_page

        if not valid_page(screen, key):
            return None
    return False
