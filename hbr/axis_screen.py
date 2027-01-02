"""战斗轴用的局部识别。以角色编号绑定模板，不以固定站位猜测成员。"""

import re
from dataclasses import dataclass
from .overdrive import badge
import cv2
import numpy as np
from .party_data import TEAMS, read_image, title
from .party_read import face, template
from .party_pages import switch_icon, title_strip
from .skill_elements import badge_strip, element
from .vision import canonical
from .axis_special import changes_portrait


def match(image, patch):
    return float(
        cv2.minMaxLoc(cv2.matchTemplate(image, patch, cv2.TM_CCOEFF_NORMED))[1]
    )


MIN_FACE_SCORE = 0.76
MIN_FACE_GAP = 0.075


class BattleImages:
    def __init__(self, team):
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", team["key"]):
            raise ValueError("队伍路径不正确")
        self.root = TEAMS / team["key"]
        self.names = {m["slot"]: m["character"] for m in team["members"]}
        self.portraits = []
        self.skills = {}
        self.elements = {}
        for m in team["members"]:
            who = m["slot"]
            path = self.root / f"{who}_battle.png"
            if not path.is_file():
                path = self.root / f"{who}_avatar.png"
            im = read_image(path)
            if im.shape[:2] != (68, 68):
                raise ValueError("缺少战斗头像，请重新读取队伍")
            self.portraits.append([(im, cv2.resize(im, (54, 54)))])
            preview = self.root / f"{who}_change.png"
            if changes_portrait(m) and preview.is_file():
                self.add_change_portrait(who, read_image(preview))
            for item in m["skills"]:
                for form in item["forms"]:
                    name = form["image"]
                    if not re.fullmatch(r"[1-6]_[0-9]+(?:_other)?\.png", name):
                        raise ValueError("技能标题路径有误")
                    self.skills[who, form["name"]] = read_image(self.root / name)
                    if form.get("element"):
                        self.elements[who, form["name"]] = form["element"]

    def order(self, frame):
        return self.identify(frame)[0]

    def add_change_portrait(self, actor, preview):
        # 预览来自同一角色的 CHANGE 按钮，不能作为第七人参与第二名比较。
        if preview.shape != (96, 96, 3):
            raise ValueError("形态预览尺寸不符，请重新读取队伍")
        variants = self.portraits[actor - 1]
        if not any(match(front, preview[30:66, 30:66]) >= 0.88 for front, _ in variants):
            variants.append((preview, cv2.resize(preview, (76, 76))))

    def portrait(self, frame, slot):
        patch = face(frame, slot)
        # 常量图块在归一化相关匹配中可能对每个候选都返回 1.0。
        if patch.std(axis=(0, 1)).max() < 2:
            return None, f"第 {slot + 1} 位头像区域无纹理，得分不可用"
        scores = sorted(
            (max(match(pair[int(slot >= 3)], patch) for pair in variants), i)
            for i, variants in enumerate(self.portraits, 1)
        )
        best, n = scores[-1]
        second, other = scores[-2]
        detail = f"第 {slot + 1} 位头像最接近{self.names[n]}，得分 {best:.3f}，"
        if best < MIN_FACE_SCORE:
            return None, detail + f"低于阈值 {MIN_FACE_SCORE:.3f}"
        if best - second < MIN_FACE_GAP:
            return None, detail + f"与{self.names[other]} {second:.3f} 过于接近"
        return n, detail

    def matches_slot(self, frame, slot, actor):
        """选人时其他不可选头像可能被遮盖，只核对目标本人。"""
        return self.portrait(frame, slot)[0] == actor

    def current_form(self, frame, slot, actor):
        """按读取队伍时的头像及 CHANGE 预览判定，不能从回合数推测。"""
        variants = self.portraits[actor - 1]
        if len(variants) < 2:
            raise RuntimeError("缺少可怜的第二个头像，请重新读取队伍并核对 CHANGE 预览")
        patch = face(frame, slot)
        if patch.std(axis=(0, 1)).max() < 2:
            return None
        a, b = (match(pair[int(slot >= 3)], patch) for pair in variants[:2])
        if max(a, b) < MIN_FACE_SCORE or abs(a - b) < MIN_FACE_GAP:
            return None
        return 1 if a > b else 2

    def identify(self, frame, expected=None):
        """严格识别六人顺序，返回首个无法确认的位置和原因。"""
        order = []
        for slot in range(6):
            n, detail = self.portrait(frame, slot)
            if n is None:
                return None, detail
            if n in order:
                return None, detail + f"与第 {order.index(n) + 1} 位识别重复"
            if expected is not None and expected[slot] != n:
                return None, detail + f"预期为{self.names[expected[slot]]}"
            order.append(n)
        return tuple(order), ""

    def visible_name(self, frame, actor, line, candidates, *, ocr=True):
        strip = title_strip(frame, line)
        # 只比较文字区域，切换技能可能共用很长的前缀，分数接近时由 OCR 判别。
        scores = []
        badge = None
        for name in candidates:
            ref = self.skills[actor, name]
            expected = self.elements.get((actor, name))
            if expected:
                if badge is None:
                    confidence, point = switch_icon(frame, line, template("switch"))
                    badge = element(badge_strip(frame, point)) if confidence >= 0.81 else ""
                if badge != expected:
                    continue
            width = min(378, 12 + 26 * (len(name) - (3 if expected else 0)))
            score = match(strip, ref[:, 4:width])
            scores.append((score, name))
        if not scores:
            return None
        scores.sort(reverse=True)
        if scores[0][0] >= 0.93 and (
            len(scores) < 2 or scores[0][0] - scores[1][0] > 0.04
        ):
            return scores[0][1]
        if not ocr:
            return None
        try:
            value = canonical(title(strip))
        except ValueError:
            # 单行文字置信度不足时继续检查其他行。
            return None
        matches = []
        for _, name in scores:
            raw = name[:-3] if (actor, name) in self.elements else name
            if canonical(raw) == value:
                matches.append(name)
        return matches[0] if len(matches) == 1 else None


def usable(frame, line):
    # 禁用行的标题是灰字，已采样的白字与灰字亮度分别接近 255 和 160。
    strip = cv2.cvtColor(title_strip(frame, line)[:, :100], cv2.COLOR_BGR2GRAY)
    return np.percentile(strip, 98) > 197


def bar_light(frame):
    return float(cv2.cvtColor(frame[51:68, 820:1020], cv2.COLOR_BGR2GRAY).mean())


@dataclass
class Reservation:
    reference: float
    dark_frames: int = 0
    queued: bool = False
    last_try: float = -100.0
    attempts: int = 0

    def update(self, frame, now, level=1, *, allow_click=True):
        if self.queued:
            return False
        current = badge(frame)
        if (
            current is None
            or not gauge_present(frame)
            or (current.queued and bar_light(frame) < max(25, self.reference * 0.60))
        ):
            self.dark_frames = 0
            return False
        if current.queued:
            self.dark_frames += 1
            self.queued = self.dark_frames >= 3
            return False
        self.dark_frames = 0
        if not allow_click:
            return False
        if current.level < level:
            self.last_try = -100.0
            return False
        if now - self.last_try < 0.045:
            return False
        self.last_try = now
        self.attempts += 1
        self.reference = bar_light(frame)
        return True


def gauge_present(frame):
    # 能量条上下边缘沿水平方向延伸。使用边缘而非能量条内部的填充颜色。
    band = cv2.cvtColor(frame[40:79, 807:1058], cv2.COLOR_BGR2GRAY)
    edges = np.abs(np.diff(band.astype(np.float32), axis=0)).mean(axis=1)
    return bool(edges[3:14].max() > 14 and edges[24:36].max() > 14)
