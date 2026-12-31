"""Win32 后台适配器。不切换焦点，不移动系统鼠标，不回退到桌面点击。"""

import ctypes as c
from ctypes import wintypes as w
import os
from time import sleep
from .feedback import nonblank

SIZE = (1280, 720)
u, g = c.WinDLL("user32", use_last_error=True), c.WinDLL("gdi32", use_last_error=True)
H, INT, U, P = w.HANDLE, c.c_int, c.c_uint, c.c_void_p


def api(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = result, args
    return fn


get_dc = api(u, "GetDC", H, H)
release = api(u, "ReleaseDC", INT, H, H)
create_dc = api(g, "CreateCompatibleDC", H, H)
bitmap = api(g, "CreateCompatibleBitmap", H, H, INT, INT)
select = api(g, "SelectObject", H, H, H)
delete = api(g, "DeleteObject", INT, H)
delete_dc = api(g, "DeleteDC", INT, H)
render = api(u, "PrintWindow", INT, H, H, U)
pixels = api(g, "GetDIBits", INT, H, H, U, U, P, P, U)
rect = api(u, "GetClientRect", INT, H, P)
visible = api(u, "IsWindowVisible", INT, H)
minimized = api(u, "IsIconic", INT, H)
find_pid = api(u, "GetWindowThreadProcessId", U, H, P)
get_title = api(u, "GetWindowTextW", INT, H, w.LPWSTR, INT)
send = api(u, "PostMessageW", INT, H, U, w.WPARAM, w.LPARAM)
pressed = api(u, "GetAsyncKeyState", c.c_short, INT)
foreground = api(u, "GetForegroundWindow", H)
to_screen = api(u, "ClientToScreen", INT, H, P)


def dpi_aware():
    try:
        if not u.SetProcessDpiAwarenessContext(c.c_void_p(-4)):
            u.SetProcessDPIAware()
    except AttributeError:
        u.SetProcessDPIAware()


def title_of(hwnd):
    buf = c.create_unicode_buffer(1024)
    get_title(hwnd, buf, len(buf))
    return buf.value


def pid_of(hwnd):
    pid = U()
    find_pid(hwnd, c.byref(pid))
    return pid.value


def size_of(hwnd):
    r = w.RECT()
    if not rect(hwnd, c.byref(r)):
        return None
    return r.right, r.bottom


def windows():
    found = []

    @c.WINFUNCTYPE(INT, H, w.LPARAM)
    def visit(hwnd, _):
        if visible(hwnd) and pid_of(hwnd) != os.getpid() and size_of(hwnd) == SIZE:
            text = title_of(hwnd)
            if text:
                found.append((hwnd, text))
        return 1

    u.EnumWindows(visit, 0)
    return found


class CaptureError(RuntimeError):
    """窗口仍有效，但本次 PrintWindow 或像素复制失败。"""


class GameWindow:
    def __init__(self, title):
        choices = [h for h, t in windows() if t == title]
        if len(choices) != 1:
            raise RuntimeError("需要唯一匹配标题的窗口，客户区须为 1280×720，请检查窗口模式与分辨率")
        self.hwnd = choices[0]
        self.pid = pid_of(self.hwnd)
        self.title = title
        self.check()

    def check(self):
        h = self.hwnd
        if (
            not visible(h)
            or minimized(h)
            or pid_of(h) != self.pid
            or title_of(h) != self.title
            or size_of(h) != SIZE
        ):
            raise RuntimeError("窗口已关闭、最小化、改名或尺寸变化，已停止输入")

    def visible_frame(self):
        """只读取前台客户区，供校准和用户明确启用的前台模式使用。"""
        from PIL import ImageGrab
        import numpy as np

        self.check()

        def origin():
            point = w.POINT()
            if self.hwnd != foreground() or not to_screen(self.hwnd, c.byref(point)):
                raise RuntimeError("请先将游戏置于前台并保持客户区无遮挡")
            return point.x, point.y

        x, y = origin()
        area = (x, y, x + SIZE[0], y + SIZE[1])
        image = ImageGrab.grab(bbox=area, all_screens=True)
        self.check()
        if (x, y) != origin() or image.size != SIZE:
            raise RuntimeError("截图时游戏窗口发生移动，请重试")
        return np.asarray(image.convert("RGB"))[:, :, ::-1].copy()

    def capture(self):
        for attempt in range(3):
            try:
                return self._capture_once()
            except CaptureError:
                if attempt == 2:
                    raise
                sleep(0.08 * (attempt + 1))

    def _capture_once(self):
        import numpy as np

        self.check()
        h, (width, height) = self.hwnd, SIZE
        dc = get_dc(h)
        mem = create_dc(dc)
        bmp = bitmap(dc, width, height)
        try:
            if not (dc and mem and bmp):
                raise RuntimeError("无法创建窗口截图缓冲区")
            old = select(mem, bmp)
            try:
                c.set_last_error(0)
                ok = render(h, mem, 3)  # PW_CLIENTONLY | PW_RENDERFULLCONTENT
                if not ok and c.get_last_error() == 5:
                    raise PermissionError(
                        "Windows 拒绝后台截图（错误 5），请检查游戏和助手权限是否一致。可用前台只读校准。"
                    )
            finally:
                select(mem, old)
            header = (c.c_int32 * 10)(40, width, -height, (32 << 16) | 1)
            frame = np.empty((height, width, 4), dtype=np.uint8)
            if not ok or pixels(mem, bmp, 0, height, frame.ctypes.data, header, 0) != height:
                raise CaptureError("后台截取失败，客户端可能不支持 PrintWindow")
            bgr = frame[:, :, :3].copy()
            return nonblank(bgr)
        finally:
            if bmp:
                delete(bmp)
            if mem:
                delete_dc(mem)
            if dc:
                release(h, dc)

    def post(self, message, key, param):
        if not send(self.hwnd, message, key, param):
            raise c.WinError(c.get_last_error())

    def click(self, xy, *, hold=0.055):
        self.check()
        x, y = xy
        if not (0 <= x < SIZE[0] and 0 <= y < SIZE[1]):
            raise ValueError("点击位置超出客户区")
        point = (int(y) << 16) | int(x)
        self.post(0x200, 0, point)
        self.post(0x201, 1, point)
        try:
            sleep(hold)
        finally:
            if pid_of(self.hwnd) == self.pid:
                self.post(0x202, 0, point)

    def pickup(self):
        self.check()
        self.post(0x100, 0x46, 0x210001)
        try:
            sleep(0.065)
        finally:
            if pid_of(self.hwnd) == self.pid:
                self.post(0x101, 0x46, 0xC0210001)

    def escape(self):
        self.check()
        self.post(0x100, 27, 0x10001)
        try:
            sleep(0.06)
        finally:
            if pid_of(self.hwnd) == self.pid:
                self.post(0x101, 27, 0xC0010001)


class Hotkeys:
    """仅读取所配置的三个功能键。"""

    def __init__(self):
        self.last = set()

    def poll(self, keys):
        down = {k for k in keys if pressed(111 + int(k[1:])) & 0x8000}
        new, self.last = down - self.last, down
        return new
