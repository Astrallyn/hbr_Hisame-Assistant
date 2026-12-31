"""梦幻螺旋入场道具白名单，勾选与排序在保存时一起生效。"""

import tkinter as tk

from .settings import SPIRAL_ITEMS
from .spiral_route_ui import toggle
from .ui_kit import CARD, MUTED, PALE, TEAL, button, frame, label, px


class ItemEditor:
    def __init__(self, page):
        self.page = page
        win = self.win = tk.Toplevel(page.app.root)
        win.wallpaper = False
        win.transient(page.app.root)
        win.title("梦幻螺旋 · 道具消耗顺序")
        win.bind("<Escape>", lambda _: win.destroy())
        body = frame(win, CARD, padx=px(20), pady=px(16))
        body.pack(fill="both", expand=True)
        label(body, "道具消耗顺序", 14, bold=True).pack(fill="x")
        label(
            body, "仅使用勾选的道具，从上往下依次尝试。每局只用一种。", 10, MUTED
        ).pack(fill="x", pady=(px(6), px(10)))
        self.order = [i for i in page.items if i in SPIRAL_ITEMS]
        self.order = list(dict.fromkeys([*self.order, *SPIRAL_ITEMS]))
        self.rows = {}
        choices = frame(body)
        choices.pack(fill="x")
        choices.columnconfigure(0, weight=1)
        for item in self.order:
            row = frame(choices, CARD, pady=px(4))
            rank = label(row, "", 10, TEAL, True, width=4)
            rank.pack(side="left")
            checked, box = toggle(row, item, item in page.items)
            box.config(command=self.refresh)
            down = button(row, "下移", lambda i=item: self.move(i, 1))
            down.pack(side="right")
            up = button(row, "上移", lambda i=item: self.move(i, -1))
            up.pack(side="right", padx=px(6))
            self.rows[item] = row, rank, checked, up, down
        summary = frame(body, PALE, padx=px(12), pady=px(9))
        summary.pack(fill="x", pady=px(12))
        self.preview = label(summary, "", 10, TEAL, True)
        self.preview.pack(fill="x")
        label(
            summary,
            "常规循环先用完余量，下一局再换。自定义路线按指定倍率选择数量足够的道具。库存读不清或均不足时停止。",
            9,
            MUTED,
            wraplength=px(395),
            justify="left",
        ).pack(fill="x", pady=(px(4), 0))
        actions = frame(body)
        actions.pack(fill="x")
        self.apply = button(actions, "保存顺序", self.save, "primary")
        self.apply.pack(side="right")
        button(actions, "取消", win.destroy).pack(side="right", padx=px(8))
        self.refresh()
        win.grab_set()

    def move(self, item, delta):
        i = self.order.index(item)
        j = i + delta
        if 0 <= j < len(self.order):
            self.order[i], self.order[j] = self.order[j], self.order[i]
            self.refresh()

    def refresh(self):
        selected = []
        for i, item in enumerate(self.order):
            row, rank, checked, up, down = self.rows[item]
            row.grid(row=i, column=0, sticky="ew")
            if checked.get():
                selected.append(item)
            rank.config(text=str(len(selected)) if checked.get() else "–")
            up.config(state="normal" if i else "disabled")
            down.config(state="normal" if i + 1 < len(self.order) else "disabled")
        self.apply.config(state="normal" if selected else "disabled")
        self.preview.config(text=" → ".join(selected) or "请至少勾选一种道具")
        return selected

    def save(self):
        items = self.refresh()
        page = self.page
        if not items or page.app.control or page.app.confirming:
            return
        previous = page.items
        page.fallback_items = items[1:]
        page.app.vars["spiral_item"].set(items[0])
        if not page.app.save():
            page.fallback_items = previous[1:]
            page.app.vars["spiral_item"].set(previous[0])
            return
        self.win.destroy()
