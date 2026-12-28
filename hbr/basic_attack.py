"""全程普攻。只在手动指令页操作，独立于队伍、技能库和战斗轴。"""

from time import monotonic

from .axis_live import manual_command, ocr_turn
from .feedback import ClickAttempts, Loading
from .flow import END
from .skirmish_cycle import check_return
from .party_read import command_page, panel
from .overdrive import read_menu

ACTION = (1175, 590)
RETRY_DELAY = 6.0


def fight(driver):
    """连续确认指令页，提交后等待其退出。同一回合的追加行动也可再次提交。"""
    control, log = driver.control, driver.log
    loading = Loading(log)
    limit = driver.cfg.battle_timeout
    deadline = monotonic() + limit
    version = control.version
    previous = None
    departed = 0
    clicks = ClickAttempts()
    sent_turn = None
    retry_at = check_at = 0.0

    while True:
        frozen = control.wait(0.12)
        deadline += frozen
        retry_at += frozen
        if monotonic() >= deadline:
            raise RuntimeError("全程普攻等待我方指令或结算超时，未重复出击")
        if version != control.version:
            version = control.version
            previous = None
            departed = 0
        frame = loading.read(driver.window.capture)
        if frame is None or version != control.version:
            previous = None
            departed = 0
            continue

        if not manual_command(frame):
            previous = None
            # 空白、技能面板和 OD 菜单不能作为行动已提交的凭据。
            if command_page(frame) or panel(frame) or read_menu(frame):
                departed = 0
            elif clicks.sent:
                departed += 1
                if departed < 2:
                    # 先快速确认退出，再做耗时的整屏结算识别。
                    continue
                clicks = ClickAttempts()
                departed = 0
                deadline = monotonic() + limit
            if monotonic() >= check_at:
                screen = driver.detector.scan(frame)
                if version != control.version:
                    continue
                check_return(screen)
                if screen.get("blocked") is not None:
                    raise RuntimeError(screen.warning or "全程普攻遇到失败或异常提示")
                for key in END:
                    if screen.get(key) is not None:
                        return key
                if screen.get("auto_on") is not None:
                    raise RuntimeError("全程普攻期间游戏 AUTO 已开启，停止操作")
                check_at = monotonic() + 1.0
            continue

        departed = 0
        if clicks.sent and monotonic() < retry_at:
            continue
        turn = ocr_turn(frame)
        stamp = (version, turn)
        if previous != stamp:
            previous = stamp
            continue
        previous = None
        if clicks.sent:
            if not turn or not sent_turn or turn != sent_turn:
                raise RuntimeError("未确认上一回合指令页退出，停止补点")
            if clicks.exhausted:
                raise RuntimeError(f"T{turn} 普攻已尝试 {clicks.sent} 次，仍在原指令页")
        deadline += control.wait()
        if version != control.version:
            continue
        if not clicks.send(driver.window, ACTION, log):
            continue
        sent_turn = turn
        retry_at = monotonic() + RETRY_DELAY
        label = f"T{turn}" if turn else "我方回合"
        log(
            f"全程普攻 · {label} · 开始行动"
            + (f"（重试 {clicks.sent}/{clicks.limit}）" if clicks.sent > 1 else "")
        )
