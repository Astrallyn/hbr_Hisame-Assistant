"""仅向已绑定的窗口投递按键。临时定位光标需要单独选择。"""

import ctypes as c
import logging
import os
from .feedback import CursorMoved, SENT_WITH_INTERFERENCE
from ctypes import wintypes as w
from time import sleep

from .window import (
    GameWindow,
    client_point,
    api,
    u,
    pressed,
    to_screen,
    pid_of,
    foreground,
    H,
    U,
    INT,
    P,
)

# WM_ACTIVATE / WA_ACTIVE，调用超时或目标退出时中止。
notify = api(u, "SendMessageTimeoutW", c.c_ssize_t, H, U, w.WPARAM, w.LPARAM, U, U, P)
get_cursor = api(u, "GetCursorPos", INT, P)
set_cursor = api(u, "SetCursorPos", INT, INT, INT)
monitor_at = api(u, "MonitorFromPoint", H, w.POINT, U)
set_foreground = api(u, "SetForegroundWindow", INT, H)

WM_ACTIVATE, WA_ACTIVE = 0x0006, 1
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP = 0x200, 0x201, 0x202
HOLD_SECONDS = 0.018
# PostMessage 只保证入队。松手后让光标多停留约两帧（30 FPS），再复位。
RESTORE_DELAY = 0.080


def cursor():
    pt = w.POINT()
    if not get_cursor(c.byref(pt)):
        raise c.WinError(c.get_last_error())
    return pt.x, pt.y


def move(xy):
    if not set_cursor(*xy):
        raise c.WinError(c.get_last_error())


def target_point(hwnd, xy):
    point = w.POINT(*xy)
    if not to_screen(hwnd, c.byref(point)) or not monitor_at(point, 0):
        raise RuntimeError("按钮不在可见显示器范围内，未移动光标")
    return point.x, point.y


def manual_input():
    return any(pressed(k) & 0x8000 for k in (1, 2, 4, 5, 6, 16, 17, 18))


class BackgroundWindow(GameWindow):
    def __init__(self, title, stop, *, restore=False):
        super().__init__(title)
        self.stop = stop
        self.restore = restore

    def cursor_idle(self):
        if not self.restore:
            return True
        origin = cursor()
        sleep(0.10)
        return cursor() == origin and not manual_input()

    def ready(self):
        size = self.check()
        if self.stop():
            raise RuntimeError("已暂停或停止，取消后台点击")
        return size

    def activate(self):
        result = c.c_size_t()
        c.set_last_error(0)
        if not notify(self.hwnd, WM_ACTIVATE, WA_ACTIVE, 0, 0x22, 350, c.byref(result)):
            err = c.get_last_error()
            if err == 5:
                raise PermissionError("游戏拒绝窗口消息，请检查助手与游戏权限")
            raise RuntimeError(f"激活通知超时或失败（错误 {err}），未点击")

    def focus_for_paging(self):
        """后台点击复位或前台键盘获准时，可由助手把焦点交给绑定游戏。"""
        self.ready()
        active = foreground()
        if not self.restore or not active or pid_of(active) != os.getpid():
            return False
        return bool(set_foreground(self.hwnd))

    def press(self, point, hold=HOLD_SECONDS):
        self.post(WM_LBUTTONDOWN, 1, point)
        try:
            sleep(hold)
        finally:
            # 停止或异常也要向原窗口释放。句柄失效或被其他进程复用时禁止投递。
            if pid_of(self.hwnd) != self.pid:
                raise RuntimeError("原游戏窗口已失效，停止投递")
            self.post(WM_LBUTTONUP, 0, point)

    def click(self, xy, *, hold=HOLD_SECONDS, verify=None):
        return self.at_point(xy, lambda point: self.press(point, hold), verify=verify)

    def scroll(self, xy, ticks):
        scroll = super().scroll
        return self.at_point(xy, lambda _: scroll(xy, ticks))

    def at_point(self, xy, perform, *, verify=None):
        size = self.ready()
        x, y = client_point(xy, size)
        if self.restore and manual_input():
            raise CursorMoved("检测到手动按键，暂不定位")
        self.activate()
        # 激活通知可能阻塞，等它返回再验证即将自动消失的目标。
        if verify is not None and not verify():
            return False
        current = self.ready()
        if current != size:
            x, y = client_point(xy, current)
        point = (y << 16) | x
        if not self.restore:
            self.post(WM_MOUSEMOVE, 0, point)
            perform(point)
            return

        target = target_point(self.hwnd, (x, y))
        if manual_input():
            raise CursorMoved("检测到手动按键，取消光标定位")
        origin = cursor()
        move(target)
        displaced = False
        try:
            current = client_point(xy, self.ready())
            if target_point(self.hwnd, current) != target or current != (x, y):
                raise RuntimeError("游戏窗口发生移动，未点击")
            if manual_input():
                raise CursorMoved("检测到手动按键，取消点击")
            if cursor() != target:
                displaced = True
                raise CursorMoved("定位时鼠标移动，未点击")
            perform(point)
            sleep(RESTORE_DELAY)
        finally:
            # 已发出按下时禁止在此处补点。保留用户的新位置，交给上层核对结果。
            if not displaced:
                if manual_input() or cursor() != target:
                    displaced = True
                    logging.info("鼠标已移动或正在使用，跳过复位，保留当前位置")
                elif origin != target:
                    move(origin)
                    if cursor() != origin:
                        displaced = True
                        logging.info("复位时光标位置已改变，不再移动，继续核对游戏画面")
        if displaced or manual_input():
            return SENT_WITH_INTERFERENCE

    def pickup(self):
        self.ready()
        self.activate()
        self.ready()
        super().pickup()

    def escape(self):
        self.ready()
        self.activate()
        self.ready()
        super().escape()
