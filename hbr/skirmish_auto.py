"""跟踪游戏 AUTO。第四场选卡暂停很短，只读取顶部阶段及 AUTO 按钮。"""

from time import monotonic
from .skirmish_screen import phase, REWARD_POINT
from .feedback import ClickAttempts, Loading
from .vision import recognize_line
from .skirmish_cycle import check_return


def _text(region):
    text, score = recognize_line(region)
    return text if score >= 0.88 else ""


def top_state(frame):
    # 战斗页和战术卡页的 Phase 标记分别靠近 x=378、x=188。
    # 两排圆圈有重叠，必须同时确认 Phase 的位置。
    card = phase(frame, cards=True)
    if card and _text(frame[28:60, 154:218]) == "phase":
        toggle = _text(frame[30:58, 25:125])
        return "card", card, toggle
    current = phase(frame)
    if current and _text(frame[26:58, 345:410]) == "phase":
        return "battle", current, _text(frame[29:56, 200:300])
    return None


def watch(driver):
    control, log = driver.control, driver.log
    loading = Loading(log)
    limit = driver.cfg.battle_timeout
    deadline = monotonic() + limit
    last_phase = 0
    previous = None
    last_click = None
    retry_at = 0
    toggle = ClickAttempts()
    last_known = monotonic()
    next_reward = 0.0
    rewards = ClickAttempts()
    while True:
        deadline += control.wait(0.025)
        now = monotonic()
        if now >= deadline:
            raise RuntimeError("等待遭遇战 AUTO 推进超时，未确认第四场选卡或第五场")
        version = control.version
        frame = loading.read(driver.window.capture)
        state = top_state(frame) if frame is not None else None
        if state is None:
            previous = None
            difficulty = False
            if frame is not None and now >= next_reward:
                next_reward = now + 0.2
                if (
                    _text(frame[15:49, 48:169]) == "战斗奖励"
                    and _text(frame[125:172, 70:176]) == "获取gp"
                ):
                    deadline += control.wait()
                    if version != control.version:
                        continue
                    control.round_score.reward()
                    if rewards.exhausted:
                        raise RuntimeError("AUTO 战斗奖励页多次点击后未推进")
                    if rewards.send(driver.window, REWARD_POINT, log):
                        log("AUTO · 推进战斗奖励")
                        next_reward = monotonic() + 1.05
                    continue
                # 只在疑似难度页时提前做整屏核验，避免拖慢第四场关 AUTO。
                difficulty = _text(frame[154:193, 688:802]) == "选择难度"
            if frame is not None and (difficulty or now - last_known > 8):
                screen = driver.detector.scan(frame)
                deadline += control.wait()
                if version != control.version:
                    continue
                check_return(screen)
                if screen.get("blocked") is not None:
                    raise RuntimeError(screen.warning or "遭遇战 AUTO 遇到异常提示")
                last_known = monotonic()
            continue
        if rewards.sent or rewards.waiting:
            rewards = ClickAttempts()
        page, n, auto = state
        last_known = now
        if n < last_phase:
            previous = None
            continue
        stamp = (version, state)
        if previous != stamp:
            previous = stamp
            continue
        deadline += control.wait()
        if version != control.version:
            previous = None
            continue
        control.round_score.observe(n, won=page == "card")
        if n > last_phase:
            log(f"AUTO · 已确认第 {n} 场")
            last_phase = n
            deadline = monotonic() + limit
        if auto not in ("autoon", "autooff"):
            continue
        # 前三场由游戏自动选卡。第四场战斗期间保持 AUTO，直到战术卡页。
        fourth = page == "card" and n == 4
        fifth = page == "battle" and n == 5
        if fourth or fifth:
            if auto == "autooff":
                if fifth:
                    log("未赶上第四场手选，已到第五场，直接进入撤退流程")
                    return "phase_5"
                log("第四场战术卡页已确认 AUTO OFF")
                return "cards_4"
        elif n >= 5 or auto == "autoon":
            continue
        if last_click != state:
            toggle = ClickAttempts()
            last_click = state
        elif now < retry_at:
            continue
        if toggle.exhausted:
            raise RuntimeError("AUTO 开关连续操作未生效，已停止")
        point = (75, 44) if page == "card" else (249, 42)
        previous = None
        if toggle.send(driver.window, point, log):
            retry_at = monotonic() + (0.23 if fourth or fifth else 0.65)
            action = "关闭" if auto == "autoon" else "开启"
            log(f"第 {n} 场 · {action} AUTO · {point}")
