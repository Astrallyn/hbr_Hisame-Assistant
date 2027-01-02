"""梦幻螺旋的每场战斗编排与增益卡切轴。"""

from copy import deepcopy
import tkinter as tk
from tkinter import messagebox, ttk

from . import axis_store
from .appearance import Checkbutton
from .axis_ui import compact
from .settings import SPIRAL_BATTLES
from .spiral_bosses import BOSSES
from .spiral_cards import catalog, search
from .spiral_order import GROUPS
from .task_combat import load_record
from .ui_kit import CARD, MUTED, TEAL, TEXT, card, font, frame, label, px


def combo(box, options=(), width=10):
    widget = ttk.Combobox(
        box, values=options, width=width, state="readonly", font=font()
    )
    if options:
        widget.current(0)
    return widget


class QueuePane:
    def __init__(self, parent, order, rules):
        self.order, self.rules = order, rules
        self.box = box = card(parent)
        box.config(pady=px(10))
        box.grid(
            row=0,
            column=int(rules),
            sticky="nsew",
            padx=(px(6), 0) if rules else (0, px(6)),
        )
        heading = frame(box)
        heading.pack(fill="x")
        label(heading, "增益卡切轴" if rules else "每场战斗顺序", 12, bold=True).pack(
            side="left"
        )
        self.total = label(heading, "", 9, TEAL, True)
        self.total.pack(side="right")
        text = (
            "只匹配已发动的卡，第一条命中生效。失效后从原位置继续。"
            if rules
            else "启动轴只走一遍，之后重复循环轴。BOSS 轴独立轮换。"
        )
        label(box, text, 9, MUTED).pack(fill="x", pady=px(4))
        line = frame(box)
        line.pack(fill="x")
        names = SPIRAL_BATTLES if rules else GROUPS
        self.keys = list(names)
        self.kind = combo(line, list(names.values()), 10)
        self.kind.pack(side="left")
        self.kind.bind("<<ComboboxSelected>>", lambda e: self.reload())
        self.axes = combo(line)
        self.axes.pack(side="left", fill="x", expand=True, padx=(px(6), 0))
        self.axes.configure(postcommand=self.reload)
        line = frame(box)
        line.pack(fill="x", pady=px(6))
        if rules:
            self.query = tk.StringVar()
            label(line, "搜卡", 9).pack(side="left")
            ttk.Entry(line, textvariable=self.query, width=8, font=font()).pack(
                side="left", padx=px(5)
            )
            self.card = combo(line)
            self.card.pack(side="left", fill="x", expand=True)
            self.query.trace_add("write", self.filter_cards)
            self.filter_cards()
        else:
            label(line, "连续使用", 10).pack(side="left")
            self.count = ttk.Spinbox(line, from_=1, to=9999, width=5, font=font())
            self.count.set("1")
            self.count.pack(side="left", padx=px(6))
            label(line, "场", 10).pack(side="left")
        compact(line, "添加", self.add, "primary").pack(side="right", padx=(px(6), 0))
        bar = frame(box)
        bar.pack(side="bottom", fill="x", pady=(px(6), 0))
        for title, fn in (
            ("上移", lambda: self.move(-1)),
            ("下移", lambda: self.move(1)),
            ("移除", self.remove),
        ):
            compact(bar, title, fn).pack(side="left", padx=(0, px(5)))
        compact(bar, "替换选中项", lambda: self.add(True), "secondary").pack(
            side="right"
        )
        self.detail = label(
            box, "", 9, MUTED, wraplength=px(395), justify="left", height=2
        )
        self.detail.pack(side="bottom", fill="x")
        holder = frame(box)
        holder.pack(fill="both", expand=True)
        cols = (
            [("顺位", 45), ("适用", 79), ("触发卡", 126), ("战斗轴", 120)]
            if rules
            else [("顺位", 45), ("类型", 80), ("连续场数", 80), ("战斗轴", 130)]
        )
        self.tree = tree = ttk.Treeview(
            holder,
            show="headings",
            columns=[c for c, _ in cols],
            height=4,
            selectmode="browse",
        )
        for name, width in cols:
            tree.heading(name, text=name, anchor="w")
            tree.column(
                name,
                width=px(width),
                minwidth=px(35),
                stretch=name == "战斗轴",
                anchor="w",
            )
        scroll = ttk.Scrollbar(holder, command=tree.yview)
        scroll.pack(side="right", fill="y")
        tree.config(yscrollcommand=scroll.set)
        tree.pack(fill="both", expand=True)
        tree.bind("<<TreeviewSelect>>", self.inspect)
        tree.bind("<Delete>", lambda e: self.remove())
        self.render()

    def filter_cards(self, *_):
        self.cards = search(self.query.get())
        self.card["values"] = [f"#{c.number:03} · {c.effect}" for c in self.cards]
        if self.cards:
            self.card.current(0)
        else:
            self.card.set("无匹配卡片")

    def reload(self):
        key = self.keys[self.kind.current()]
        self.group = "rules" if self.rules else key
        self.scope = key if self.rules else ("boss" if key == "boss" else "mob")
        self.records = axis_store.available(self.scope, dual=False)
        before = self.axes.get()
        names = [axis_store.record_name(r, self.scope) for r in self.records]
        self.axes["values"] = names
        self.axes.set(
            before
            if before in names
            else names[0]
            if names
            else "请先在" + SPIRAL_BATTLES[self.scope] + "页保存轴"
        )

    def selected(self):
        sel = self.tree.selection()
        return self.rows.get(sel[0]) if sel else None

    def inspect(self, event=None):
        where = self.selected()
        if not where:
            return
        group, i = where
        row = getattr(self.order.plan, group)[i]
        info = row["axis"]["name"]
        if self.rules:
            c = catalog().get(row["card"])
            info = (c.effect if c else "已失效") + " → " + info
        else:
            info += f" · 连续 {row['count']} 场 · 每场从第 1 行开始"
        self.detail.config(text=info)

    def render(self, select=None):
        self.rows = {}
        self.tree.delete(*self.tree.get_children())
        for group in ["rules"] if self.rules else GROUPS:
            for i, row in enumerate(getattr(self.order.plan, group)):
                item = f"{group}-{i}"
                self.rows[item] = (group, i)
                if self.rules:
                    c = catalog().get(row["card"])
                    desc = f"#{c.number:03} {c.effect}" if c else "已失效"
                    name = SPIRAL_BATTLES[row["kind"]]
                else:
                    name = GROUPS[group]
                    desc = f"× {row['count']}"
                self.tree.insert(
                    "", "end", iid=item, values=(i + 1, name, desc, row["axis"]["name"])
                )
                if select == (group, i):
                    self.tree.selection_set(item)
                    self.tree.see(item)
        plan = self.order.plan
        self.total.config(
            text=f"{len(plan.rules)} 条"
            if self.rules
            else " · ".join(f"{title} {plan.count(k)}" for k, title in GROUPS.items())
        )
        self.detail.config(
            text="选中后可调整顺位，或用上方设置替换。"
            if self.rules
            else "道中按启动轴、循环轴依次执行。空档使用默认轴，未设则 AUTO。"
        )

    def add(self, replace=False):
        target = self.selected()
        if replace and (not target or target[0] != self.group):
            return messagebox.showinfo("战斗顺序", "请选中一条同类型的记录。")
        try:
            index = self.axes.current()
            if index < 0:
                raise ValueError(
                    "请先在「"
                    + SPIRAL_BATTLES[self.scope]
                    + "」页保存并选择可用的战斗轴。"
                )
            doc = load_record(self.records[index])
            if doc.get("dual"):
                raise ValueError("请将双体战斗轴放在双体 BOSS 专用栏")
            axis_store.executable(doc, self.order.app.data["skills"])
            row = {"axis": doc}
            if self.rules:
                if self.card.current() < 0:
                    raise ValueError("请选择要匹配的增益卡")
                row.update(card=self.cards[self.card.current()].id, kind=self.scope)
            else:
                count = self.count.get().strip()
                if not count.isdecimal() or not 1 <= int(count) <= 9999:
                    raise ValueError("连续场数应为 1 至 9999 之间的整数")
                row["count"] = int(count)
        except (ValueError, KeyError, TypeError, OSError) as e:
            return messagebox.showwarning("无法添加战斗轴", str(e))
        rows = getattr(self.order.plan, self.group)
        if replace:
            pos = target[1]
            rows[pos] = row
        else:
            pos = len(rows)
            rows.append(row)
        self.order.enabled.set(True)
        self.render((self.group, pos))
        self.order.change(activate_mob=self.scope == "mob")

    def move(self, delta):
        target = self.selected()
        if target:
            group, i = target
            rows = getattr(self.order.plan, group)
            if 0 <= i + delta < len(rows):
                rows.insert(i + delta, rows.pop(i))
                self.render((group, i + delta))
                self.order.change()

    def remove(self):
        target = self.selected()
        if target:
            group, i = target
            rows = getattr(self.order.plan, group)
            rows.pop(i)
            self.render((group, min(i, len(rows) - 1)))
            if not any(getattr(self.order.plan, key) for key in (*GROUPS, "rules")):
                self.order.enabled.set(False)
            self.order.change()


class OrderEditor:
    def __init__(self, parent, app):
        self.app = app
        self.plan = deepcopy(app.cfg.spiral_order)
        self.enabled = tk.BooleanVar(value=self.plan.enabled)
        toolbar = frame(parent)
        toolbar.pack(fill="x", pady=(0, px(2)))
        self.toggle = Checkbutton(
            toolbar,
            text="启用战斗顺序与切轴",
            variable=self.enabled,
            command=lambda: self.change(activate_mob=True),
            font=font(10, True),
            bg=CARD,
            fg=TEXT,
            selectcolor=CARD,
            activebackground=CARD,
            activeforeground=TEAL,
        )
        self.toggle.pack(side="left")
        self.special_button = compact(
            toolbar, "专用战斗轴…", self.open_special, "secondary"
        )
        self.special_button.pack(side="right")
        self.special_summary = label(toolbar, "", 9, MUTED)
        self.special_summary.pack(side="left", fill="x", expand=True, padx=px(14))
        self.build_special_window()
        self.update_special_summary()
        panes = frame(parent)
        panes.pack(fill="both", expand=True)
        panes.rowconfigure(0, weight=1)
        for i in (0, 1):
            panes.columnconfigure(i, uniform="panes", weight=1)
        self.sequence = QueuePane(panes, self, False)
        self.rules = QueuePane(panes, self, True)

    def build_special_window(self):
        win = self.window = tk.Toplevel(self.app.root)
        win.wallpaper = False
        win.title("梦幻螺旋 · 专用战斗轴")
        win.transient(self.app.root)
        win.minsize(px(800), px(420))
        win.geometry(f"{px(900)}x{px(480)}")
        win.protocol("WM_DELETE_WINDOW", win.withdraw)
        win.bind("<Escape>", lambda _: win.withdraw())
        body = frame(win, CARD, padx=px(20), pady=px(16))
        body.pack(fill="both", expand=True)
        head = frame(body)
        head.pack(fill="x")
        label(head, "专用战斗轴", 14, bold=True).pack(side="left")
        compact(head, "关闭", win.withdraw, "secondary").pack(side="right")
        label(
            body,
            "这里的轴用于覆盖常规轮换，不占 BOSS 轮换场次。未指定时继续使用"
            "主界面「每场战斗顺序 → BOSS 轴」或对应的默认战斗方式。",
            9,
            MUTED,
            justify="left",
            wraplength=px(900),
        ).pack(fill="x", pady=(px(6), px(14)))
        label(body, "通用专用轴", 11, TEAL, True).pack(fill="x")
        label(
            body,
            "双体 BOSS 和黄金跳虫未命中按 BOSS 覆盖时使用；留空则沿用原设置。",
            9,
            MUTED,
        ).pack(fill="x", pady=(px(2), px(6)))
        special_row = frame(body)
        special_row.pack(fill="x")
        self.special_boxes = {}
        for key, title in (("dual", "双体 BOSS"), ("gold", "黄金跳虫")):
            label(special_row, title, 10, TEAL, True).pack(side="left", padx=px(7))
            box = self.special_boxes[key] = combo(special_row, width=19)
            box.pack(side="left", fill="x", expand=True)
            box.configure(postcommand=lambda k=key: self.refresh_special(k))
            box.bind("<<ComboboxSelected>>", lambda e, k=key: self.choose_special(k))
            self.refresh_special(key)
        self.special_hint = label(
            body, "", 9, MUTED, justify="left", wraplength=px(850)
        )
        self.special_hint.pack(fill="x", pady=(px(4), 0))
        self.update_special_hints()
        advanced = frame(body)
        advanced.pack(fill="x", pady=(px(16), 0))
        self.boss_advanced = tk.BooleanVar(value=self.plan.boss_advanced)
        Checkbutton(
            advanced,
            text="启用按 BOSS 自定义轴（优先）",
            variable=self.boss_advanced,
            command=self.toggle_boss_advanced,
            font=font(9, True),
            bg=CARD,
            fg=TEAL,
            selectcolor=CARD,
            activebackground=CARD,
            activeforeground=TEAL,
        ).pack(anchor="w", pady=(px(5), 0))
        label(
            advanced,
            "识别到对应 BOSS 时优先于通用专用轴和常规轮换；选择「沿用默认」即不覆盖。",
            9,
            MUTED,
        ).pack(fill="x", pady=(px(3), px(5)))
        self.boss_panel = frame(advanced, CARD)
        self.boss_panel.columnconfigure(0, uniform="boss", weight=1)
        self.boss_panel.columnconfigure(1, uniform="boss", weight=1)
        self.boss_boxes = {}
        for index, (key, spec) in enumerate(BOSSES.items()):
            cell = frame(self.boss_panel, CARD)
            cell.grid(
                row=index // 2, column=index % 2, sticky="ew",
                padx=(0, px(8)) if index % 2 == 0 else (px(4), 0), pady=px(2),
            )
            cell.columnconfigure(1, weight=1)
            title = spec["name"] + (" · 双体" if spec["dual"] else "")
            label(cell, title, 9, TEAL, True).pack(side="left", padx=(0, px(4)))
            box = self.boss_boxes[key] = combo(cell, width=16)
            box.pack(side="left", fill="x", expand=True)
            box.configure(postcommand=lambda k=key: self.refresh_boss(k))
            box.bind("<<ComboboxSelected>>", lambda e, k=key: self.choose_boss(k))
            self.refresh_boss(key)
        self.update_boss_panel()
        foot = frame(body)
        foot.pack(side="bottom", fill="x", pady=(px(10), 0))
        label(
            foot,
            "修改写入当前草稿；返回主界面后点击「保存配置」生效。",
            9,
            MUTED,
        ).pack(side="left")
        compact(foot, "完成", win.withdraw, "primary").pack(side="right")
        win.withdraw()

    def open_special(self):
        self.refresh_special_controls()
        self.window.deiconify()
        self.window.lift()

    def refresh_special_controls(self):
        for key in self.special_boxes:
            self.refresh_special(key)
        for key in self.boss_boxes:
            self.refresh_boss(key)
        self.update_boss_panel()

    def update_special_summary(self):
        plan = self.plan
        parts = []
        if plan.special:
            parts.append(f"通用专用轴 {len(plan.special)} 个")
        if plan.boss_advanced:
            parts.append(
                f"BOSS 覆盖 {len(plan.boss_axes)} 个生效"
                if plan.boss_axes
                else "BOSS 覆盖已开启"
            )
        elif plan.boss_axes:
            parts.append(f"BOSS 覆盖 {len(plan.boss_axes)} 个已暂停")
        self.special_summary.config(
            text="专用轴：" + (" · ".join(parts) if parts else "全部沿用常规轮换")
        )

    def update_special_hints(self):
        hints = []
        if len(self.special_boxes["dual"].docs) <= 1:
            count = len(axis_store.available("boss", dual=False))
            if count:
                hints.append(
                    f"双体 BOSS 暂无可选轴：现有 {count} 条可用 BOSS 轴均未勾选「双体」，"
                    "普通单体轴不会出现在这里。请到「关底 BOSS」页编辑并勾选"
                    "「双体 · 左 1 / 右 2」后保存。"
                )
            else:
                hints.append(
                    "双体 BOSS 暂无可选轴：请到「关底 BOSS」页新建或编辑轴，"
                    "勾选「双体 · 左 1 / 右 2」后保存。"
                )
        if len(self.special_boxes["gold"].docs) <= 1:
            hints.append("黄金跳虫暂无可选轴：请到「道中小怪」页保存战斗轴。")
        self.special_hint.config(text="\n".join(hints))

    def refresh_special(self, key):
        box = self.special_boxes[key]
        scope = "boss" if key == "dual" else "mob"
        current = self.plan.special.get(key)
        fallback = "沿用 BOSS 设置" if key == "dual" else "沿用小怪设置"
        choices, docs = [fallback], [None]
        selected = 0
        for record in axis_store.available(scope, dual=key == "dual"):
            try:
                doc = load_record(record)
            except (OSError, KeyError, ValueError, TypeError):
                continue
            if not selected and axis_store.same_revision(doc, current, self.app.data["skills"]):
                selected = len(docs)
            docs.append(doc)
            choices.append(axis_store.record_name(record, scope))
        if current and not selected:
            docs.insert(1, current)
            choices.insert(1, current["name"] + "（已保存副本）")
            selected = 1
        box.docs = docs
        box["values"] = choices
        box.current(selected)
        if hasattr(self, "special_summary"):
            self.update_special_summary()
        if hasattr(self, "special_hint"):
            self.update_special_hints()

    def choose_special(self, key):
        box = self.special_boxes[key]
        if self.app.control or self.app.confirming or box.current() < 0:
            return self.refresh_special(key)
        doc = box.docs[box.current()]
        try:
            if doc:
                axis_store.executable(doc, self.app.data["skills"])
                self.plan.special[key] = deepcopy(doc)
            else:
                self.plan.special.pop(key, None)
        except (KeyError, TypeError, ValueError) as exc:
            messagebox.showwarning("专用战斗轴", str(exc), parent=box)
            self.refresh_special(key)
        self.update_special_summary()
        self.app.update_summary()

    def toggle_boss_advanced(self):
        self.plan.boss_advanced = self.boss_advanced.get()
        self.update_boss_panel()
        self.update_special_summary()
        self.app.update_summary()

    def update_boss_panel(self):
        if self.plan.boss_advanced:
            if not self.boss_panel.winfo_manager():
                self.boss_panel.pack(fill="x", pady=(px(4), 0))
        else:
            self.boss_panel.pack_forget()

    def refresh_boss(self, key):
        box = self.boss_boxes[key]
        spec = BOSSES[key]
        current = self.plan.boss_axes.get(key)
        choices, docs = ["沿用默认"], [None]
        selected = 0
        for record in axis_store.available("boss", dual=spec["dual"]):
            try:
                doc = load_record(record)
            except (OSError, KeyError, ValueError, TypeError):
                continue
            if not selected and axis_store.same_revision(
                doc, current, self.app.data["skills"]
            ):
                selected = len(docs)
            docs.append(doc)
            choices.append(axis_store.record_name(record, "boss"))
        if current and not selected:
            docs.insert(1, current)
            choices.insert(1, current["name"] + "（已保存副本）")
            selected = 1
        box.docs = docs
        box["values"] = choices
        box.current(selected)

    def choose_boss(self, key):
        box = self.boss_boxes[key]
        if self.app.control or self.app.confirming or box.current() < 0:
            return self.refresh_boss(key)
        spec = BOSSES[key]
        doc = box.docs[box.current()]
        try:
            if doc:
                if bool(doc.get("dual")) != spec["dual"]:
                    raise ValueError("该 BOSS 的战斗轴类型不匹配")
                axis_store.executable(doc, self.app.data["skills"])
                self.plan.boss_axes[key] = deepcopy(doc)
            else:
                self.plan.boss_axes.pop(key, None)
        except (KeyError, TypeError, ValueError) as exc:
            messagebox.showwarning("BOSS 专用战斗轴", str(exc), parent=box)
            self.refresh_boss(key)
        self.update_special_summary()
        self.app.update_summary()

    def change(self, activate_mob=False):
        self.plan.enabled = self.enabled.get()
        mob = self.app.combat.pickers["mob"].profile
        if self.plan.enabled and self.plan.has_mob and activate_mob:
            mob.strategy = "战斗轴"
        elif not (self.plan.enabled and self.plan.has_mob) and not mob.axis_doc:
            mob.strategy = "AUTO"
        self.app.update_summary()

    def show(self):
        self.refresh_special_controls()
        self.update_special_summary()
        self.sequence.reload()
        self.rules.reload()
