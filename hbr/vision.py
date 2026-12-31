"""精确文字检测和基于用户截图的固定区域彩色模板。"""

import hashlib
import unicodedata
from functools import lru_cache
import threading
from .catalog import ROOT, read_json, write_json
from .settings import ORBS
from .cn_layout import ClientLayout

TEMPLATES = ROOT / "templates"
LOCK = threading.Lock()


def canonical(text):
    value = unicodedata.normalize("NFKC", text).casefold().replace("×", "x")
    return "".join(c for c in value if c.isalnum() or c in "+-∞")


def labels(cfg, skills):
    entries = read_json(ROOT / "labels.json")
    tier = ORBS[cfg.orb]
    entries["boss"] = [f"光球BOSS{tier}", f"光球BOSS{'ⅠⅡⅢⅣ'.index(tier) + 1}"]
    entries["orb"] = [cfg.orb]
    entries["item"] = [cfg.item]
    entries.update(auto_on=[], auto_off=[])
    if cfg.is_spiral or (cfg.is_skirmish and cfg.strategy != "战斗轴"):
        return entries
    for action in cfg.axis:
        n = action.turn
        entries[f"turn_{n}"] = [f"TURN {n}", f"回合{n}", f"第{n}回合"]
        if action.slot:
            entries[f"slot_{action.slot}"] = []
            entries[f"skill_{action.skill}"] = [skills[action.skill]["name"]]
        if action.target:
            entries[f"target_{action.target}"] = []
    if cfg.axis_doc and cfg.strategy=="战斗轴":
        for n in range(1,7):
            entries[f"target_{n}"]=[]
    return entries


def identity(cfg, key):
    values = {
        "boss": ORBS[cfg.orb],
        "orb": cfg.orb,
        "item": cfg.item,
        "item_selected": cfg.item,
        "multiplier": cfg.multiplier,
        "multiplier_selected": cfg.multiplier,
    }
    return key + ("_" + values[key] if key in values else "")


def required(cfg):
    keys = []
    if not cfg.is_spiral and cfg.strategy == "战斗轴":
        for a in cfg.axis:
            if a.target:
                keys.append(f"target_{a.target}")
    return list(dict.fromkeys(keys))


def template_path(cfg, key, folder=TEMPLATES):
    tag = hashlib.sha256(identity(cfg, key).encode()).hexdigest()[:12]
    return folder / f"{key}_{tag}.json"


def save_template(cfg, key, frame, box, folder=TEMPLATES):
    import cv2

    x, y, w, h = box
    patch = frame[y : y + h, x : x + w]
    if w < 10 or h < 10 or w * h > 320 * 180 or patch.shape[:2] != (h, w):
        raise ValueError("请框选一个小按钮或状态标记，最小 10×10，面积不超过 57600 像素")
    if patch.std(axis=(0, 1)).max() < 9:
        raise ValueError("选区缺少图案，请包含文字或图标轮廓")
    path = template_path(cfg, key, folder)
    folder.mkdir(parents=True, exist_ok=True)
    cv2.imencode(".png", patch)[1].tofile(str(path.with_suffix(".png")))
    write_json(path, dict(label=identity(cfg, key), box=box, max_error=0.105))


@lru_cache(maxsize=1)
def ocr_engine():
    from rapidocr import RapidOCR

    return RapidOCR(
        params={
            "Global.use_cls": False,
            "EngineConfig.onnxruntime.intra_op_num_threads": 3,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1,
        }
    )


def recognize_line(bgr):
    """对已定位的单行文字直接识别，避免检测器漏掉孤立数字。"""
    with LOCK:
        result = ocr_engine()(bgr, use_det=False, use_cls=False)
    if result.txts and len(result.txts) == 1:
        return canonical(result.txts[0]), float(result.scores[0])
    return "", 0.0


def recognize(bgr):
    with LOCK:
        # RapidOCR 会沿用上一次的检测模式，单行识别后须重新启用检测。
        result = ocr_engine()(bgr, use_det=True, use_cls=False)
    if result.txts is None:
        return []
    return [
        (text, tuple(map(int, box.mean(axis=0))), float(score))
        for text, box, score in zip(result.txts, result.boxes, result.scores)
    ]


class Screen:
    def __init__(self, words, hits, warning=None, *, ticket_multiplier=None, ticket_info=None):
        self.words, self.hits, self.warning = words, hits, warning
        self.ticket_multiplier = ticket_multiplier
        self.ticket_info = ticket_info

    def get(self, key):
        return self.hits.get(key)


class Detector:
    def __init__(self, cfg, skills, folder=TEMPLATES):
        import cv2
        import numpy as np

        self.cfg = cfg
        self.aliases = labels(cfg, skills)
        self.templates = {}
        for key in self.aliases:
            path = template_path(cfg, key, folder)
            if path.is_file():
                meta = read_json(path)
                image = cv2.imdecode(np.fromfile(str(path.with_suffix(".png")), np.uint8), 1)
                x, y, w, h = meta["box"]
                if (
                    image is None
                    or image.shape[:2] != (h, w)
                    or x < 0
                    or y < 0
                    or x + w > 1280
                    or y + h > 720
                    or not 0 < meta["max_error"] < 0.3
                ):
                    raise ValueError(f"模板 {key} 需要重新校准")
                self.templates[key] = (meta, image)

    def scan(self, bgr, words=None):
        import cv2

        from .overdrive import read_menu, entry_on_command

        menu = read_menu(bgr)
        if menu:
            # 遮罩下的 AUTO 和战斗按钮不能穿透菜单。
            hits = menu.hits()
            if not menu.consistent:
                hits["blocked"] = (0, 0)
                return Screen([], hits, "OD 数字颜色和按键提示不一致")
            return Screen([], hits)
        if words is None:
            words = recognize(bgr)
        hits, text = {}, {}
        for word, point, score in words:
            if score >= 0.82:
                text.setdefault(canonical(word), []).append(point)
        for key, names in self.aliases.items():
            if key in self.templates:
                meta, image = self.templates[key]
                x, y, w, h = meta["box"]
                area = bgr[y : y + h, x : x + w]
                error = cv2.norm(area, image, cv2.NORM_L2) / (255 * (w * h * 3) ** 0.5)
                if error <= meta["max_error"]:
                    hits[key] = (x + w // 2, y + h // 2)
                continue
            if key == "blocked":
                continue  # 统一在下方按风险类型处理，包括完整命中和部分命中。
            choices = {point for name in names for point in text.get(canonical(name), [])}
            if len(choices) == 1:
                hits[key] = choices.pop()
        risks = {
            canonical(n)
            for n in self.aliases["blocked"]
            for word, _, score in words
            if score >= 0.72 and canonical(n) in canonical(word)
        }
        if risks:
            # 仅演习战斗中允许等待纯战败提示自动消失。其他风险仍然拦截。
            if (
                self.cfg.is_skirmish
                and "blocked" not in hits
                and risks <= {"战斗失败", "战败", "defeat"}
            ):
                hits["drill_defeat"] = (0, 0)
            hits["blocked"] = (0, 0)
        layout = ClientLayout(self.cfg, canonical)
        warning = layout.apply(bgr, words, hits, self.templates, recognize)
        if warning:
            hits.pop("drill_defeat", None)
            hits["blocked"] = (0, 0)
        if "auto_on" in hits and "auto_off" in hits:
            raise RuntimeError("AUTO 两个状态模板同时命中，请缩小选区至颜色变化处")
        if not warning and "attack" in hits and "auto_off" in hits:
            point = entry_on_command(bgr)
            if point:
                hits["od_open"] = point
        return Screen(
            words, hits, warning,
            ticket_multiplier=layout.ticket_multiplier,
            ticket_info=layout.ticket_info,
        )
