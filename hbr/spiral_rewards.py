"""国服编队与潜在天赋。普通天赋看角色头像，专属转化看风格头像。"""

from functools import lru_cache

import cv2
import numpy as np

from .catalog import ROOT, read_json
from .spiral_team import abilities, roster
from .vision import canonical, recognize, recognize_line

CENTERS = (159, 352, 546, 738, 931, 1123)


@lru_cache(maxsize=1)
def characters():
    return read_json(ROOT / "data/spiral/spiral.json")["cn"]["characters"]


def read_team(words, frame):
    lookup = {canonical(v): v for v in characters().values()}

    def decode(text):
        text = canonical(text).replace("-", "")
        if text in lookup:
            return lookup[text]
        # 卡面姓名之间的横线有时会读成汉字“一”。
        matches = {
            lookup[w]
            for i, c in enumerate(text)
            if c == "一" and (w := text[:i] + text[i + 1 :]) in lookup
        }
        return matches.pop() if len(matches) == 1 else None

    names = []
    for cx in CENTERS:
        options = {
            name
            for t, (x, y), s in words
            if abs(cx - x) < 60
            and abs(y - 359) <= 16
            and s >= 0.72
            and (name := decode(t))
        }
        if not options:
            t, s = recognize_line(frame[341:377, cx - 89 : cx + 89])
            if s >= 0.75 and (name := decode(t)):
                options.add(name)
        if len(options) != 1:
            raise ValueError(f"未识别第 {len(names) + 1} 位队员，请确认队伍卡面已展开")
        names.append(options.pop())
    if len(set(names)) != 6:
        raise ValueError("识别到重名队员，请核对编队")
    return roster(names)


def scan_team(title):
    from .window import GameWindow

    frame = GameWindow(title).capture()
    words = recognize(frame)
    if any("持有卡片" in t and x < 240 and y < 135 for t, (x, y), s in words):
        return field_team(frame)
    if not any(
        t == "队伍" and x < 190 and y < 75 and s > 0.7 for t, (x, y), s in words
    ):
        raise ValueError("请在迷宫跑图或队伍界面扫描")
    return read_team(words, frame)


@lru_cache(maxsize=1)
def templates():
    with np.load(ROOT / "data/spiral/cn_faces.npz", allow_pickle=False) as f:
        return dict(f)


def field_team(frame):
    names = []
    for cx in (254, 400, 544, 690, 835, 980):
        label = match_face(frame[575:671, cx - 48 : cx + 48], "style_", (36, 38))
        if not label or label not in characters():
            raise ValueError(f"未确认下方第 {len(names) + 1} 个头像")
        names.append(characters()[label])
    if len(set(names)) != 6:
        raise ValueError("六个头像的匹配结果存在重名")
    return roster(names)


def portrait(frame, unique):
    # 两类弹窗使用不同立绘，按头像内部纹理小范围搜索缩放和位移。
    x, y, r = (857, 325, 56) if unique else (414, 222, 39)
    crop = frame[y - r : y + r, x - r : x + r]
    # 普通天赋的白虎头像在 36 像素时才有足够细节，步长 3 会跳过。
    scales = range(28, 47, 3) if unique else range(28, 47)
    return match_face(crop, "unique_" if unique else "normal_", scales)


def match_face(crop, prefix, scales, *, inside=False):
    # 战斗头像只截了圆心区域，缩小后在模板内搜索。迷宫和潜能弹窗则相反。
    interpolation = cv2.INTER_AREA if inside else cv2.INTER_LINEAR
    sizes = [cv2.resize(crop, (n, n), interpolation=interpolation) for n in scales]
    by_character = {}
    for key, template in templates().items():
        if key.startswith(prefix):
            score = 0
            for im in sizes:
                image, part = (template, im) if inside else (im, template)
                score = max(score, cv2.matchTemplate(image, part, cv2.TM_CCOEFF_NORMED).max())
            label = key[len(prefix) :].split("_")[0]
            by_character[label] = max(score, by_character.get(label, 0))
    scores = sorted(((s, label) for label, s in by_character.items()), reverse=True)
    minimum, margin = (0.85, 0.075) if inside else (0.80, 0.055)
    if len(scores) >= 2 and scores[0][0] >= minimum and scores[0][0] - scores[1][0] >= margin:
        return scores[0][1]
    return None


def popup(words):
    lines = [(canonical(t), x, y) for t, (x, y), s in words if s >= 0.7]

    def near(text, cx, cy):
        return any(
            text in t and abs(x - cx) < 85 and abs(y - cy) < 26 for t, x, y in lines
        )

    # 普通天赋重复时只展示图标，红字可能整行识别，也可能从逗号处分开。
    # “继续”下移且会闪烁，红字完整时不依赖它。
    if near("获得了新的潜在天赋", 640, 216):
        learned = near("已习得", 575, 595)
        converted = near("转换为道具", 705, 595)
        if (learned and converted) or (
            (learned or converted) and near("点击画面继续", 640, 644)
        ):
            return False, True

    if near("获取潜在天赋", 975, 157) and near("点击画面继续", 1065, 661):
        unique = True
    elif near("潜在天赋", 640, 220) and (
        near("点击画面继续", 640, 600)
        or (near("获得了新的潜在天赋", 640, 220) and ability_row(words, False))
    ):
        # “继续”会闪烁。此时必须在指定位置读到完整的普通天赋名称。
        unique = False
    else:
        return None
    duplicate = any(("已习得" in t or "转换为道具" in t) for t, _, _ in lines)
    return unique, duplicate


def ability_row(words, unique):
    # 严格匹配名称，尤其保留普通潜能末尾的小、中、大。
    y0 = 435 if unique else 322
    names = {
        canonical(t)
        for t, (x, y), s in words
        if abs(y - y0) <= 16
        and s >= 0.72
        and (765 <= x <= 1180 if unique else 485 <= x <= 995)
    }
    hits = [
        a for a in abilities().values()
        if a["unique"] == unique and canonical(a["name"]) in names
    ]
    return hits[0] if len(hits) == 1 else None


def identify(frame, words, unique, duplicate):
    if duplicate:
        if not unique:
            return None
        label = portrait(frame, True)
        row = (
            next(
                (
                    a
                    for a in abilities().values()
                    if a["unique"] and a["chara_label"] == label
                ),
                None,
            )
            if label
            else None
        )
    else:
        row = ability_row(words, unique)
        label = row["chara_label"] if unique and row else portrait(frame, False)
    if not row or label not in characters():
        raise ValueError("未核实潜能名称或角色头像")
    return characters()[label], row["id"], duplicate


class Journal:
    """工作线程只传递不可变事件，由主线程维护窗口和记录。"""

    def __init__(self, members, post):
        self.members = members
        self.post = post
        self.index = 0
        self.remaining = 3

    def enter(self, frame, log):
        self.index += 1
        self.remaining = 3
        self.scan(frame, log)

    def scan(self, frame, log):
        if self.remaining <= 0:
            return
        # AUTO 移动时底部栏可能完全隐藏，等它出现再占用重试次数。
        if (
            sum(
                (frame[676:697, x - 45 : x + 45].min(axis=2) > 200).sum() > 120
                for x in (254, 400, 544, 690, 835, 980)
            )
            < 4
        ):
            return
        try:
            names = field_team(frame)
        except (OSError, ValueError, cv2.error) as exc:
            self.remaining -= 1
            if not self.remaining:
                log(f"迷宫头像扫描未完成 · {exc}，保留上次完整编队")
            return
        self.remaining = 0
        log("迷宫编队 · " + "、".join(names))
        self.index = self.index or 1
        if set(names) != set(self.members):
            self.members = names
        self.post(("team", self.members))

    def record(self, gain):
        name, aid, duplicate = gain
        if name not in self.members:
            raise ValueError(f"{name} 不在扫描到的六人编队中")
        self.post(
            ("gain", (self.index or 1, self.members.index(name) + 1, aid, duplicate))
        )
