"""后置 OD 监视期间复用客户区位图。前台读游戏客户区，后台仍用 PrintWindow。"""

from contextlib import contextmanager
import ctypes as c
import cv2
import numpy as np
from .window import (
    GameWindow,
    SIZE,
    g,
    api,
    H,
    INT,
    U,
    get_dc,
    create_dc,
    bitmap,
    select,
    render,
    pixels,
    delete,
    delete_dc,
    release,
)
from .foreground import ForegroundWindow

copy_pixels = api(g, "BitBlt", INT, H, INT, INT, INT, INT, H, INT, INT, U)


@contextmanager
def frames(window):
    if not isinstance(window, GameWindow):
        yield window.capture
        return
    window.check()
    front = isinstance(window, ForegroundWindow)
    w, h = SIZE
    dc = get_dc(window.hwnd)
    mem = create_dc(dc)
    bmp = bitmap(dc, w, h)
    try:
        if not (dc and mem and bmp):
            raise RuntimeError("OD 截图缓冲区不可用")
        header = (c.c_int32 * 10)(40, w, -h, (32 << 16) | 1)
        buffer = np.empty((h, w, 4), dtype=np.uint8)
        bgr = np.empty((h, w, 3), dtype=np.uint8)

        def get():
            if front:
                window.ensure_active()
            else:
                window.check()
            old = select(mem, bmp)
            try:
                ok = (
                    copy_pixels(mem, 0, 0, w, h, dc, 0, 0, 0x00CC0020)
                    if front
                    else render(window.hwnd, mem, 3)
                )
            finally:
                select(mem, old)
            if not ok or pixels(mem, bmp, 0, h, buffer.ctypes.data, header, 0) != h:
                raise RuntimeError("OD 截图失败")
            cv2.cvtColor(buffer, cv2.COLOR_BGRA2BGR, dst=bgr)
            return bgr

        yield get
    finally:
        if bmp:
            delete(bmp)
        if mem:
            delete_dc(mem)
        if dc:
            release(window.hwnd, dc)
