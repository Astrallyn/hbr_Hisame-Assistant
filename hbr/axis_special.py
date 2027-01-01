"""不占用行动的战斗按钮，坐标基于 1280 × 720 游戏客户区。"""

import cv2

from .vision import canonical, recognize, recognize_line

CHANGE_POINT = (645, 57)
SIDE_POINT = (1174, 443)
KAREN_FORMS = {"对称·启示": "可怜", "暗夜的杀戮之刃": "可镰"}
LIMITER_POINT = (1115, 153)


def limiter_offset(frame):
    """限制器上方的分隔线从白点延伸到开关。两种状态的技能均下移 35 像素。"""
    line = cv2.inRange(frame[144:162, 501:980], (218, 218, 218), (255, 255, 255))
    if line.mean(axis=1).max() < 210:
        return 0
    dot = cv2.inRange(frame[144:161, 460:477], (221, 221, 221), (255, 255, 255))
    return 35 if cv2.countNonZero(dot) >= 105 else 0


def skill_layout(frame):
    """返回可见技能行数和首行偏移。少于三项时，每少一行向下居中半行。"""
    base = limiter_offset(frame)
    # 按横向长边和卡片内部的明暗差判断，不把背景、描述文字或 SP 当成标题。
    band = frame[base + 130:base + 514, 510:1080]
    blue = cv2.reduce(band, 1, cv2.REDUCE_AVG, dtype=cv2.CV_32F)[:, 0, 0]

    def edge(y, dy):
        start = y - 130 - 6
        return (blue[start:start+13] - blue[start+dy:start+dy+13]).max() >= 55

    def card(top):
        return edge(top, 6) and edge(top + 102, -6)

    if not edge(146, 6) and not edge(496, -6):
        if card(208) and card(332):
            return 2, base + 62
        if card(270) and not edge(248, -6) and not edge(394, 6):
            return 1, base + 124
    return 3, base


def skill_offset(frame):
    return skill_layout(frame)[1]


def limiter_state(frame):
    """文字与底色相符才认定开关状态，缺失或过渡帧返回 None。"""
    if not limiter_offset(frame):
        return None
    text, confidence = recognize_line(frame[139:167, 1035:1194])
    if confidence < 0.90 or text not in ("伤害限制器on", "伤害限制器off"):
        return None
    enabled = text.endswith("on")
    for x in (1012, 1191):
        b, g, r, _ = cv2.mean(frame[146:159, x:x+22])
        if enabled and not (g > 135 and min(b, g) > r + 35):
            return None
        if not enabled and not (g < 125 and b > g + 10):
            return None
    return enabled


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
    point = ghost_point(frame)
    if point:
        x, y = point
        # 读队只关心按钮是否存在；执行时还需排除灰色不可用的文字。
        if (frame[y - 17:y + 17, x - 50:x + 50].min(axis=2) > 200).sum() > 100:
            return point
    return None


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
