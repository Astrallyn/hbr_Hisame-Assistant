"""非阻塞更新公告。已读版本和自动检查偏好独立于任务配置保存。"""

import logging
import os
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox
import webbrowser

from . import APP_NAME, APP_VERSION, RELEASE_REPO
from .appearance import Text
from .catalog import ROOT, read_json, write_json
from .ui_kit import CARD, MUTED, TEAL, TEXT, button, font, frame, label, px
from .updates import latest, parse_release, version_number

CHECK_MS = 2 * 60 * 60 * 1000


class UpdateCenter:
    def __init__(self, app, parent):
        self.app = app
        self.root = app.root
        self.running = self.manual = False
        self.pending = self.window = self.window_release = None
        self.open_after_check = False
        self.status = tk.StringVar(self.root)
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
        # 沿用旧版的已读标签。按数字比较，避免 v1.2.3 与 1.2.3 重复提醒。
        try:
            self.seen = version_number(self.saved.get(RELEASE_REPO))
        except ValueError:
            self.seen = ()
        self.history_key = f"history:{RELEASE_REPO}"
        self.history = {}
        entries = self.saved.get(self.history_key, [])
        for entry in entries if isinstance(entries, list) else ():
            try:
                release = parse_release(
                    RELEASE_REPO, entry,
                    from_manifest=isinstance(entry, dict) and entry.get("from_manifest") is True,
                )
            except ValueError:
                continue
            self.history[version_number(release.tag)] = release
        try:
            local = parse_release(RELEASE_REPO, read_json(ROOT / "release.json"))
            if version_number(local.tag) == version_number(APP_VERSION):
                self.history.setdefault(version_number(local.tag), local)
        except (OSError, ValueError):
            pass
        self.enabled = tk.BooleanVar(
            self.root, self.saved.get("receive_notices") is not False
        )
        self.check_button = button(
            parent, "检查更新", lambda: self.check(True), "secondary", width=12
        )
        self.check_button.pack(side="right")
        self.notice_button = button(parent, "查看公告", self.view, "secondary")
        self.notice_button.pack(side="right", padx=px(8))
        self.timer = self.retry = None
        if self.enabled.get():
            self.timer = self.root.after(1000, self.poll)
        self.root.bind("<Destroy>", self.close, add="+")

    @property
    def current(self):
        return self.history[max(self.history)] if self.history else None

    def save_notices(self):
        entries = [
            dict(tag_name=r.tag, name=r.title, body=r.notes, published_at=r.date,
                 from_manifest=r.from_manifest)
            for r in self.history.values()
        ]
        data = {**self.saved, self.history_key: entries}
        if self.seen:
            data[RELEASE_REPO] = "v" + ".".join(map(str, self.seen))
        if data == self.saved:
            return
        try:
            write_json(self.state, data)
        except OSError as exc:
            logging.warning("无法保存公告及已读状态 · %s", exc)
            self.status.set("公告记录未能保存，请检查本机写入权限。")
        else:
            self.saved = data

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
        self.open_after_check = False
        if self.reset():
            panel = self.check_button.winfo_toplevel()
            messagebox.showwarning(
                "检查更新",
                reason,
                parent=panel if panel.winfo_viewable() else self.root,
            )
        else:
            # 安装包自带的本版公告即使离线也可以显示。
            self.schedule_notice()

    def result(self, release):
        if isinstance(release, str):
            self.error(release)
            return
        manual = self.reset()
        if not manual and not self.enabled.get():
            return
        self.history[version_number(release.tag)] = release
        self.save_notices()
        newest = self.current
        if manual or newest.newer:
            self.status.set(
                f"发现新版本 {newest.tag}，可在「查看公告」中下载。"
                if newest.newer else f"当前已是最新版本 v{APP_VERSION}"
            )
        if self.open_after_check:
            self.open_after_check = False
            self.view()
        else:
            self.schedule_notice(manual)

    def schedule_notice(self, manual=False):
        release = self.current
        if not release or not self.enabled.get():
            return
        version = version_number(release.tag)
        if version < version_number(APP_VERSION) or version <= self.seen:
            return
        if manual and not (self.window and self.window.winfo_exists()):
            self.view()
        else:
            self.pending = release
            self.announce()

    def announce(self):
        if self.retry:
            self.root.after_cancel(self.retry)
            self.retry = None
        if not self.enabled.get() or not self.pending:
            return
        if version_number(self.pending.tag) <= self.seen:
            self.pending = None
            return
        try:
            focus = self.root.focus_get()
        except (tk.TclError, KeyError):
            focus = None
        if (
            self.app.control
            or self.app.busy
            or self.app.confirming
            or (self.window and self.window.winfo_exists())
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
            self.open_after_check = True
            self.check(True)
            return
        if self.window and self.window.winfo_exists():
            if self.window_release == release:
                self.window.lift()
                self.window.focus_set()
                return
            self.window.destroy()
        self.window_release = release
        self.pending = None
        if self.retry:
            self.root.after_cancel(self.retry)
            self.retry = None
        win = self.window = tk.Toplevel(self.root)
        win.title(f"{APP_NAME} · 更新公告")
        win.wallpaper = False
        win.transient(self.root)
        width, height = px(640), px(480)
        x = self.root.winfo_rootx() + (self.root.winfo_width() - width) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - height) // 2
        win.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")
        win.minsize(px(480), px(330))
        win.bind("<Escape>", lambda _: win.destroy())
        panel = frame(win, CARD, padx=px(22), pady=px(18))
        panel.pack(fill="both", expand=True)
        head = frame(panel)
        head.pack(fill="x")
        heading = label(head, "更新公告", 16, TEAL, True)
        heading.pack(side="left")
        releases = [self.history[key] for key in sorted(self.history, reverse=True)]
        picker = ttk.Combobox(
            head, values=[r.tag for r in releases], state="readonly", width=12, font=font()
        )
        picker.current(0)
        picker.pack(side="right")
        info = label(panel, "", 10, MUTED)
        info.pack(fill="x", pady=px(6))
        title = label(panel, "", 11, TEXT, True, wraplength=px(430), justify="left")
        title.pack(fill="x")
        footer = frame(panel)
        footer.pack(side="bottom", fill="x")
        button(
            footer, "打开下载页", lambda: self.open_page(releases[picker.current()].url), "primary"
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

        def display(event=None):
            item = releases[picker.current()]
            heading.config(text="发现新版本" if item.newer else "更新公告")
            date = f"   ·   {item.date}" if item.date else ""
            info.config(text=f"当前 v{APP_VERSION}   ·   公告 {item.tag}{date}")
            title.config(text=item.title)
            notes.config(state="normal")
            notes.delete("1.0", "end")
            notes.insert("1.0", item.notes)
            notes.yview_moveto(0)
            notes.config(state="disabled")

        def shown(event):
            if event.widget is win and version_number(release.tag) > self.seen:
                self.seen = version_number(release.tag)
                self.save_notices()

        picker.bind("<<ComboboxSelected>>", display)
        win.bind("<Map>", shown, add="+")
        display()
        win.lift()
        win.focus_set()

    def open_page(self, url):
        try:
            if webbrowser.open(url):
                return
        except (OSError, webbrowser.Error):
            pass
        messagebox.showinfo("请在浏览器打开下载页", url, parent=self.window)
