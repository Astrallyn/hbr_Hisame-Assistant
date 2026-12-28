"""仅由本次实机任务触发的关机计时。倒计时结束前不向系统提交命令。"""

from math import ceil
import os
from pathlib import Path
import subprocess
from time import monotonic
import tkinter as tk
from tkinter import ttk, messagebox

from . import APP_NAME
from .appearance import Checkbutton
from .ui_kit import CARD, TEXT, RED, button, font, frame, label, px

GRACE_SECONDS = 60


def request_shutdown():
    # 倒计时在助手内完成，不使用强制关闭参数，也不取消其他程序的系统预约。
    exe = Path(os.environ["SystemRoot"]) / "System32" / "shutdown.exe"
    subprocess.run(
        [str(exe), "/s", "/t", "0"],
        check=True,
        timeout=10,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def remaining_text(seconds):
    remaining = ceil(seconds)
    if remaining <= 0:
        return "本轮后倒计时"
    hours, rest = divmod(remaining, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"关机计时 {hours:02}:{minutes:02}:{seconds:02}"


class ShutdownPanel:
    def __init__(self, parent, app):
        self.app = app
        self.enabled = tk.BooleanVar(parent, False)
        self.deadline = self.dialog = None
        self.box = frame(parent)
        self.box.pack(side="right", padx=px(9))
        self.form = frame(self.box)
        self.form.pack()
        self.toggle = Checkbutton(
            self.form,
            text="定时关机",
            variable=self.enabled,
            font=font(9, True),
            bg=CARD,
            fg=TEXT,
            activebackground=CARD,
            activeforeground=TEXT,
            selectcolor=CARD,
            command=self.sync,
        )
        self.toggle.pack(side="left")
        self.minutes = ttk.Entry(
            self.form,
            textvariable=app.vars["shutdown_minutes"],
            width=6,
            font=font(9),
            justify="center",
        )
        self.minutes.pack(side="left", padx=px(4))
        label(self.form, "分钟", 9).pack(side="left")
        self.running = frame(self.box)
        self.clock = label(self.running, "", 9, RED, True)
        self.clock.pack(side="left", padx=px(5))
        button(
            self.running,
            "取消关机",
            self.cancel,
            "stop",
        ).pack(side="left")
        self.sync()

    def sync(self):
        self.minutes.config(state="normal" if self.enabled.get() else "disabled")

    @property
    def pending(self):
        return self.deadline is not None

    def begin(self, minutes):
        self.enabled.set(False)
        self.sync()
        self.toggle.config(state="disabled")
        if minutes is not None:
            self.app.control.shutdown_after = minutes * 60
            self.form.pack_forget()
            self.running.pack()
            self.clock.config(text="等待任务启动")
            self.app.log(
                f"已启用本次定时关机 · 运行 {minutes} 分钟或任务提前完成后倒计时 {GRACE_SECONDS} 秒"
            )

    def reset(self):
        self.deadline = None
        if self.dialog is not None:
            self.dialog.destroy()
            self.dialog = None
        if self.app.control:
            self.app.control.shutdown_after = None
        self.running.pack_forget()
        self.form.pack()
        self.toggle.config(state="disabled" if self.app.control else "normal")
        self.sync()

    def cancel(self):
        if self.pending:
            self.app.finish("已取消关机")
        else:
            self.reset()
            self.app.log("已取消定时关机，任务继续运行")

    def countdown(self):
        self.app.pause.config(state="disabled")
        self.app.status.set("等待关机")
        self.app.log(f"任务正常完成，{GRACE_SECONDS} 秒后关机，可取消")
        self.dialog = dialog = tk.Toplevel(self.app.root)
        dialog.title(f"{APP_NAME} · 定时关机")
        dialog.resizable(False, False)
        dialog.attributes("-topmost", True)
        dialog.protocol("WM_DELETE_WINDOW", self.cancel)
        dialog.bind("<Escape>", lambda _: self.cancel())
        body = ttk.Frame(dialog, padding=px(24))
        body.pack(fill="both", expand=True)
        self.notice = ttk.Label(body, font=font(16, True), anchor="center")
        self.notice.pack(fill="x")
        msg = (
            f"任务已结束，请保存工作。按 {self.app.active_keys[2]} 或 Esc 可取消关机。"
        )
        ttk.Label(body, text=msg, font=font(10)).pack(pady=px(14))
        cancel = button(body, "取消关机", self.cancel, "primary")
        cancel.pack(fill="x")
        self.show_seconds(GRACE_SECONDS)
        dialog.update_idletasks()
        w, h = dialog.winfo_reqwidth(), dialog.winfo_reqheight()
        dialog.geometry(
            f"+{max(0, (dialog.winfo_screenwidth() - w) // 2)}+{max(0, (dialog.winfo_screenheight() - h) // 2)}"
        )
        dialog.grab_set()
        cancel.focus_set()
        self.deadline = monotonic() + GRACE_SECONDS

    def show_seconds(self, seconds):
        self.clock.config(text=f"{seconds} 秒后关机")
        self.notice.config(text=f"电脑将在 {seconds} 秒后关机")

    def tick(self):
        control = self.app.control
        if not control or not control.shutdown_after:
            return
        if self.pending:
            if control.stop.is_set() or not self.dialog.winfo_exists():
                self.cancel()
                return
            seconds = ceil(self.deadline - monotonic())
            if seconds > 0:
                if self.clock["text"] != f"{seconds} 秒后关机":
                    self.show_seconds(seconds)
                return
            self.deadline = None
            try:
                request_shutdown()
            except (OSError, subprocess.SubprocessError, KeyError) as exc:
                self.app.finish(f"关机失败 · {exc}")
                messagebox.showerror("关机失败", str(exc), parent=self.app.root)
            else:
                self.app.finish("已向 Windows 提交关机请求")
        elif control.started is not None:
            text = remaining_text(control.shutdown_after - control.elapsed())
            if self.clock["text"] != text:
                self.clock.config(text=text)
