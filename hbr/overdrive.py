"""国服 1280 × 720 的 OD 菜单识别。此模块只读取画面，不发送输入。"""

from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np
from .catalog import ROOT

ENTRY = (1186, 59)
CANCEL = (640, 634)
CENTERS = ((302, 360), (640, 360), (978, 360))
# OpenCV H 在 0～179。实测发光周期内，粉红约 166、青绿 84～86、黄 25～26。
HUES = ((154, 179), (69, 97), (16, 36))
AVAILABLE = "可选"
DISABLED = "灰色"
UNKNOWN = "待确认"


@lru_cache(maxsize=8)
def _template(name):
    path = ROOT / "templates" / "od" / (name + ".png")
    return cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_GRAYSCALE)


def _matches(bgr, key):
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    return float(cv2.matchTemplate(gray, _template(key), cv2.TM_CCOEFF_NORMED)[0, 0])


@lru_cache(maxsize=1)
def _ring():
    y, x = np.ogrid[-60:61, -60:61]
    rr = x * x + y * y
    return (rr > 22**2) & (rr < 60**2)


def _state(frame, level):
    x, y = CENTERS[level - 1]
    h, s, v = cv2.cvtColor(frame[y - 60 : y + 61, x - 60 : x + 61], cv2.COLOR_BGR2HSV)[
        _ring()
    ].T
    lo, hi = HUES[level - 1]
    hue = (lo <= h) & (h <= hi)
    if level == 1:
        hue |= h < 7
    lit = float(np.mean(hue & (s >= 60) & (v >= 100)))
    gray = float(np.mean((s < 23) & (v >= 65)))
    hint = _matches(frame[466:504, x - 20 : x + 20], f"key{level}")
    if lit >= 0.58 and hint >= 0.75:
        return AVAILABLE
    if gray >= 0.78 and hint < 0.55:
        return DISABLED
    return UNKNOWN


@dataclass(frozen=True)
class ODMenu:
    states: tuple[str, ...]

    @property
    def consistent(self):
        # 可用等级从 1 开始连续，灰色或不确定的低档不能越过。
        n = self.states.count(AVAILABLE)
        return self.states == (AVAILABLE,) * n + (DISABLED,) * (3 - n)

    def hits(self):
        result = {"od_menu": CANCEL, "od_cancel": CANCEL}
        if self.consistent:
            for level, state in enumerate(self.states, 1):
                if state == AVAILABLE:
                    result[f"od_{level}"] = CENTERS[level - 1]
        return result

    def available(self, level):
        return type(level) is int and level in (1, 2, 3) and self.states[level - 1] == AVAILABLE

    def describe(self):
        return "    ".join(f"OD{i} {s}" for i, s in enumerate(self.states, 1))


def read_menu(frame):
    if frame is None or frame.shape != (720, 1280, 3):
        return None
    if _matches(frame[612:656, 594:686], "cancel") < 0.80:
        return None
    if any(
        _matches(frame[y - 23 : y + 23, x - 22 : x + 22], f"number{i}") < 0.75
        for i, (x, y) in enumerate(CENTERS, 1)
    ):
        return None
    return ODMenu(tuple(_state(frame, i) for i in (1, 2, 3)))


@lru_cache(maxsize=3)
def digits(level):
    return tuple(
        cv2.resize(_template(f"number{level}"), (j, j)) for j in (27, 29, 31, 33)
    )


@dataclass(frozen=True)
class Badge:
    level: int
    queued: bool


def badge(frame):
    """右上角表示可选上限；遮罩上的暗图标不能用作预约依据。"""
    if frame is None or frame.shape != (720, 1280, 3):
        return None
    patch = frame[34:84, 1161:1211]
    gray = cv2.cvtColor(patch[7:43, 7:43], cv2.COLOR_BGR2GRAY)
    hue, sat, _ = np.median(
        cv2.cvtColor(patch, cv2.COLOR_BGR2HSV).reshape(-1, 3), axis=0
    )
    if sat < 52:
        gray_icon = frame[25:93, 1152:1220]
        return (
            Badge(0, False)
            if sat < 26 and _matches(gray_icon, "inactive") > 0.72
            else None
        )
    for i, (lo, hi) in enumerate(HUES, 1):
        if not (lo <= hue <= hi or i == 1 and hue <= 6):
            continue
        if (
            max(
                cv2.minMaxLoc(cv2.matchTemplate(gray, d, cv2.TM_CCOEFF_NORMED))[1]
                for d in digits(i)
            )
            < 0.72
        ):
            return None
        # 实机 OD1～3 的亮态数字约 245～253，预约后约 122～131，光点避开中心。
        white = float(np.percentile(gray[5:31, 5:31], 97))
        if white >= 198:
            return Badge(i, False)
        if 78 <= white <= 156:
            return Badge(i, True)
    return None


def entry_on_command(frame):
    """只在确认 AUTO OFF 和开始行动后使用。灰色的右上角不提供入口。"""
    if frame is None or frame.shape != (720, 1280, 3):
        return None
    from .party_read import command_page

    if not command_page(frame):
        return None
    state = badge(frame)
    return ENTRY if state and state.level and not state.queued else None


def selection_point(previous, current, level):
    """仅同一菜单连续两帧状态一致时返回指定档位，不替换用户的等级。"""
    if type(level) is not int or level not in (1, 2, 3):
        raise ValueError("OD 等级仅支持 1、2、3")
    first = read_menu(previous)
    second = read_menu(current)
    if first is None or first != second:
        raise RuntimeError("OD 菜单状态不稳定，未选择")
    if not second.available(level):
        raise RuntimeError(f"OD{level} 不可选，未改用其他等级")
    return CENTERS[level - 1]


def inspect_window(title="HeavenBurnsRed", stop=lambda: False):
    """优先后台截图，权限不足时等待游戏前台，只读两帧。"""
    from time import monotonic, sleep
    from .window import GameWindow, foreground

    window = GameWindow(title)
    capture = window.capture
    try:
        first = capture()
    except PermissionError:
        deadline = monotonic() + 20
        while foreground() != window.hwnd:
            if stop() or monotonic() >= deadline:
                raise RuntimeError("无法后台截图，请在检测时切回游戏")
            sleep(0.2)
        capture = window.visible_frame
        first = capture()
    sleep(0.23)
    second = capture()
    menu = read_menu(second)
    if menu and menu == read_menu(first) and menu.consistent:
        return menu.describe()
    state = badge(second)
    if not menu and state is not None and state == badge(first):
        if not state.level:
            return "OD 暂不可选，右上角为灰色"
        return f"当前最高可选 OD{state.level} · " + (
            "预约成功" if state.queued else "尚未预约"
        )
    raise RuntimeError("未确认稳定的 OD 选择菜单，请保持菜单展开")


if __name__ == "__main__":
    from .window import dpi_aware

    dpi_aware()
    print(inspect_window())
