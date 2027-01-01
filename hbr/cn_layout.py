"""国服 PC 客户区 1280×720。按页面和区域消歧，所有坐标均相对于客户区。"""

import re
from .settings import ITEMS, MODES, ORBS, ORB_MAX_MULTIPLIER
from .skirmish import detect as detect_skirmish

MAX_BUTTON = (976, 512)


def turn_digits(text):
    """只容许 TURN 与数字之间多出一个短横线，保留完整的一到两位回合数。"""
    match = re.fullmatch(r"turn-?([1-9][0-9]?)", text)
    return match[1] if match else None


def turn_from_crop(frame, read):
    """全图模式经常漏掉 TURN；数字独立识别，只在战斗指令页调用。"""
    import cv2

    crop = frame[442:481, 145:195]
    enlarged = cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    values = [int(s) for s, _, p in read(enlarged) if p >= 0.91 and re.fullmatch(r"[1-9]\d?", s)]
    return values[0] if len(values) == 1 else None


class ClientLayout:
    def __init__(self, cfg, canonical):
        self.cfg = cfg
        self.norm = canonical

    def apply(self, frame, words, hits, templates, read):
        """仅接受在对应区域、对应页面出现的候选。返回明确的停止原因。"""
        self.raw = words
        self.words = [(self.norm(w), xy) for w, xy, p in words if p >= 0.79]
        self.hits = hits
        self.ticket_multiplier = None
        self.ticket_info = None
        self.templates = templates
        self.frame = frame
        self.menu()
        if self.cfg.mode == MODES[0] and "blocked" not in hits:
            self.orb_notice(read)
        self.battle(read)
        if self.cfg.is_skirmish:
            return detect_skirmish(self)
        return self.resources()

    def one(self, name, x0, y0, x1, y1):
        points = {
            xy
            for word, xy in self.words
            if word == self.norm(name) and x0 <= xy[0] <= x1 and y0 <= xy[1] <= y1
        }
        return points.pop() if len(points) == 1 else None

    def put(self, key, xy):
        if key in self.templates:
            return
        if xy is None:
            self.hits.pop(key, None)
        else:
            self.hits[key] = xy

    def menu(self):
        cfg = self.cfg
        if self.one("超高阶任务", 110, 15, 430, 95) or self.one("光球BOSS", 935, 475, 1130, 570):
            self.hits.pop("home", None)
            if self.one("光球BOSS", 935, 475, 1130, 570):
                self.put("orb_menu", (1029, 475))
        enhance = self.one("强化/养成", 805, 620, 960, 695)
        battle = self.one("战斗", 940, 610, 1095, 695)
        if enhance and battle:
            self.put("home", (enhance[0], 641))
            self.hits["battle_menu"] = (battle[0], 641)
        # 新版强化页中光球已移到最下方，废域仍需与其他迷宫入口消歧。
        if self.one("ENHANCE", 520, 98, 780, 168) or self.one("宝石棱镜战", 820, 420, 1070, 493):
            orb = self.one("光球BOSS", 835, 575, 1090, 665)
            if orb:
                self.put("orb_menu", orb)
            dungeon = self.one("废域", 830, 285, 1030, 380)
            if dungeon:
                self.hits["dungeon"] = dungeon
        if self.one("废域", 75, 12, 230, 70):
            self.put("spiral_gate", self.one("梦幻螺旋", 60, 145, 1220, 360))
        if self.one("梦幻螺旋", 75, 10, 330, 80) and self.one("附加效果一览", 900, 10, 1200, 95):
            self.hits["spiral_floors"] = (170, 40)
        # 相邻罗马数字在 OCR 中易混淆，要求同一行出现至少三个分组才按栏位定位。
        tabs = [p for w, p in self.words if w.startswith("光球boss") and 105 <= p[1] <= 150]
        if len(tabs) >= 3 and (
            self.one("光球BOSS", 50, 10, 350, 70) or self.one("OrbBoss", 50, 35, 350, 90)
        ):
            self.hits.pop("orb_menu", None)
            col = "ⅠⅡⅢⅣ".index(ORBS[cfg.orb])
            self.put("boss", ((208, 496, 785, 1073)[col], 128))
            self.put("orb", self.one(cfg.orb, 90, 522, 1145, 584))
            other = [w for w, p in self.words if p[1] in range(522, 585) and "光球" in w]
            if self.hits.get("orb") is None and other:
                # 仅在同一组已知卡片可见时尝试翻页，禁止按序号猜测具体目标。
                group = [self.norm(o) for o, t in ORBS.items() if t == ORBS[cfg.orb]]
                positions = [group.index(w) for w in other if w in group]
                wanted = group.index(self.norm(cfg.orb))
                if positions and wanted > max(positions):
                    self.hits["orb_right"] = (1234, 360)
                elif positions and wanted < min(positions):
                    self.hits["orb_left"] = (46, 360)
        if "challenge" in self.hits:
            # 动画尚未展开时挑战按钮和角色信息仍在移动，跳过这些帧。
            if self.one(cfg.orb, 120, 495, 360, 545) and self.one("推荐战力", 555, 240, 760, 320):
                self.hits["orb_detail"] = (206, 524)
        if self.one("队伍", 50, 10, 270, 75) and self.one("出击", 440, 610, 850, 700):
            self.hits["team_screen"] = (128, 37)

    def orb_notice(self, read):
        # 国服光球提示的标题实际为 INFOMATION，部分版本/识别结果带 R。
        title = self.one("INFOMATION", 450, 90, 800, 180) or self.one(
            "INFORMATION", 450, 90, 800, 180
        )
        if not title or not self.one("取消", 320, 507, 600, 590):
            return
        body = "".join(w for w, (x, y) in self.words if 260 <= x <= 1020 and 180 <= y < 490)
        if "熟练度" not in body and "进行挑战" not in body:
            return
        self.hits["challenge_notice"] = title
        if "ok" in self.templates:
            return
        # 全屏检测可能漏掉发光的 OK。只复查右侧按钮，不能用固定坐标代替识别。
        point = self.hits.get("ok")
        if point and 700 <= point[0] <= 900 and 515 <= point[1] <= 585:
            return
        self.hits.pop("ok", None)
        if self.frame is None:
            return
        matches = [
            (650 + x, 500 + y)
            for text, (x, y), score in read(self.frame[500:602, 650:960])
            if score >= 0.85 and self.norm(text) in ("ok", "确定")
            and 50 <= x <= 250 and 15 <= y <= 85
        ]
        if len(matches) == 1:
            self.hits["ok"] = matches[0]

    def resources(self):
        cfg = self.cfg
        if self.one("请选择要使用的道具", 430, 175, 870, 255):
            self.hits.pop("item_selected", None)
            self.hits["item_page"] = (640, 216)
            idx = ITEMS.index(cfg.item)
            x = (301, 527, 753, 979)[idx]
            name = self.one(cfg.item, x - 90, 375, x + 90, 421)
            self.put("item", name)
            if name:
                quantities = [
                    int(w)
                    for w, (cx, cy) in self.words
                    if w.isdecimal() and x + 5 <= cx <= x + 80 and 422 <= cy <= 453
                ]
                if quantities == [0]:
                    return f"{cfg.item} 数量为 0，不会切换其他道具"
                selected = self.one("已选择", x - 56, 260, x + 56, 310)
                if selected:
                    self.hits["item_selected"] = selected
                else:
                    self.hits.pop("item_selected", None)
        if not self.one("奖励倍率", 450, 470, 645, 553):
            return
        self.hits["multiplier_page"] = (542, 512)
        self.hits.pop("multiplier_selected", None)
        # 识别奖励区的 ×N，忽略页面上方所有物品图标的掉落数量。
        matches = [
            int(w[1:])
            for w, (x, y) in self.words
            if 650 <= x <= 804 and 475 <= y <= 545 and re.fullmatch(r"x[1-9]\d?", w)
        ]
        if len(matches) != 1:
            return
        current = matches[0]
        if not self.one(cfg.item, 265, 399, 490, 454):
            if any(self.one(item, 265, 399, 490, 454) for item in ITEMS):
                return "倍率页的消耗道具与配置不一致"
            return
        if not cfg.max_multiplier and current != int(cfg.multiplier):
            if current < int(cfg.multiplier):
                self.hits["increase"] = (889, 512)
            else:
                self.hits["decrease"] = (390, 512)
            return
        line = "".join(
            w
            for w, (x, y) in sorted(self.words, key=lambda row: row[1][0])
            if 560 <= x <= 1040 and 398 <= y <= 455
        )
        # 保留数字间隔，从未经标点压缩的原文提取消耗、持有及结余。
        raw = " ".join(
            w
            for w, (x, y), p in sorted(self.raw, key=lambda r: r[1][0])
            if p >= 0.76 and 560 <= x <= 1040 and 398 <= y <= 455
        )
        amounts = [int(n) for n in re.findall(r"\d+", raw)]
        if "消耗数" not in line or "持有数" not in line or len(amounts) != 3:
            return
        cost, have, remain = amounts
        if have < cost:
            return "道具余量不足"
        if cost != current or have - cost != remain:
            return "消耗、倍率或结余不匹配，请手动核对"
        if cfg.max_multiplier:
            # 光球上限为 5，库存不足时按本场所选道具的持有数核对。
            target = min(ORB_MAX_MULTIPLIER, have)
            if current > target:
                return "识别到的倍率超过光球可用上限"
            if current < target:
                self.hits["maximize"] = MAX_BUTTON
                return
        self.hits["multiplier_selected"] = (708, 512)
        self.hits["cost_checked"] = (791, 426)

    def battle(self, read):
        for key, word in (("auto_on", "AUTO ON"), ("auto_off", "AUTO OFF")):
            point = self.one(word, 175, 10, 340, 78)
            if point:
                self.put(key, point)
        action = self.one("开始行动", 1090, 515, 1265, 655)
        if action:
            self.put("attack", action)
        elif self.one("开始行动", 1090, 675, 1279, 719):
            self.put("attack", None)
        if not action or "auto_off" not in self.hits:
            return
        for i, x in enumerate((108, 302, 494), 1):
            self.put(f"slot_{i}", (x, 590))
        for key in list(self.hits):
            if key.startswith("turn_") and key not in self.templates:
                self.hits.pop(key)
        turns = [
            int(digits)
            for w, (x, y) in self.words
            if 60 < x < 245 and 425 < y < 495 and (digits := turn_digits(w))
        ]
        n = turns[0] if len(turns) == 1 else None
        if n is None and self.frame is not None:
            n = turn_from_crop(self.frame, read)
        if n:
            self.put(f"turn_{n}", (162, 461))
