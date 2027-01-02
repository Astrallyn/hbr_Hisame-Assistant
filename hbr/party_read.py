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


def panel_scores(frame):
    """同时核对自动配置和取消。多目标时底栏会增加 Q/E，取消随之左移。"""
    top = cv2.matchTemplate(
        frame[34:78, 240:455], template("top"), cv2.TM_CCOEFF_NORMED
    )
    _, header, _, (_, dy) = cv2.minMaxLoc(top)
    # 取消在基础布局中从 x=685 开始，多目标时左移到 491，
    # 方向键选中形态或伤害限制器按钮时再右移 122 像素。
    # 根据顶部按钮的实际纵向偏移，在同一条快捷键栏内定位「取消」。
    y = 688 + dy - 4
    bottom = cv2.matchTemplate(
        frame[y - 3 : y + 23, 420:920], template("bottom"), cv2.TM_CCOEFF_NORMED
    )
    _, cancel, _, (dx, _) = cv2.minMaxLoc(bottom)
    return header, cancel, 420 + dx


# 确定键显示为 Space 时，底栏比 Enter 布局左移约 20 像素。
CONTROL_CANCEL_X = (593, 613, 787, 807)
CANCEL_X = (471, 491, 665, 685, *CONTROL_CANCEL_X)


def panel_confirmed(header, cancel, x):
    if header > 0.72 and cancel > 0.80:
        return True
    # 底栏半透明。仅在「取消」位于已知布局时，允许两个按钮的匹配度互相补充。
    return (
        ((header >= 0.82 and cancel >= 0.74)
         or (header >= 0.78 and cancel >= 0.76)
         or (header >= 0.70 and cancel >= 0.85))
        and any(abs(x - anchor) <= 6 for anchor in CANCEL_X)
    )


def panel(frame):
    return panel_confirmed(*panel_scores(frame))


def kishin_button(frame):
    """手冢咲独立按钮的文字。与列表中的技能描述分开读取。"""
    from .vision import recognize_line

    text, score = recognize_line(frame[38:72, 590:700])
    return text == "鬼神化" and score >= 0.92


def kishin_focus(frame):
    # 选中时整圈亮粉色发光，未选中时只有细边框。
    return (frame[20:92, 500:739, 2] > 220).sum() > 4000 and kishin_button(frame)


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
    # 两个按钮应整体同向偏移。缩放采样时允许高置信度峰值相差两像素。
    manual = cv2.matchTemplate(frame[26:59, 201:304], template("manual"), cv2.TM_CCOEFF_NORMED)
    if manual.max() < 0.8:
        return False
    action = cv2.matchTemplate(frame[564:614, 1116:1224], template("attack"), cv2.TM_CCOEFF_NORMED)
    aligned = ((manual >= 0.8) & (action >= 0.72)).any()
    if not aligned and manual.max() >= .89 and action.max() >= .81:
        mx, my = cv2.minMaxLoc(manual)[3]
        ax, ay = cv2.minMaxLoc(action)[3]
        aligned = max(abs(mx-ax), abs(my-ay)) <= 4
    return bool(aligned) and not target_page(frame)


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
