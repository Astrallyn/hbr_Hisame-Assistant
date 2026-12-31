"""炽天使遭遇战演习。从主界面进场，出击后交给任务选定的战斗方式。"""

DESTINATIONS = {
    "battle_menu": ("skirmish",),
    "skirmish": ("difficulty_page",),
    "difficulty_min": ("difficulty_one",),
    "drill_start": ("ticket_page",),
    "ticket_max": ("ticket_ready",),
    "ticket_ok": ("skip_page",),
    "skip_toggle": ("skip_off",),
    "formation": ("drill_team",),
    "drill_deploy": ("drill_battle", "drill_reward"),
    "drill_reward": ("cards",),
    "card_auto_on": ("card_auto_off",),
    "first_card": ("drill_battle", "drill_reward"),
    "exit_fifth": ("retreat_button",),
    "retreat_button": ("retreat_ok",),
    "retreat_ok": ("difficulty_page",),
}


def entry(cfg):
    from .flow import Step, tap

    page = yield Step(
        "主界面打开战斗，已在演习难度页则直接继续",
        ("difficulty_page", "battle_menu"),
        ("battle_menu",),
        recoverable=True,
    )
    if page != "difficulty_page":
        yield tap("进入炽天使遭遇战演习，等待加载", "skirmish", retry=True)
    yield from prepare(cfg)


def prepare(cfg):
    from .flow import Step, tap

    yield Step(
        "选择最低难度 1（<<）",
        ("difficulty_min", "difficulty_one"),
        ("difficulty_min",),
        ("difficulty_page",),
        recoverable=True,
    )
    yield tap("核对难度 1，开始演习", "drill_start", "difficulty_one", retry=True)
    yield Step(
        "选择最大消耗票券（>>）",
        ("ticket_max", "ticket_ready"),
        ("ticket_max",),
        ("ticket_page",),
    )
    yield tap("确认遭遇战入场券数量", "ticket_ok", "ticket_page", "ticket_ready")
    yield Step(
        "核对 SKIP，已开启时切换至 OFF",
        ("skip_toggle", "skip_off"),
        ("skip_toggle",),
        ("skip_page",),
    )
    yield tap("SKIP OFF · 前往部队编队", "formation", "skip_page", "skip_off")
    yield tap("沿用当前队伍出击，等待进入战斗", "drill_deploy", "drill_team")


def number(frame, box):
    """难度和票数在整页 OCR 中容易缺失，固定区域单独识别。"""
    from .vision import recognize_line

    x, y, right, bottom = box
    if frame is None or frame.shape[0] < bottom or frame.shape[1] < right:
        return None
    text, confidence = recognize_line(frame[y:bottom, x:right])
    if confidence >= 0.92 and text.isdecimal() and len(text) <= 4:
        return int(text)
    return None


def ticket_button(frame):
    """区分可增加的 >>、亮色 >| 和达到单次上限后的灰色 >|。"""
    end = frame[340:362, 917:932, 1]
    bright = (end > 185).sum(axis=0)
    if 2 <= (bright >= 17).sum() <= 5:
        return "亮色上限"

    # 持有 11 张、已选 10 张时，竖线亮度仅约 178。还需验证相邻灰色加号，
    # 避免把过渡动画、整体变暗或无图标的灰色块当成已达上限。
    dim = (end > 150).sum(axis=0)
    if 2 <= (dim >= 17).sum() <= 5:
        plus = frame[340:362, 835:852]
        strokes = plus[:, :, 1] > 150
        if (
            95 <= plus.mean() <= 155
            and plus.std(axis=2).mean() < 8
            and 2 <= (strokes.sum(axis=0) >= 15).sum() <= 6
            and 2 <= (strokes.sum(axis=1) >= 11).sum() <= 6
        ):
            return "灰色上限"
        return "未确认"
    if 7 <= bright.max() <= 14:
        return "可增加"
    return "未确认"


def tickets(page):
    one, hits, frame = page.one, page.hits, page.frame
    if not (
        one("遭遇战入场券", 550, 275, 730, 320)
        and one("消耗票券", 330, 328, 500, 375)
        and one("练习模式", 590, 485, 725, 540)
        and one("取消", 380, 560, 530, 635)
    ):
        return
    have = number(frame, (1198, 38, 1256, 68))
    if have == 0:
        return "遭遇战入场券为 0，停止进场"
    selected = number(frame, (734, 332, 798, 370))
    if have is None or selected is None:
        page.ticket_info = "未读清持有数" if have is None else "未读清消耗数"
        return
    button = ticket_button(frame)
    page.ticket_info = f"持有 {have} 张 · 已选 {selected} 张 · {button}"
    if not 1 <= selected <= have:
        return "遭遇战票券消耗与持有数不符"
    # 未选中练习模式时圆心为深灰色。未知或已勾选时不确认。
    center = frame[504:520, 568:584]
    if not (30 <= center.mean() <= 75 and center.std() < 12):
        return "请确认练习模式未勾选，未提交票券"
    hits["ticket_page"] = (410, 351)
    if selected == have or button in ("亮色上限", "灰色上限"):
        page.ticket_multiplier = selected
        hits["ticket_ready"] = (766, 351)
        ok = one("OK", 750, 555, 900, 635)
        if ok:
            hits["ticket_ok"] = ok
    elif button == "可增加":
        hits["ticket_max"] = (915, 351)


def skip(page):
    one, hits = page.one, page.hits
    if not (one("SKIP", 510, 425, 620, 486) and one("取消", 390, 535, 525, 600)):
        return
    hits["skip_page"] = (572, 455)
    off = one("OFF", 640, 425, 775, 486)
    on = one("ON", 630, 425, 775, 486)
    formation = one("前往部队编队", 710, 530, 940, 605)
    if off and not on and formation:
        hits["skip_off"] = off
        hits["formation"] = formation
    elif on and not off and not formation:
        hits["skip_toggle"] = (700, 455)


def detect(page):
    from .skirmish_screen import in_battle

    one, hits = page.one, page.hits
    if in_battle(page):
        return
    if one("INFORMATION", 500, 75, 780, 150):
        if one("将要挑战演习", 500, 125, 765, 175):
            return tickets(page)
        if one("要跳过战斗吗", 495, 153, 778, 212):
            return skip(page)
        return
    battle = one("战斗", 940, 610, 1095, 697)
    if hits.get("home") and battle:
        hits["battle_menu"] = (battle[0], 641)
    if (
        one("炽天使", 740, 185, 915, 237)
        and one("遭遇战演习", 740, 230, 940, 288)
        or one("炽天使遭遇战演习", 735, 180, 960, 285)
    ):
        hits["skirmish"] = (850, 245)
    start = one("开始演习", 1080, 555, 1265, 697)
    if (
        start
        and one("选择难度", 680, 145, 830, 201)
        and any(
            w.startswith("炽天使遭遇战演习") and 85 <= x <= 450 and 10 <= y <= 72
            for w, (x, y) in page.words
        )
    ):
        hits["difficulty_page"] = (743, 175)
        if number(page.frame, (1123, 38, 1181, 69)) == 0:
            # 已返回的上一轮仍需记账，只拦截下一次进场。
            hits["no_tickets"] = (1166, 52)
            return
        levels = [
            int(w)
            for w, (x, y) in page.words
            if w.isdecimal() and 905 <= x <= 1025 and 210 <= y <= 263
        ]
        local = number(page.frame, (930, 216, 1001, 256))
        if local is not None:
            if levels and levels != [local]:
                return
            levels = [local]
        if levels == [1]:
            hits["difficulty_one"] = (965, 236)
            hits["drill_start"] = start
        elif len(levels) == 1 and levels[0] > 1:
            hits["difficulty_min"] = (776, 236)
    deploy = one("出击", 540, 610, 740, 700)
    if deploy and hits.get("team_screen") and one("快捷编队", 1080, 605, 1270, 710):
        hits["drill_team"] = hits["team_screen"]
        hits["drill_deploy"] = deploy
    if (
        one("AUTO ON", 175, 10, 340, 78)
        or one("AUTO OFF", 175, 10, 340, 78)
        or one("开始行动", 1090, 515, 1265, 655)
    ):
        hits["drill_battle"] = (250, 41)
