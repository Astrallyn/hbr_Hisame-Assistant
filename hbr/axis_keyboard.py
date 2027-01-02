"""战斗轴的前台键盘操作。只向已核对的游戏窗口发键。"""

from time import sleep

import numpy as np

from .party_pages import send_scan
from .party_read import SLOTS
from .window import foreground, pid_of, pressed

SCANS = {
    "O": 0x18, "Q": 0x10, "E": 0x12, "R": 0x13, "Alt": 0x38,
    "Enter": 0x1C, "Space": 0x39, "Tab": 0x0F, "Backspace": 0x0E,
    "Left": 0x4B, "Right": 0x4D, "Up": 0x48, "Down": 0x50,
    # 主键盘上排 1–6，后台对应 VK 0x31–0x36。禁止映射到数字小键盘。
    "1": 0x02, "2": 0x03, "3": 0x04, "4": 0x05, "5": 0x06, "6": 0x07,
}


VIRTUAL_KEYS = {
    "Enter": 0x0D, "Space": 0x20, "Tab": 0x09, "Alt": 0x12, "Backspace": 0x08,
    "Left": 0x25, "Right": 0x27, "Up": 0x26, "Down": 0x28,
}


def press_key(window, key, *, background=False, follow_focus=False):
    """与技能翻页共用。后台点击复位和前台键盘可先切回游戏再用前台扫描码。"""
    scan = SCANS[key]
    extended = key in ("Left", "Right", "Up", "Down")
    window.check()
    if background and (not follow_focus or foreground() != window.hwnd):
        if hasattr(window, "activate"):
            window.ready()
            window.activate()
            window.ready()
        vk = ord(key) if len(key) == 1 else VIRTUAL_KEYS[key]
        flags = 1 | (scan << 16) | (int(extended) << 24)
        down = 0x104 if key == "Alt" else 0x100
        window.post(down, vk, flags)
        try:
            sleep(0.065)
        finally:
            if pid_of(window.hwnd) != window.pid:
                raise RuntimeError("原游戏窗口已失效，未向其他窗口投递松键消息")
            window.post(down + 1, vk, flags | 0xC0000000)
        return "窗口按键消息"
    if any(pressed(vk) & 0x8000 for vk in (16, 17, 18, 91, 92)):
        raise RuntimeError(f"检测到手动按住修饰键，未发送 {key}")
    if foreground() != window.hwnd:
        raise RuntimeError(f"纯键盘模式需要游戏在前台，未发送 {key}")
    send_scan(scan, False, extended=extended)
    try:
        sleep(0.065)
    finally:
        # 即使中途暂停、失焦，也必须松开已经按下的键。
        send_scan(scan, True, extended=extended)
    return "前台扫描码"


def portrait_focus(frame, *, front_only=False):
    """取头像上方额外的白色弧线，避开常驻粉圈、SP 和换位数字。"""
    scores = []
    dx = np.arange(-20, 21)
    for i, (x, y) in enumerate(SLOTS[:3] if front_only else SLOTS):
        radius = 78 if i < 3 else 63
        top = y - np.rint(np.sqrt(radius ** 2 - dx ** 2)).astype(int)
        ys = top + np.arange(-6, 7)[:, None]
        white = frame[ys, x + dx].min(axis=2).astype(np.int16)
        # 每列允许中心偏移两像素，要求弧线比内外两侧同时更亮。
        peak = white[4:-4]
        contrast = peak - np.maximum(white[:-8], white[8:])
        scores.append(np.where(peak > 200, contrast, 0).max(axis=0).mean())
    best = max(scores)
    if best >= 24 and best - sorted(scores)[-2] >= 14:
        return scores.index(best)
    return None
