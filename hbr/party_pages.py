"""按原始站位成对交换，保存技能列表后复原。只在已确认的技能页发送向下键。"""

from time import sleep
import ctypes as c
from ctypes import wintypes as w
import cv2
import numpy as np
from .foreground import Input, send_input
from .window import dpi_aware, foreground
from .background import BackgroundWindow, manual_input
from .party_read import (
    row,
    face,
    panel,
    panel_scores,
    command_page,
    exchanged,
    template,
    SLOTS,
    similarity,
)
from .party_data import assemble, TEAMS
from .axis_special import change_preview, change_visible, ghost_point, skill_layout, skill_offset
from .skill_elements import badge_strip, element
from .window import pressed
from time import monotonic
from datetime import datetime

PORTRAIT_HOLD = 0.10


class Key(c.Structure):
    _fields_ = [
        ("vk", w.WORD),
        ("scan", w.WORD),
        ("flags", w.DWORD),
        ("time", w.DWORD),
        ("extra", c.c_size_t),
    ]


def arrow(release):
    event = Input()
    event.kind = 1
    key = Key.from_buffer(event, Input.mouse.offset)
    key.scan = 0x50
    key.flags = 0x9 | (2 if release else 0)
    if send_input(1, c.byref(event), c.sizeof(event)) != 1:
        raise RuntimeError("方向键未发送")


def selected_line(frame):
    count, offset = skill_layout(frame)
    if similarity(template("ring"), frame[166+offset:226+offset, 399:427]) > 0.60:
        return 1
    scores = []
    for x, y in ((1237, 196), (1215, 320), (1192, 443))[:count]:
        y += offset
        patch = frame[y - 35 : y + 35, x - 12 : x + 12]
        scores.append(
            int(
                np.count_nonzero(
                    (patch[:, :, 0] > 200)
                    & (patch[:, :, 1] > 168)
                    & (patch[:, :, 2] > 222)
                )
            )
        )
    return 1 + int(np.argmax(scores)) if max(scores) > 275 else 0


def title_strip(frame, line):
    x, y = ((467, 173), (446, 297), (425, 421))[line - 1]
    y += skill_offset(frame)
    return frame[y - 17 : y + 17, x - 6 : x + 380]


def switch_icon(frame, line, icon):
    x, y = ((1227, 197), (1205, 321), (1183, 445))[line - 1]
    y += skill_offset(frame)
    area = frame[y - 40 : y + 40, x - 46 : x + 39]
    _, score, _, (dx, dy) = cv2.minMaxLoc(
        cv2.matchTemplate(area, icon, cv2.TM_CCOEFF_NORMED)
    )
    return score, (x - 28 + dx, y - 22 + dy)


def same_name(a, b):
    return similarity(a[:, :215], b[:, :215])


def ring_score(frame, x, y, right=False):
    """在小范围内匹配光圈形状，兼容发光强度变化和几像素的偏移。"""
    ring = template("ring")
    if right:
        ring = cv2.flip(ring, 1)
    area = frame[y - 40 : y + 40, x - 24 : x + 24]
    return float(cv2.matchTemplate(area, ring, cv2.TM_CCOEFF_NORMED).max())


FORM_FOCUS = -1


def scan_focus(frame):
    # 形态按钮选中时底栏隐藏「选择技能」，取消右移。只识别焦点，
    # 不点击形态按钮，也不把它当作第一项技能。
    header, cancel, x = panel_scores(frame)
    if header > 0.72 and cancel > 0.8 and min(abs(x - (base + 122)) for base in (491, 685)) <= 12:
        if change_visible(frame) or ghost_point(frame) is not None:
            return FORM_FOCUS
    # 普攻和技能均有弧形光圈。光圈可能被技能切换图标遮住。
    default = max(ring_score(frame, 58, 432), ring_score(frame, 257, 432, True))
    count, offset = skill_layout(frame)
    scores = [
        ring_score(frame, x, y + offset, True)
        for x, y in ((1237, 196), (1215, 320), (1192, 443))[:count]
    ]
    if default >= 0.56 and max(scores) < 0.65:
        return 0
    if max(scores) >= 0.65:
        return 1 + int(np.argmax(scores))
    return selected_line(frame) or None


def title_matches(frame, line, reference, old_line):
    # 滚动后同一技能在不同行的绘制位置略有偏差。
    area = title_strip(frame, line)[:, :230]
    text = title_strip(reference, old_line)[4:-4, 8:222]
    return cv2.matchTemplate(area, text, cv2.TM_CCOEFF_NORMED).max() >= 0.90


def same_page(frame, reference):
    layout = skill_layout(frame)
    return layout == skill_layout(reference) and all(
        title_matches(frame, k, reference, k) for k in range(1, layout[0] + 1)
    )


def default_restored(first, before, frame):
    # 特殊默认技能的按钮可能比“通常攻击”更宽。用本角色初始截图复核，
    # 只认相对上一项重新出现的光圈，排除一直相同的立绘背景。
    for x in (42, 239):
        initial = first[399:465, x : x + 36]
        old, current = (
            cv2.matchTemplate(
                pic[394:470, x - 6 : x + 42], initial, cv2.TM_CCOEFF_NORMED
            ).max()
            for pic in (before, frame)
        )
        if current > 0.83 and current - old > 0.12:
            return True
    return False


def default_ring_transition(before, frame):
    """同一页从末行回到默认行动。亮色立绘可能使光圈的绝对分数偏低。"""
    if scan_focus(before) != 3:
        return False
    bottom = (1192, 443 + skill_offset(before), True)
    if ring_score(before, *bottom) - ring_score(frame, *bottom) < 0.30:
        return False
    # 通常攻击、指挥行动等共用按钮。两侧都须新出现光圈，排除单侧特效。
    return all(
        ring_score(frame, x, 432, right) - ring_score(before, x, 432, right) >= 0.20
        for x, right in ((58, False), (257, True))
    )


def scan_step(first, before, frame, count, focus):
    """返回可见行或 FORM_FOCUS，0 表示默认行动，None 表示继续观测。"""
    if focus == FORM_FOCUS:
        return FORM_FOCUS if not count and same_page(first, frame) else None
    if count >= 3 and all(title_matches(frame, k, before, k + 1) for k in (1, 2)):
        # 右侧光圈被遮挡时，用连续两项上移和底部新标题确认前进一项。
        if not title_matches(frame, 3, before, 3) and focus in (3, None):
            return 3
        return None
    if count and focus in (0, None):
        at_top = same_page(frame, first)
        if count > 3 and at_top and not same_page(before, first):
            return 0
        unchanged = same_page(frame, before)
        if (at_top or unchanged) and (
            focus == 0 or default_restored(first, before, frame)
        ):
            return 0
        if count >= 3 and unchanged and default_ring_transition(before, frame):
            return 0
    if count < 3 and same_page(frame, before):
        if focus == count + 1:
            return focus
        if (
            count == 0
            and focus is None
            and switch_icon(frame, 1, template("switch"))[0] > 0.81
        ):
            return 1
    return None


def scan(
    title="HeavenBurnsRed", progress=print, cancelled=lambda: False, *, spiral=False
):
    key = datetime.now().strftime("read_%Y%m%d_%H%M%S_%f")
    source = TEAMS / "samples" / key
    source.mkdir(parents=True, exist_ok=False)

    def stop():
        return cancelled() or bool(pressed(0x79) & 0x8000)

    def save(im, name):
        cv2.imencode(".png", im)[1].tofile(str(source / (name + ".png")))

    def log(msg):
        if stop():
            raise RuntimeError("已停止读取，请核对当前站位和技能状态")
        progress(msg)

    win = BackgroundWindow(title, stop, restore=True)
    icon = template("switch")
    log("逐行查找技能及形态，等待游戏前台")
    end = monotonic() + 70
    while foreground() != win.hwnd:
        if stop() or monotonic() > end:
            raise RuntimeError("未切回游戏")
        sleep(0.25)
    sleep(0.9)

    def check():
        win.ready()
        if foreground() != win.hwnd or manual_input():
            raise RuntimeError("游戏切出或有手动输入")
        return win.capture()

    def normal():
        f = check()
        if not command_page(f):
            raise RuntimeError("指令页未确认")
        return f

    def wait_panel(n, reference, *, opening=False):
        # 仅当打开面板超时，且连续两帧确认仍为同一队伍的指令页时补点一次。
        deadline = monotonic() + (3.0 if opening else 1.2)
        retried = False
        while True:
            f = check()
            visible = panel(f)
            if opening:
                matched = row(f, reference)
            else:
                matched = similarity(f[85:345, 15:310], reference[85:345, 15:310]) >= 0.82
            if visible and matched:
                return f
            if monotonic() >= deadline:
                if opening and not retried and not visible and matched and command_page(f):
                    sleep(0.15)
                    f = check()
                    visible = panel(f)
                    if visible and row(f, reference):
                        return f
                    if not visible and command_page(f) and row(f, reference):
                        retried = True
                        log(f"第 {n} 位头像点击后仍在指令页，重新点击一次")
                        win.click(SLOTS[(n - 1) % 3], hold=PORTRAIT_HOLD)
                        sleep(0.9)
                        deadline = monotonic() + 3.0
                        continue
                break
            sleep(0.12)
        base = f"scan{n}_panel_failed"
        save(reference, base + "_before")
        save(f, base)
        header, cancel, x = panel_scores(f)
        if not visible:
            reason = "技能页未确认"
        elif opening:
            reason = "打开技能页后队伍头像不符"
        else:
            reason = "技能面板角色不符"
        log(
            f"第 {n} 位 · {reason} · 自动配置 {header:.2f} · 取消 {cancel:.2f} (x={x})"
            f" · 截图 {source / (base + '.png')}"
        )
        raise RuntimeError(f"第 {n} 位角色{reason}，请回到战斗指令页后重试。")

    def read_switch(n, pic, line, base, ref):
        score, pt = switch_icon(pic, line, icon)
        if score < 0.81:
            if score > 0.62:
                log(f"{base} 图标待复核 {score:.2f}")
            return
        before = title_strip(pic, line)

        def toggle():
            f = wait_panel(n, ref)
            confidence, now = switch_icon(f, line, icon)
            if confidence < 0.81 or max(abs(v - w) for v, w in zip(now, pt)) > 3:
                raise RuntimeError("切换图标已变化")
            win.click(now)
            sleep(0.88)
            return wait_panel(n, ref)

        save(before, base + "_before")
        log(f"{base} 识别切换图标 {score:.2f}")
        changed = toggle()
        after = title_strip(changed, line)
        save(after, base + "_other")
        diff = same_name(before, after)
        first, second = (badge_strip(image, pt) for image in (pic, changed))
        if diff > 0.995 and element(first) == element(second):
            raise RuntimeError(f"{base} 技能名称及属性未确认变化，请核对技能形态")
        restored = toggle()
        result = title_strip(restored, line)
        save(result, base + "_restore")
        if same_name(before, result) < 0.88:
            raise RuntimeError("技能名称未复原")
        final = badge_strip(restored, pt)
        for phase, patch in zip(("before", "other", "restore"), (first, second, final)):
            save(patch, base + "_" + phase + "_badge")
        if diff > 0.995 and (not element(first) or element(first) != element(final)):
            raise RuntimeError(f"{base} 技能属性未确认复原")
        log(f"{base} 双形态已采集并复原，名称相似度 {diff:.2f}")

    def advance(n, ref, first, count, *, after_form=False):
        before = wait_panel(n, ref)
        previous = FORM_FOCUS if after_form else min(count, 3)
        if after_form and (scan_focus(before) != FORM_FOCUS or not same_page(first, before)):
            raise RuntimeError(f"第 {n} 位形态按钮焦点已变化，未继续翻页")
        for attempt in range(2):
            arrow(False)
            try:
                sleep(0.065)
            finally:
                arrow(True)
            end = monotonic() + 2.6
            sleep(0.38)
            last, last_line = None, None
            unchanged = True
            while True:
                pic = wait_panel(n, ref)
                focus = scan_focus(pic)
                line = scan_step(first, before, pic, count, focus)
                if after_form and line == FORM_FOCUS:
                    line = None
                if (
                    line in (1, 2, 3)
                    and cv2.cvtColor(
                        title_strip(pic, line)[:, :96], cv2.COLOR_BGR2GRAY
                    ).std()
                    < 18
                ):
                    line = None
                if line is not None and line == last_line and same_page(pic, last):
                    if line and focus is None:
                        log(f"角色 {n} 第 {count + 1} 项 · 已通过技能列表变化确认")
                    return pic, line
                # 只在原选中项和三个标题始终不变时允许补发一次向下键。
                unchanged = unchanged and focus == previous and same_page(pic, before)
                last, last_line = pic, line
                if monotonic() >= end:
                    break
                sleep(0.12)
            if attempt or not unchanged:
                break
            log(f"角色 {n} 已读 {count} 项 · 列表未移动，重试一次向下键")
            now = wait_panel(n, ref)
            if scan_focus(now) != previous or not same_page(now, before):
                unchanged = False
                pic, focus = now, scan_focus(now)
                break
        base = f"scan{n}_{count + 1:02}_failed"
        save(before, base + "_before")
        save(pic, base)
        reason = "向下键未推进列表" if unchanged else "未能确认选中行或列表末尾"
        log(
            f"角色 {n} 已读 {count} 项 · {reason} · 选中行 {focus} · 截图 {source / (base + '.png')}"
        )
        raise RuntimeError(
            f"第 {n} 位角色已读 {count} 项，{reason}。请回到战斗指令页后重试。"
        )

    def traverse(n, ref):
        first = wait_panel(n, ref)
        count, _ = skill_layout(first)
        if count == 3 and scan_focus(first) not in (0, None):
            raise RuntimeError("未从默认行动开始")
        save(first[410:454, 92:225], f"scan{n}_default")
        if count < 3:
            # 一、二项列表已完整显示，无需用方向键循环回普攻。
            sleep(0.12)
            for line in range(1, count + 1):
                pic = wait_panel(n, ref)
                if not same_page(pic, first):
                    raise RuntimeError(f"第 {n} 位短技能列表未稳定，请重试")
                base = f"scan{n}_{line:02}"
                save(title_strip(pic, line), base)
                read_switch(n, pic, line, base, ref)
            log(f"角色 {n} 已直接读取全部 {count} 项技能")
            return count
        for line in (1, 2, 3):
            read_switch(n, wait_panel(n, ref), line, f"scan{n}_{line:02}", ref)
        j = 0
        deadline = monotonic() + 60
        while monotonic() < deadline:
            pic, line = advance(n, ref, first, j)
            if line == FORM_FOCUS:
                log(f"第 {n} 位 · 方向键选中形态按钮，跳过该按钮继续读取技能")
                pic, line = advance(n, ref, first, j, after_form=True)
            if line == 0:
                log(f"角色 {n} 自上而下共 {j} 项，回到默认行动")
                return j
            j += 1
            base = f"scan{n}_{j:02}"
            save(title_strip(pic, line), base)

            log(f"{base} 可见行 {line}")
            if j > 3:
                read_switch(n, pic, line, base, ref)
        raise RuntimeError("操作超时，列表未读完")

    orig = normal()
    avatars = [None] * 6
    counts = [0] * 6
    for slot in (0, 1, 2):
        for n in (slot + 1, slot + 4):
            before = normal()
            if not (row(before, orig) if n < 4 else exchanged(before, orig, slot)):
                raise RuntimeError("交换前的队列不符")
            avatars[n - 1] = face(before, slot, 34).copy()
            win.click(SLOTS[slot], hold=PORTRAIT_HOLD)
            sleep(0.9)
            ref = wait_panel(n, before, opening=True)
            if change_visible(ref):
                save(change_preview(ref), f"scan{n}_change")
                log(f"第 {n} 位 · 发现 CHANGE，已记录形态预览")
            counts[n - 1] = traverse(n, ref)
            wait_panel(n, ref)
            win.click(SLOTS[slot + 3], hold=PORTRAIT_HOLD)
            sleep(1.1)
            after = normal()
            if not (exchanged(after, orig, slot) if n < 4 else row(after, orig)):
                raise RuntimeError("站位变化与预期不符，请检查前后排")
    log("六名角色站位已复原，正在识别技能名称")
    return assemble(source, key, [None] * 6, avatars, counts, log, spiral=spiral)


if __name__ == "__main__":
    dpi_aware()
    scan()
