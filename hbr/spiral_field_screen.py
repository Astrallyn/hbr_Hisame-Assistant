"""国服梦幻螺旋，使用 1280×720 客户区坐标。小地图只提供线索。"""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache

import cv2
import numpy as np

from .spiral_active import known_title
from .spiral_cards import CN_ALIASES, catalog
from .settings import SPIRAL_SUPPLIES
from .vision import canonical, recognize, recognize_line

CENTERS = (256, 640, 1024)
REFRESH_X = (380, 764, 1149)
ACTIVE_X = (208, 496, 784, 1072)
SUPPLY_TITLES = ("休息点", "休息目标地点")
SUPPLY_Y = (259, 409, 559)


@dataclass(frozen=True)
class Scene:
    kind: str
    cards: tuple = ()
    refresh: tuple = ()
    pickup: tuple | None = None
    auto: str = ""
    markers: tuple = ()
    titles: tuple = ()
    activated: bool = False
    effects: tuple = ()


def normalized(effect):
    value = canonical(effect)
    value = re.sub(r"编入(\d+)名及以上(.+?)时", r"若\2有\1名以上", value)
    for source, target in (
        ("有色结晶青", "有色结晶蓝"),
        ("抗性降低", "抗性下降"),
        ("全体友方", "我方全体"),
        ("友方全体", "我方全体"),
        ("仅发挥", "仅"),
        ("仅限", "仅"),
        ("信念", "标记"),
        ("立即发动", "立刻发动"),
        ("回复友方技能使用次数", "恢复我方的技能使用次数"),
        ("伤害值", "伤害"),
        ("且", "和"),
        ("最多", "最大"),
        ("上升", "提升"),
        ("无法重复", "不可重复"),
    ):
        value = value.replace(source, target)
    return value


def traits(text):
    # 数值、队伍、属性不同的卡常常只差一个字。
    return re.findall(r"[+-]?\d+[a-z]?|[火冰雷光暗斩突打]|特大", text)


@lru_cache(maxsize=1)
def effects():
    result = {}
    for card in catalog().values():
        for text in (card.effect, CN_ALIASES.get(card.number)):
            if text:
                value = normalized(text)
                result.setdefault(card.id, []).append((value, traits(value)))
    return result


def match_card(effect):
    text = normalized(effect)
    if not text:
        return None
    key = traits(text)
    candidates = []
    for card_id, aliases in effects().items():
        for value, signature in aliases:
            if key == signature:
                score = SequenceMatcher(None, text, value).ratio()
                candidates.append((score, card_id))
    candidates.sort(reverse=True)
    if not candidates:
        return None
    best, card_id = candidates[0]
    # 先排名再按最佳候选的来源校验，禁止次优的宽松候选顶替未达标的国服卡。
    if best < catalog()[card_id].match_threshold:
        return None
    if any(i != card_id and s >= best - 0.035 for s, i in candidates[1:]):
        return None
    return card_id


def components(mask):
    return cv2.connectedComponentsWithStats(mask.astype("uint8"))[2][1:]


def map_markers(frame):
    b, g, r = cv2.split(frame[37:154, 960:1245].astype("int32"))
    pink = (r >= 235) & (g >= 183) & (g <= 225) & (abs(b - g) < 12) & (r - g > 25)
    warm = (r > 190) & (r - b > 20) & (g - b > 5)
    found = []
    for x, y, w, h, area in components(
        cv2.dilate(pink.astype("uint8"), np.ones((3, 3), "uint8"))
    ):
        if 16 <= w <= 28 and 16 <= h <= 29 and 180 <= area <= 480:
            found.append(("增益卡", int(x + w // 2 + 960), int(y + h // 2 + 37)))
    for x, y, w, h, area in components((b > 237) & (g > 237) & (r > 237)):
        if 5 <= w <= 11 and 8 <= h <= 14 and 18 <= area <= 58:
            if warm[max(0, y - 3) : y + h + 3, max(0, x - 3) : x + w + 3].sum() >= 6:
                cx, cy = int(x + w // 2 + 960), int(y + h // 2 + 37)
                if not any(
                    k == "饰品" and abs(cx - left) < 15 and abs(cy - top) < 12
                    for k, left, top in found
                ):
                    found.append(("饰品", cx, cy))
    return tuple(found)


def can_refresh(frame, x):
    # 刷新图标右下角的 ×1，必须同时看到乘号和竖向数字。
    stats = components(frame[160:187, x + 10 : x + 35].min(2) > 170)
    return any(
        1 <= a <= 10 and 5 <= b <= 15 and 3 <= w <= 8 and 3 <= h <= 8
        and 5 <= c - a <= 11 and 0 <= b - d <= 6
        and 2 <= u <= 6 and 8 <= v <= 14
        for a, b, w, h, _ in stats
        for c, d, u, v, _ in stats
    )


def star_count(frame, cx, offset):
    b, g, r = cv2.split(
        frame[504 + offset : 540 + offset, cx - 56 : cx + 56].astype("int16")
    )
    gold = (r > 200) & (g > 150) & (r - b > 65) & (g - b > 30)
    centers = [
        x + w / 2
        for x, _, w, h, area in components(gold)
        if 17 <= w <= 28 and 14 <= h <= 25 and 140 <= area <= 390
    ]
    # 按中心对称分布校验，避免把漏掉一颗星的两星卡判成一星。
    for count, expected in enumerate(((56,), (39, 73), (22, 56, 90)), 1):
        if len(centers) == count and all(
            abs(a - b) < 6 for a, b in zip(sorted(centers), expected)
        ):
            return count
    return None


def title_card(title, stars):
    key = known_title(title)
    if key or not stars:
        return key
    if not title.startswith("技能攻击力提升"):
        return None
    suffix = title.removeprefix("技能攻击力提升")
    if suffix in ("火", "冰", "雷", "光", "暗"):
        prefix = suffix + "属性风格的"
    elif suffix == "31a":
        # 固定加攻和击破叠加共用标题、星级，必须依赖效果区。
        return None
    elif re.fullmatch("31[b-fx]|30g", suffix):
        prefix = suffix.upper() + "的"
    else:
        return None
    return next(
        (
            c.id
            for c in catalog().values()
            if c.rarity == stars and c.effect.startswith(prefix + "技能攻击力+")
        ),
        None,
    )


def identify_card(frame, cx, offset, title, text):
    """优先读数值。整帧识别不完整时，只放大重读该卡效果区。"""
    stars = star_count(frame, cx, offset)
    by_title = title_card(title, stars)

    def agrees(key):
        return (
            key is not None
            and (not stars or catalog()[key].rarity == stars)
            and (not by_title or key == by_title)
        )

    key = match_card(text)
    if agrees(key):
        return key, text
    patch = frame[395 + offset : 508 + offset, cx - 123 : cx + 123]
    words = recognize(
        cv2.resize(patch, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    )
    lines = sorted((y, x, t) for t, (x, y), s in words if s >= 0.55)
    extra = "".join(t for _, _, t in lines)
    if extra:
        text = extra
        key = match_card(extra) or key
    # 标题、星级和已识别效果明确冲突时等待下一帧。
    if not key and by_title and traits(normalized(text)):
        if not any(signature == traits(normalized(text))
                   for _, signature in effects()[by_title]):
            return None, text
    key = key or by_title
    return (key if agrees(key) else None), text


def close_cross(frame, point):
    """结晶统计和楼层地图的亮色 ×。四条斜线都应存在，排除亮背景及淡出帧。"""
    x, y = point
    bright = frame[y - 24:y + 25, x - 24:x + 25].min(axis=2) >= 195
    if not 180 <= bright.sum() <= 800:
        return False
    offsets = np.arange(5, 22)
    for dx in (-1, 1):
        for dy in (-1, 1):
            rows = 24 + dy * offsets
            cols = 24 + dx * offsets
            if bright[rows[:, None], cols[:, None] + np.arange(-3, 4)].any(axis=1).sum() < 14:
                return False
    return True


def expanded_map(words):
    """展开地图左栏有独立的标题和楼层行，区别于换层提示及跑图 HUD。"""
    labels = [(canonical(t), x, y) for t, (x, y), s in words if s >= 0.90]
    return (
        any(t == "梦幻螺旋" and 30 <= x <= 100 and 24 <= y <= 52 for t, x, y in labels)
        and any(re.fullmatch(r"梦幻螺旋\d{1,3}f", t) and 70 <= x <= 155 and 125 <= y <= 165
                for t, x, y in labels)
    )


def battle_settlement(words):
    """战斗 AUTO 停止时可能逐页停留。与撤退后的整局结算分开。"""
    lines = [(canonical(t), x, y) for t, (x, y), score in words if score >= 0.82]

    def near(label, cx, cy):
        return any(t == label and abs(x - cx) <= 40 and abs(y - cy) <= 16
                   for t, x, y in lines)

    if near("点击画面继续", 640, 451):
        for t, x, y in lines:
            if abs(x - 700) >= 85 or abs(y - 360) >= 18:
                continue
            if re.fullmatch(r"获得.{1,10}因子(?:lv\d+)?", t):
                return "factor"
            if re.fullmatch(r"获得开眼碎晶(?:.{1,3}属性)?", t):
                return "crystal"
    if (
        near("战斗奖励", 111, 33) and near("获取讨伐分数", 158, 145)
        and (near("获取gp", 129, 248) or near("获取道具", 135, 359))
    ):
        return "battle_reward"
    if near("有色结晶持有情况", 640, 90) and any(
        abs(x - 640) <= 40 and abs(y - 130) <= 16
        and "同色的有色结晶" in t and "讨伐分数奖励" in t
        for t, x, y in lines
    ):
        return "crystal_summary"
    if (
        near("已将能量用尽", 640, 340) and near("ok", 640, 553)
        and near("能量", 80, 50) and not any(t == "取消" for t, _, _ in lines)
    ):
        return "energy_empty"
    return None


def read_scene(frame, screen, *, auto_cards=False, track_active=False):
    words = [(canonical(t), x, y) for t, (x, y), score in screen.words if score >= 0.55]

    def near(label, cx, cy, dx=60, dy=20):
        return any(
            t == label and abs(x - cx) <= dx and abs(y - cy) <= dy for t, x, y in words
        )

    def card_scene(kind, centers, offset=0, refresh=()):
        titles = tuple(title(x, offset) for x in centers)
        reads = [read_card(x, name, offset) for x, name in zip(centers, titles)]
        cards, texts = zip(*reads)
        return Scene(kind, cards, refresh, titles=titles, effects=texts)

    def read_card(cx, name, offset):
        lines = sorted(
            (y, x, t)
            for t, x, y in words
            if abs(x - cx) < 130 and 403 <= y - offset <= 505
        )
        return identify_card(frame, cx, offset, name, "".join(t for y, x, t in lines))

    def title(cx, offset=0):
        parts = sorted(
            (y, x, t)
            for t, x, y in words
            if abs(x - cx) < 126 and 163 <= y - offset <= 218
        )
        return "".join(t for _, _, t in parts)

    if any(near(t, 620, 63, 85) for t in SUPPLY_TITLES) and all(
        near(canonical(label), 640, y, 115, 35)
        for label, y in zip(SPIRAL_SUPPLIES, SUPPLY_Y)
    ):
        return Scene("supply")
    if near("已有4张附加效果卡正在发动请选择要弃置的卡片", 640, 145):
        if auto_cards and not track_active:
            return Scene("auto_cards")
        return card_scene("replace", ACTIVE_X, 63)
    if near("储备已满请选择要弃置的卡片", 640, 149, dx=90):
        if auto_cards and not track_active:
            return Scene("auto_cards")
        return card_scene("reserve_replace", ACTIVE_X, 63)
    if near("请选择要获取的卡片", 640, 86):
        if auto_cards and not track_active:
            return Scene("auto_cards")
        if near("储备", 360, 454) and near("发动", 910, 454):
            return card_scene("confirm", (640,))
        if auto_cards:
            return Scene("cards")
        if near("弃置", 1176, 67) and near("持有卡片", 131, 67):
            return card_scene(
                "cards",
                CENTERS,
                refresh=tuple(can_refresh(frame, x) for x in REFRESH_X),
            )
        return Scene("unknown")
    if near("点击画面继续", 640, 503) and any(
        t.startswith(("已获得", "已获取")) and abs(x - 640) < 80 and abs(y - 432) < 22
        for t, x, y in words
    ):
        return Scene("accessory")
    for t, x, y in words:
        m = re.fullmatch(r"已?(发动|储备)(.{3,})", t)
        if m and abs(x - 640) < 95 and abs(y - 365) < 18:
            return Scene("banner", titles=(m[2],), activated=m[1] == "发动")
    if not (
        near("能量", 80, 50)
        and near("持有卡片", 160, 106)
        and (near("讨伐分数", 997, 204) or near("有色结晶", 1200, 216))
    ):
        return Scene("unknown")
    auto = ""
    if near("autooff", 464, 55):
        normal, full = near("normal", 596, 56), near("full", 711, 56)
        auto = "menu" if normal and full else "" if normal or full else "off"
    elif near("autoon", 464, 55):
        auto = "on"
    pickup = None
    for t, x, y in words:
        if t == "拾取" and 95 <= x <= 1250 and 190 <= y <= 545:
            letter, score = recognize_line(
                cv2.resize(frame[y - 10 : y + 11, x - 87 : x - 66], (64, 64))
            )
            if letter == "f" and score > 0.8:
                pickup = (x, y)
                break
    titles = tuple(
        "".join(
            t
            for _, t in sorted(
                (x, t) for t, x, y in words if 140 <= x <= 405 and abs(y - row) <= 16
            )
        )
        for row in (158, 232, 305, 378)
    )
    return Scene(
        "field", pickup=pickup, auto=auto, markers=map_markers(frame), titles=titles
    )
