"""非阻塞更新公告。已读版本和自动检查偏好独立于任务配置保存。"""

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
            saved = read_json(self.state)
        except (OSError, ValueError):
            saved = {}
        self.saved = saved if isinstance(saved, dict) else {}
        self.seen = self.saved.get(RELEASE_REPO)
        self.enabled = tk.BooleanVar(
            self.root, self.saved.get("receive_notices") is not False
        )
        self.check_button = button(
            parent, "检查更新", lambda: self.check(True), "secondary", width=12
        )
        self.check_button.pack(side="right")
        self.badge = button(parent, "", self.view, "primary")
        self.timer = self.retry = None
        if self.enabled.get():
            self.timer = self.root.after(4000, self.poll)
        self.root.bind("<Destroy>", self.close, add="+")

    def cancel_jobs(self):
        for job in (self.timer, self.retry):
            if job:
                self.root.after_cancel(job)
        self.timer = self.retry = self.pending = None

    def toggle(self):
        enabled = self.enabled.get()
        data = {**self.saved, "receive_notices": enabled}
        try:
            write_json(self.state, data)
        except OSError as exc:
            self.enabled.set(not enabled)
            messagebox.showwarning(
                "设置未保存", str(exc), parent=self.check_button.winfo_toplevel()
            )
            return
        self.saved = data
        self.cancel_jobs()
        self.badge.pack_forget()
        if enabled:
            self.timer = self.root.after(1000, self.poll)

    def close(self, event):
        if event.widget is self.root:
            self.cancel_jobs()

    def poll(self):
        self.timer = None
        if not self.enabled.get():
            return
        self.timer = self.root.after(CHECK_MS, self.poll)
        if RELEASE_REPO and not self.running:
            self.check(False)

    def check(self, manual):
        if not manual and not self.enabled.get():
            return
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
            panel = self.check_button.winfo_toplevel()
            messagebox.showwarning(
                "检查更新",
                reason,
                parent=panel if panel.winfo_viewable() else self.root,
            )

    def result(self, release):
        if isinstance(release, str):
            self.error(release)
            return
        manual = self.reset()
        if not manual and not self.enabled.get():
            return
        self.current = release
        self.pending = None
        if release.newer and self.enabled.get():
            self.badge.config(text="查看新公告")
            self.badge.pack(side="right", padx=px(8))
            if self.seen != release.tag and not manual:
                self.app.log(
                    f"发现新版本 {release.tag} · {release.title}，可在右上角设置中查看公告。"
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
        if not self.enabled.get() or not self.pending:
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
                self.saved[RELEASE_REPO] = self.seen
                write_json(self.state, self.saved)
            except OSError:
                logging.warning("无法保存公告已读状态")

    def open_page(self, url):
        try:
            if webbrowser.open(url):
                return
        except (OSError, webbrowser.Error):
            pass
        messagebox.showinfo("请在浏览器打开下载页", url, parent=self.window)
