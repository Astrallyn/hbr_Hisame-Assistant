"""梦幻螺旋入口与局内交互，可分步执行或由路线控制。"""

from datetime import datetime
from time import monotonic

import cv2

from .catalog import USER_ROOT

from .feedback import ClickAttempts, Loading
from .orb_page import valid_page
from .settings import ENERGY_RETREAT, ENERGY_STOP, MAX_MULTIPLIER, SPIRAL_SUPPLIES
from .spiral_combat import Combat
from .spiral_rewards import identify, popup
from .spiral_cards import (
    catalog,
    crystal_delta,
    discard_slot,
    preferred_card,
    ranks,
    reserve_discard_slot,
    superior,
)
from .spiral_field_screen import (
    ACTIVE_X, CENTERS, REFRESH_X, SUPPLY_Y, battle_settlement, close_cross, expanded_map, read_scene,
)

# 新卡确认页只比对标题；卡面和按钮在返回确认页时可能带有高亮动画。
CONFIRM_TITLE_GUARD = (480, 65, 800, 103)


SUMMARY_AUTO_WAIT = 3.0
MAP_RECOVERY_WINDOW = 6.0
MAP_CLOSE = (1225, 55)


# 操作名、点击位置、点击前须再次匹配的文字区域。战斗奖励页无“继续”文字。
SETTLEMENT_STEPS = {
    "factor": ("领取战斗因子", (640, 451), (540, 338, 860, 382)),
    "crystal": ("领取开眼碎晶", (640, 451), (540, 338, 860, 382)),
    "battle_reward": ("确认战斗奖励", (640, 450), (83, 128, 232, 165)),
    "crystal_summary": ("请求关闭有色结晶持有情况", (1078, 90), (530, 70, 750, 111)),
    "energy_empty": ("确认能量用尽", (640, 553), (550, 318, 730, 363)),
}


def frames(driver, combat=None):
    control = driver.control
    loading = Loading(driver.log)
    while True:
        control.wait()
        version = control.version
        frame = loading.read(driver.window.capture)
        if combat and frame is not None and combat.poll(frame, version):
            yield version, frame, None
            control.wait(0.025)
            continue
        screen = driver.detector.scan(frame) if frame is not None else None
        control.wait()
        if version == control.version:
            if screen is not None and (screen.warning or screen.get("blocked")):
                raise RuntimeError(screen.warning or "存在未确认的弹窗")
            yield version, frame, screen
        control.wait(0.12)


def enter(driver):
    route = (
        ("home", "强化 / 养成"),
        ("dungeon", "废域"),
        ("spiral_gate", "梦幻螺旋"),
        ("spiral_floors", "选层"),
    )
    previous = -1
    deadline = driver.control.elapsed() + driver.cfg.timeout
    for version, frame, screen in frames(driver):
        if driver.control.elapsed() > deadline:
            raise RuntimeError("未找到螺旋入口，请从主界面、强化 / 养成或废域页开始")
        if screen is None:
            continue
        for index, (key, label) in enumerate(route):
            point = screen.get(key)
            if point and index >= previous:
                break
        else:
            continue
        if key == "spiral_floors":
            return "已到梦幻螺旋选层页 · 请手动选层并确认消耗"
        if key == "home" and not valid_page(screen, "home"):
            continue
        if index != previous:
            previous = index
            attempts = ClickAttempts()
            deadline = driver.control.elapsed() + driver.cfg.timeout
        if attempts.exhausted:
            raise RuntimeError(f"点击「{label}」后未进入下一页")
        if attempts.send(driver.window, point, driver.log):
            driver.log("梦幻螺旋 · " + label)
            driver.control.wait(0.8)


def save_card_error(frame, log, *, replacing=False):
    # 只保留游戏内的卡片区域，不截取桌面、队伍或其他窗口。
    path = USER_ROOT / "diagnostics" / f"spiral_cards_{datetime.now():%Y%m%d_%H%M%S_%f}.png"
    try:
        path.parent.mkdir(exist_ok=True)
        bottom = 610 if replacing else 568
        ok, data = cv2.imencode(".png", frame[32:bottom])
        if not ok:
            raise ValueError("无法编码截图")
        path.write_bytes(data.tobytes())
    except (OSError, ValueError, cv2.error) as exc:
        log(f"选卡诊断图保存失败 · {exc}")
    else:
        log(f"选卡诊断图 · {path}")


def still_visible(driver, version, frame, box, *, close_at=None):
    """点击前核对当前弹窗的固定文字，拒绝向已经恢复跑图的画面发送旧点击。"""
    latest = Loading(driver.log).read(driver.window.capture)
    if latest is None or driver.control.version != version:
        return False
    if close_at is not None and not close_cross(latest, close_at):
        return False
    x1, y1, x2, y2 = box
    a = cv2.cvtColor(frame[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
    b = cv2.cvtColor(latest[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
    if a.std() < 10 or b.std() < 10:
        return False
    return cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED)[0, 0] >= 0.82


class Pickup:
    def __init__(self):
        self.presses = 0
        self.drops = 0
        self.refreshed = set()
        self.final_cards = None
        self.stability_budget = False
        self.retry_budget = False
        self.confirm_sent = False
        self.refresh_seen = set()
        self.pending = None
        self.retry_count = 0
        self.unchanged = 0
        self.misses = [0, 0, 0]
        self.last_read = None
        self.wait_reason = ""
        self.selected = None
        self.selection_label = None
        self.abandoned = False
        self.reward_seen = False
        self.reserve = False
        self.replacing = None
        self.discard_clicks = 0
        self.replaced_slot = None
        self.activation_requested = False
        self.reserve_clicks = 0
        self.reserve_replacing = None
        self.reserve_declined = False

    def new_offer(self, scene, last_kind):
        """已离开上一批的三选一。刷新或确认页加载中的重复帧不算新拾取。"""
        if scene.kind != "cards":
            return False
        if last_kind in (
            "confirm", "replace", "reserve_replace", "banner",
        ) or self.confirm_sent or self.reserve or self.discard_clicks == 2:
            return True
        # 弃置后可能连续拾取，看见全新的可刷新批次才解除防重复点击。
        return self.abandoned and bool(scene.refresh) and all(scene.refresh)

    def report(self, scene, levels, log):
        if scene == self.last_read:
            return
        self.last_read = scene
        rows = []
        for i, key in enumerate(scene.cards):
            name = scene.titles[i] if scene.titles else ""
            text = scene.effects[i] if scene.effects else ""
            status = ""
            if scene.refresh:
                status = " · 可刷新" if scene.refresh[i] else " · 未见×1"
            if key is None:
                info = f"未识别 · {text or '无效果文字'}"
            else:
                info = f"#{catalog()[key].number:03} · 优先级 {levels.get(key, '未设')}"
            rows.append(f"{i + 1}号 {name} {info}{status}")
        label = {
            "replace": "已发动",
            "reserve_replace": "储备已满",
        }.get(scene.kind, "三选一")
        log(label + " · " + " / ".join(rows))

    def choose(self, scene, priority, send, active=(), log=lambda _: None, *, full=None):
        levels = ranks(priority)
        self.report(scene, levels, log)
        if self.abandoned:
            self.wait_reason = "等待弃置三选一后返回迷宫"
            return
        self.refresh_seen.update(i for i, ready in enumerate(scene.refresh) if ready)
        self.wait_reason = ""
        for i, key in enumerate(scene.cards):
            self.misses[i] = self.misses[i] + 1 if key is None else 0
        if self.selected is not None:
            # 确认页出现前，不能对剩余卡位再发刷新。
            self.wait_reason = "选卡后未进入确认页"
            if self.selection_label and self.selected in scene.cards:
                index = scene.cards.index(self.selected)
                send(self.selection_label, (CENTERS[index], 320))
            return
        if self.pending:
            i, old = self.pending
            current = scene.cards[i]
            if current is None and old is not None:
                self.unchanged = 0
                self.wait_reason = f"第 {i + 1} 张卡刷新后暂未识别"
                if self.misses[i] < 3:
                    return
                log(self.wait_reason + "，继续核对其他卡位")
            elif scene.refresh[i] and current == old:
                self.wait_reason = f"第 {i + 1} 张卡刷新后仍显示 ×1"
                # 连续两帧仍是原卡且有刷新次数，才重发未生效的点击。
                self.unchanged += 1
                if self.unchanged < 2:
                    return
                if self.retry_count < 3:
                    label = f"刷新第 {i + 1} 张卡未生效 · 重试 {self.retry_count + 1}/3"
                    if send(label, (REFRESH_X[i], 156)):
                        self.retry_count += 1
                        self.unchanged = 0
                    return
                log(f"第 {i + 1} 张刷新重试已达上限，保留当前卡并继续")
            else:
                log(
                    f"第 {i + 1} 张刷新后 · "
                    + ("卡片已变化" if current and current != old else "未见 ×1")
                )
            self.pending = None
        if full is None:
            full = len(active) == 4
        redundant = {
            c for c in scene.cards if full and c is not None
            and any((delta := crystal_delta(c, old)) is not None and delta <= 0 for old in active)
        }
        covered = redundant | {
            c
            for c in scene.cards
            if c is not None and any(superior(old, c) for old in active)
        }
        # 保留已命中的卡位，其他位置全部刷新完再统一比较。
        for i, key in enumerate(scene.cards):
            if (
                i not in self.refresh_seen
                or i in self.refreshed
                or (key is None and self.misses[i] < 3)
                or (key in levels and key not in covered)
            ):
                continue
            why = "同色结晶加成不提高" if key in redundant else (
                "已有上位卡" if key in covered else "未设优先级"
            )
            if send(f"刷新第 {i + 1} 张卡 · {why}", (REFRESH_X[i], 156)):
                self.final_cards = None
                self.stability_budget = False
                self.retry_budget = False
                self.refreshed.add(i)
                self.pending = i, key
                self.retry_count = self.unchanged = self.misses[i] = 0
            return
        missing = [i for i, key in enumerate(scene.cards) if key is None]
        known = [c for c in scene.cards if c is not None]
        if missing:
            slots = "、".join(str(i + 1) for i in missing)
            self.wait_reason = f"第 {slots} 张卡无法识别"
            if not known or any(self.misses[i] < 3 for i in missing):
                return
            log(f"{self.wait_reason}，仅比较已识别的卡片")
        if self.final_cards != scene.cards:
            self.final_cards = scene.cards
            self.wait_reason = "等待刷新后三张卡稳定"
            return
        # 未识别的卡可能是优先卡。确认本批三张均无可用优先项才点右上角弃置。
        if not any(c in levels and c not in redundant for c in known):
            if missing or len(known) != 3:
                self.wait_reason = "还有卡片未确认，暂不弃置"
                return
            if any(scene.refresh):
                self.wait_reason = "仍有可刷新项，等待核实"
                return
            if send("刷新后无可用优先卡，弃置本次三选一", (1175, 67)):
                self.abandoned = True
            return
        candidates = [c for c in known if c not in covered]
        best = preferred_card(priority, candidates)
        chosen = best or preferred_card(priority, [c for c in known if c not in redundant])
        index = scene.cards.index(chosen)
        reason = "命中优先列表" if best is not None else "优先卡已有上位，保留优先项"
        self.selection_label = f"{reason} · #{catalog()[chosen].number:03}"
        if send(self.selection_label, (CENTERS[index], 320)):
            self.selected = chosen
            self.wait_reason = "选卡后未进入确认页"

    def confirm(self, scene, send, *, priority=(), reserve_single_use=True):
        recognized = catalog().get(scene.cards[0])
        if recognized is not None and self.selected and self.selected != recognized.id:
            raise RuntimeError("确认页与选中的卡片不一致，请手动确认")
        # 动画期间可能重复读到上一次的确认页。每次进入只发送一次。
        if self.confirm_sent:
            return
        if self.discard_clicks:
            if self.discard_clicks != 2 or not self.selected:
                raise RuntimeError("弃置操作未完成，请核对卡片")
            card = catalog().get(self.selected)
            if card is None:
                raise RuntimeError("本次选中的新卡无法核对，请手动确认")
            # 两次点击旧卡后可能回到原确认页，仅可对同一张新卡再次发动。
            # 高亮动画可能让卡面暂时识别失败，按已选中卡重试，直到真正发送成功。
            if send(f"弃置后确认发动 · #{card.number:03} {card.effect}", (910, 454)):
                self.confirm_sent = True
                self.activation_requested = True
            return
        card = recognized
        if card is None:
            return
        # 关闭强制储备只放行优先列表中的一次性卡。弃置页退回时仍须储备。
        reserve_once = card.single_use and (reserve_single_use or card.id not in ranks(priority))
        action, point = (
            ("储备", (360, 454))
            if self.reserve or reserve_once
            else ("发动", (910, 454))
        )
        if send(f"{action} · #{card.number:03} {card.effect}", point):
            self.selected = card.id
            self.confirm_sent = True
            self.activation_requested = action == "发动"

    def replace(self, scene, priority, send, log=lambda _: None):
        if self.selected is None:
            raise RuntimeError("本次未读取新卡，无法比较优先级，已保留原卡")
        self.wait_reason = ""
        if self.discard_clicks >= 2 or self.reserve:
            return
        self.report(scene, ranks(priority), log)
        if None in scene.cards:
            missing = "、".join(str(i + 1) for i, k in enumerate(scene.cards) if k is None)
            self.wait_reason = f"已发动的第 {missing} 张卡无法识别"
            return
        if self.replacing and self.replacing != scene.cards:
            raise RuntimeError("四张已发动卡的位置发生变化，停止弃置")
        slot = discard_slot(priority, scene.cards, self.selected)
        if slot is None:
            if send("保留四张已发动卡，返回储备新卡", (1210, 100)):
                self.reserve = True
                self.confirm_sent = False
                self.activation_requested = False
            return
        old = scene.cards[slot]
        number = catalog()[old].number
        reason = "末位优先级"
        if crystal_delta(self.selected, old) is not None:
            reason = "升级同色结晶掉落率"
        elif any((crystal_delta(key, old) or 0) > 0 for key in scene.cards):
            reason = "已有更强的同色结晶掉落卡"
        elif superior(self.selected, old):
            reason = "新卡的下位"
        elif any(superior(key, old) for key in scene.cards):
            reason = "已有上位卡"
        if send(
            f"弃置第 {slot + 1} 张卡 #{number:03} · {reason} · {self.discard_clicks + 1}/2",
            (ACTIVE_X[slot], 380),
        ):
            self.discard_clicks += 1
            if self.discard_clicks == 2:
                self.confirm_sent = False
            self.replaced_slot = slot
            self.replacing = scene.cards

    def discard_reserve(self, scene, priority, send, log=lambda _: None):
        """储备已满时按优先级替换最弱储备卡，或放弃不够强的新卡。"""
        if self.selected is None:
            raise RuntimeError("本次未读取新卡，无法处理已满的储备区")
        if self.reserve_clicks >= 2 or self.reserve_declined:
            return
        self.wait_reason = ""
        if None in scene.cards:
            missing = "、".join(
                str(i + 1) for i, key in enumerate(scene.cards) if key is None
            )
            self.wait_reason = f"储备区第 {missing} 张卡无法识别"
            return
        if self.reserve_replacing and self.reserve_replacing != scene.cards:
            raise RuntimeError("四张储备卡的位置发生变化，停止弃置")
        self.report(scene, ranks(priority), log)
        slot = reserve_discard_slot(priority, scene.cards, self.selected)
        if slot is None:
            if send("新卡未强于储备区最弱卡，放弃本次新卡", (1210, 100)):
                self.reserve_declined = True
            return
        old = scene.cards[slot]
        number = catalog()[old].number
        label = (
            f"弃置储备卡 #{number:03} · 最弱储备 · "
            f"{self.reserve_clicks + 1}/2"
        )
        # 两次点击同一卡位；第一次后缩短等待，确保游戏把两次输入识别为双击。
        delay = 0.18 if self.reserve_clicks == 0 else 0.65
        if send(label, (ACTIVE_X[slot], 380), delay):
            self.reserve_clicks += 1
            self.reserve_replacing = scene.cards


def assist(driver, once=False, skills=None, *, combat=None, handle_scene=None):
    cfg, control = driver.cfg, driver.control
    auto = not once
    mode = cfg.spiral_mob_auto
    auto_cards = auto and mode == "FULL"
    track_active = auto_cards and cfg.spiral_order.enabled and bool(cfg.spiral_order.rules)
    if auto_cards:
        driver.log("跑图 FULL · 由游戏自动选择增益卡，跳过优先级与刷新")
    elif not cfg.spiral_reserve_single_use:
        driver.log("一次性增益卡强制储备已关闭 · 命中优先列表时按普通卡处理")
    combat = None if once else combat or Combat(driver, skills)
    limit = 5 if cfg.spiral_multiplier == MAX_MULTIPLIER else int(cfg.spiral_multiplier)
    pickup = Pickup()
    last_action = None
    attempts = ClickAttempts()
    last_markers = None
    last_kind = None
    banner_since = 0
    last_card_frame = None
    reward_seen = None
    reward_misses = 0
    journal = getattr(driver, "journal", None)
    auto_verified = False
    auto_batch = False
    auto_drops = 0
    energy_action = None
    summary_wait = None
    map_recovery = None
    error = "未识别到梦幻螺旋局内画面"
    deadline = control.elapsed() + cfg.timeout
    card_deadline = 0

    def extend():
        nonlocal deadline
        deadline = control.elapsed() + cfg.timeout

    def reset_pickup():
        nonlocal pickup, last_action, last_kind, last_card_frame, card_deadline
        pickup = Pickup()
        last_action = last_kind = last_card_frame = None
        card_deadline = 0

    def guarded_send(label, point, delay=0.65, *, closing=False):
        def verify():
            return still_visible(driver, version, frame, guard, close_at=point if closing else None)

        if (closing and not close_cross(frame, point)) or not verify():
            driver.log("游戏画面已变化，跳过旧点击 · " + label)
            return False
        # 前台定位和后台激活都可能耗时，实际按下前再核对一次。
        return send(label, point, delay, verify=verify if closing else None)

    def reward_send(label, point):
        nonlocal last_action, reward_seen, reward_misses
        if not guarded_send(label, point, 0):
            return False
        # 相同物品或天赋可能连续掉落。利用两页间的退场动画区分新页面和原页卡住，
        # 两次查看均已离开原页才重置重试次数。之后仍须重新 OCR 才能点击。
        control.wait(0.22)
        gone = not still_visible(driver, version, frame, guard)
        control.wait(0.25)
        if gone and not still_visible(driver, version, frame, guard) and version == control.version:
            last_action = reward_seen = None
            reward_misses = 0
        control.wait(0.2)
        return True

    def send(label, point, delay=0.65, *, verify=None):
        nonlocal last_action, attempts
        if last_action != label:
            last_action, attempts = label, ClickAttempts()
        if attempts.exhausted:
            raise RuntimeError(f"多次操作后画面未切换 · {label}")
        if not attempts.send(driver.window, point, driver.log, verify=verify):
            return False
        driver.log("梦幻螺旋 · " + label)
        extend()
        control.wait(delay)
        return True

    for version, frame, screen in frames(driver, combat):
        if frame is not None and screen is None:
            summary_wait = map_recovery = None
            # combat.poll 已接管战斗或过场，可能完全跳过常规跑图帧。
            # 黑屏加载时 frame 为 None，不应解除同一次储备、弃置的防重保护。
            if pickup.reward_seen:
                reset_pickup()
                driver.log("战斗或换层已接管，结束上一次拾取")
            deadline = control.elapsed() + cfg.battle_timeout
            continue
        if pickup.confirm_sent:
            # 确认点击已经发出，后面通常接加载或战斗过场。此时只等待画面，
            # 不沿用普通界面超时再次点击。
            wait_deadline = max(deadline, card_deadline)
        else:
            card_deadline = 0
            wait_deadline = deadline
        if control.elapsed() > wait_deadline:
            diagnostic = None
            if pickup.confirm_sent:
                diagnostic = frame if frame is not None else last_card_frame
            elif last_kind in ("cards", "confirm", "replace", "reserve_replace"):
                diagnostic = last_card_frame
            if diagnostic is not None:
                save_card_error(
                    diagnostic, driver.log,
                    replacing=last_kind in ("replace", "reserve_replace"),
                )
            raise RuntimeError(error)
        if screen is None:
            summary_wait = None
            continue
        # 统计页 × 与跑图小地图重叠。仅处理本次点击后紧接着出现的地图，
        # 不把展开地图当作已回迷宫，不推进场次或重新选择战斗轴。
        if map_recovery is not None:
            sent_version, until = map_recovery
            if version != sent_version or control.elapsed() > until or last_kind != "crystal_summary":
                map_recovery = None
            elif expanded_map(screen.words):
                guard = (48, 125, 200, 163)
                error = "结晶统计后地图已展开，未能确认收起，请手动关闭地图"
                if guarded_send("请求收起结晶统计后展开的地图", MAP_CLOSE, closing=True):
                    map_recovery = None
                    summary_wait = None
                    last_kind = "expanded_map"
                continue
        settlement = battle_settlement(screen.words) if combat else None
        if settlement != "crystal_summary":
            summary_wait = None
            if settlement:
                map_recovery = None
        if settlement:
            reward_seen = None
            reward_misses = 0
            label, point, guard = SETTLEMENT_STEPS[settlement]
            error = f"等待{label}超时"
            if settlement == "crystal_summary":
                # 不阻塞轮询，AUTO 自行翻页时可立即接管下一页或下一战。
                if last_kind != settlement:
                    last_kind, last_action = settlement, None
                    deadline = control.elapsed() + SUMMARY_AUTO_WAIT + cfg.timeout
                if summary_wait is None or summary_wait[0] != version:
                    summary_wait = (version, control.elapsed() + SUMMARY_AUTO_WAIT)
                    continue
                if control.elapsed() < summary_wait[1]:
                    continue
                if guarded_send(label, point, 0, closing=True):
                    map_recovery = (version, control.elapsed() + MAP_RECOVERY_WINDOW)
                    control.wait(0.9)
                continue
            if settlement != last_kind:
                # 正常 AUTO 会自行跳过短暂奖励页。等待动画后必须再次确认画面。
                last_kind, last_action = settlement, None
                extend()
                if settlement != "energy_empty":
                    control.wait(1.0)
                    continue
            if settlement in ("factor", "crystal"):
                reward_send(label, point)
                continue
            if guarded_send(label, point, 0.9) and settlement == "energy_empty":
                energy_action = (
                    cfg.spiral_energy_after if combat.boss_seen else cfg.spiral_energy_before
                )
                combat.route_verified = False
                auto_verified = False
                combat.reset_route_request()
                stage = "BOSS 后" if combat.boss_seen else "BOSS 前"
                driver.log(f"能量用尽 · {stage} · {energy_action}，等待返回地图")
            continue
        reward = popup(screen.words)
        if reward:
            map_recovery = None
            if combat:
                combat.field_seen("潜能提示")
            unique, duplicate = reward
            if unique:
                point, guard = (1065, 660), (870, 135, 1080, 182)
            elif duplicate:
                # 与普通天赋共用标题，改用转化说明复核，避免点到下一页。
                point, guard = (640, 644), (448, 575, 832, 617)
            else:
                point, guard = (640, 600), (526, 201, 750, 239)
            if last_kind != "talent":
                last_kind = "talent"
                extend()
            error = "等待潜能提示关闭超时"
            gain = None
            if journal and journal.members and (unique or not duplicate):
                try:
                    gain = identify(frame, screen.words, unique, duplicate)
                except ValueError as exc:
                    reward_misses += 1
                    if reward_misses < 3:
                        continue
                    if reward_misses == 3:
                        driver.log(f"潜能跳过记录 · {exc}")
            control.wait()
            if version != control.version:
                continue
            event = (reward, gain)
            if reward_seen != event:
                if gain:
                    try:
                        journal.record(gain)
                    except ValueError as exc:
                        driver.log(f"潜能跳过记录 · {exc}")
                elif not unique and duplicate:
                    driver.log("普通潜能重复，已转为道具，不计入新天赋")
                elif not journal or not journal.members:
                    driver.log("未扫描编队，跳过潜能记录")
                reward_seen = event
                last_action = None
            if reward_send("确认潜能提示", point) and once:
                return "已处理潜能提示"
            continue
        swap = combat.boss_swap if combat else None
        scene = read_scene(frame, screen, auto_cards=auto_cards and not swap, track_active=track_active)
        if scene.kind != "unknown":
            map_recovery = None
            reward_seen = None
            reward_misses = 0
        elif last_kind in SETTLEMENT_STEPS or last_kind == "talent":
            # 仅有标题不足以发送点击，也不能继续报告上一页的操作超时。
            if any("潜在天赋" in t and score >= 0.7 and 130 <= y <= 245
                   for t, (_, y), score in screen.words):
                error = "检测到潜在天赋，未能确认奖励内容或继续提示，已停止"
            else:
                error = "战斗结算中未能识别下一页，请核对当前游戏画面"
        control.wait()
        if control.version != version:
            continue
        if energy_action and scene.kind == "field":
            combat.returned_to_field()
            error = "能量用尽后未能确认地图的跑图状态"
            if energy_action in (ENERGY_STOP, ENERGY_RETREAT):
                if scene.auto in ("on", "menu"):
                    guard = (404, 40, 518, 71)
                    guarded_send("能量用尽后暂停跑图", (464, 55))
                    continue
                if scene.auto != "off":
                    continue
                if energy_action == ENERGY_STOP:
                    return "能量用尽，已停在地图，未撤退"
                if not handle_scene:
                    from .spiral_entry import retreat

                    retreat(driver)
                    return "能量用尽，已撤退结算"
                # 一键循环复用原有撤退流程，确认回到选层页后才推进局数。
                combat.early_retreat = True
            energy_action = None
            last_action = None
            extend()
        if swap:
            # 先于 Trip.handle 和道中辅助接管，避免在核对储备时重新开跑。
            if swap.handle(scene, frame, screen, version):
                combat.boss_swap = None
                auto_verified = False
                combat.reset_route_request()
                combat.mode_selected = False
                reset_pickup()
            extend()
            continue
        if pickup.new_offer(scene, last_kind):
            reset_pickup()
            driver.log("连续拾取 · 重新判断三张增益卡")
        if combat:
            # 先移除上一战消耗的一次性卡，再登记本次新发动的卡。
            # 必须早于跑图 AUTO 的二次核对，核对期间可能已经进入下一战。
            if scene.kind in (
                "cards", "auto_cards", "confirm", "replace", "reserve_replace", "banner",
            ):
                combat.field_seen("增益卡界面")
            elif scene.kind == "accessory":
                combat.field_seen("饰品提示")
            elif scene.kind == "field":
                combat.field_seen("跑图界面")
            elif scene.kind == "unknown":
                combat.remember_unknown(frame)
            if not auto_cards or track_active:
                combat.cards.observe(scene, pickup)
            if any(
                "黄金跳虫" in t and 340 < x < 940 and y < 215 and score > .8
                for t, (x, y), score in screen.words
            ):
                combat.gold_floor = combat.floor
        if journal and journal.remaining and scene.kind in ("field", "cards", "confirm", "replace"):
            journal.scan(frame, driver.log)
            control.wait()
            if version != control.version:
                continue
        if scene.kind == "field":
            auto_batch = False
        if scene.kind == "accessory" and (auto or not pickup.presses):
            if not auto_batch:
                auto_batch = True
                if cfg.spiral_multiplier == MAX_MULTIPLIER:
                    auto_drops += 1
                    driver.log(f"饰品掉落 · AUTO 累计 {auto_drops} 批，实际倍率待确认")
                else:
                    auto_drops += limit
                    driver.log(f"饰品掉落 · AUTO ×{limit} · 累计 {auto_drops} 件")
                error = "等待游戏自动关闭饰品提示超时，未点击画面"
                extend()
                if once:
                    return "已记录饰品掉落，交给游戏自动关闭"
            continue
        if any(
            t == "岔路" and score >= 0.8 and abs(x - 600) < 60 and abs(y - 60) < 26
            for t, (x, y), score in screen.words
        ) and all(
            any(
                485 < x < 1050 and abs(y - row) < 35 and score >= 0.7 and len(t) >= 3
                for t, (x, y), score in screen.words
            )
            for row in (274, 460)
        ):
            if not once:
                combat.field_seen("岔路")
                guard = (545, 250, 915, 301)
                guarded_send("岔路 · 第一项", (725, 274))
            continue
        if auto and scene.kind == "field" and scene.auto in ("off", "on", "menu"):
            # 全屏 OCR 期间可能已进战、弹出选卡或自行恢复跑图。操作前重读局部。
            from .vision import recognize_line

            latest = Loading(driver.log).read(driver.window.capture)
            if latest is None:
                continue
            state, confidence = recognize_line(latest[40:71, 404:518])
            expected = "autoon" if scene.auto == "on" else "autooff"
            if scene.auto == "menu":
                a, b = frame[42:70, 552:747], latest[42:70, 552:747]
                if cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED)[0, 0] < 0.80:
                    continue
            control.wait()
            if version != control.version or confidence < 0.90 or state != expected:
                continue
            if pickup.reward_seen and scene.auto == "off":
                driver.log("选卡后已确认跑图 AUTO OFF，恢复设置的跑图模式")
            if pickup.reward_seen and scene.auto == "on":
                auto_verified = True
                if handle_scene:
                    combat.mode_selected = True
        if handle_scene:
            result = handle_scene(scene, frame, screen)
            if result == "done":
                return
            if result == "handled":
                if scene.kind == "field":
                    reset_pickup()
                extend()
                continue
        if scene.kind == "unknown":
            continue
        if scene.kind != last_kind:
            last_kind = scene.kind
            if last_kind == "banner":
                banner_since = control.elapsed()
            extend()
        if auto_cards and scene.kind in (
            "auto_cards", "cards", "confirm", "replace", "reserve_replace", "banner",
        ):
            pickup.reward_seen = True
            error = "FULL 模式等待游戏自动选卡超时，请手动核对"
            continue
        if scene.kind in ("cards", "confirm", "replace", "reserve_replace"):
            last_card_frame = frame
        if scene.kind == "supply":
            if once:
                raise RuntimeError("当前为补给页，请使用道中辅助")
            y = SUPPLY_Y[SPIRAL_SUPPLIES.index(cfg.spiral_supply)]
            guard = (530, y - 24, 710, y + 24)
            if guarded_send("BOSS 前补给 · " + cfg.spiral_supply, (720, y), 0.1):
                combat.before_boss()
            continue
        if scene.kind != "field":
            pickup.reward_seen = True
        if scene.kind == "cards":
            error = "无法核对三张卡或刷新结果，请手动选卡"
            guard = (1100, 43, 1204, 88)
            pickup.choose(
                scene,
                cfg.spiral_card_priority,
                guarded_send,
                combat.cards.ids if combat else (),
                driver.log,
                full=combat.cards.full if combat else False,
            )
            # 刷新后重读与最终稳定确认各续期一次，不随相同的画面无限续期。
            if pickup.pending and not pickup.retry_budget and pickup.misses[pickup.pending[0]]:
                pickup.retry_budget = True
                extend()
            if pickup.final_cards and not pickup.stability_budget:
                pickup.stability_budget = True
                extend()
            if pickup.wait_reason:
                error = pickup.wait_reason + "，请手动选卡"
        elif scene.kind == "confirm":
            error = "无法核对卡片效果，请手动选择储备或发动"
            guard = CONFIRM_TITLE_GUARD
            pickup.confirm(
                scene, guarded_send, priority=cfg.spiral_card_priority,
                reserve_single_use=cfg.spiral_reserve_single_use,
            )
            if pickup.confirm_sent:
                error = "已确认卡片，等待游戏切换画面超时，未重复点击"
                if not card_deadline:
                    wait = max(cfg.timeout, cfg.battle_timeout)
                    card_deadline = control.elapsed() + wait
                    driver.log(
                        f"卡片确认已发送，切换到下一画面最多等待 {wait} 秒，"
                        "期间不重复点击"
                    )
        elif scene.kind == "replace":
            error = "未能核实已发动卡或替换结果，已停止弃置"
            guard = (337, 123, 941, 165)
            pickup.replace(scene, cfg.spiral_card_priority, guarded_send, driver.log)
            if pickup.wait_reason:
                error = pickup.wait_reason + "，已停止弃置"
        elif scene.kind == "reserve_replace":
            error = "无法核对储备区卡牌，请手动选择要弃置的储备卡"
            guard = (337, 130, 946, 169)
            pickup.discard_reserve(
                scene, cfg.spiral_card_priority, guarded_send, driver.log,
            )
            if pickup.wait_reason:
                error = pickup.wait_reason + "，已停止弃置储备卡"
            elif pickup.reserve_declined:
                error = "储备区已满且新卡未强于最弱储备卡，已放弃新卡，等待切换画面超时"
            elif pickup.reserve_clicks >= 2:
                error = "已双击储备卡弃置并替换，等待游戏切换画面超时，未重复点击"
            else:
                error = "已确认要弃置的储备卡，等待游戏切换画面超时"
        elif scene.kind == "banner":
            # AUTO 会自行收起短暂提示。仅在提示持续存在时才核实并关闭。
            if not auto or control.elapsed() - banner_since >= 2.5:
                guard = (485, 345, 795, 380)
                guarded_send("关闭卡片提示", (640, 362))
        elif scene.kind == "accessory":
            if pickup.drops >= limit:
                raise RuntimeError("掉落提示仍在，已达设置的倍率上限，请核对实际倍率")
            guard = (552, 480, 733, 525)
            if guarded_send(f"关闭第 {pickup.drops + 1} 件饰品提示", (640, 502)):
                pickup.drops += 1
        elif scene.kind == "field":
            if pickup.reward_seen:
                result = (
                    f"已关闭 {pickup.drops} 件饰品提示"
                    if pickup.drops
                    else "增益卡处理完成"
                )
                if once:
                    return result
                driver.log(result)
                reset_pickup()
                extend()
                # 本帧已确认回到迷宫，直接检查 AUTO，不再等一次全屏 OCR。
            markers = sorted({name for name, _, _ in scene.markers})
            if markers and markers != last_markers:
                driver.log(
                    "小地图发现"
                    + "、".join(markers)
                    + ("，等待游戏拾取" if auto else "，等待 F 拾取")
                )
            last_markers = markers
            if once and scene.pickup and scene.auto == "off":
                error = "按 F 后未出现选卡或饰品提示"
                if pickup.presses >= 3:
                    raise RuntimeError(error)
                driver.window.pickup()
                pickup.presses += 1
                driver.log(f"F 拾取 · 第 {pickup.presses} 次")
                extend()
                control.wait(0.75)
            elif pickup.presses:
                # 拾取提示已消失，等掉落弹窗，期间不操作 AUTO。
                continue
            elif once:
                error = "未出现 F 拾取提示，请靠近红雾或黄雾"
            elif auto and scene.auto in ("off", "menu") and combat.waiting_for_mode(scene.auto):
                continue
            elif auto and scene.auto == "menu":
                error = "选择道中模式后未能确认 AUTO ON"
                if send("跑图 AUTO · " + mode, (596 if mode == "NORMAL" else 711, 55)):
                    combat.requested_mode()
                    auto_verified = False
            elif auto and scene.auto == "off":
                combat.route_verified = False
                error = "道中 AUTO 菜单未展开"
                send("展开跑图 AUTO", (464, 55))
                auto_verified = False
            elif scene.auto == "on":
                if not auto_verified and not combat.mode_selected:
                    error = "无法重新选择跑图模式，请先手动关闭跑图 AUTO"
                    send("当前跑图模式未知，先关闭再选择 " + mode, (464, 55))
                    continue
                if not auto_verified:
                    driver.log("已确认 AUTO ON")
                    auto_verified = True
                combat.route_verified = True
                combat.reset_route_request()
                last_action = None
                error = "局内画面长时间不可见，已停止道中辅助"
                deadline = control.elapsed() + cfg.battle_timeout


def run_tool(driver, action, skills=None, progress=lambda _: None):
    if not driver.cfg.is_spiral:
        raise ValueError("请先选择梦幻螺旋")
    driver.control.started = monotonic()
    if action == "cycle":
        from .spiral_cycle import execute
        return execute(driver, skills, progress)
    if action == "enter":
        return enter(driver)
    if action in ("assist", "pickup"):
        return assist(driver, once=action == "pickup", skills=skills)
    raise ValueError("未知的螺旋操作")
