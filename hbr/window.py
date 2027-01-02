"""Win32 后台适配器。不切换焦点，不移动系统鼠标，不回退到桌面点击。"""

import ctypes as c
from ctypes import wintypes as w
import os
from time import sleep
from .feedback import nonblank

SIZE = (1280, 720)
SIZE_HINT = "1280×720（宽高各允许 ±1 像素）"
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


def compatible_size(size):
    return size is not None and abs(size[0] - SIZE[0]) <= 1 and abs(size[1] - SIZE[1]) <= 1


def size_text(size):
    return f"{size[0]}×{size[1]}" if size is not None else "尺寸读取失败"


def normalize_frame(frame, dst=None):
    """只在客户区有取整偏差时调整，保留模板、字体边缘和颜色采样值。"""
    size = frame.shape[1], frame.shape[0]
    if size == SIZE:
        return frame
    if not compatible_size(size):
        raise ValueError(f"截图为 {size_text(size)}，需要 {SIZE_HINT}")
    import cv2

    return cv2.resize(frame, SIZE, dst=dst, interpolation=cv2.INTER_NEAREST_EXACT)


def client_point(xy, size):
    """标准坐标对应的客户区像素，与 INTER_NEAREST_EXACT 的像素中心取样一致。"""
    x, y = xy
    if not (0 <= x < SIZE[0] and 0 <= y < SIZE[1]):
        raise ValueError("点击位置超出客户区")
    x, y = int(x), int(y)
    if size == SIZE:
        return x, y
    return (
        (2 * x + 1) * size[0] // (2 * SIZE[0]),
        (2 * y + 1) * size[1] // (2 * SIZE[1]),
    )


def _visible_windows():
    found = []

    @c.WINFUNCTYPE(INT, H, w.LPARAM)
    def visit(hwnd, _):
        if visible(hwnd) and pid_of(hwnd) != os.getpid():
            text = title_of(hwnd)
            if text:
                found.append((hwnd, text, size_of(hwnd), bool(minimized(hwnd))))
        return 1

    u.EnumWindows(visit, 0)
    return found


def windows():
    return [(h, name) for h, name, size, mini in _visible_windows()
            if not mini and compatible_size(size)]


def find_window(title):
    named = [(h, size, mini) for h, name, size, mini in _visible_windows() if name == title]
    if not named:
        raise RuntimeError(f"未找到标题为「{title}」的可见窗口，请刷新窗口并核对完整标题")
    choices = [h for h, size, mini in named if not mini and compatible_size(size)]
    if len(choices) != 1:
        sizes = "、".join(size_text(size) + ("（已最小化）" if mini else "")
                         for _, size, mini in named)
        raise RuntimeError(
            f"「{title}」检测到的客户区为 {sizes}。需要唯一一个未最小化的窗口，"
            f"尺寸为 {SIZE_HINT}，当前符合条件的有 {len(choices)} 个"
        )
    return choices[0]


class CaptureError(RuntimeError):
    """窗口仍有效，但本次 PrintWindow 或像素复制失败。"""


class GameWindow:
    def __init__(self, title):
        self.hwnd = find_window(title)
        self.pid = pid_of(self.hwnd)
        self.title = title
        self.check()

    def check(self):
        h = self.hwnd
        if not visible(h) or pid_of(h) != self.pid or title_of(h) != self.title:
            raise RuntimeError(f"「{self.title}」窗口已关闭、隐藏或改名，已停止输入")
        if minimized(h):
            raise RuntimeError(f"「{self.title}」已最小化，请还原窗口后重试")
        size = size_of(h)
        if not compatible_size(size):
            raise RuntimeError(
                f"「{self.title}」当前客户区为 {size_text(size)}，需要 {SIZE_HINT}，已停止输入"
            )
        return size

    def visible_frame(self):
        """只读取前台客户区，供校准和用户明确启用的前台模式使用。"""
        from PIL import ImageGrab
        import numpy as np

        size = self.check()

        def origin():
            point = w.POINT()
            if self.hwnd != foreground() or not to_screen(self.hwnd, c.byref(point)):
                raise RuntimeError("请先将游戏置于前台并保持客户区无遮挡")
            return point.x, point.y

        x, y = origin()
        area = (x, y, x + size[0], y + size[1])
        image = ImageGrab.grab(bbox=area, all_screens=True)
        current = self.check()
        if (x, y) != origin() or current != size or image.size != size:
            raise RuntimeError(
                f"截图时窗口位置或尺寸变化，客户区 {size_text(size)} → {size_text(current)}，"
                f"截图 {size_text(image.size)}，请重试"
            )
        return normalize_frame(np.asarray(image.convert("RGB"))[:, :, ::-1].copy())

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

        width, height = self.check()
        h = self.hwnd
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
                        f"Windows 拒绝后台截图（错误 5，客户区 {width}×{height}），"
                        "请检查游戏和助手权限是否一致。可用前台只读校准。"
                    )
            finally:
                select(mem, old)
            header = (c.c_int32 * 10)(40, width, -height, (32 << 16) | 1)
            frame = np.empty((height, width, 4), dtype=np.uint8)
            if not ok or pixels(mem, bmp, 0, height, frame.ctypes.data, header, 0) != height:
                raise CaptureError("后台截取失败，客户端可能不支持 PrintWindow")
            bgr = frame[:, :, :3].copy()
            current = self.check()
            if current != (width, height):
                raise CaptureError(f"后台截图期间客户区从 {width}×{height} 变为 {size_text(current)}")
            return normalize_frame(nonblank(bgr))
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

    def click(self, xy, *, hold=0.055, verify=None):
        x, y = client_point(xy, self.check())
        point = (y << 16) | x
        self.post(0x200, 0, point)
        if verify is not None and not verify():
            return False
        self.post(0x201, 1, point)
        try:
            sleep(hold)
        finally:
            if pid_of(self.hwnd) == self.pid:
                self.post(0x202, 0, point)

    def scroll(self, xy, ticks):
        """WM_MOUSEWHEEL 的坐标使用屏幕坐标，消息仍只发给目标窗口。"""
        x, y = client_point(xy, self.check())
        pt = w.POINT(x, y)
        if not to_screen(self.hwnd, c.byref(pt)):
            raise RuntimeError("列表位置无效，未滚动")
        self.post(0x200, 0, (y << 16) | x)
        self.post(0x20A, (ticks * 120 & 0xffff) << 16, ((pt.y & 0xffff) << 16) | (pt.x & 0xffff))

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
