"""非阻塞更新公告。已读版本和自动检查偏好独立于任务配置保存。"""

import logging
import os
from pathlib import Path
import shutil
import threading
import tkinter as tk
from tkinter import ttk, messagebox
import webbrowser

from . import APP_NAME, APP_VERSION, RELEASE_REPO
from .appearance import Checkbutton, Text
from .catalog import ROOT, read_json, write_json
from .ui_kit import CARD, MUTED, TEAL, TEXT, button, font, frame, label, px
from .updates import latest, parse_release, version_number
from . import update_download

CHECK_MS = 2 * 60 * 60 * 1000


class UpdateCenter:
    def __init__(self, app, parent):
        self.app = app
        self.root = app.root
        self.running = self.manual = False
        self.updating = False
        self.pending = self.window = self.window_release = None
        self.open_after_check = False
        self.immediate = False
        self.first_check = True
        self.dismissed = ()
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
            self.timer = self.root.after(0, self.poll)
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
        else:
            data.pop(RELEASE_REPO, None)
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
            self.first_check = True
            self.dismissed = ()
            self.timer = self.root.after(0, self.poll)

    def close(self, event):
        if event.widget is self.root:
            self.cancel_jobs()

    def poll(self):
        self.timer = None
        if not self.enabled.get():
            return
        immediate, self.first_check = self.first_check, False
        self.timer = self.root.after(CHECK_MS, self.poll)
        if RELEASE_REPO and not self.running:
            self.check(False, immediate=immediate)

    def check(self, manual, *, immediate=False):
        if self.updating:
            return
        if not manual and not self.enabled.get():
            return
        self.manual |= manual
        if self.running:
            return
        self.immediate = immediate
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
        self.immediate = False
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
        immediate, self.immediate = self.immediate, False
        manual = self.reset()
        if not manual and not self.enabled.get():
            return
        self.history[version_number(release.tag)] = release
        self.save_notices()
        newest = self.current
        if manual or newest.newer:
            self.status.set(
                f"发现新版本 {newest.tag}，可在「查看公告」中更新。"
                if newest.newer else f"当前已是最新版本 v{APP_VERSION}"
            )
        if self.open_after_check or (manual and newest.newer):
            self.open_after_check = False
            self.view()
        else:
            self.schedule_notice(manual, immediate=immediate)

    def schedule_notice(self, manual=False, *, immediate=False):
        release = self.current
        if not release or not self.enabled.get():
            return
        version = version_number(release.tag)
        if (
            version < version_number(APP_VERSION)
            or version <= self.seen
            or (not manual and version <= self.dismissed)
        ):
            return
        if manual and not (self.window and self.window.winfo_exists()):
            self.view()
        else:
            self.pending = release
            self.announce(immediate=immediate)

    def announce(self, *, immediate=False):
        if self.retry:
            self.root.after_cancel(self.retry)
            self.retry = None
        if not self.enabled.get() or not self.pending:
            return
        if version_number(self.pending.tag) <= self.seen:
            self.pending = None
            return
        blocked = (
            self.app.control
            or self.app.busy
            or self.app.confirming
            or (self.window and self.window.winfo_exists())
            or self.root.grab_current()
            or self.root.state() in ("iconic", "withdrawn")
        )
        if not immediate and not blocked:
            try:
                focus = self.root.focus_get()
            except (tk.TclError, KeyError):
                focus = None
            blocked = not focus or focus.winfo_toplevel() is not self.root
        if blocked:
            self.retry = self.root.after(5000, lambda: self.announce(immediate=immediate))
            return
        self.view(immediate=immediate)

    def close_announcement(self, read=None):
        """关闭公告窗口；只有用户明确勾选已读并关闭时才跨启动抑制提醒。"""
        release = self.window_release
        if release is not None:
            version = version_number(release.tag)
            self.dismissed = max(self.dismissed, version)
            if read is True and version > self.seen:
                self.seen = version
            elif read is False and self.seen >= version:
                self.seen = max(
                    (key for key in self.history if key < version), default=()
                )
            self.save_notices()
        if self.window and self.window.winfo_exists():
            self.window.destroy()

    def view(self, *, immediate=False):
        if self.updating:
            self.window.lift()
            return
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
        actions = self.controls = InstallControls(self, panel, picker, releases)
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
            actions.display(item)
            heading.config(text="发现新版本" if item.newer else "更新公告")
            date = f"   ·   {item.date}" if item.date else ""
            info.config(text=f"当前 v{APP_VERSION}   ·   公告 {item.tag}{date}")
            title.config(text=item.title)
            notes.config(state="normal")
            notes.delete("1.0", "end")
            notes.insert("1.0", item.notes)
            notes.yview_moveto(0)
            notes.config(state="disabled")

        picker.bind("<<ComboboxSelected>>", display)
        display()
        win.lift()
        if immediate:
            win.focus_force()
        else:
            win.focus_set()

    def open_page(self, url):
        try:
            if webbrowser.open(url):
                return
        except (OSError, webbrowser.Error):
            pass
        messagebox.showinfo("请在浏览器打开下载页", url, parent=self.window)


class InstallControls:
    """公告里的下载与重启操作。工作线程只向主线程队列发送进度。"""

    def __init__(self, center, panel, picker, releases):
        self.center, self.app = center, center.app
        self.win, self.picker = center.window, picker
        self.cancel = threading.Event()
        self.installing = False
        self.can_install = update_download.portable(ROOT)
        footer = frame(panel)
        footer.pack(side="bottom", fill="x")
        self.download = button(
            footer, "打开下载页", lambda: center.open_page(releases[picker.current()].url), "secondary"
        )
        self.download.pack(side="left")
        self.close = button(footer, "关闭", self.dismiss)
        self.close.pack(side="right", padx=px(8))
        self.install = button(footer, "一键更新", self.start, "primary")
        self.read = tk.BooleanVar(self.win, value=False)
        self.read_applies = False
        self.read_box = Checkbutton(
            panel,
            text="已读（关闭后下次启动不再弹出，直到新版本发布）",
            variable=self.read,
            font=font(9, True),
            bg=CARD,
            fg=TEAL,
            activebackground=CARD,
            activeforeground=TEAL,
            selectcolor=CARD,
            disabledforeground=MUTED,
            cursor="hand2",
            highlightthickness=0,
        )
        self.read_box.pack(side="bottom", anchor="w", pady=(px(6), 0))
        self.progress = ttk.Progressbar(panel, maximum=100)
        self.hint = label(panel, "", 9, MUTED, wraplength=px(430), justify="left")
        self.hint.pack(side="bottom", fill="x", pady=px(6))
        self.win.protocol("WM_DELETE_WINDOW", self.dismiss)
        self.win.bind("<Escape>", lambda _: self.dismiss())

    def display(self, item):
        self.item = item
        self.install.pack_forget()
        self.read_applies = item == self.center.current
        if self.read_applies:
            self.read.set(version_number(item.tag) <= self.center.seen)
            self.read_box.config(
                state="normal",
                text=f"已读 {item.tag}（关闭后下次启动不再弹出，直到新版本发布）",
            )
        else:
            self.read.set(False)
            self.read_box.config(
                state="disabled",
                text="已读（仅最新公告可设置）",
            )
        if item == self.center.current and item.newer and self.can_install:
            self.install.pack(side="right", before=self.close)
            self.hint.config(text="请先保存修改。更新完成后自动重启，保留已保存的配置、队伍和战斗轴。")
        elif item.newer and not self.can_install:
            self.hint.config(text="一键更新适用于公开免安装版。当前目录请手动更新。")
        else:
            self.hint.config(text="")

    def dismiss(self):
        if not self.center.updating:
            self.center.close_announcement(
                self.read.get() if self.read_applies else None
            )
        elif not self.installing:
            self.cancel.set()
            self.close.config(state="disabled", text="取消中…")

    def finish(self, reason):
        self.center.updating = self.app.busy = self.installing = False
        self.win.grab_release()
        self.picker.config(state="readonly")
        self.close.config(text="关闭", state="normal")
        self.download.config(state="normal")
        self.install.config(state="normal", text="重试更新")
        self.progress.pack_forget()
        self.hint.config(text=reason)
        self.app.log("版本更新 · " + reason)

    def show_progress(self, data):
        value, text = data
        if not self.cancel.is_set():
            self.progress.config(value=value)
            self.hint.config(text=f"{text}    {value:.0f}%")

    def prepared(self, work):
        if not work or self.cancel.is_set():
            if work:
                shutil.rmtree(work, ignore_errors=True)
            self.finish("已取消更新，当前版本未更改。")
            return
        self.installing = True
        self.close.config(state="disabled")
        self.show_progress((99, "正在准备重启…"))

        def failed(reason):
            shutil.rmtree(work, ignore_errors=True)
            self.finish("无法启动安装程序 · " + reason)

        def restart(_):
            self.show_progress((100, "安装包已就绪，正在退出…"))
            self.app.root.after_idle(self.app.root.destroy)

        self.app.background(lambda: update_download.handoff(work), restart, failed)

    def start(self):
        app = self.app
        item = self.item
        if self.center.updating or item != self.center.current or not item.newer:
            return
        if app.control or app.busy or app.confirming or app.shutdown.pending or app.root.grab_current():
            self.hint.config(text="请先结束当前任务或关闭其他对话框，再更新。")
            return
        if any(editor.dirty for editor in app.editors):
            self.hint.config(text="有未保存的战斗轴，请先保存或放弃修改，再更新。")
            return
        self.cancel.clear()
        app.busy = self.center.updating = True
        self.picker.config(state="disabled")
        self.download.config(state="disabled")
        self.install.config(state="disabled", text="正在更新…")
        self.close.config(text="取消更新")
        self.progress.pack(side="bottom", before=self.hint, fill="x", pady=px(4))
        self.show_progress((0, "准备更新 " + item.tag))
        self.win.grab_set()

        def report(value, text):
            app.jobs.put((self.show_progress, (value, text)))

        def run():
            try:
                return update_download.prepare(item, report, self.cancel)
            except update_download.Cancelled:
                return None

        def failed(reason):
            self.finish("已取消更新。" if self.cancel.is_set() else "更新失败 · " + reason)

        app.background(run, self.prepared, failed)
