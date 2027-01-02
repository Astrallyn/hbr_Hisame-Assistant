"""梦幻螺旋可单独指定战斗轴的 BOSS。名称取自战斗页右上角。"""

BOSSES = {
    "thunder_slug": {"name": "雷霆蛞蝓", "dual": False},
    "ivory_spider": {"name": "象牙异蛛", "dual": True},
    "sensor_tentacle": {"name": "感应触须", "dual": False},
    "right_muscle": {"name": "正之右肌·空无Y", "dual": True},
}


def identify_boss(frame):
    """识别已知 BOSS 名称；未列出的 BOSS 返回 None，沿用原逻辑。"""
    from .vision import canonical, recognize_line

    text, score = recognize_line(frame[118:152, 1015:1217])
    if score < 0.85:
        return None
    for key, spec in BOSSES.items():
        if text == canonical(spec["name"]):
            return key
    return None
