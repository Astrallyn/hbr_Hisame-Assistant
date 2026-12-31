"""梦幻螺旋路线编辑器。修改只影响草稿，保存后下一次启动生效。"""

import tkinter as tk
from tkinter import messagebox, ttk

from .appearance import Checkbutton
from .axis_ui import compact
from .settings import SPIRAL_MULTIPLIERS
from .spiral_route import Leg, Route
from .ui_kit import CARD, MUTED, TEAL, button, font, frame, label, px, table


def toggle(parent, title, value):
    var = tk.BooleanVar(parent, value=value)
    widget = Checkbutton(
        parent,
        variable=var,
        text=title,
        font=font(10, True),
        bg=CARD,
        fg=TEAL,
        activebackground=CARD,
        activeforeground=TEAL,
        selectcolor=CARD,
        cursor="hand2",
        highlightthickness=0,
    )
    widget.pack(side="left")
    return var, widget


def number(parent, start, end, value):
    widget = ttk.Spinbox(parent, from_=start, to=end, width=5, font=font())
    widget.set(str(value))
    widget.pack(side="left", padx=px(6))
    return widget


class RouteEditor:
    def __init__(self, page):
        self.page = page
        route = page.route
        self.legs = list(route.legs) or [Leg()]
        win = self.win = tk.Toplevel(page.app.root)
        win.wallpaper = False
        win.title("梦幻螺旋 · 路线编辑")
        win.transient(page.app.root)
        win.minsize(px(740), px(455))
        win.geometry(f"{px(780)}x{px(510)}")
        win.bind("<Escape>", lambda _: win.destroy())
        body = frame(win, CARD, padx=px(20), pady=px(16))
        body.pack(fill="both", expand=True)
        head = self.line(body)
        label(head, "路线编辑", 14, bold=True).pack(side="left", padx=(0, px(20)))
        self.enabled, _ = toggle(head, "启用自定义路线", route.enabled)
        label(head, "　自定义列表从第一局开始，跑完最后一局即停止。", 9, MUTED).pack(
            side="left"
        )
        normal = self.line(body)
        label(normal, "常规路线", 10, TEAL, True).pack(side="left", padx=(0, px(16)))
        label(normal, "每局战斗数（含 BOSS）", 10).pack(side="left")
        self.battles = number(normal, 1, 99, route.battles)
        label(normal, "　循环局数", 10).pack(side="left")
        self.repeat = number(normal, 1, 9999, route.repeats)
        self.infinite, self.infinite_button = toggle(normal, "无限循环", route.infinite)
        self.enabled.trace_add("write", self.update_controls)
        self.infinite.trace_add("write", self.update_controls)
        label(
            body,
            "自定义路线从 51F 出击。每局使用自己的倍率，沿用道中设置和战斗编排。",
            9,
            MUTED,
        ).pack(fill="x")
        footer = self.line(body, "bottom")
        self.note = label(footer, "", 10, TEAL, True)
        self.note.pack(side="left")
        button(footer, "保存路线", self.save, "primary").pack(side="right")
        button(footer, "取消", win.destroy).pack(side="right", padx=px(8))
        actions = self.line(body, "bottom")
        for title, action in (
            ("新增一局", self.add),
            ("复制", self.copy),
            ("上移", lambda: self.move(-1)),
            ("下移", lambda: self.move(1)),
            ("删除", self.remove),
        ):
            compact(actions, title, action).pack(side="left", padx=(0, px(6)))
        compact(actions, "更新选中局", self.replace, "secondary").pack(side="right")
        line = self.line(body, "bottom")
        label(line, "BOSS 前小怪", 10).pack(side="left")
        self.before = number(line, 0, 99, 15)
        self.boss, _ = toggle(line, "打 BOSS", True)
        label(line, "　BOSS 后小怪", 10).pack(side="left")
        self.after = number(line, 0, 98, 4)
        self.boss.trace_add("write", self.update_controls)
        label(line, "　奖励倍率", 10).pack(side="left")
        self.mult = ttk.Combobox(
            line, values=SPIRAL_MULTIPLIERS, state="readonly", width=6, font=font()
        )
        self.mult.pack(side="left", padx=px(6))
        self.tree = table(
            body, [("局次", 70), ("战斗顺序", 356), ("总场数", 90), ("倍率", 80)]
        )
        self.tree.bind("<<TreeviewSelect>>", self.choose)
        self.render(0)
        win.grab_set()

    @staticmethod
    def line(body, side="top"):
        line = frame(body)
        line.pack(side=side, fill="x", pady=px(7))
        return line

    def update_controls(self, *_):
        regular = "disabled" if self.enabled.get() else "normal"
        self.battles.configure(state=regular)
        self.repeat.configure(state="disabled" if self.infinite.get() else regular)
        self.infinite_button.configure(state=regular)
        self.after.configure(state="normal" if self.boss.get() else "disabled")
        if not self.boss.get():
            self.after.set("0")

    def choose(self, event=None):
        selection = self.tree.selection()
        if not selection:
            return
        self.index = int(selection[0])
        leg = self.legs[self.index]
        self.before.set(leg.before)
        self.boss.set(leg.boss)
        self.after.set(leg.after)
        self.mult.set(leg.multiplier)
        self.update_controls()

    def render(self, index):
        self.tree.delete(*self.tree.get_children())
        for i, leg in enumerate(self.legs):
            self.tree.insert(
                "",
                "end",
                iid=str(i),
                values=(
                    f"局 {i + 1}",
                    leg.path(),
                    leg.total,
                    f"×{leg.multiplier}",
                ),
            )
        self.tree.selection_set(str(index))
        self.tree.see(str(index))
        self.choose()
        self.note.config(
            text=f"自定义列表 {len(self.legs)} 局 · 共 {sum(leg.total for leg in self.legs)} 场战斗"
        )

    def read(self):
        try:
            leg = Leg(
                int(self.before.get()),
                self.boss.get(),
                int(self.after.get()) if self.boss.get() else 0,
                self.mult.get(),
            )
        except ValueError:
            raise ValueError("请填写整数场数") from None
        leg.validate()
        return leg

    def apply_edit(self, append=False):
        try:
            leg = self.read()
        except ValueError as exc:
            messagebox.showerror("路线编辑", str(exc), parent=self.win)
            return False
        if append:
            self.legs.append(leg)
        else:
            self.legs[self.index] = leg
        self.enabled.set(True)
        self.render(len(self.legs) - 1 if append else self.index)
        return True

    def add(self):
        self.apply_edit(True)

    def replace(self):
        self.apply_edit()

    def copy(self):
        self.legs.insert(self.index + 1, self.legs[self.index])
        self.enabled.set(True)
        self.render(self.index + 1)

    def move(self, delta):
        i, j = self.index, self.index + delta
        if 0 <= j < len(self.legs):
            self.legs[i], self.legs[j] = self.legs[j], self.legs[i]
            self.render(j)

    def remove(self):
        if len(self.legs) == 1:
            return messagebox.showinfo(
                "路线编辑",
                "请保留一局。可取消勾选「启用自定义路线」恢复常规跑图。",
                parent=self.win,
            )
        self.legs.pop(self.index)
        self.render(min(self.index, len(self.legs) - 1))

    def save(self):
        try:
            if self.enabled.get():
                self.legs[self.index] = self.read()
            times = self.repeat.get().strip()
            battles = self.battles.get().strip()
            if (
                not self.enabled.get()
                and not self.infinite.get()
                and not times.isdecimal()
            ):
                raise ValueError("请填写循环局数")
            if not self.enabled.get() and not battles.isdecimal():
                raise ValueError("请填写每局战斗数")
            repeat = int(times) if times.isdecimal() else self.page.route.repeats
            count = int(battles) if battles.isdecimal() else self.page.route.battles
            if self.enabled.get() or self.infinite.get():
                repeat = self.page.route.repeats
            if self.enabled.get():
                count = self.page.route.battles
            route = Route(
                self.enabled.get(), repeat, self.infinite.get(), list(self.legs), count
            )
            route.validate()
        except ValueError as exc:
            return messagebox.showerror("路线编辑", str(exc), parent=self.win)
        if self.page.app.control:
            return
        previous = self.page.route
        self.page.set_route(route)
        if not self.page.app.save():
            self.page.set_route(previous)
            return
        self.page.app.update_summary()
        self.win.destroy()
