"""螺旋换层及战斗接管。战斗 AUTO 与跑图 AUTO 分开识别。"""

import re
from datetime import datetime

import cv2

from .catalog import ROOT
from .feedback import ClickAttempts
from .settings import SPIRAL_BATTLES
from .spiral_order import Rotation
from .spiral_active import ActiveCards
from .spiral_field_screen import SUPPLY_TITLES
from .spiral_enemies import is_dual, is_gold
from .vision import recognize_line


AUTO_RETRY_DELAYS = (0.85, 1.25, 1.6)
AUTO_FINAL_WAIT = 2.0
AUTO_SAMPLE_GAP = 0.08


def save_auto_error(frame, log):
    # 仅保存战斗 AUTO 按钮与开始行动区域，不记录队伍和桌面。
    path = ROOT / "diagnostics" / f"spiral_auto_{datetime.now():%Y%m%d_%H%M%S_%f}.png"
    try:
        path.parent.mkdir(exist_ok=True)
        buttons = cv2.vconcat([frame[0:96, 130:350], frame[544:640, 1060:1280]])
        ok, data = cv2.imencode(".png", buttons)
        if not ok:
            raise ValueError("无法编码截图")
        path.write_bytes(data.tobytes())
    except (OSError, ValueError, cv2.error) as exc:
        log(f"战斗 AUTO 诊断图保存失败 · {exc}")
    else:
        log(f"战斗 AUTO 诊断图 · {path}")


def floor_transition(frame):
    """返回目标层，0 表示换层画面数字还未读清，None 表示其他画面。"""
    if frame[72:165:12, ::16].mean() > 32 or frame[550:650:12, ::16].mean() > 32:
        return None
    if any(frame[y : y + 34, ::12].mean(axis=(1, 2)).max() < 185 for y in (194, 488)):
        return None
    floors = []
    for x1, x2 in ((936, 1037), (1116, 1220)):
        text, score = recognize_line(frame[332:390, x1:x2])
        match = re.fullmatch(r"(\d{1,3})f", text)
        if not match or score < 0.90:
            return 0
        floors.append(int(match[1]))
    return floors[1] if floors[0] + 1 == floors[1] else 0


def battle_kind(floor):
    return "boss" if floor >= 55 and floor % 5 == 0 else "mob"


def battle_auto(frame):
    # 不等全屏 OCR，左上角只读战斗按钮。跑图按钮在 x=464。
    crop = frame[28:57, 196:308]
    if crop.max() < 130:
        return None
    text, confidence = recognize_line(crop)
    if confidence >= 0.92 and text in ("autoon", "autooff"):
        return text == "autoon"
    return None


class Combat:
    def __init__(self, driver, skills):
        self.driver, self.skills = driver, skills
        self.floor = driver.cfg.spiral_start_floor
        self.armed = False
        self.transition_read = None
        self.fast_until = 0
        self.supply_seen = False
        self.route_verified = False
        self.route_visible = False
        self.rotation = Rotation(driver.cfg.active_order)
        self.cards = ActiveCards()
        self.gold_floor = None
        self.returned_to_field()

    def before_boss(self):
        self.armed = self.supply_seen = True
        self.fast_until = self.driver.control.elapsed() + 2
        self.returned_to_field()

    def check_battle(self, boss):
        """固定场数的路线在操作前核对本场类型。"""

    def returned_to_field(self):
        if getattr(self, "started", None) is not None:
            self.cards.after_battle()
        self.started = None
        self.override = None
        self.chosen = False
        self.axis_ran = False
        self.first_turn = None
        self.confirmed_auto = None
        self.reset_auto()

    def reset_auto(self):
        self.clicks = ClickAttempts()
        self.retry_at = 0
        self.auto_target = None
        self.auto_sample = None

    def request_auto(self, target, label):
        driver = self.driver
        if not self.clicks.send(driver.window, (251, 42), driver.log):
            return
        self.auto_target = target
        self.auto_sample = None
        n = self.clicks.sent
        delay = AUTO_RETRY_DELAYS[min(n, len(AUTO_RETRY_DELAYS)) - 1]
        self.retry_at = driver.control.elapsed() + (
            AUTO_FINAL_WAIT if self.clicks.exhausted else delay
        )
        driver.log(
            f"{label} · 请求{'开启' if target else '关闭'}战斗 AUTO · 第 {n} 次"
        )

    def stable_auto(self, version, now, active):
        sample = self.auto_sample
        if sample is None or sample[:2] != (version, active):
            self.auto_sample = (version, active, now)
            return False
        return now - sample[2] >= AUTO_SAMPLE_GAP

    def waiting_for_auto(self, frame, version, now, active, label):
        # AUTO 是开关。立即检查成功，但只有冷却结束后仍连续读到原状态才补点。
        if active != self.auto_target and now < self.retry_at:
            self.auto_sample = None
            return True
        if not self.stable_auto(version, now, active):
            return True
        if active == self.auto_target:
            self.driver.log(f"{label} · 已确认战斗 AUTO {'ON' if active else 'OFF'}")
            self.reset_auto()
            return False
        if self.clicks.exhausted:
            save_auto_error(frame, self.driver.log)
            raise RuntimeError(
                f"{label} · 未能切换战斗 AUTO · 已点击 {self.clicks.sent} 次，"
                f"仍识别为 {'ON' if active else 'OFF'}"
            )
        self.request_auto(self.auto_target, label)
        return True

    def transition(self, target, now):
        self.fast_until = now + 4
        if self.transition_read is None:
            self.transition_read = 0
        if target and not self.transition_read:
            self.floor = target
            self.supply_seen = False
            self.armed = True
            self.transition_read = target
            self.returned_to_field()
            label = SPIRAL_BATTLES[battle_kind(target)]
            self.driver.log(f"到达 {target}F · {label}")

    def poll(self, frame, version):
        driver = self.driver
        control = driver.control
        now = control.elapsed()
        target = floor_transition(frame)
        if target is not None:
            self.transition(target, now)
            return True
        if self.transition_read is not None:
            if not self.transition_read:
                raise RuntimeError("换层数字未读清，无法区分小怪和 BOSS，请核对楼层")
            self.transition_read = None
        if not self.armed:
            return False
        active = battle_auto(frame)
        if active is not False:
            self.first_turn = None
        if active is None:
            self.auto_sample = None
            # BOSS 前只要仍在自动跑图，就不让全屏文字检测占用进战时机。
            if self.route_verified and (
                self.supply_seen or battle_kind(self.floor) == "boss"
            ):
                text, confidence = recognize_line(frame[40:71, 404:518])
                if text == "autoon" and confidence >= 0.9:
                    self.route_visible = True
                    self.returned_to_field()
                    return True
                if self.route_visible:
                    self.route_visible = False
                    self.fast_until = max(self.fast_until, now + 0.6)
            return now < self.fast_until
        self.route_visible = False
        control.wait()
        if version != control.version:
            self.auto_sample = None
            return True
        kind = "boss" if self.supply_seen else battle_kind(self.floor)
        if self.started is None:
            self.check_battle(kind == "boss")
            self.started = now
        if now - self.started > driver.cfg.battle_timeout:
            if self.auto_target is not None:
                save_auto_error(frame, driver.log)
            raise RuntimeError("等待螺旋战斗结束超时")
        label = SPIRAL_BATTLES[kind]
        if self.auto_target is not None and self.waiting_for_auto(
            frame, version, now, active, label
        ):
            return True
        if not self.chosen:
            from .party_read import command_page

            key = "dual" if kind == "boss" else "gold"
            special = driver.cfg.spiral_order.special.get(key)
            # 专用轴先保护首回合，再等敌名及血条出现。只在确认普通战时消耗队列。
            if special and not active and not command_page(frame):
                return True
            if not special or not active:
                if kind == "mob" and special and is_gold(frame):
                    self.gold_floor = self.floor
                    driver.log(f"{self.floor}F · 黄金跳虫")
                match = (
                    self.gold_floor == self.floor
                    if kind == "mob"
                    else special and is_dual(frame)
                )
                if match and special:
                    self.override = special
                    driver.log(f"{label} · 专用轴「{special['name']}」")
                else:
                    self.override = self.rotation.next_axis(
                        kind, self.cards.ids, driver.log
                    )
                self.chosen = True
        want_auto = (
            self.chosen
            and self.override is None
            and driver.cfg.spiral_default(kind).strategy == "AUTO"
        )
        if active != want_auto:
            # 进战首次接管立即点击。同一场已达标后，单帧识别跳变不反向切换。
            if self.confirmed_auto == want_auto and not self.stable_auto(
                version, now, active
            ):
                return True
            self.request_auto(want_auto, label)
            return True
        self.confirmed_auto = active
        self.auto_sample = None
        if not want_auto and not self.axis_ran:
            from .axis_live import FirstTurnCheck, manual_command

            if not manual_command(frame):
                self.first_turn = None
            else:
                if self.first_turn is None:
                    self.first_turn = FirstTurnCheck()
                if self.first_turn.confirm(frame, control, version, driver.log):
                    self.run_axis(kind, frame)
                    self.axis_ran = self.started is not None
        # 已进入战斗后降低轮询频率，换层时仍保留快速检测。
        control.wait(0.12)
        return True

    def run_axis(self, kind, frame):
        from .axis_trial import run_trial
        from .task_combat import checked_axis

        driver = self.driver
        cfg = driver.cfg.for_spiral_battle(kind, self.override)
        cfg.axis_doc = checked_axis(cfg.axis_doc, self.skills, spiral=True)
        driver.log(f"{SPIRAL_BATTLES[kind]} · 执行「{cfg.axis_doc['name']}」")
        returned = False

        def field_visible(screen):
            nonlocal returned
            words = "".join(t for t, _, score in screen.words if score >= 0.75)
            returned = (
                (
                    "持有卡片" in words
                    and any(w in words for w in ("能量", "有色结晶", "讨伐分数"))
                )
                or "请选择要获取的卡片" in words
                or any(title in words for title in SUPPLY_TITLES)
                or ("潜在天赋" in words and "点击画面继续" in words)
                or (
                    any(t in words for t in ("已获得", "已获取"))
                    and "点击画面继续" in words
                )
            )
            return returned

        result = run_trial(
            cfg,
            self.skills,
            driver.control,
            driver.log,
            window=driver.window,
            spiral_return=field_visible,
        )
        if returned:
            self.returned_to_field()
            driver.log("战斗提前结束，继续跑图")
            return
        driver.log(result.split("，测试结束")[0])
