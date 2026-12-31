"""非模态编队窗口。关窗后后台上报的记录仍由主线程保存。"""

import tkinter as tk
from tkinter import ttk

from .appearance import Text
from .spiral_team import SpiralTeam, abilities
from .spiral_rewards import Journal, scan_team
from .ui_kit import CARD, MUTED, TEAL, TEXT, button, font, frame, label, px


class TeamPanel:
    def __init__(self, parent, app):
        self.app = app
        self.team = None
        self.window = None
        self.scanning = False
        self.launch = button(parent, "编队与潜能 · 未扫描", self.open, "secondary")

    def open(self):
        if self.window and self.window.winfo_exists():
            self.window.deiconify()
            self.window.lift()
            return
        win = self.window = tk.Toplevel(self.app.root)
        win.wallpaper = False
        win.title("梦幻螺旋 · 编队与潜能特性")
        win.transient(self.app.root)
        win.minsize(px(640), px(470))
        win.geometry(f"{px(760)}x{px(520)}")
        win.bind("<Escape>", lambda _: win.destroy())
        body = frame(win, CARD, padx=px(18), pady=px(14))
        body.pack(fill="both", expand=True)
        bar = frame(body)
        bar.pack(fill="x")
        label(bar, "角色编队", 14, bold=True).pack(side="left")
        self.scan_button = button(bar, "扫描编队", self.scan, "primary")
        self.scan_button.pack(side="right")
        self.note = label(body, "", 10, MUTED)
        self.note.pack(fill="x", pady=px(7))
        self.rows = ttk.Treeview(
            body,
            columns=("slot", "name", "traits"),
            show="headings",
            height=6,
            selectmode="browse",
        )
        for key, title, width in (
            ("slot", "位置", 55),
            ("name", "角色", 155),
            ("traits", "已获得的潜能特性", 330),
        ):
            self.rows.heading(key, text=title, anchor="w")
            self.rows.column(key, width=px(width), stretch=key == "traits", anchor="w")
        self.rows.pack(fill="x")
        for slot in range(1, 7):
            self.rows.insert("", "end", iid=str(slot))
        self.rows.selection_set("1")
        self.rows.bind("<<TreeviewSelect>>", lambda _: self.details())
        self.caption = label(body, "", 11, TEAL, True)
        self.caption.pack(fill="x", pady=px(8))
        box = frame(body)
        box.pack(fill="both", expand=True)
        self.text = Text(
            box,
            wrap="char",
            font=font(),
            height=4,
            width=30,
            bg=CARD,
            fg=TEXT,
            bd=0,
            spacing3=px(5),
            state="disabled",
        )
        scroll = ttk.Scrollbar(box, command=self.text.yview)
        scroll.pack(side="right", fill="y")
        self.text.configure(yscrollcommand=scroll.set)
        self.text.pack(fill="both", expand=True)
        self.refresh()

    def scan(self):
        app = self.app
        if app.control or app.busy or app.confirming:
            return self.note.config(text="当前任务结束后可重新扫描。")
        scanner = app.hooks.spiral_scan_team or scan_team
        title = app.vars["title"].get().strip()
        if not title:
            return self.note.config(text="请先在任务控制中选择游戏窗口。")
        app.busy = self.scanning = True
        self.refresh()
        self.note.config(text="正在扫描六位角色…")

        def done(team):
            app.busy = self.scanning = False
            if not self.team or self.team.title != team.title or set(self.team.members) != set(team.members):
                self.team = team
            self.refresh()
            app.log("梦幻螺旋 · 已扫描编队 · " + "、".join(team.members))

        def failed(message):
            app.busy = self.scanning = False
            self.refresh()
            app.fail(message)

        app.background(lambda: SpiralTeam(title, scanner(title)), done, failed)

    def journal(self, title, fresh=True):
        # 迷宫内换位不改变初始槽位，同一组队员跨局沿用记录。
        members = () if fresh or not self.team or self.team.title != title else self.team.members
        first = fresh

        def receive(event):
            nonlocal first
            kind, data = event
            if kind == "team":
                if first or not self.team or self.team.members != data:
                    self.team = SpiralTeam(title, data)
                first = False
                self.refresh()
            elif self.team:
                index, slot, aid, duplicate = data
                if duplicate:
                    self.team.repeats.append((index, slot, aid))
                    self.app.log(
                        f"第 {index} 轮 · {self.team.members[slot-1]} · "
                        f"{abilities()[aid]['name']}（重复获得）"
                    )
                    self.refresh()
                else:
                    self.receive((index, [(slot, aid)]))

        return Journal(members, lambda event: self.app.jobs.put((receive, event)))

    def begin(self, title):
        if self.team and self.team.title == title:
            self.team = SpiralTeam(title, self.team.members)
        else:
            self.team = None
        self.refresh()
        return self.team.members if self.team else ()

    def receive(self, batch):
        index, pairs = batch
        if not self.team:
            return
        for _, slot, aid in self.team.record(index, pairs):
            row = abilities()[aid]
            self.app.log(
                f"第 {index} 轮 · {self.team.members[slot - 1]} · {row['rank']} {row['name']}"
            )
        self.refresh()

    def refresh(self):
        status = f"{len(self.team.gains)+len(self.team.repeats)} 项" if self.team else "未扫描"
        self.launch.config(text="编队与潜能 · " + status)
        if not self.window or not self.window.winfo_exists():
            return
        self.scan_button.configure(
            state="disabled" if self.app.control or self.scanning else "normal"
        )
        self.note.config(
            text="进入迷宫后自动扫描下方头像，也可手动扫描。选择角色查看每轮记录，普通潜能重复不计。"
        )
        for slot in range(1, 7):
            name, traits = "待扫描", "—"
            if self.team:
                name = self.team.members[slot - 1]
                names = dict.fromkeys(
                    row["name"] for _, row in self.team.by_member(slot)
                )
                traits = "、".join(names) or "暂无记录"
            self.rows.item(str(slot), values=(slot, name, traits))
        self.details()

    def details(self):
        selected = self.rows.selection()
        if not selected:
            return
        slot = int(selected[0])
        name = self.team.members[slot - 1] if self.team else f"{slot} 号位"
        self.caption.config(text=f"{name} · 获得记录")
        lines = []
        if self.team:
            for index, row in self.team.by_member(slot):
                lines.append(
                    f"第 {index} 轮   {row['rank']} · {row['name']}   {row['effect_cn']}"
                )
        self.text.config(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert(
            "end", "\n".join(lines) or ("暂无记录" if self.team else "等待扫描角色编队")
        )
        self.text.config(state="disabled")
        self.text.see("end")
