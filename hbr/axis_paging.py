"""战斗轴的技能页定位。用已读取的技能标题核对当前可见行。"""

from .party_pages import scan_focus, title_strip
from .axis_special import skill_layout
from .party_read import similarity


def paging_note(cfg):
    if not cfg.restore_cursor or cfg.strategy != "战斗轴" or not cfg.axis_doc:
        return ""
    doc = cfg.axis_doc
    for row in doc["turns"]:
        for move in row["moves"]:
            skills = doc["team"]["members"][move["actor"] - 1]["skills"]
            if any(s["skill"] == move["skill"] and s["index"] > 3 for s in skills):
                return (
                    "\n此轴需要技能翻页。后台方向键无效时，如助手在前台，将切换到游戏。"
                    "若正在使用其他程序，请在提示后用 Alt+Tab 切回游戏，翻页期间保持游戏前台。"
                )
    return ""


def locate(images, frame, person, item):
    """已打开的列表可以在任意位置，目标形态未切换时也要定位到同一行。"""
    actor = person["slot"]
    count, _ = skill_layout(frame)
    lines = range(1, count + 1)
    if count != min(3, len(person["skills"])):
        raise RuntimeError("当前技能行数与读取结果不符，请重新读取队伍")
    titles = {
        form["name"]: skill["index"]
        for skill in person["skills"]
        for form in skill["forms"]
    }
    rows = [
        images.visible_name(frame, actor, line, titles, ocr=False) for line in lines
    ]
    offsets = {titles[name] - line for line, name in enumerate(rows, 1) if name}
    if len(offsets) > 1:
        raise RuntimeError("技能列表顺序与读取结果不符，请重新读取队伍")
    if offsets:
        line = item["index"] - offsets.pop()
        if line not in lines:
            if count < 3:
                raise RuntimeError("当前短技能列表与读取顺序不符，请重新读取队伍")
            return None
        name = rows[line - 1] or images.visible_name(frame, actor, line, titles)
        if name and titles[name] == item["index"]:
            return line, name
        raise RuntimeError(f"未确认第 {item['index']} 项技能标题，停止选择")
    # 画面偏移、灰色字体或相近的名称使模板分数不足时再使用 OCR。
    for line in lines:
        name = images.visible_name(frame, actor, line, titles)
        if name and titles[name] == item["index"]:
            return line, name
    if count < 3:
        raise RuntimeError(f"未确认第 {item['index']} 项技能标题，短列表无需翻页")
    return None


def moved(before, after):
    # 前三次按键可能只移动高亮，之后高亮可能一直停在第三行。
    # 优先匹配选中光圈的形状，避免亮色背景使第一行的亮像素始终最多。
    current = scan_focus(after)
    if current and current != scan_focus(before):
        return True
    return any(
        similarity(title_strip(before, line), title_strip(after, line)) < 0.94
        for line in range(1, skill_layout(after)[0] + 1)
    )
