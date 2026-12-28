"""1280 × 720 国服战斗界面的局部图像读取。"""

from functools import lru_cache
import cv2
from .catalog import ROOT
from .party_data import read_image

SLOTS = [(108, 590), (302, 590), (494, 590), (678, 590), (838, 590), (1000, 590)]


@lru_cache(maxsize=8)
def template(name):
    return read_image(ROOT / "templates" / "party" / (name + ".png"))


def similarity(a, b):
    return float(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED)[0, 0])


def panel(frame):
    return (
        similarity(frame[38:74, 246:449], template("top")) > 0.72
        and similarity(frame[688:708, 685:750], template("bottom")) > 0.8
    )


def target_page(frame):
    """选人时指令按钮仍能匹配。先检查同一高度的两段粉线，再核对中间的「选择对象」。"""
    mask = cv2.inRange(frame[470:495, 36:1020], (170, 130, 195), (255, 231, 255))
    if not ((mask[:, :400].mean(1) > 200) & (mask[:, -400:].mean(1) > 200)).any():
        return False
    match = cv2.matchTemplate(
        frame[450:510, 456:590], template("ally_target"), cv2.TM_CCOEFF_NORMED
    )
    return bool(match.max() >= 0.76)


def command_page(frame):
    # 客户区截图可能整体偏移数像素，两个按钮必须以相同偏移匹配。
    manual = cv2.matchTemplate(frame[26:59, 201:304], template("manual"), cv2.TM_CCOEFF_NORMED)
    if manual.max() < 0.8:
        return False
    action = cv2.matchTemplate(frame[564:614, 1116:1224], template("attack"), cv2.TM_CCOEFF_NORMED)
    return bool(((manual >= 0.8) & (action >= 0.72)).any()) and not target_page(frame)


def face(frame, slot, radius=18):
    x, y = SLOTS[slot]
    return frame[y - radius : y + radius, x - radius : x + radius]


def row(frame, example):
    return all(similarity(face(frame, i), face(example, i)) > 0.83 for i in range(6))


def exchanged(frame, orig, slot):
    for i in range(6):
        if i not in (slot, slot + 3):
            if similarity(face(frame, i), face(orig, i)) < 0.83:
                return False
        elif similarity(face(frame, i), face(orig, i)) > 0.83:
            return False
    return True
