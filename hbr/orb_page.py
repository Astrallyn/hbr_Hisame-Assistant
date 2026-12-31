"""光球导航时共用的画面核验。"""

from .vision import canonical

FORBIDDEN = (
    "ok",
    "deploy",
    "item_page",
    "multiplier_page",
    "prompt",
    "auto_on",
    "auto_off",
    "result",
    "team_screen",
    "challenge_notice",
    "blocked",
)


def valid_page(screen, key):
    if any(screen.get(k) is not None for k in FORBIDDEN):
        raise RuntimeError(screen.warning or "检测到弹窗、消耗或战斗画面，停止操作")
    if key == "orb_detail":
        return bool(screen.get(key) and screen.get("challenge"))
    if screen.get("challenge") or screen.get("orb_detail"):
        raise RuntimeError("已经进入详情页，停止发送输入")
    marks = [(canonical(t), x, y) for t, (x, y), p in screen.words if p >= 0.79]
    if key == "home":
        return any(w == "战斗" and x > 935 and y > 610 for w, x, y in marks)
    if key == "orb_menu":
        return any(w in ("超高阶任务", "竞技场", "棱镜战", "前往记忆之庭", "enhance", "宝石棱镜战") for w, _, _ in marks)
    tabs = {x // 288 for w, x, y in marks if w.startswith("光球boss") and 105 <= y <= 150}
    return len(tabs) >= 3 and any(w in ("光球boss", "orbboss") and y < 90 for w, _, y in marks)
