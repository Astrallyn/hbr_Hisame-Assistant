"""换层前辨认出口方向，在远离出口的一侧短距离往返。"""

import ctypes

import cv2
import numpy as np

from .foreground import ForegroundWindow, Input, send_input
from .window import pid_of


def door():
    # 小地图上的白门框与箭头。左右方向分别匹配，忽略菱形及方块。
    image = np.zeros((21, 23), np.uint8)
    cv2.polylines(
        image,
        [np.array([(10, 3), (10, 0), (0, 0), (0, 20), (10, 20), (10, 17)])],
        False,
        1,
        2,
    )
    cv2.line(image, (8, 10), (19, 10), 1, 2)
    cv2.fillConvexPoly(image, np.array([(15, 5), (20, 10), (15, 15)]), 1)
    return image


DOOR = door()


def exit_side(frame):
    mini = (frame[62:122, 1032:1170].min(axis=2) > 190).astype(np.uint8)
    for sign, icon in ((1, DOOR), (-1, cv2.flip(DOOR, 1))):
        _, confidence, _, (x, y) = cv2.minMaxLoc(
            cv2.matchTemplate(mini, icon, cv2.TM_CCOEFF_NORMED)
        )
        if confidence > 0.59 and abs(y - 19) <= 10 and 5 <= (x - 57) * sign <= 55:
            return sign
    return 0


def arrow_side(frame):
    b, g, r = cv2.split(frame[190:540].astype(np.int16))
    glow = ((r > 218) & (b > 180) & (r - g > 12) & (g >= 110) & (b - g > 10)).astype(
        np.uint8
    )
    blobs = cv2.connectedComponentsWithStats(
        cv2.dilate(glow, np.ones((5, 5), np.uint8))
    )[2]
    for x, y, w, h, area in blobs[1:]:
        if 98 < w < 215 and 0.76 < h / w < 1.15 and 0.07 < area / (w * h) < 0.4:
            shape = glow[y : y + h, x : x + w]
            return 1 if shape[:, : w // 8].sum() > shape[:, -w // 8 :].sum() else -1
    return 0


def walk(driver, key, duration):
    from .party_pages import Key

    win, control = driver.window, driver.control
    scan = {"A": 0x1E, "D": 0x20}[key]
    control.wait()
    win.check()
    foreground = isinstance(win, ForegroundWindow)
    if foreground:
        win.ensure_active()
    elif hasattr(win, "activate"):
        win.ready()
        win.activate()

    def send(release):
        if foreground:
            event = Input()
            event.kind = 1
            data = Key.from_buffer(event, Input.mouse.offset)
            data.scan = scan
            data.flags = 10 if release else 8
            if send_input(1, ctypes.byref(event), ctypes.sizeof(event)) != 1:
                raise RuntimeError(f"未能{'释放' if release else '按下'}移动键 {key}")
        elif pid_of(win.hwnd) == win.pid:
            win.post(
                0x101 if release else 0x100,
                ord(key),
                (scan << 16) | 1 | (0xC0000000 if release else 0),
            )

    send(False)
    try:
        for _ in range(round(duration / 0.02)):
            if control.stop.wait(0.02) or control.pause.is_set():
                break
            if foreground:
                win.ensure_active()
    finally:
        send(True)
    control.wait(0.07)
