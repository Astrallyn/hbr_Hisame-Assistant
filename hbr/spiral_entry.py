"""按梦幻螺旋当前页面依次入场、撤退并核对结算。"""

import re

from .feedback import ClickAttempts, Loading
from .settings import MAX_MULTIPLIER, SPIRAL_ITEMS
from .spiral_field_screen import read_scene
from .vision import Screen, canonical, recognize, recognize_line

FIELD_LOAD_TIMEOUT = 120

ITEMS = (
    (301, ("废域入场券", "废域入场卷", "废域票")),
    (527, ("体力石",)),
    (753, ("备用体力",)),
    (979, ("体力",)),
)


class Page:
    def __init__(self, frame, words, floor=51):
        self.frame, self.words = frame, words
        self.labels = [
            (canonical(s), x, y) for s, (x, y), score in words if score >= 0.72
        ]
        self.floor_point = None
        self.kind = self.identify(floor)

    def near(self, text, x, y, dx=65, dy=22):
        return any(
            label == text and abs(a - x) <= dx and abs(b - y) <= dy
            for label, a, b in self.labels
        )

    def identify(self, floor):
        has = self.near
        number = f"{floor}f" if floor == 51 else f"{floor}f-{floor + 4}f"
        heading = "梦幻螺旋" + number
        if has(heading, 640, 157) and has("请选择要使用的道具", 640, 217):
            return "item"
        if has(heading, 640, 74) and has("奖励倍率", 540, 510):
            return "mult"
        if (
            has(number, 820, 126)
            and has("挑战", 835, 580)
            and has("梦幻螺旋", 315, 340)
        ):
            return "challenge"
        if has("附加效果一览", 1064, 52) and has("梦幻螺旋", 170, 38):
            points = [
                (x, y)
                for t, x, y in self.labels
                if t == number and 50 < x < 1230 and 160 < y < 565
            ]
            if len(points) == 1:
                self.floor_point = points[0]
            return "floor"
        if has("队伍", 130, 39) and has("替换", 1165, 140) and has("出击", 640, 660):
            return "deploy"
        if has("撤退", 285, 133) and has("队伍", 425, 620):
            return "menu"
        if has("要返回吗", 637, 342) and has("取消", 480, 554) and has("ok", 800, 555):
            return "quit"
        if has("讨伐分数明细", 915, 140) and has("点击画面继续", 1150, 681):
            return "result"
        if (
            has("持有卡片", 160, 105)
            and read_scene(self.frame, Screen(self.words, {})).kind == "field"
        ):
            return "field"
        return ""

    def stock(self, index):
        """读取道具名下的库存数字。图标、空白和低置信度结果不能当成 0。"""
        x, aliases = ITEMS[index]
        if not any(self.near(name, x, 403, 81, 15) for name in aliases):
            return None
        values = {
            int(text)
            for text, (cx, cy), score in self.words
            if abs(cx - x - 28) < 24
            and abs(cy - 434) < 12
            and score >= 0.88
            and re.fullmatch(r"[0-9]{1,5}", text)
        }
        if len(values) == 1:
            return values.pop()
        if not values:
            text, score = recognize_line(self.frame[420:448, x + 1 : x + 59])
            if score < 0.88 and text == "0":
                # 孤立的 0 两侧留白过多时置信度低，换较窄的区域重新核对。
                text, score = recognize_line(self.frame[420:448, x + 8 : x + 50])
                if text != "0":
                    return None
            if score >= 0.88 and re.fullmatch(r"[0-9]{1,5}", text):
                return int(text)
        return None

    def choose_item(self, order, target, strict):
        """每局重新读取库存，严格路线只接受完整倍率，不混用多种道具。"""
        stocks = []
        for name in order:
            index = SPIRAL_ITEMS.index(name)
            count = self.stock(index)
            if count is None:
                return None
            stocks.append((name, count))
            if count == 0:
                continue
            if target == MAX_MULTIPLIER:
                amount = min(5, count)
            elif strict and count < target:
                continue
            else:
                amount = min(target, count)
            return index, amount, stocks
        return None, None, stocks

    def multiplier(self, index, target):
        """倍数和实际消耗必须一致。max 使用当前道具库存，最高 5 份。"""
        aliases = ITEMS[index][1]
        if not self.near("ok", 800, 622) or not any(
            self.near(t, 360, 422, 92) for t in aliases
        ):
            return
        value, a = recognize_line(self.frame[485:531, 704:744])
        cost, b = recognize_line(self.frame[396:436, 699:731])
        if value != cost or min(a, b) < 0.85 or not re.fullmatch("[1-5]", value):
            return
        inventory = re.search(
            r"持有数\s*([0-9]+)",
            " ".join(
                t
                for t, (x, y), c in self.words
                if x > 560 and abs(y - 422) < 21 and c > 0.7
            ),
        )
        balance = int(inventory[1]) if inventory else None
        if target == MAX_MULTIPLIER:
            if balance is None:
                return
            target = min(5, balance)
        if not 1 <= target <= 5 or (balance is not None and balance < target):
            raise RuntimeError("倍率页持有数不足，已停止出击，请核对道具库存")
        if int(value) == target:
            return "确认倍率", (800, 620), target
        return f"调整倍率 ×{value}", (889 if int(value) < target else 390, 510), None


def pages(driver, page_type=Page, *, entering=None):
    control = driver.control
    loader = Loading(driver.log)
    last = None
    deadline = control.elapsed() + driver.cfg.timeout
    loading_since = None
    load_limit = max(FIELD_LOAD_TIMEOUT, driver.cfg.timeout)
    while True:
        # 出击只提交一次。过场中可能重复看到编队页或全黑画面，不重置总时限。
        if loading_since is None and entering and entering():
            loading_since = control.elapsed()
            deadline = loading_since + load_limit
            driver.log(f"已出击，等待迷宫加载和过场动画，最多 {load_limit} 秒")
        control.wait(0.15)
        if control.elapsed() > deadline:
            if loading_since is not None:
                raise RuntimeError(f"出击后等待迷宫画面超时（{load_limit} 秒），请核对过场动画和当前画面，未重复出击")
            raise RuntimeError(f"等待迷宫画面超时 · 上一页 {last or '未识别'}")
        version = control.version
        image = loader.read(driver.window.capture)
        if image is None:
            continue
        words = recognize(image)
        control.wait()
        if version != control.version:
            continue
        if any(
            re.search("不足|购买|消耗石英|恢复体力|连接失败|网络错误", canonical(t))
            for t, _, c in words
            if c > 0.7
        ):
            raise RuntimeError("检测到资源不足、购买或网络提示，已停止")
        page = page_type(image, words, driver.cfg.spiral_start_floor)
        if page.kind:
            if loading_since is not None:
                if page.kind != "field":
                    continue
                driver.log(f"已进入迷宫 · 加载和过场用时 {control.elapsed() - loading_since:.1f} 秒")
            elif last != page.kind:
                last = page.kind
                deadline = control.elapsed() + driver.cfg.timeout
            if version == control.version:
                yield page


class Actions:
    def __init__(self, driver):
        self.driver = driver
        self.last = None

    def click(self, name, point, delay=0.65):
        d = self.driver
        if self.last != name:
            self.last, self.attempts = name, ClickAttempts()
        if self.attempts.exhausted:
            raise RuntimeError(f"{name} · 重试后仍未切换")
        if not self.attempts.send(d.window, point, d.log):
            return False
        d.log("梦幻螺旋 · " + name)
        d.control.wait(delay)
        return True


def deploy(driver, target, check_team=None, *, strict=True):
    cfg = driver.cfg
    order = cfg.spiral_items
    previous = choice = None
    unreadable = 0
    actions = Actions(driver)
    stage, pending = "floor", None
    confirmed = None
    misses = 0
    for page in pages(driver, entering=lambda: pending == "field"):
        if page.kind == pending:
            stage, pending = pending, None
        if page.kind != stage:
            continue
        if stage == "floor":
            if not page.floor_point:
                misses += 1
                if misses < 3:
                    continue
                raise RuntimeError(
                    f"未看到 {cfg.spiral_start_floor}F，请将对应区域移到屏幕内再启动"
                )
            if actions.click(f"选择 {cfg.spiral_start_floor}F", page.floor_point):
                pending = "challenge"
        elif stage == "challenge":
            if actions.click("挑战", (836, 580)):
                pending = "item"
        elif stage == "item":
            if pending:
                continue
            result = page.choose_item(order, target, strict)
            if result is None:
                previous = None
                unreadable += 1
                if unreadable >= 6:
                    raise RuntimeError(
                        "未能读清道具名称或库存，已停止，未自动跳到下一种道具"
                    )
                continue
            unreadable = 0
            index, amount, stocks = result
            # 换用备用道具前须在连续两帧中确认前一项确实不足。
            if result != previous and (len(stocks) > 1 or index is None):
                previous = result
                continue
            if choice != result:
                if choice is not None:
                    raise RuntimeError("道具库存或选择发生变化，请核对后重新启动")
                choice = result
                summary = " → ".join(f"{name} {qty}" for name, qty in stocks)
                if index is None:
                    raise RuntimeError(f"已勾选的道具均不足以出击 · 库存 {summary}")
                name = SPIRAL_ITEMS[index]
                driver.log(f"道具库存 · {summary} · 本局使用 {name} ×{amount}")
            x = ITEMS[index][0]
            if not page.near("已选择", x, 285):
                actions.click("选择" + SPIRAL_ITEMS[index], (x, 350))
            elif page.near("ok", 822, 585) and actions.click("确认道具", (822, 583)):
                pending = "mult"
        elif stage == "mult":
            if pending:
                continue
            index, wanted, _ = choice
            command = page.multiplier(index, wanted)
            if not command:
                continue
            label, point, amount = command
            if actions.click(label, point) and amount:
                confirmed, pending = amount, "deploy"
                driver.log(f"已确认 {SPIRAL_ITEMS[index]} ×{confirmed}")
        elif stage == "deploy" and not pending:
            if check_team:
                check_team(page.words)
            if actions.click("出击", (642, 659), 1.2):
                pending = "field"
        elif stage == "field":
            journal = getattr(driver, "journal", None)
            if journal:
                journal.enter(page.frame, driver.log)
            return confirmed


def retreat(driver):
    actions = Actions(driver)
    expected = "field"
    sent = False
    steps = {
        "field": ("菜单", (110, 632), "menu"),
        "menu": ("撤退", (278, 133), "quit"),
        "quit": ("确认撤退", (801, 554), "result"),
        "result": ("领取结算", (1146, 680), "floor"),
    }
    for page in pages(driver):
        if sent and page.kind == steps[expected][2]:
            expected, sent = page.kind, False
        if page.kind != expected:
            continue
        if expected == "floor":
            return
        if expected == "field" and not (
            page.near("autooff", 463, 55) and page.near("菜单", 110, 665)
        ):
            continue
        name, point, _ = steps[expected]
        sent = actions.click(name, point) or sent
