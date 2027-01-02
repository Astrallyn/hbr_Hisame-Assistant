"""补给后只在确认的附加效果卡列表操作。卡名可能同名，按效果识别。"""

from .feedback import ClickAttempts, CursorMoved
from .spiral_cards import boss_swap, catalog, is_drop
from .spiral_field_screen import ACTIVE_X, identify_card, match_card
from .vision import canonical, recognize_line

LIST_TITLE = (552, 61, 726, 102)
HELD_BUTTON = (113, 90, 210, 121)
REPLACE_TITLE = (337, 123, 941, 165)
CENTERS = (302, 527, 752, 977)
SECTION_HINTS = {
    "发动中": ("这是已设为发动中的卡片", 980),
    "储备": ("这是储备中的卡片", 1007),
}


def labels(screen):
    return [(canonical(t), x, y) for t, (x, y), score in screen.words if score >= 0.65]


def heading(words, name, frame, *, fallback_y=None):
    """分区左侧的图标可能被 OCR 并入标题，用同一横条右侧的说明定位。"""
    hint, hint_x = SECTION_HINTS[name]
    for text, x, y in words:
        if not 145 <= y <= 610:
            continue
        if text == name and 210 <= x <= 290:
            return y
        if text == hint and abs(x - hint_x) <= 40:
            return y
    # 两侧都未精确命中时，只把「本发动中」等疑似标题当作取景线索。
    # 去掉左侧图标后必须重新读到完整标题，不能用卡片文字推断分区。
    y = next((y for text, x, y in words
              if 210 <= x <= 290 and 145 <= y <= 610 and text.endswith(name)), fallback_y)
    if y is not None:
        label, score = recognize_line(frame[y - 16:y + 16, 221:309])
        if label == name and score >= 0.90:
            return y
    return None


def read_row(words, y):
    """以分区标题为基准定位四张小卡，保留空位和同名卡的下标。"""
    cards, titles = [], []
    for x in CENTERS:
        def lines(top, bottom):
            return "".join(t for _, _, t in sorted(
                (cy, cx, t) for t, cx, cy in words
                if abs(cx - x) < 106 and top <= cy - y <= bottom
            ))
        titles.append(lines(43, 110))
        cards.append(match_card(lines(212, 317)))
    return tuple(cards), tuple(titles)


class BossSwap:
    def __init__(self, driver, cards):
        self.driver = driver
        self.cards = cards
        self.stage = "等待跑图暂停"
        self.started = driver.control.elapsed()
        self.last_stop = -1
        self.stops = ClickAttempts()
        self.active = None
        self.incoming = None
        self.replacing = None
        self.discards = 0
        self.count = 0
        self.action = None
        self.attempts = ClickAttempts()
        self.scrolls = 0
        self.missing_top = 0

    def pause_route(self, frame, version):
        """尽早暂停，避免全屏识别期间走进 BOSS。"""
        d = self.driver
        now = d.control.elapsed()
        if now - self.started > max(90, d.cfg.timeout):
            raise RuntimeError("BOSS 前换卡超时 · " + self.stage)
        if self.stage not in ("等待跑图暂停", "读取发动卡", "核对发动结果", "弃置完成"):
            return False
        state, score = recognize_line(frame[40:71, 404:518])
        if state != "autoon" or score < 0.92:
            return False
        d.control.wait()
        if version == d.control.version and now - self.last_stop >= 0.85:
            if self.stops.exhausted:
                raise RuntimeError("BOSS 前换卡未能暂停跑图")
            if self.stops.send(d.window, (464, 55), d.log):
                d.log("BOSS 前换卡 · 暂停跑图")
                self.last_stop = now
        return True

    def send(self, action, point, guard, next_stage):
        from .spiral_field import still_visible

        d = self.driver
        if not still_visible(d, self.version, self.frame, guard):
            return False
        if action != self.action:
            self.action, self.attempts = action, ClickAttempts()
        if self.attempts.exhausted:
            raise RuntimeError("换卡未确认 · " + action)
        if not self.attempts.send(d.window, point, d.log):
            return False
        self.stage = next_stage
        d.log("BOSS 前换卡 · " + action)
        d.control.wait(0.65)
        return True

    def close(self):
        self.send("关闭附加效果卡列表", (1150, 81), LIST_TITLE, "等待返回迷宫")

    def scroll(self, down):
        from .spiral_field import still_visible

        d = self.driver
        if self.scrolls >= 4:
            target = "储备区" if down else "发动区"
            raise RuntimeError(f"附加效果卡列表滚动后仍未确认{target}，请检查列表位置与输入模式")
        # 优先点滚动条空白处。游戏未翻页时再向列表投递滚轮。
        if not self.scrolls:
            action = "滚动至储备区" if down else "返回发动区"
            if self.send(action, (1121, 614 if down else 160), LIST_TITLE, self.stage):
                self.scrolls += 1
            return
        if not still_visible(d, self.version, self.frame, LIST_TITLE):
            return
        try:
            d.window.scroll((645, 380), -6 if down else 6)
        except CursorMoved:
            return
        self.scrolls += 1
        d.control.wait(0.85)

    def inventory(self, words):
        if self.stage in ("核对库存", "核对弃置"):
            return
        bottom = heading(words, "储备", self.frame)
        if self.stage != "读取储备卡":
            # 储备栏位于列表下沿时，发动栏已经在视野内。两栏相距约 374 像素。
            expected = bottom - 374 if bottom is not None and 530 <= bottom <= 560 else None
            top = heading(words, "发动中", self.frame, fallback_y=expected)
            if top is None and expected is not None:
                self.missing_top += 1
                if self.missing_top >= 3:
                    raise RuntimeError("附加效果卡列表已显示上部，但未能识别「发动中」标题，未继续滚动")
                return
            self.missing_top = 0
            if top is None:
                # 发动后列表可能仍停在底部，先用滚动条返回上方。
                if bottom:
                    self.scroll(False)
                return
            self.scrolls = 0
            active, titles = read_row(words, top)
            if self.incoming is not None:
                if active.count(self.incoming) <= self.active.count(self.incoming):
                    return
                self.count += 1
                self.driver.log(f"已核对储备卡 #{catalog()[self.incoming].number:03} 发动")
                self.incoming = self.replacing = None
                self.discards = 0
            self.active = active
            self.cards.from_inventory(active, titles)
            if self.count >= 4 or not any(map(is_drop, active)):
                self.driver.log("发动区没有待替换的已识别掉落卡")
                return self.close()
            self.stage = "读取储备卡"
        if any(t == "没有储备中的卡片" for t, _, _ in words):
            self.driver.log("储备区为空")
            return self.close()
        if not bottom:
            return
        if bottom > 300:
            self.scroll(True)
            return
        if bottom < 260:  # 列表回弹中
            return
        self.scrolls = 0
        reserve, _ = read_row(words, bottom)
        pair = boss_swap(self.driver.cfg.spiral_card_priority, self.active, reserve)
        if pair is None:
            self.driver.log("储备区未识别到可用战斗卡，保留当前发动卡")
            return self.close()
        index, _ = pair
        key = reserve[index]
        x = CENTERS[index]
        guard = (x - 95, bottom + 212, x + 95, bottom + 317)
        if self.send(f"选择储备卡 #{catalog()[key].number:03}", (x, bottom + 170), guard, "核对库存"):
            self.incoming = key

    def detail(self, words):
        if self.incoming is None or self.stage not in ("核对库存", "弃置完成"):
            return
        if not all(any(t == label and abs(x - cx) < 50 and abs(y - cy) < 18
                       for t, x, y in words)
                   for label, cx, cy in (("库存中", 640, 135), ("弃置", 390, 500), ("发动", 910, 500))):
            return
        # 储备详情的效果与按钮比拾取页低约 45 像素。
        key, _ = identify_card(self.frame, 640, 45, "", "")
        if key != self.incoming:
            return
        self.send(f"发动储备卡 #{catalog()[key].number:03}", (910, 500),
                  (519, 438, 760, 548), "核对发动结果")

    def replace(self, scene):
        if self.stage not in ("核对发动结果", "核对弃置") or self.discards >= 2:
            return
        if self.incoming is None or None in scene.cards:
            return
        if self.replacing and self.replacing != scene.cards:
            raise RuntimeError("BOSS 前换卡期间发动卡位置变化，停止弃置")
        if any(k and k != seen for k, seen in zip(self.active, scene.cards)):
            raise RuntimeError("弃置页与持有卡片列表不一致，停止弃置")
        pair = boss_swap(self.driver.cfg.spiral_card_priority, scene.cards, [self.incoming])
        if not pair:
            raise RuntimeError("未确认可替换的掉落卡，停止弃置")
        _, slot = pair
        old = scene.cards[slot]
        label = f"弃置掉落卡 #{catalog()[old].number:03} · {self.discards + 1}/2"
        if self.send(label, (ACTIVE_X[slot], 380), REPLACE_TITLE,
                     "弃置完成" if self.discards else "核对弃置"):
            self.discards += 1
            self.replacing = scene.cards

    def handle(self, scene, frame, screen, version):
        self.frame, self.version = frame, version
        words = labels(screen)
        if scene.kind == "field":
            if self.stage == "等待返回迷宫":
                self.driver.log(f"BOSS 前换卡完成 · 发动 {self.count} 张储备卡")
                return True
            if self.stage == "等待跑图暂停" and scene.auto == "menu":
                self.send("收起跑图菜单", (464, 55), (548, 39, 751, 74), self.stage)
            elif self.stage in ("等待跑图暂停", "读取发动卡", "核对发动结果", "弃置完成") and scene.auto == "off":
                self.send("打开持有卡片", (158, 106), HELD_BUTTON, "读取发动卡")
            return False
        if scene.kind == "replace":
            self.replace(scene)
        elif scene.kind == "banner" and scene.activated and self.incoming:
            self.send("关闭发动提示", (640, 362), (485, 345, 795, 380), "核对发动结果")
        elif any(t == "库存中" for t, _, _ in words):
            self.detail(words)
        elif any(t == "附加效果卡列表" and abs(x - 640) < 50 and abs(y - 81) < 16
               for t, x, y in words):
            if self.stage == "等待返回迷宫":
                self.close()
            else:
                self.inventory(words)
        return False
