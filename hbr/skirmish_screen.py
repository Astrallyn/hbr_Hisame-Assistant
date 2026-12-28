"""演习场次、战斗奖励、战术卡和撤退弹窗的识别。"""

import cv2
import numpy as np

REWARD_POINT = (42, 420)  # 在战术卡左侧留白，避免切页时误触卡片。

# 只有当前场次的圆圈上方带有倒三角。允许截图有少量平移。
_POINTER = np.zeros((14, 17), np.uint8)
cv2.fillConvexPoly(_POINTER, np.int32([[3, 2], [13, 2], [8, 12]]), 255)


def phase(frame, *, cards=False):
    if frame is None or frame.shape[0] < 40 or frame.shape[1] < 650:
        return None
    origin = 240 if cards else 437
    scores = []
    for n in range(5):
        x = origin + 48 * n
        region = frame[11:39, x - 15 : x + 16, 1]
        scores.append(
            float(cv2.matchTemplate(region, _POINTER, cv2.TM_CCOEFF_NORMED).max())
        )
    best, second = sorted(scores, reverse=True)[:2]
    if best >= 0.73 and best - second >= 0.12:
        return scores.index(best) + 1
    return None


def _clear_controls(hits):
    for key in ("attack", "auto_on", "auto_off", "drill_battle", "od_open"):
        hits.pop(key, None)


def in_battle(page):
    one, hits = page.one, page.hits
    if one("INFORMATION", 490, 95, 800, 180):
        _clear_controls(hits)
        # 两个弹窗分开识别，排除购买、重试以及其他同名 OK。
        if (
            one("要撤退吗也可通过重试按钮重新来过", 420, 298, 850, 376)
            and one("取消", 235, 506, 411, 597)
            and one("重试", 560, 506, 715, 597)
        ):
            withdraw = one("撤退", 870, 506, 1040, 597)
            if withdraw:
                hits["retreat_button"] = withdraw
        elif one("确定要接受失败撤出战斗吗", 440, 300, 850, 378) and one(
            "取消", 380, 506, 565, 597
        ):
            ok = one("OK", 720, 506, 900, 597)
            if ok:
                hits["retreat_ok"] = ok
        else:
            return False
        current = phase(page.frame)
        if current is not None and current != 5:
            hits["wrong_retreat_phase"] = (0, 0)
        return True

    if (one("战斗奖励", 45, 12, 220, 65) or one("Battle Result", 45, 36, 220, 82)) and (
        one("获取GP", 45, 108, 240, 195) or one("获取道具", 45, 220, 245, 295)
    ):
        _clear_controls(hits)
        hits["result"] = hits["drill_reward"] = REWARD_POINT
        return True

    if one("请选择战术卡", 490, 85, 790, 154) and one("Phase", 135, 10, 225, 78):
        _clear_controls(hits)
        hits["cards"] = hits["result"] = (637, 122)
        current = phase(page.frame, cards=True)
        if current:
            hits[f"cards_{current}"] = (240 + 48 * (current - 1), 44)
        off = one("AUTO OFF", 15, 14, 136, 78)
        on = one("AUTO ON", 15, 14, 136, 78)
        if off and not on:
            hits["card_auto_off"] = off
            hits["first_card"] = (244, 350)
        elif on and not off:
            hits["card_auto_on"] = on
        return True

    if one("Phase", 325, 13, 420, 72) and one("特殊规则", 648, 12, 788, 78):
        current = phase(page.frame)
        if current:
            hits[f"phase_{current}"] = (437 + 48 * (current - 1), 42)
            if (
                current == 5
                and hits.get("auto_off")
                and one("开始行动", 1090, 515, 1265, 655)
            ):
                hits["exit_fifth"] = (78, 42)
    return False
