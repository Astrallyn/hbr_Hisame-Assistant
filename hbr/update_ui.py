"""非阻塞更新公告。任务运行时只改变按钮，不打断游戏。"""

import logging
import os
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox
import webbrowser

from . import APP_NAME, APP_VERSION, RELEASE_REPO
from .appearance import Text
from .catalog import read_json, write_json
from .ui_kit import CARD, MUTED, TEAL, TEXT, button, font, frame, label, px
from .updates import latest

CHECK_MS = 2 * 60 * 60 * 1000


class UpdateCenter:
    def __init__(self, app, parent):
        self.app = app
        self.root = app.root
        self.running = self.manual = False
        self.current = self.pending = self.window = None
        self.state = (
            Path(os.getenv("LOCALAPPDATA") or Path.home())
            / "HisameAssistant"
            / "notices.json"
        )
        try:
            self.seen = read_json(self.state).get(RELEASE_REPO)
        except (OSError, ValueError, AttributeError):
            self.seen = None
        self.check_button = button(
            parent, "检查更新", lambda: self.check(True), "secondary"
        )
        self.check_button.pack(side="left", padx=px(15))
        self.badge = button(parent, "", self.view, "primary")
        self.timer = self.root.after(4000, self.poll)
        self.retry = None
        self.root.bind("<Destroy>", self.close, add="+")

    def close(self, event):
        if event.widget is self.root:
            for job in (self.timer, self.retry):
                if job:
                    self.root.after_cancel(job)

    def poll(self):
        self.timer = self.root.after(CHECK_MS, self.poll)
        if RELEASE_REPO and not self.running:
            self.check(False)

    def check(self, manual):
        self.manual |= manual
        if self.running:
            return
        self.running = True
        self.check_button.config(text="正在检查…", state="disabled")

        def fetch():
            try:
                return latest(RELEASE_REPO)
            except ValueError as exc:
                return str(exc)

        self.app.background(fetch, self.result, self.error)

    def reset(self):
        manual = self.manual
        self.running = self.manual = False
        self.check_button.config(text="检查更新", state="normal")
        return manual

    def error(self, reason):
        if self.reset():
            messagebox.showwarning("检查更新", reason, parent=self.root)

    def result(self, release):
        if isinstance(release, str):
            self.error(release)
            return
        manual = self.reset()
        self.current = release
        self.pending = None
        if release.newer:
            self.badge.config(text=f"新版本 {release.tag}")
            self.badge.pack(side="left")
            if self.seen != release.tag and not manual:
                self.app.log(
                    f"发现新版本 {release.tag} · {release.title}，可点击顶部新版本按钮查看公告。"
                )
                self.pending = release
                self.announce()
        else:
            self.badge.pack_forget()
        if manual:
            self.view()

    def announce(self):
        if self.retry:
            self.root.after_cancel(self.retry)
            self.retry = None
        if not self.pending:
            return
        try:
            focus = self.root.focus_get()
        except (tk.TclError, KeyError):
            focus = None
        if (
            self.app.control
            or self.app.busy
            or self.app.confirming
            or self.root.grab_current()
            or self.root.state() in ("iconic", "withdrawn")
            or not focus
            or focus.winfo_toplevel() is not self.root
        ):
            self.retry = self.root.after(5000, self.announce)
            return
        self.view()

    def view(self):
        release = self.current
        if release is None:
            return
        self.pending = None
        if self.window and self.window.winfo_exists():
            self.window.destroy()
        win = self.window = tk.Toplevel(self.root)
        win.title(f"{APP_NAME} · 更新公告")
        win.wallpaper = False
        win.transient(self.root)
        win.geometry(f"{px(620)}x{px(455)}")
        win.minsize(px(480), px(330))
        win.bind("<Escape>", lambda _: win.destroy())
        panel = frame(win, CARD, padx=px(22), pady=px(18))
        panel.pack(fill="both", expand=True)
        title = f"发现新版本 {release.tag}" if release.newer else "当前已是最新版本"
        label(panel, title, 16, TEAL, True).pack(fill="x")
        label(
            panel,
            f"当前 v{APP_VERSION}   ·   GitHub {release.tag}   ·   {release.date}",
            10,
            MUTED,
        ).pack(fill="x", pady=px(6))
        label(
            panel, release.title, 11, TEXT, True, wraplength=px(430), justify="left"
        ).pack(fill="x")
        footer = frame(panel)
        footer.pack(side="bottom", fill="x")
        button(
            footer, "打开下载页", lambda: self.open_page(release.url), "primary"
        ).pack(side="right")
        button(footer, "关闭", win.destroy).pack(side="right", padx=px(8))
        label(footer, "仅打开 GitHub，不自动安装。", 9, MUTED).pack(side="left")
        box = frame(panel)
        box.pack(fill="both", expand=True, pady=px(12))
        notes = Text(
            box,
            wrap="word",
            width=1,
            height=1,
            bg=CARD,
            fg=TEXT,
            font=font(),
            relief="flat",
            spacing3=px(5),
        )
        bar = ttk.Scrollbar(box, command=notes.yview)
        bar.pack(side="right", fill="y")
        notes.config(yscrollcommand=bar.set)
        notes.pack(fill="both", expand=True)
        notes.insert("1.0", release.notes)
        notes.config(state="disabled")
        if release.newer and self.seen != release.tag:
            self.seen = release.tag
            try:
                write_json(self.state, {RELEASE_REPO: self.seen})
            except OSError:
                logging.warning("无法保存公告已读状态")

    def open_page(self, url):
        try:
            if webbrowser.open(url):
                return
        except (OSError, webbrowser.Error):
            pass
        messagebox.showinfo("请在浏览器打开下载页", url, parent=self.window)
