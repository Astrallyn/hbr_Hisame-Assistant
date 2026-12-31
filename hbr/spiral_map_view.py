"""按国服模板的区域坐标和连接绘制路线，点位只在各自区域内排布。"""

from collections import defaultdict
import tkinter as tk

from .ui_kit import font, px


INK = "#2b2235"
MARKS = {
    "增益卡": ("⬢", "#ffd3ed"),
    "奖励": ("★", "#ffd578"),
    "楼层连接": ("➜", "#f8fbff"),
    "休息": ("✚", "#73ebbe"),
    "螺旋敌人": ("▲", "#ff7f85"),
    "普通遇敌": ("△", "#ffb798"),
    "存档": ("◇", "#84e9ff"),
    "死路": ("Ⅱ", "#f7b4cf"),
}


def layout(template, width, height):
    """横向按原坐标，纵向合并同一道路的微小偏差，给每条支路留出空间。"""
    coords = {a: v["position"][:2] for a, v in template["areas"].items()}
    rows = {}
    levels = []
    for a, (_, y) in sorted(coords.items(), key=lambda item: -item[1][1]):
        if not levels or levels[-1] - y > 20:
            levels.append(y)
        rows[a] = len(levels) - 1
    xs = [x for x, _ in coords.values()]
    dx = max(xs) - min(xs)
    step = width / (dx + 260)
    pitch = min(px(117), height / max(1, len(levels) - 1))
    result = {}
    for area, (x, _) in coords.items():
        cx = width / 2 + (x - min(xs) - dx / 2) * step
        cy = height / 2 + (rows[area] - (len(levels) - 1) / 2) * pitch
        gap = min(
            (
                abs(x - u)
                for k, (u, _) in coords.items()
                if k != area and rows[k] == rows[area]
            ),
            default=300,
        )
        radius = min(101, gap * 0.36) * step
        if template["areas"][area]["part"] == "City_StraightRoad":
            radius = px(18)
        result[area] = cx, cy, radius
    return result


def positions(points, radius):
    """局部 X 决定标记次序，拉开临近图标，避免多个奖励重叠。"""
    points = sorted(points, key=lambda p: p[1]["position"])
    xs = [p["position"][0] for _, p in points]
    lo, hi = min([0, *xs]), max([70, *xs])
    gap = min(px(21), 2 * radius / max(1, len(points) - 1))
    prev = -radius - gap
    for n, (idx, _) in enumerate(points):
        offset = (2 * (xs[n] - lo) / (hi - lo) - 1) * radius
        prev = min(max(offset, prev + gap), radius - gap * (len(points) - n - 1))
        yield idx, prev


def paths(template, nodes, zoom=1):
    tracks = [(x - r, y, x + r, y) for x, y, r in nodes.values()]
    roads = template["roads"]

    def endpoint(link, n):
        a, port = link[f"area{n}"], link[f"port{n}"]
        x, y, r = nodes[a]
        side, branch = roads[a][port]
        end = x + side * r
        if branch:
            dy = nodes[link[f"area{3 - n}"]][1] - y
            turn = min(abs(dy), px(42) * zoom) * (-1 if dy < 0 else 1)
            tracks.append(
                (
                    x,
                    y,
                    x,
                    y + turn * 0.56,
                    x + side * r * 0.46,
                    y + turn,
                    end,
                    y + turn,
                )
            )
            y += turn
        return end, y

    links = []
    for link in template["connections"]:
        x, y = endpoint(link, 1)
        xx, yy = endpoint(link, 2)
        mid = (x + xx) / 2
        links.append((x, y, mid, y, mid, yy, xx, yy))
    return tracks, links


class RouteMap(tk.Canvas):
    def __init__(self, parent, select):
        super().__init__(parent, bg=INK, highlightthickness=0, height=1, width=1)
        self.select = select
        self.template = self.active = None
        self.scale_factor = 1
        self.pan = (0, 0)
        self.bind("<Configure>", self.draw)
        self.bind("<MouseWheel>", self.wheel)
        self.bind("<ButtonPress-1>", self.press)
        self.bind("<B1-Motion>", self.drag)
        self.bind("<ButtonRelease-1>", self.release)
        self.bind("<Double-Button-1>", lambda _: self.reset())
        self.bind("<Motion>", self.hover)
        self.bind("<Leave>", lambda _: self.delete("hint"))

    def show(self, template, visible):
        self.template, self.visible = template, visible
        self.active = 0 if visible else None
        self.reset()

    def reset(self):
        self.scale_factor, self.pan = 1, (0, 0)
        self.draw()

    def wheel(self, event):
        old = self.scale_factor
        self.scale_factor = min(4, max(1, old * (1.25 if event.delta > 0 else 0.8)))
        if self.scale_factor == 1:
            return self.reset()
        ratio = self.scale_factor / old
        self.pan = tuple(
            round(offset * ratio + (pos - size / 2) * (1 - ratio))
            for offset, pos, size in zip(
                self.pan, (event.x, event.y), (self.winfo_width(), self.winfo_height())
            )
        )
        self.draw()

    def press(self, event):
        self.press_at = event.x, event.y
        self.origin = self.pan

    def drag(self, event):
        if self.scale_factor == 1:
            return
        self.pan = (
            self.origin[0] + event.x - self.press_at[0],
            self.origin[1] + event.y - self.press_at[1],
        )
        self.draw()

    def hit(self, event):
        for obj in reversed(self.find_overlapping(event.x, event.y, event.x, event.y)):
            for tag in self.gettags(obj):
                if tag.startswith("point:"):
                    return int(tag[6:])
        return None

    def release(self, event):
        if abs(event.x - self.press_at[0]) + abs(event.y - self.press_at[1]) < 5:
            i = self.hit(event)
            if i is not None:
                self.select(i)

    def hover(self, event):
        self.delete("hint")
        i = self.hit(event)
        self.config(
            cursor="hand2"
            if i is not None
            else "fleur"
            if self.scale_factor > 1
            else ""
        )
        if i is None:
            return
        p = self.visible[i]
        text = f"{p['area']}  ·  {p['kind']}  ·  {p['waypoint']}"
        x = min(max(px(125), event.x), self.winfo_width() - px(125))
        y = event.y + (px(30) if event.y < px(44) else -px(30))
        tag = self.create_text(
            x, y, text=text, fill=INK, font=font(9, True), tags="hint"
        )
        left, top, right, bottom = self.bbox(tag)
        box = self.create_rectangle(
            left - 6,
            top - 3,
            right + 6,
            bottom + 3,
            fill="#edfbff",
            outline="",
            tags="hint",
        )
        self.tag_lower(box, tag)

    def draw(self, event=None):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 100 or h < 80:
            return
        if not self.template:
            self.create_text(
                w / 2, h / 2, text="没有匹配的地图", fill="white", font=font()
            )
            return
        # 暗紫到暖棕的底色，避免网格线与细连接线混淆。
        for i in range(40):
            shade = f"#{38 + i // 2:02x}{32 + i // 5:02x}{51 - i // 4:02x}"
            self.create_rectangle(
                0, h * i / 40, w, h * (i + 1) / 40 + 1, fill=shade, outline=""
            )
        zoom = self.scale_factor
        areas = layout(self.template, w - px(54), h - px(78))
        nodes = {
            k: (
                w / 2 + (x - (w - px(54)) / 2) * zoom + self.pan[0],
                h / 2 + (y - (h - px(78)) / 2) * zoom + self.pan[1] - px(5),
                r * zoom,
            )
            for k, (x, y, r) in areas.items()
        }
        tracks, links = paths(self.template, nodes, zoom)
        for link in links:
            self.create_line(*link, fill="#e4acd3", width=px(2))
        for size, color in (
            (17, "#a95c83"),
            (15, "#ef92b6"),
            (11, "#c07097"),
            (7, "#975276"),
        ):
            for path in tracks:
                self.create_line(*path, width=px(size), fill=color, joinstyle="round")
        groups = defaultdict(list)
        for i, p in enumerate(self.visible):
            groups[p["area"]].append((i, p))
        for a, (x, y, r) in nodes.items():
            if zoom >= 1.35:
                self.create_text(
                    x,
                    y + px(21),
                    text=a.removeprefix("Area"),
                    fill="#e9c3d8",
                    font=font(9),
                )
            for i, delta in positions(groups[a], r):
                self.mark(x + delta, y, i)

    def mark(self, x, y, index):
        point = self.visible[index]
        kind = point["kind"]
        symbol, color = MARKS[kind]
        tag = f"point:{index}"
        r = px(10)
        if self.active == index:
            self.create_oval(
                x - r - 4, y - r - 4, x + r + 4, y + r + 4, outline="#72f5ed", width=2
            )
        if kind == "存档":
            edge = color if point["waypoint"] == "SavePoint_1" else "#fff5f8"
            self.create_polygon(
                x - r,
                y,
                x,
                y - r,
                x + r,
                y,
                x,
                y + r,
                fill="#483855",
                outline=edge,
                width=px(2),
                tags=tag,
            )
            symbol, color = "◆", edge
        elif kind == "增益卡":
            for pts, fill in (
                ((-1, -0.45, 0, -1, 1, -0.45, 0, 0.1), "#fff1f6"),
                ((-1, -0.45, 0, 0.1, 0, 1, -1, 0.48), "#ffcde7"),
                ((1, -0.45, 0, 0.1, 0, 1, 1, 0.48), "#e29ece"),
            ):
                self.create_polygon(
                    *(v * r + (x if i % 2 == 0 else y) for i, v in enumerate(pts)),
                    fill=fill,
                    outline="#b56b9f",
                    tags=tag,
                )
            symbol = " "
        elif kind in ("普通遇敌", "螺旋敌人"):
            for i in range(-4, 5):
                for j in range(-4, 5):
                    if i * i + j * j > 19:
                        continue
                    u, v = x + i * px(4), y + j * px(4)
                    self.create_oval(u - 1, v - 1, u + 1, v + 1, fill=color, outline="")
            symbol = "◆"
        elif kind == "奖励":
            self.create_text(
                x - r * 0.7, y - r * 0.55, text="✦", fill="#ffc456", font=font(9)
            )
            symbol, color = "✦", "#fff5b8"
        elif kind == "楼层连接":
            self.create_line(
                x,
                y - r,
                x - r,
                y - r,
                x - r,
                y + r,
                x,
                y + r,
                fill="white",
                width=2,
                tags=tag,
            )
        size = 9 if kind in ("存档", "螺旋敌人", "普通遇敌") else 14
        self.create_text(x, y, text=symbol, fill=color, font=font(size, True), tags=tag)
