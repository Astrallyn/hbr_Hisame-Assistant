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
    command_page,
    exchanged,
    template,
    SLOTS,
    similarity,
)
from .party_data import assemble, TEAMS
from .window import pressed
from time import monotonic
from datetime import datetime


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
    if similarity(template("ring"), frame[166:226, 399:427]) > 0.60:
        return 1
    scores = []
    for x, y in ((1237, 196), (1215, 320), (1192, 443)):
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
    return frame[y - 17 : y + 17, x - 6 : x + 380]


def switch_icon(frame, line, icon):
    x, y = ((1227, 197), (1205, 321), (1183, 445))[line - 1]
    area = frame[y - 40 : y + 40, x - 46 : x + 39]
    _, score, _, (dx, dy) = cv2.minMaxLoc(
        cv2.matchTemplate(area, icon, cv2.TM_CCOEFF_NORMED)
    )
    return score, (x - 28 + dx, y - 22 + dy)


def same_name(a, b):
    return similarity(a[:, :215], b[:, :215])


def scan(title="HeavenBurnsRed", progress=print, cancelled=lambda: False):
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

    def skill_page(ref):
        f = check()
        if not panel(f) or similarity(f[85:345, 15:310], ref[85:345, 15:310]) < 0.82:
            raise RuntimeError("技能面板或角色不符")
        return f

    def read_switch(pic, line, base, ref):
        score, pt = switch_icon(pic, line, icon)
        if score < 0.81:
            if score > 0.62:
                log(f"{base} 图标待复核 {score:.2f}")
            return
        before = title_strip(pic, line)

        def toggle():
            f = skill_page(ref)
            confidence, now = switch_icon(f, line, icon)
            if confidence < 0.81 or max(abs(v - w) for v, w in zip(now, pt)) > 3:
                raise RuntimeError("切换图标已变化")
            win.click(now)
            sleep(0.88)
            return skill_page(ref)

        save(before, base + "_before")
        log(f"{base} 识别切换图标 {score:.2f}")
        changed = toggle()
        after = title_strip(changed, line)
        save(after, base + "_other")
        diff = same_name(before, after)
        if diff > 0.995:
            raise RuntimeError(f"{base} 名称未变化，停止操作，请核对技能形态")
        restored = toggle()
        result = title_strip(restored, line)
        save(result, base + "_restore")
        if same_name(before, result) < 0.88:
            raise RuntimeError("技能名称未复原")
        log(f"{base} 双形态已采集并复原，名称相似度 {diff:.2f}")

    def traverse(n, ref):
        first = skill_page(ref)
        if selected_line(first) != 0:
            raise RuntimeError("未从默认行动开始")
        save(first[410:454, 92:225], f"scan{n}_default")
        for line in (1, 2, 3):
            read_switch(skill_page(ref), line, f"scan{n}_{line:02}", ref)
        j = 0
        deadline = monotonic() + 60
        while monotonic() < deadline:
            skill_page(ref)
            arrow(False)
            try:
                sleep(0.065)
            finally:
                arrow(True)
            sleep(0.5)
            pic = skill_page(ref)
            line = selected_line(pic)
            if not line:
                sleep(0.18)
                pic = skill_page(ref)
                line = selected_line(pic)
            if (
                not line
                and (
                    similarity(pic[399:465, 42:78], first[399:465, 42:78]) > 0.83
                    or similarity(pic[399:465, 239:275], first[399:465, 239:275]) > 0.83
                    or (
                        j >= 3
                        and all(
                            same_name(title_strip(pic, k), title_strip(first, k)) > 0.90
                            for k in (1, 2, 3)
                        )
                        and switch_icon(pic, 1, icon)[0] < 0.81
                    )
                )
                and j
            ):
                log(f"角色 {n} 自上而下共 {j} 项，回到默认行动")
                return j
            if not line:
                if (
                    j == 0
                    and same_name(title_strip(pic, 1), title_strip(first, 1)) > 0.8
                    and switch_icon(pic, 1, icon)[0] > 0.80
                ):
                    line = 1
                else:
                    raise RuntimeError("未识别当前行")
            j += 1
            base = f"scan{n}_{j:02}"
            save(title_strip(pic, line), base)

            log(f"{base} 可见行 {line}")
            if j > 3:
                read_switch(pic, line, base, ref)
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
            win.click(SLOTS[slot])
            sleep(0.9)
            ref = check()
            if not panel(ref) or not row(ref, before):
                raise RuntimeError("技能页未确认")
            counts[n - 1] = traverse(n, ref)
            skill_page(ref)
            win.click(SLOTS[slot + 3])
            sleep(1.1)
            after = normal()
            if not (exchanged(after, orig, slot) if n < 4 else row(after, orig)):
                raise RuntimeError("站位变化与预期不符，请检查前后排")
    log("六名角色站位已复原，正在识别技能名称")
    return assemble(source, key, [None] * 6, avatars, counts, log)


if __name__ == "__main__":
    dpi_aware()
    scan()
