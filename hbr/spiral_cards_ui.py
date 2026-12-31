"""增益卡优先级编辑器。筛选只影响左侧，应用前保留任务原有的列表。"""

from collections import Counter
import tkinter as tk
from tkinter import messagebox, ttk

from . import APP_NAME
from .spiral_cards import attack_percent, catalog, search, validate_priority, priority_groups, ranks, superior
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
        self.priority = priority_groups(priority)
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
        self.related = label(detail, "", 9, MUTED, wraplength=px(870), justify="left")
        self.related.pack(fill="x", pady=(px(3), 0))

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
        self.add_button = button(bar, "加入", self.add, "secondary")
        self.add_button.pack(side="right")
        self.add_level = ttk.Combobox(bar, state="readonly", width=11, font=font(10))
        self.add_level.pack(side="right", padx=px(6))
        label(
            left,
            "双击加入所选等级。按 Ctrl 或 Shift 多选，可一次加入同一级。",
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
        tiers = frame(right)
        tiers.pack(fill="x", pady=(px(6), 0))
        for name, fn in (("合为同级", self.merge), ("拆分等级", self.split)):
            action = button(tiers, name, fn, "secondary")
            action.config(padx=px(6), pady=px(4), font=font(9, True))
            action.pack(side="left", padx=(0, px(5)))
            self.actions[name] = action
        self.destination = ttk.Combobox(tiers, state="readonly", width=10, font=font(9))
        self.destination.pack(side="right")
        self.destination.bind("<<ComboboxSelected>>", self.assign)
        label(tiers, "选中卡移到 ", 9, MUTED).pack(side="right")
        label(right, "第 1 级最高 · 同色相邻卡同级 · 上下移动整级", 9, MUTED).pack(
            fill="x", pady=(px(6), 0))
        self.order = card_table(
            right, (("优先级", 72), ("卡号", 45), ("增益效果", 250)), True
        )
        self.order.tag_configure("band", background=root.appearance.color(BG))
        self.order.tag_configure("first", foreground=root.appearance.color(TEAL), font=font(10, True))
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
        levels = ranks(self.priority)
        for c in cards:
            self.results.insert(
                "",
                "end",
                iid=str(c.id),
                values=(f"{c.number:03}", c.rarity, c.effect, levels.get(c.id, "")),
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
        self.related.config(text="先比优先级。同级优先选上位，满四张时优先换掉新卡的下位。")
        self.results.yview_moveto(0)

    def inspect(self, event):
        tree = event.widget
        self.sync_buttons()
        if not tree.selection():
            return
        key = tree.focus() if tree.focus() in tree.selection() else tree.selection()[0]
        c = self.cards.get(int(key))
        if c is None:
            self.related.config(text="")
            self.info.config(text="此卡已不在本地卡库，请从列表移除。")
            self.effect.config(text=f"ID {key}")
            return
        self.info.config(
            text=f"#{c.number:03}   ·   {c.category}   ·   稀有度 {c.rarity}   ·   条件  {c.condition or '无额外条件'}"
        )
        self.effect.config(text=c.effect)
        percent = attack_percent(c)
        if percent is not None:
            groups = Counter(attack_percent(card) for card in self.cards.values())
            values = sorted(v for v in groups if v is not None)
            def describe(compare):
                return "、".join(f"+{v}%（{groups[v]} 张）" for v in values if compare(v)) or "无"
            self.related.config(text=(
                f"攻击力按卡面 +{percent}% 比较，同值平级，不区分队伍和属性\n"
                f"上位  {describe(lambda v: v > percent)}\n下位  {describe(lambda v: v < percent)}"
            ))
            return
        lines = []
        for other in self.cards.values():
            if superior(other.id, c.id):
                kind = "上位"
            elif superior(c.id, other.id):
                kind = "下位"
            else:
                continue
            lines.append(f"{kind}  #{other.number:03}  {other.effect}")
        self.related.config(text="\n".join(lines) or "暂无同条件的完全上位或下位卡")

    def sync_buttons(self):
        levels = ranks(self.priority)
        can_add = any(int(i) not in levels for i in self.results.selection())
        self.add_button.config(state="normal" if can_add else "disabled")
        ids = self.order.selection()
        self.destination.configure(state="readonly" if ids else "disabled")
        groups = {levels[int(i)] - 1 for i in ids}
        pos = next(iter(groups)) if len(groups) == 1 else -1
        for name, btn in self.actions.items():
            enabled = {
                "移除": bool(ids),
                "合为同级": len(groups) > 1,
                "拆分等级": any(len(self.priority[n]) > 1 for n in groups),
                "置顶": pos > 0,
                "上移": pos > 0,
                "下移": 0 <= pos < len(self.priority) - 1,
            }[name]
            btn.config(state="normal" if enabled else "disabled")

    def refresh_order(self, selected=None):
        levels = ranks(self.priority)
        self.chosen.config(text=f"{len(levels)} 张 · {len(self.priority)} 级")
        choices = ["新建末级"] + [f"第 {n+1} 级" for n in range(len(self.priority))]
        self.add_level["values"] = [*choices, "逐张分级"]
        if self.add_level.current() < 0:
            self.add_level.current(0)
        self.destination["values"] = choices
        self.destination.set("选择等级")
        if self.priority:
            self.empty.place_forget()
        else:
            self.empty.place(relx=0.5, rely=0.5, anchor="center")
        self.order.delete(*self.order.get_children())
        for i, n in levels.items():
            c = self.cards.get(i)
            self.order.insert(
                "",
                "end",
                iid=str(i),
                tags=("first",) if n == 1 else ("band",) if n % 2 == 0 else (),
                values=(
                    f"第 {n} 级",
                    f"{c.number:03}" if c else "—",
                    c.effect if c else f"失效卡片 {i}",
                ),
            )
        for key in self.results.get_children():
            self.results.set(key, "已选", levels.get(int(key), ""))
        if selected is not None:
            key = str(selected)
            self.order.selection_set(key)
            self.order.focus(key)
            self.order.see(key)
        self.sync_buttons()

    def add(self):
        levels = ranks(self.priority)
        ids = [int(i) for i in self.results.selection() if int(i) not in levels]
        if ids:
            level = self.add_level.current()
            if level == 0:
                self.priority.append(ids)
            elif 1 <= level <= len(self.priority):
                self.priority[level-1].extend(ids)
            else:
                self.priority.extend([i] for i in ids)
            self.refresh_order(ids[-1])

    def assign(self, event=None):
        ids = list(map(int, self.order.selection()))
        n = self.destination.current()
        if not ids or n < 0:
            return
        chosen = set(ids)
        groups = [[i for i in row if i not in chosen] for row in self.priority]
        if n:
            groups[n-1].extend(ids)
        else:
            groups.append(ids)
        self.priority = [g for g in groups if g]
        self.refresh_order(ids[0])
        self.order.selection_set(*map(str, ids))

    def merge(self):
        ids = set(map(int, self.order.selection()))
        if len(ids) < 2:
            return
        levels = ranks(self.priority)
        first = min(levels[i] for i in ids) - 1
        group = self.priority[first]
        group.extend(i for i in levels if i in ids and i not in group)
        for n in range(len(self.priority) - 1, first, -1):
            self.priority[n] = [i for i in self.priority[n] if i not in ids]
            if not self.priority[n]:
                self.priority.pop(n)
        self.refresh_order(group[0])

    def split(self):
        ids = set(map(int, self.order.selection()))
        if ids:
            self.priority = [
                part
                for group in self.priority
                for part in (
                    [[i] for i in group] if ids.intersection(group) else [group]
                )
            ]
            self.refresh_order(next(iter(ids)))

    def move(self, delta):
        ids = self.order.selection()
        if not ids:
            return
        pos = ranks(self.priority)[int(ids[0])] - 1
        dest = 0 if delta is None else pos + delta
        if 0 <= dest < len(self.priority):
            key = self.priority.pop(pos)
            self.priority.insert(dest, key)
            self.refresh_order(int(ids[0]))

    def remove(self):
        ids = self.order.selection()
        if ids:
            removed = set(map(int, ids))
            self.priority = [[i for i in g if i not in removed] for g in self.priority]
            self.priority = [g for g in self.priority if g]
            self.refresh_order()

    def apply(self):
        try:
            validate_priority(self.priority)
        except ValueError as exc:
            return messagebox.showwarning("检查增益卡", str(exc), parent=self)
        self.on_apply(
            [group[0] if len(group) == 1 else group.copy() for group in self.priority]
        )
        self.destroy()
