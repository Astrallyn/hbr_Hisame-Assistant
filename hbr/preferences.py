"""右上角的应用设置，独立于任务配置。"""

import tkinter as tk

from . import APP_NAME, APP_VERSION, RELEASE_REPO
from .appearance import Button, Checkbutton, LINE
from .ui_kit import CARD, MUTED, NAVY, TEAL, TEXT, button, font, frame, label, px
from .update_ui import UpdateCenter


class Preferences:
    def __init__(self, app, top):
        self.root = app.root
        self.gear = Button(
            top,
            text="⚙",
            command=self.show,
            font=("Segoe UI Symbol", -px(18)),
            fg=CARD,
            bg=NAVY,
            activeforeground="#78E1CE",
            activebackground=NAVY,
            cursor="hand2",
            bd=0,
            highlightthickness=0,
            padx=px(4),
            pady=0,
            relief="flat",
            takefocus=True,
        )
        self.gear.pack(side="right", padx=(px(14), 0))
        self.gear.bind("<Return>", lambda _: self.show())
        self.root.bind("<Control-comma>", lambda _: self.show(), add="+")
        win = self.window = tk.Toplevel(self.root)
        win.withdraw()
        win.wallpaper = False
        win.title(f"{APP_NAME} · 设置")
        win.transient(self.root)
        win.resizable(False, False)
        win.minsize(px(390), 1)
        win.protocol("WM_DELETE_WINDOW", win.withdraw)
        win.bind("<Escape>", lambda _: win.withdraw())

        panel = frame(win, CARD, padx=px(22), pady=px(18))
        panel.pack(fill="both", expand=True)
        head = frame(panel)
        head.pack(fill="x")
        label(head, "设置", 16, bold=True).pack(side="left")
        label(head, f"当前版本   v{APP_VERSION}", 10, MUTED).pack(side="right")
        frame(panel, LINE, height=1).pack(fill="x", pady=px(13))

        row = frame(panel)
        row.pack(fill="x")
        label(row, "背景颜色", 11, bold=True).pack(side="left")
        skin = self.root.appearance
        self.background = button(
            row,
            "",
            lambda: skin.menu(self.background),
            "secondary",
            textvariable=skin.caption,
            width=12,
        )
        self.background.pack(side="right")
        label(
            panel, "可选择配色或自定义图片，上传后可调整图片不透明度。", 9, MUTED
        ).pack(fill="x", pady=(px(6), 0))
        frame(panel, LINE, height=1).pack(fill="x", pady=px(14))

        row = frame(panel)
        row.pack(fill="x")
        label(row, "版本更新", 11, bold=True).pack(side="left")
        self.updates = UpdateCenter(app, row) if RELEASE_REPO else None
        if not self.updates:
            button(row, "检查更新", None, "secondary", state="disabled", width=12).pack(
                side="right"
            )
        self.receive_notices = (
            self.updates.enabled if self.updates else tk.BooleanVar(win, False)
        )
        self.notices = Checkbutton(
            panel,
            text="接收更新公告",
            font=font(10, True),
            variable=self.receive_notices,
            command=self.updates.toggle if self.updates else None,
            state="normal" if self.updates else "disabled",
            bg=CARD,
            fg=TEXT,
            activeforeground=TEAL,
            activebackground=CARD,
            selectcolor=CARD,
            disabledforeground=MUTED,
            anchor="w",
            padx=0,
        )
        self.notices.pack(anchor="w", pady=(px(8), px(4)))
        help_text = (
            "每个版本只自动弹窗一次。关闭后仍可手动检查和查看公告。"
            if self.updates
            else "当前版本未配置更新渠道，检查更新和公告已停用。"
        )
        label(panel, help_text, 9, MUTED).pack(fill="x")
        if self.updates:
            label(panel, textvariable=self.updates.status, size=9, color=TEAL).pack(fill="x")
        frame(panel, LINE, height=1).pack(fill="x", pady=px(14))
        footer = frame(panel)
        footer.pack(fill="x")
        label(footer, "设置自动保存", 9, MUTED).pack(side="left")
        button(footer, "完成", win.withdraw, "primary", width=8).pack(side="right")

    def show(self):
        win = self.window
        win.update_idletasks()
        width = max(win.winfo_reqwidth(), win.minsize()[0])
        x = self.gear.winfo_rootx() + self.gear.winfo_width() - width
        y = self.gear.winfo_rooty() + self.gear.winfo_height() + px(10)
        win.geometry(
            f"+{max(0, x)}+{max(0, min(y, win.winfo_screenheight() - win.winfo_reqheight() - px(50)))}"
        )
        win.deiconify()
        win.lift()
        self.background.focus_set()
