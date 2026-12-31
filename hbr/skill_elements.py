"""技能形态只根据当前画面的圆形属性徽章判断，不假设初始形态。"""

import cv2
import numpy as np


def badge_strip(frame, switch_point):
    x, y = switch_point
    # 有物理图标时元素图标左移一格。只截取 SP 左边的两格。
    return frame[y - 43 : y - 7, x - 206 : x - 133]


def element(strip):
    # BGR 底色。剔除白字和外圈，保留灰色的暗属性，排除绿色打和紫色斩。
    if strip.shape[:2] != (36, 73):
        return None
    white = strip.min(axis=2) >= 174
    yy, xx = np.ogrid[-18:18, -18:18]
    radius = xx * xx + yy * yy
    for center in (19, 55):
        patch = strip[:, center - 18 : center + 18]
        bright = white[:, center - 18 : center + 18]
        if bright[(radius > 12**2) & (radius < 18**2)].sum() < 27:
            continue
        if bright[radius <= 10**2].sum() < 24:
            continue
        b, g, r = np.percentile(patch[radius <= 12**2], 28, axis=0)
        if b > max(g, r) + 34 and abs(r - g) < 35:
            return "冰"
        if min(r, g) > b + 35 and abs(r - g) < 42:
            return "雷"
        if r > max(g, b) + 36 and abs(g - b) < 33:
            return "火"
        if max(r, g, b) - min(r, g, b) < 20:
            if 48 <= g <= 125:
                return "暗"
            if (
                g > 202
                and cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)[radius < 11**2].min() < 88
            ):
                return "光"
    return None


def display_names(skill):
    return {
        skill["name"],
        *skill.get("switch_forms", {}),
        *(f"{skill['name']}（{e}）" for e in skill.get("switch_elements", {})),
    }
