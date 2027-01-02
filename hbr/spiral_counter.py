"""自定义路线的场次显示。只消费循环任务已确认的进度，在主线程更新。"""

import tkinter as tk
from tkinter import ttk

from .ui_kit import CARD, MUTED, PALE, TEAL, button, frame, label, px, table


def battle_row(index, leg, done):
    def count(value, target):
        return f"{value} / {target}" if target else "—"

    before = min(done, leg.before)
    boss = int(leg.boss and done > leg.before)
    after = done - before - boss
    return (
        f"第 {index + 1} 局",
        count(before, leg.before),
        count(boss, int(leg.boss)),
        count(after, leg.after),
        count(done, leg.total),
    )


class RouteCounter:
    def __init__(self, root):
        self.root = root
        self.window = None
        self.legs = ()
        self.running = False

    def start(self, legs):
        self.legs = tuple(legs)
        self.counts = [0] * len(legs)
        self.settled = 0
        self.running = True
        self.show()
        self.rows.delete(*self.rows.get_children())
        for i, leg in enumerate(self.legs):
            self.rows.insert("", "end", iid=str(i), values=battle_row(i, leg, 0))
        self.set_paused(False)
        self.update(0, 0)

    def update(self, settled, battles):
        # 每次收到的是本局累计值。结算后的 0 属于下一局，保留上一局实际场次。
        self.settled = settled
        if settled < len(self.legs):
            self.counts[settled] = battles
            self.rows.item(str(settled), values=battle_row(settled, self.legs[settled], battles))
        i = min(settled, len(self.legs) - 1)
        done, total = self.counts[i], self.legs[i].total
        self.current.config(text=f"第 {i + 1} 局   {done} / {total} 战")
        self.bar.config(maximum=total, value=done)
        self.summary.config(text=f"累计 {sum(self.counts)} 战    ·    已结算 {settled} / {len(self.legs)} 局")
        self.rows.selection_set(str(i))
        self.rows.see(str(i))

    def set_paused(self, paused):
        self.state.config(text="已暂停" if paused else "自动记战中")

    def finish(self):
        self.running = False
        self.state.config(text="路线已完成" if self.settled == len(self.legs) else "已停止")

    def show(self):
        if self.window is not None:
            self.window.deiconify()
            self.window.lift()
            return
        top = self.window = tk.Toplevel(self.root)
        top.wallpaper = False
        top.title("梦幻螺旋 · 自定义路线自动记战")
        # 不强制置顶，避免遮挡前台模式的游戏画面。隐藏不影响计数。
        top.protocol("WM_DELETE_WINDOW", top.withdraw)
        top.bind("<Escape>", lambda _: top.withdraw())
        top.minsize(px(400), px(250))
        body = frame(top, CARD, padx=px(12), pady=px(12))
        body.pack(fill="both", expand=True)
        head = frame(body, PALE, padx=px(12), pady=px(10))
        head.pack(fill="x", pady=(0, px(10)))
        line = frame(head, PALE)
        line.pack(fill="x")
        self.current = label(line, "", 14, TEAL, True)
        self.current.pack(side="left")
        self.state = label(line, "", 10, TEAL, True)
        self.state.pack(side="right")
        self.bar = ttk.Progressbar(head, mode="determinate")
        self.bar.pack(fill="x", pady=px(7))
        self.summary = label(head, "", 10)
        self.summary.pack(fill="x")
        foot = frame(body)
        foot.pack(side="bottom", fill="x", pady=(px(10), 0))
        label(foot, "按实际战斗计数，隐藏窗口不影响运行。", 9, MUTED).pack(side="left")
        button(foot, "隐藏窗口", top.withdraw, "secondary").pack(side="right")
        self.rows = table(body, (
            ("局次", 75), ("前段小怪", 90), ("BOSS", 70), ("后段小怪", 90), ("合计", 85),
        ), height=5)
