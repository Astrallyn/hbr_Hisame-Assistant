"""不占用行动的战斗按钮，坐标基于 1280 × 720 游戏客户区。"""

import cv2

from .vision import canonical, recognize, recognize_line

CHANGE_POINT = (645, 57)
SIDE_POINT = (1174, 443)
KAREN_FORMS = {"对称·启示": "可怜", "暗夜的杀戮之刃": "可镰"}


def changes_portrait(person):
    return canonical(person["character"]) == "朝仓可怜"


def is_tezuka(person):
    return canonical(person["character"]) in ("手冢咲", "手塚咲", "手冢", "手塚")


def can_change(person):
    # 旧队伍没有记录 CHANGE，执行前仍须核对游戏按钮。
    return person.get("change") is True or changes_portrait(person) or is_tezuka(person)


def form_label(person):
    return "鬼神化" if is_tezuka(person) else "切换形态 · CHANGE"


def change_visible(frame):
    text, score = recognize_line(frame[39:77, 585:705])
    return text == "change" and score >= 0.92


def form_point(frame, person):
    if not is_tezuka(person):
        return CHANGE_POINT if change_visible(frame) else None
    # 鬼神化是单向发动。每行重新找按钮，不用头像或上次发动时间推断。
    return ghost_point(frame)


def ghost_point(frame):
    for word, (x, y), score in recognize(frame[12:104, 470:778]):
        if canonical(word) == "鬼神化" and score >= 0.90 and 18 <= y <= 75:
            return 470 + x, 12 + y
    return None


def change_preview(frame):
    # 保留小头像中部，去掉按钮光圈。放大至前排比例供头像匹配。
    return cv2.resize(frame[33:81, 512:560], (96, 96))


def side_button(frame):
    """只在 Alt 快捷键位识别，返回 (可见, 可辨认的数字)。"""
    visible, number = False, None
    for word, (x, y), confidence in recognize(frame[383:501, 1095:1264]):
        text = canonical(word)
        if 113 <= x <= 156 and 45 <= y <= 80 and text == "alt" and confidence >= 0.90:
            visible = True
        if 53 <= x <= 103 and 78 <= y <= 110 and text.isdecimal() and confidence >= 0.90:
            number = int(text)
    return visible, number if visible else None
