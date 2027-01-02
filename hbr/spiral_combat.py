"""螺旋换层及战斗接管。战斗 AUTO 与跑图 AUTO 分开识别。"""

from collections import deque
import re
from datetime import datetime

import cv2

from .catalog import USER_ROOT
from .feedback import ClickAttempts
from .party_read import command_page, panel, target_page
from .settings import SPIRAL_BATTLES
from .spiral_order import Rotation
from .spiral_active import ActiveCards
from .spiral_field_screen import SUPPLY_TITLES, battle_settlement
from .spiral_rewards import popup
from .spiral_enemies import is_dual, is_gold
from .spiral_bosses import BOSSES, identify_boss
from .vision import recognize_line


AUTO_RETRY_DELAYS = (0.85, 1.25, 1.6)
AUTO_FINAL_WAIT = 2.0
AUTO_SAMPLE_GAP = 0.08
AUTO_HOLD = 0.10
COMMAND_RECHECK = 5.0


def save_auto_error(frame, log):
    # 保留战斗模式选项，以区分未打开菜单和选项未生效。
    path = USER_ROOT / "diagnostics" / f"spiral_auto_{datetime.now():%Y%m%d_%H%M%S_%f}.png"
    try:
        path.parent.mkdir(exist_ok=True)
        buttons = cv2.hconcat([frame[0:96, 130:565], frame[544:640, -220:]])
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


def fast_route_auto(frame):
    """弹窗后仍能读到跑图 AUTO，按钮变暗时交给全屏识别，不提前计战。"""
    button = frame[40:71, 404:518]
    if button.max() < 220:
        return None
    state, confidence = recognize_line(button)
    if state in ("autoon", "autooff") and confidence >= 0.93:
        return state
    return None


def battle_auto(frame):
    # 不等全屏 OCR，左上角只读战斗按钮。跑图按钮在 x=464。
    crop = frame[28:57, 196:308]
    if crop.max() < 130:
        return None
    text, confidence = recognize_line(crop)
    if confidence >= 0.92 and text in ("autoon", "autooff"):
        return text == "autoon"
    return None


def auto_ready(frame):
    """已读到战斗 AUTO OFF 时，确认开始行动已亮起，排除进场、遮罩及技能页。"""
    b, g, r, _ = cv2.mean(frame[544:640, 1100:1240])
    if r < 150 or b < 115 or r - g < 40 or panel(frame):
        return False
    if command_page(frame):
        return True
    # 部分窗口的图像采样有偏移，允许文字和按钮底色共同确认。
    if target_page(frame):
        return False
    text, score = recognize_line(frame[567:602, 1100:1240])
    return text == "开始行动" and score >= 0.92


def battle_menu(frame):
    """国服战斗菜单紧邻 AUTO OFF，跑图菜单另在 x=596、711。"""
    options = {}
    for mode, x, radius in (("NORMAL", 382, 43), ("FULL", 495, 30)):
        text, score = recognize_line(frame[30:54, x - radius:x + radius])
        if text == mode.lower() and score >= 0.90:
            options[mode] = (x, 42)
    if not options:
        # 个别缩放设置下两侧分开读不清，整行仍可读到两个模式。
        text, score = recognize_line(frame[29:55, 324:553])
        if text == "normalfull" and score >= 0.92:
            return {"NORMAL": (382, 42), "FULL": (495, 42)}
        if "normal" in text or "full" in text:
            return None
    return options


class Combat:
    def __init__(self, driver, skills):
        self.driver, self.skills = driver, skills
        self.floor = driver.cfg.spiral_start_floor
        self.armed = False
        self.transition_read = None
        self.fast_until = 0
        self.supply_seen = False
        self.boss_seen = False
        self.boss_swap = None
        self.route_verified = False
        self.mode_selected = False
        self.reset_route_request()
        self.route_visible = False
        self.rotation = Rotation(driver.cfg.active_order)
        self.cards = ActiveCards()
        self.gold_floor = None
        self.auto_mode = None
        self.returned_to_field()

    def before_boss(self):
        self.armed = self.supply_seen = True
        self.fast_until = self.driver.control.elapsed() + 2
        self.returned_to_field()
        if self.driver.cfg.spiral_boss_swap:
            from .spiral_reserve import BossSwap

            self.boss_swap = BossSwap(self.driver, self.cards)
            self.route_verified = False
            self.fast_until = 0

    def check_battle(self, boss):
        """固定场数的路线在操作前核对本场类型。"""

    def returned_to_field(self):
        if getattr(self, "started", None) is not None:
            self.cards.after_battle()
            self.reset_route_request()
        self.started = None
        self.override = None
        self.chosen = False
        self.axis_ran = False
        self.idle_command = None
        self.rechecked = False
        self.field_samples = deque(maxlen=3)
        self.first_turn = None
        self.confirmed_auto = None
        self.boss_wait = None
        self.reset_auto()

    def field_seen(self, reason):
        """跑图和局内弹窗均证明战斗已结束。同一场只结算一次，保留轮换位置。"""
        self.armed = True
        if self.started is not None:
            self.driver.log(f"已确认{reason}，上一场战斗结束")
            self.returned_to_field()

    def remember_unknown(self, frame):
        # 选卡动画或过场可能遮住部分 HUD。只缓存小块，正常流程不增加 OCR。
        if self.axis_ran:
            self.field_samples.append((
                frame[40:71, 404:518].copy(), frame[91:123, 112:210].copy()
            ))

    def recheck_command(self, frame, version, now):
        """同一场追加回合也可能显示 T1。只有跨场证据才能重新选轴。"""
        from .axis_live import manual_command

        if not manual_command(frame):
            self.idle_command = None
            return
        if self.idle_command is None or self.idle_command[0] != version:
            self.idle_command = (version, now)
            self.rechecked = False
            return
        if self.rechecked or now - self.idle_command[1] < COMMAND_RECHECK:
            return
        self.rechecked = True
        for button, cards in reversed(self.field_samples):
            state, score = recognize_line(button)
            if state not in ("autoon", "autooff") or score < 0.93:
                continue
            label, score = recognize_line(cards)
            if label == "持有卡片" and score >= 0.93:
                self.driver.control.wait()
                if version == self.driver.control.version:
                    self.field_seen("两战之间的跑图界面")
                return
        self.driver.log("战斗轴已执行，指令页仍可见。未确认中途返回迷宫，暂不重复出招")

    def reset_route_request(self):
        self.awaiting_auto = None
        self.mode_attempts = 0
        self.mode_sample = None

    def requested_mode(self):
        self.mode_selected = True
        self.awaiting_auto = self.driver.control.elapsed()
        self.mode_attempts += 1
        self.mode_sample = None

    def waiting_for_mode(self, state):
        """选过模式后只在两帧均确认未开启时重试，避免开关立即被点回 OFF。"""
        if self.awaiting_auto is None:
            return False
        control = self.driver.control
        stamp = (control.version, state)
        if control.elapsed() - self.awaiting_auto < 3:
            return True
        if self.mode_sample != stamp:
            self.mode_sample = stamp
            return True
        if self.mode_attempts >= 3:
            raise RuntimeError("已选择跑图模式 3 次，仍未确认 AUTO ON，请检查游戏画面")
        self.driver.log(f"跑图 AUTO 未开启，重新选择模式 · 第 {self.mode_attempts + 1}/3 次")
        self.awaiting_auto = None
        return False

    def reset_auto(self):
        self.auto_attempts = {}
        self.awaiting_command = False
        self.auto_action = None
        self.auto_sample = None
        self.retry_at = 0

    def stable_auto(self, version, now, state):
        sample = self.auto_sample
        if sample is None or sample[:2] != (version, state):
            self.auto_sample = (version, state, now)
            return False
        return now - sample[2] >= AUTO_SAMPLE_GAP

    def sync_auto(self, frame, version, active, mode, label):
        """分别等待关停、展开菜单、选择档位。单帧跳变不能触发反向点击。"""
        driver = self.driver
        control = driver.control
        now = control.elapsed()
        if version != control.version:
            self.auto_sample = None
            return False
        pending = self.auto_action
        # 部分客户端点开关直接变为 ON。连续两帧确认，避免来回开关。
        selected = active and mode and pending in (mode, "展开")
        matched = active == bool(mode) and (not active or mode == self.auto_mode or selected)
        if matched:
            if pending:
                if not self.stable_auto(version, now, active):
                    return False
                if pending == "展开":
                    driver.log(f"{label} · 已确认战斗 AUTO ON，游戏未显示菜单，无法核实 {mode}")
                else:
                    driver.log(f"{label} · 已确认战斗 AUTO {mode or 'OFF'}")
                self.reset_auto()
            self.auto_sample = None
            self.auto_mode = mode
            self.confirmed_auto = active
            return True

        if now < self.retry_at:
            self.auto_sample = None
            return False
        point = (251, 42)
        if active:
            action = "关闭"
        else:
            menu = battle_menu(frame)
            if menu is None or len(menu) == 1:
                # 菜单尚未展开完整，不要把开关点回去。
                self.auto_sample = None
                return False
            if menu:
                action, point = mode, menu[mode]
            else:
                action = "展开"

        # 关闭要抢在首回合前，开启、选档及补点前需要连续两帧确认。
        if mode or pending or self.confirmed_auto == bool(mode):
            if not self.stable_auto(version, now, action):
                return False
        control.wait()
        if version != control.version:
            self.auto_sample = None
            return False
        # 选档后若仍是 OFF 且菜单收起，允许重新展开。各动作独立限次，不能互相重置。
        clicks = self.auto_attempts.setdefault(action, ClickAttempts())
        if clicks.exhausted:
            save_auto_error(frame, driver.log)
            raise RuntimeError(f"{label} · 战斗 AUTO {action}后未确认画面变化，请核对游戏菜单")
        if not mode and driver.cfg.axis_key:
            from .axis_keyboard import press_key

            press_key(driver.window, "R")
            clicks.sent += 1
            sent = True
        else:
            sent = clicks.send(driver.window, point, driver.log, hold=AUTO_HOLD)
        if sent:
            self.auto_action = action
            self.auto_mode = self.auto_sample = None
            n = clicks.sent
            delay = AUTO_RETRY_DELAYS[min(n, len(AUTO_RETRY_DELAYS)) - 1]
            self.retry_at = control.elapsed() + (
                AUTO_FINAL_WAIT if clicks.exhausted else delay
            )
            driver.log(f"{label} · 战斗 AUTO · {action} · 第 {n} 次")
        return False

    def transition(self, target, now):
        self.fast_until = now + 4
        if self.transition_read is None:
            self.transition_read = 0
        if target and not self.transition_read:
            self.floor = target
            self.supply_seen = False
            self.boss_swap = None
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
            self.idle_command = None
            self.first_turn = None
        if self.boss_swap:
            if active is None:
                return self.boss_swap.pause_route(frame, version)
            driver.log("已进入战斗，停止 BOSS 前换卡")
            self.boss_swap = None
        if active is None:
            self.auto_sample = None
            # BOSS 前只要仍在自动跑图，就不让全屏文字检测占用进战时机。
            if self.route_verified and (
                self.supply_seen or battle_kind(self.floor) == "boss"
            ):
                if fast_route_auto(frame) == "autoon":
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
            # 用实际进战记录区分阶段，换层和补给本身不算打过 BOSS。
            if kind == "boss":
                self.boss_seen = True
            self.started = now
        if now - self.started > driver.cfg.battle_timeout:
            if self.auto_action is not None or self.awaiting_command:
                save_auto_error(frame, driver.log)
            if self.awaiting_command:
                raise RuntimeError("等待「开始行动」亮起超时，未在过场中点击战斗 AUTO")
            raise RuntimeError("等待螺旋战斗结束超时")
        label = SPIRAL_BATTLES[kind]
        if active:
            self.awaiting_command = False
        if not self.chosen:
            order = driver.cfg.spiral_order
            key = "dual" if kind == "boss" else "gold"
            special = order.special.get(key)
            boss_key = None
            if kind == "boss" and order.boss_axes:
                boss_key = identify_boss(frame) if order.boss_advanced else None
                if order.boss_advanced and boss_key is None:
                    # 等战斗 HUD 出现后再计时，给敌名 OCR 少量重试余量。
                    if not active and not auto_ready(frame):
                        return True
                    if self.boss_wait is None:
                        self.boss_wait = now
                    if now - self.boss_wait < 1.5:
                        return True
                elif boss_key is not None:
                    self.boss_wait = None
            custom = order.boss_axis_for(boss_key) if boss_key else None
            if custom:
                self.override = custom
                driver.log(
                    f"{label} · {BOSSES[boss_key]['name']} · 专用轴「{custom['name']}」"
                )
                self.chosen = True
            else:
                # 专用轴先保护首回合，再等敌名及血条出现。只在确认普通战时消耗队列。
                if special and not active and not auto_ready(frame):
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
        profile = driver.cfg.spiral_default(kind)
        want_auto = self.chosen and self.override is None and profile.strategy == "AUTO"
        mode = profile.auto_mode if want_auto else None
        if want_auto and not active and not self.ready_to_enable(frame, label):
            return True
        if not self.sync_auto(frame, version, active, mode, label):
            return True
        if not want_auto and self.axis_ran:
            self.recheck_command(frame, version, now)
        elif not want_auto:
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

    def ready_to_enable(self, frame, label):
        if auto_ready(frame):
            self.awaiting_command = False
            return True
        self.auto_sample = None
        if not self.awaiting_command:
            self.driver.log(f"{label} · 等待「开始行动」亮起，暂不点击战斗 AUTO")
        self.awaiting_command = True
        return False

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
            if battle_settlement(screen.words) or popup(screen.words):
                # 只结束战斗轴。等实际返回地图再计数，弹窗由道中流程依次核对。
                return True
            words = "".join(t for t, _, score in screen.words if score >= 0.75)
            returned = (
                (
                    "持有卡片" in words
                    and any(w in words for w in ("能量", "有色结晶", "讨伐分数"))
                )
                or "请选择要获取的卡片" in words
                or any(title in words for title in SUPPLY_TITLES)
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
