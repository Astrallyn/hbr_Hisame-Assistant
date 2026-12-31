"""国服地图与配置点位的只读查询窗口。"""

import tkinter as tk
from tkinter import ttk

from .spiral_maps import points, connections
from .spiral_map_view import RouteMap, INK, MARKS
from .ui_kit import CARD, MUTED, TEAL, button, frame, font, label, px, table


class MapBrowser(tk.Toplevel):
    def __init__(self, root, data):
        self.maps = data["maps"]
        counts = data["counts"]
        super().__init__(root)
        self.wallpaper = False
        self.title("梦幻螺旋 · 国服地图")
        self.transient(root)
        self.geometry(f"{px(1040)}x{px(710)}")
        self.minsize(px(900), px(600))
        self.bind("<Escape>", lambda _: self.destroy())
        body = frame(self, CARD, padx=px(18), pady=px(16))
        body.pack(fill="both", expand=True)
        label(
            body,
            f"国服 {data['version']}   ·   {counts['maps']} 个模板   ·   {counts['areas']} 个区域   ·   {counts['connections']} 条连接   ·   {counts['points']:,} 个点位",
            12,
            TEAL,
            True,
        ).pack(fill="x")
        label(
            body,
            "按区域坐标和连接绘制示意图，数字为区域编号。模板不对应固定楼层，增益卡点位未指定卡牌。",
            9,
            MUTED,
        ).pack(fill="x", pady=px(6))
        filters = frame(body)
        filters.pack(fill="x", pady=px(6))

        def choice(options, width, callback):
            box = ttk.Combobox(
                filters, state="readonly", values=options, font=font(), width=width
            )
            box.pack(side="left", padx=(0, px(9)))
            if options:
                box.current(0)
            box.bind("<<ComboboxSelected>>", callback)
            return box

        kinds = dict.fromkeys(m["kind"] for m in self.maps.values())
        self.kind = choice(["全部地图", *kinds], 10, self.filter_maps)
        self.code = choice([], 23, self.show_map)
        for text, step in (("上一张", -1), ("下一张", 1)):
            btn = button(filters, text, lambda n=step: self.step(n))
            btn.config(padx=px(7), pady=px(4))
            btn.pack(side="left", padx=(0, px(8)))
        self.point = choice(["全部点位", *counts["point_types"]], 12, self.filter_maps)
        self.summary = label(filters, "", 9, MUTED)
        self.summary.pack(side="left", fill="x", expand=True)

        bottom = frame(body)
        bottom.pack(side="bottom", fill="x", pady=(px(10), 0))
        self.area = label(bottom, "", 9, TEAL, True)
        self.area.pack(fill="x")
        self.detail = label(
            bottom, "", 9, MUTED, wraplength=px(855), justify="left", height=3
        )
        self.detail.pack(fill="x")
        bar = frame(body)
        bar.pack(fill="x", pady=(0, px(6)))
        self.switch = button(bar, "查看点位表", self.toggle, "secondary")
        self.switch.pack(side="left", padx=(0, px(10)))
        self.hint = label(
            bar, "滚轮缩放 · 拖动平移 · 双击复位 · 点击标记查看详情", 9, MUTED
        )
        self.hint.pack(side="left")
        self.map_box = frame(body)
        self.map_box.pack(fill="both", expand=True)
        self.chart = RouteMap(self.map_box, self.select)
        legend = tk.Frame(self.map_box, bg=INK, pady=px(6))
        legend.pack(side="bottom", fill="x")
        self.counts = {}
        for kind, (_, color) in MARKS.items():
            item = tk.Label(
                legend, fg=color, bg=INK, font=font(9, True), cursor="hand2"
            )
            item.pack(side="left", expand=True)
            item.bind("<Button-1>", lambda _, k=kind: self.filter_kind(k))
            self.counts[kind] = item
        self.chart.pack(fill="both", expand=True)
        self.table_box = frame(body)
        self.tree = table(
            self.table_box,
            [
                ("区域", 90),
                ("部件", 235),
                ("点位类型", 104),
                ("位置", 127),
                ("局部坐标 (X, Y, Z)", 165),
            ],
            height=9,
        )
        self.tree.bind("<<TreeviewSelect>>", self.inspect)
        self.filter_maps()

    def toggle(self):
        if self.map_box.winfo_manager():
            self.map_box.pack_forget()
            self.table_box.pack(fill="both", expand=True)
            self.switch.config(text="返回路线图")
            self.hint.config(text="选中点位后返回路线图，可查看对应标记。")
            if self.tree.selection():
                self.tree.see(self.tree.selection()[0])
        else:
            self.table_box.pack_forget()
            self.map_box.pack(fill="both", expand=True)
            self.switch.config(text="查看点位表")
            self.hint.config(text="滚轮缩放 · 拖动平移 · 双击复位 · 点击标记查看详情")
            self.chart.reset()

    def step(self, offset):
        count = len(self.code["values"])
        if count:
            self.code.current((self.code.current() + offset) % count)
            self.show_map()

    def filter_kind(self, kind):
        self.point.set(kind if self.point.get() != kind else "全部点位")
        self.filter_maps()

    def select(self, index):
        self.tree.selection_set(str(index))
        self.tree.see(str(index))

    def filter_maps(self, event=None):
        kind = self.kind.get() if self.kind.current() > 0 else None
        self.point_type = self.point.get() if self.point.current() > 0 else None
        codes = [
            code
            for code, m in self.maps.items()
            if (kind is None or m["kind"] == kind) and points(m, self.point_type)
        ]
        current = self.code.get()
        self.code["values"] = codes
        self.code.set(current if current in codes else next(iter(codes), ""))
        self.show_map()

    def show_map(self, event=None):
        self.tree.delete(*self.tree.get_children())
        self.area.config(text="")
        self.detail.config(text="")
        self.template = self.maps.get(self.code.get())
        self.visible = points(self.template, self.point_type) if self.template else []
        self.chart.show(self.template, self.visible)
        for kind, item in self.counts.items():
            symbol, color = MARKS[kind]
            count = len(points(self.template, kind)) if self.template else 0
            item.config(
                text=f"{symbol} {kind} {count}", fg=color if count else "#8190ac"
            )
        if not self.template:
            self.summary.config(text="没有匹配的模板")
            return
        m = self.template
        self.summary.config(
            text=f"{m['kind']} · {len(m['areas'])} 区域 · {len(m['connections'])} 连接 · {len(self.visible)} / {len(m['points'])} 点位"
        )
        for index, p in enumerate(self.visible):
            area = p["area"]
            xyz = ", ".join(f"{n:g}" for n in p["position"])
            self.tree.insert(
                "",
                "end",
                iid=str(index),
                values=(area, m["areas"][area]["part"], p["kind"], p["waypoint"], xyz),
            )
        if self.visible:
            self.tree.selection_set("0")
            self.tree.yview_moveto(0)
            self.inspect()

    def inspect(self, event=None):
        if not self.tree.selection():
            return
        index = int(self.tree.selection()[0])
        p = self.visible[index]
        if self.chart.active != index:
            self.chart.active = index
            self.chart.draw()
        links = "   /   ".join(
            f"{here} — {other} · {there}"
            for here, other, there in connections(self.template, p["area"])
        )
        xyz = ", ".join(f"{n:g}" for n in p["position"])
        self.area.config(
            text=f"{p['area']} · {p['kind']} · {p['waypoint']}  ({xyz})     {p['label']}"
        )
        lines = ["区域连接   " + (links or "无")]
        if p["enchant_labels"]:
            lines.append("效果标识   " + "  /  ".join(p["enchant_labels"]))
        self.detail.config(text="\n".join(lines))
