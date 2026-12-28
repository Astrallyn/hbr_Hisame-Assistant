"""增益卡优先级编辑器。筛选只影响左侧，应用前保留任务原有的列表。"""

from collections import Counter
import tkinter as tk
from tkinter import messagebox, ttk

from . import APP_NAME
from .spiral_cards import catalog, search, validate_priority
from .ui_kit import BG, CARD, MUTED, TEAL, button, card, font, frame, label, px


def card_table(parent, columns, multiple=False):
    box = frame(parent)
    box.pack(fill="both", expand=True, pady=(px(9), 0))
    tree = ttk.Treeview(
        box,
        columns=[name for name, _ in columns],
        show="headings",
        selectmode="extended" if multiple else "browse",
        height=7,
    )
    for name, width in columns:
        tree.heading(name, text=name, anchor="w")
        tree.column(name, width=px(width), minwidth=px(40), stretch=name == "增益效果")
    scroll = ttk.Scrollbar(box, command=tree.yview)
    scroll.pack(side="right", fill="y")
    tree.configure(yscrollcommand=scroll.set)
    tree.pack(side="left", fill="both", expand=True)
    return tree


class CardEditor(tk.Toplevel):
    def __init__(self, root, priority, on_apply):
        self.cards = catalog()
        self.priority = list(priority)
        self.on_apply = on_apply
        super().__init__(root)
        self.wallpaper = False
        self.title(f"{APP_NAME} · 梦幻螺旋 · 增益卡优先级")
        self.transient(root)
        self.minsize(px(920), px(560))
        self.geometry(f"{px(1060)}x{px(660)}")
        self.config(bg=root.appearance.color(BG))
        self.bind("<Escape>", lambda _: self.destroy())

        filters = frame(self, CARD, padx=px(16), pady=px(12))
        filters.pack(fill="x")
        label(filters, "搜索", 10, bold=True).pack(side="left")
        self.query = tk.StringVar(self)
        self.entry = ttk.Entry(filters, textvariable=self.query, font=font(), width=18)
        self.entry.pack(side="left", fill="x", expand=True, padx=px(9))
        counts = Counter(c.category for c in self.cards.values())
        self.categories = list(counts)
        self.category = ttk.Combobox(
            filters,
            state="readonly",
            width=18,
            font=font(),
            values=["全部分类"] + [f"{name}（{n}）" for name, n in counts.items()],
        )
        self.rarity = ttk.Combobox(
            filters,
            state="readonly",
            width=11,
            font=font(),
            values=("全部稀有度", "稀有度 1", "稀有度 2", "稀有度 3"),
        )
        for picker in (self.category, self.rarity):
            picker.current(0)
            picker.pack(side="left", padx=(0, px(8)))
            picker.bind("<<ComboboxSelected>>", self.filter_cards)
        button(filters, "重置筛选", self.reset).pack(side="left")

        footer = frame(self, CARD, padx=px(16), pady=px(10))
        footer.pack(side="bottom", fill="x")
        button(footer, "应用到任务", self.apply, "primary").pack(side="right")
        button(footer, "取消", self.destroy).pack(side="right", padx=px(8))
        label(
            footer, "应用后点击任务页的「保存配置」，下次启动时恢复。", 9, MUTED
        ).pack(side="left")
        detail = frame(self, padx=px(18), pady=px(10))
        detail.pack(side="bottom", fill="x")
        self.info = label(detail, "", 9, TEAL, True)
        self.info.pack(fill="x")
        self.effect = label(detail, "", 11, wraplength=px(870), justify="left")
        self.effect.pack(fill="x", pady=(px(3), 0))

        body = frame(self, padx=px(12), pady=px(10))
        body.pack(fill="both", expand=True)
        body.rowconfigure(0, weight=1)
        left, right = card(body), card(body)
        for col, pane in enumerate((left, right)):
            body.columnconfigure(col, weight=(54, 46)[col], uniform="cards")
            pane.grid(row=0, column=col, sticky="nsew", padx=px(4))
        bar = frame(left)
        bar.pack(fill="x")
        self.count = label(bar, "", 12, bold=True)
        self.count.pack(side="left")
        self.add_button = button(bar, "加入优先列表", self.add, "secondary")
        self.add_button.pack(side="right")
        label(
            left,
            "按效果、队伍或卡号搜索。可双击加入，按 Ctrl 或 Shift 多选。",
            9,
            MUTED,
        ).pack(fill="x", pady=(px(6), 0))
        self.results = card_table(
            left, (("卡号", 50), ("稀有度", 65), ("增益效果", 270), ("已选", 48)), True
        )

        bar = frame(right)
        bar.pack(fill="x")
        self.chosen = label(bar, "", 12, bold=True)
        self.chosen.pack(side="left")
        self.actions = {}
        for name, command in (
            ("移除", self.remove),
            ("下移", lambda: self.move(1)),
            ("上移", lambda: self.move(-1)),
            ("置顶", lambda: self.move(None)),
        ):
            action = button(bar, name, command, "stop" if name == "移除" else "normal")
            action.config(padx=px(7))
            action.pack(side="right", padx=(px(4), 0))
            self.actions[name] = action
        label(right, "第 1 张优先级最高。选中一张卡后可调整顺序。", 9, MUTED).pack(
            fill="x", pady=(px(6), 0)
        )
        self.order = card_table(right, (("顺位", 51), ("卡号", 50), ("增益效果", 255)))
        self.empty = label(
            self.order.master,
            "尚未添加增益卡\n从左侧选择后加入优先列表",
            10,
            MUTED,
            justify="center",
        )
        for tree in (self.results, self.order):
            tree.bind("<<TreeviewSelect>>", self.inspect)
        self.results.bind(
            "<Double-1>",
            lambda e: self.add() if self.results.identify_row(e.y) else None,
        )
        self.results.bind("<Return>", lambda _: self.add())
        self.order.bind("<Delete>", lambda _: self.remove())
        self.query.trace_add("write", self.filter_cards)
        self.filter_cards()
        self.refresh_order()
        self.entry.focus_set()
        self.grab_set()

    def reset(self):
        self.category.current(0)
        self.rarity.current(0)
        self.query.set("")

    def filter_cards(self, *_):
        idx = self.category.current()
        cards = search(
            self.query.get(),
            self.categories[idx - 1] if idx else None,
            self.rarity.current() or None,
        )
        self.count.config(text=f"增益卡库  {len(cards)} / {len(self.cards)}")
        self.results.delete(*self.results.get_children())
        ranks = {i: n for n, i in enumerate(self.priority, 1)}
        for c in cards:
            self.results.insert(
                "",
                "end",
                iid=str(c.id),
                values=(f"{c.number:03}", c.rarity, c.effect, ranks.get(c.id, "")),
            )
        self.add_button.config(state="disabled")
        self.info.config(
            text="选择卡片查看完整效果与条件"
            if cards
            else "未找到增益卡，请调整搜索词或筛选条件。"
        )
        self.effect.config(
            text="多个关键词用空格分隔，例如「31C 结晶」。" if cards else ""
        )
        self.results.yview_moveto(0)

    def inspect(self, event):
        tree = event.widget
        self.sync_buttons()
        if not tree.selection():
            return
        key = tree.focus() if tree.focus() in tree.selection() else tree.selection()[0]
        c = self.cards.get(int(key))
        if c is None:
            self.info.config(text="此卡已不在本地卡库，请从列表移除。")
            self.effect.config(text=f"ID {key}")
            return
        self.info.config(
            text=f"#{c.number:03}   ·   {c.category}   ·   稀有度 {c.rarity}   ·   条件  {c.condition or '无额外条件'}"
        )
        self.effect.config(text=c.effect)

    def sync_buttons(self):
        can_add = any(int(i) not in self.priority for i in self.results.selection())
        self.add_button.config(state="normal" if can_add else "disabled")
        ids = self.order.selection()
        pos = self.order.index(ids[0]) if ids else -1
        for name, btn in self.actions.items():
            enabled = {
                "移除": pos >= 0,
                "置顶": pos > 0,
                "上移": pos > 0,
                "下移": 0 <= pos < len(self.priority) - 1,
            }[name]
            btn.config(state="normal" if enabled else "disabled")

    def refresh_order(self, selected=None):
        self.chosen.config(text=f"优先列表  {len(self.priority)}")
        if self.priority:
            self.empty.place_forget()
        else:
            self.empty.place(relx=0.5, rely=0.5, anchor="center")
        self.order.delete(*self.order.get_children())
        for n, i in enumerate(self.priority, 1):
            c = self.cards.get(i)
            self.order.insert(
                "",
                "end",
                iid=str(i),
                values=(
                    n,
                    f"{c.number:03}" if c else "—",
                    c.effect if c else f"失效卡片 {i}",
                ),
            )
        ranks = {str(i): n for n, i in enumerate(self.priority, 1)}
        for key in self.results.get_children():
            self.results.set(key, "已选", ranks.get(key, ""))
        if selected is not None:
            key = str(selected)
            self.order.selection_set(key)
            self.order.focus(key)
            self.order.see(key)
        self.sync_buttons()

    def add(self):
        ids = [int(i) for i in self.results.selection() if int(i) not in self.priority]
        if ids:
            self.priority.extend(ids)
            self.refresh_order(ids[-1])

    def move(self, delta):
        ids = self.order.selection()
        if not ids:
            return
        pos = self.order.index(ids[0])
        dest = 0 if delta is None else pos + delta
        if 0 <= dest < len(self.priority):
            key = self.priority.pop(pos)
            self.priority.insert(dest, key)
            self.refresh_order(key)

    def remove(self):
        ids = self.order.selection()
        if ids:
            pos = self.order.index(ids[0])
            self.priority.pop(pos)
            self.refresh_order(
                self.priority[min(pos, len(self.priority) - 1)]
                if self.priority
                else None
            )

    def apply(self):
        try:
            validate_priority(self.priority)
        except ValueError as exc:
            return messagebox.showwarning("检查增益卡", str(exc), parent=self)
        self.on_apply(self.priority.copy())
        self.destroy()
