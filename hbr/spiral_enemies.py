"""1280 × 720 战斗页。敌方编号始终按画面从左到右。"""

import cv2
import numpy as np

from .vision import recognize_line

CENTERS = (760, 1046)


def enemy_bars(frame):
    """检测两排血条边框间的亮带，要求左右半段处于同一高度。"""
    gray = cv2.cvtColor(frame[180:335], cv2.COLOR_BGR2GRAY).astype("float32")
    contrast = np.maximum(gray[6:-8], gray[7:-7]) - np.maximum(gray[:-14], gray[14:])
    bars = {}
    for idx, x in enumerate(CENTERS, 1):
        right = contrast[:, x + 5 : x + 75].mean(1)
        left = contrast[:, x - 74 : x - 5].mean(1)
        peaks = np.maximum.reduce([np.roll(left, i) for i in range(-4, 5)])
        best = int(np.argmax(right + np.minimum(peaks, 60)))
        if right[best] >= 66 and peaks[best] >= 32:
            bars[idx] = (x, best + 187)
    return bars


def is_dual(frame):
    bars = enemy_bars(frame)
    if len(bars) == 2 and abs(bars[1][1] - bars[2][1]) <= 18:
        return True
    name, score = recognize_line(frame[118:152, 1015:1217])
    return score > 0.86 and name.startswith(("正之右肌", "恶之左肌"))


def is_gold(frame):
    name, score = recognize_line(frame[117:153, 1098:1213])
    return name == "黄金跳虫" and score >= 0.85


def marked(frame, index):
    x = CENTERS[index - 1]
    text, score = recognize_line(frame[190:222, x - 54 : x + 54])
    if text == "攻击目标" and score > 0.85:
        return True
    name, score = recognize_line(frame[118:152, 1015:1217])
    return score > 0.88 and name.startswith(("恶之左肌", "正之右肌")[index - 1])
