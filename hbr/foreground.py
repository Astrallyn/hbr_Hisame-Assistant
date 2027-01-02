"""用户主动选用的前台输入，绝不激活窗口或自动取得焦点。"""

import ctypes as c
from ctypes import wintypes as w
from time import monotonic, sleep
from .feedback import nonblank
from .window import GameWindow, client_point, api, foreground, to_screen, u, pressed, H, U, INT, P

window_at = api(u, "WindowFromPoint", H, w.POINT)
position = api(u, "GetCursorPos", INT, P)
metric = api(u, "GetSystemMetrics", INT, INT)
send_input = api(u, "SendInput", U, U, P, INT)


class MouseInput(c.Structure):
    _fields_ = [
        ("dx", w.LONG),
        ("dy", w.LONG),
        ("data", U),
        ("flags", U),
        ("time", U),
        ("extra", c.c_size_t),
    ]


class Input(c.Structure):
    _fields_ = [("kind", U), ("mouse", MouseInput)]


def normalize_axis(point, origin, span):
    """映射到虚拟桌面对应像素的中心，允许副显示器原点为负。"""
    if not origin <= point < origin + span:
        raise RuntimeError("按钮位于可见桌面以外，已停止")
    return ((point - origin) * 65536 + 32768) // span


def mouse_event(flags, dx=0, dy=0, *, data=0):
    event = Input(0, MouseInput(dx=dx, dy=dy, flags=flags, data=data))
    if send_input(1, c.byref(event), c.sizeof(event)) != 1:
        raise RuntimeError("前台鼠标输入未送达，请检查窗口权限")


class ForegroundWindow(GameWindow):
    def __init__(self, title, stop):
        super().__init__(title)
        self.stop = stop

    def ensure_active(self):
        size = self.check()
        if self.stop() or foreground() != self.hwnd:
            raise RuntimeError("停止键已按下或游戏失去焦点，停止前台操作")
        return size

    def await_focus(self, log, seconds=45):
        log(f"请在 {seconds} 秒内切换到游戏主窗口，保持前台无遮挡。期间请勿操作鼠标。")
        end = monotonic() + seconds
        while foreground() != self.hwnd:
            self.check()
            if self.stop() or monotonic() >= end:
                raise RuntimeError("已停止或等待游戏前台超时")
            sleep(0.1)
        sleep(0.75)
        self.ensure_active()

    def capture(self):
        self.ensure_active()
        return nonblank(self.visible_frame())

    def prepare_click(self, xy):
        pt = w.POINT(*client_point(xy, self.ensure_active()))
        if not to_screen(self.hwnd, c.byref(pt)) or window_at(pt) != self.hwnd:
            raise RuntimeError("目标位置存在遮挡，未点击")
        if any(pressed(k) & 0x8000 for k in (1, 2, 4, 16, 17, 18)):
            raise RuntimeError("检测到手动输入，未点击")
        # MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK
        dx = normalize_axis(pt.x, metric(76), metric(78))
        dy = normalize_axis(pt.y, metric(77), metric(79))
        mouse_event(0xC001, dx, dy)
        return pt

    def click_prepared(self,xy,pt,hold=0.022):
        self.check_target(xy,pt)
        mouse_event(2)
        try:
            sleep(hold)
        finally:
            mouse_event(4)

    def click(self, xy, *, hold=0.09, verify=None):
        pt=self.prepare_click(xy)
        for delay in (0.06, 0.06):
            sleep(delay)
            self.check_target(xy, pt)
        if verify is not None and not verify():
            return False
        self.click_prepared(xy,pt,hold)

    def check_target(self, xy, pt):
        current = w.POINT(*client_point(xy, self.ensure_active()))
        if not to_screen(self.hwnd, c.byref(current)) or (current.x, current.y) != (pt.x, pt.y):
            raise RuntimeError("游戏窗口位置变化，未点击")
        now = w.POINT()
        if not position(c.byref(now)):
            raise RuntimeError("无法读取鼠标位置，未点击")
        delta = (now.x - pt.x, now.y - pt.y)
        if max(map(abs, delta)) > 2:
            raise RuntimeError(f"光标相对目标偏移 {delta} 像素，未点击")
        if window_at(now) != self.hwnd:
            raise RuntimeError("光标处有其他窗口遮挡，未点击")
        if any(pressed(k) & 0x8000 for k in (1, 2, 4, 16, 17, 18)):
            raise RuntimeError("检测到鼠标按键或修饰键按下，未点击")

    def scroll(self, xy, ticks):
        pt = self.prepare_click(xy)
        sleep(0.1)
        self.check_target(xy, pt)
        mouse_event(0x0800, data=ticks * 120)

    def pickup(self):
        self.ensure_active()
        super().pickup()

    def escape(self):
        self.ensure_active()
        super().escape()
