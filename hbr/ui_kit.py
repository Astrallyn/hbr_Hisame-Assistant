import tkinter as tk
from tkinter import ttk

from .appearance import (
    BG as BG,
    CARD,
    NAVY as NAVY,
    TEXT,
    MUTED,
    TEAL,
    PALE,
    RED,
    LINE,
    FIELD,
    Appearance,
    Button,
    Frame,
    Label,
)

FONT = "Microsoft YaHei UI"
SCALE = 1


def px(n):
    return round(n * SCALE)


def font(size=10, bold=False):
    return (FONT, -px(size * 1.32), "bold" if bold else "normal")


def theme(root, directory=None):
    global SCALE
    SCALE = max(
        0.84,
        min(
            root.winfo_fpixels("1i") / 96,
            (root.winfo_screenheight() - 90) / 745,
            (root.winfo_screenwidth() - 40) / 1080,
        ),
    )
    root.geometry(f"{px(1080)}x{px(745)}")
    root.minsize(px(1010), px(700))
    root.option_add("*Font", font())
    root.option_add("*TCombobox*Listbox.font", font())
    ttk.Style(root).theme_use("clam")
    root.appearance = Appearance(root, apply_style, directory)


def apply_style(root, color):
    style = ttk.Style(root)
    ink, paper, edge = color(TEXT), color(FIELD), color(LINE)
    root.option_add("*TCombobox*Listbox.background", paper)
    root.option_add("*TCombobox*Listbox.foreground", ink)
    style.configure(".", font=font(), foreground=ink, background=color(CARD))
    style.configure("Axis.TCombobox", padding=px(3), foreground=color(TEAL))
    style.configure(
        "Vertical.TScrollbar",
        background=edge,
        troughcolor=color(CARD),
        arrowcolor=color(MUTED),
    )
    style.map("Vertical.TScrollbar", background=[("active", color(PALE))])
    for kind in ("TEntry", "TCombobox"):
        style.configure(
            kind,
            padding=px(6),
            bordercolor=edge,
            fieldbackground=paper,
            lightcolor=edge,
            darkcolor=edge,
            arrowcolor=color(MUTED),
            insertcolor=ink,
            foreground=ink,
            background=paper,
        )
        style.map(
            kind,
            bordercolor=[("focus", color(TEAL))],
            background=[("active", color(PALE)), ("readonly", paper)],
            fieldbackground=[("disabled", color(BG)), ("readonly", paper)],
            foreground=[("disabled", color(MUTED))],
            selectbackground=[("!focus", paper), ("focus", color(PALE))],
            selectforeground=[("!focus", ink), ("focus", ink)],
        )
    style.configure(
        "Treeview",
        font=font(),
        rowheight=px(30),
        borderwidth=0,
        background=color(CARD),
        fieldbackground=color(CARD),
    )
    style.configure(
        "Treeview.Heading",
        font=font(9, True),
        foreground=color(MUTED),
        background=color(BG),
        relief="flat",
        padding=px(5),
    )
    style.map(
        "Treeview",
        background=[("selected", color(PALE))],
        foreground=[("selected", color(TEAL))],
    )
    style.configure(
        "Horizontal.TProgressbar",
        background=color(TEAL),
        borderwidth=0,
        lightcolor=color(TEAL),
        darkcolor=color(TEAL),
        troughcolor=edge,
    )
    if hasattr(root, "log_console"):
        root.log_console.tag_configure("time", foreground=color(MUTED))


def surface(parent):
    return getattr(parent, "colors", {}).get("bg", BG)


def frame(parent, bg=None, **options):
    return Frame(parent, bg=bg or surface(parent), **options)


def card(parent):
    return frame(
        parent,
        CARD,
        highlightthickness=1,
        highlightbackground=LINE,
        padx=px(18),
        pady=px(14),
    )


def label(parent, text="", size=10, color=TEXT, bold=False, **opts):
    return Label(
        parent,
        text=text,
        bg=surface(parent),
        fg=color,
        font=font(size, bold),
        anchor="w",
        **opts,
    )


def button(parent, text, command, kind="normal", **kwargs):
    bg, fg, active = {
        "primary": (TEAL, CARD, "#005C51"),
        "stop": ("#FDEBED", RED, "#FBD8DD"),
        "normal": ("#E9EFF4", TEXT, "#DCE5ED"),
        "secondary": (PALE, TEAL, "#C6EBDF"),
    }[kind]
    return Button(
        parent,
        text=text,
        command=command,
        bg=bg,
        fg=fg,
        font=font(10, True),
        relief="flat",
        bd=0,
        cursor="hand2",
        padx=px(13),
        pady=px(7),
        activebackground=active,
        activeforeground=fg,
        **kwargs,
    )


def field(parent, title, var, row, col=0, values=None, editable=False, span=1):
    area = frame(parent)
    area.grid(row=row, column=col, columnspan=span, sticky="ew", padx=px(5), pady=px(4))
    label(area, title, 9, MUTED).pack(fill="x", pady=(0, px(3)))
    if values is not None:
        inp = ttk.Combobox(
            area,
            values=values,
            textvariable=var,
            width=6,
            state="normal" if editable else "readonly",
            font=font(),
        )
    else:
        inp = ttk.Entry(area, textvariable=var, width=6, font=font())
    inp.pack(fill="x")
    return inp


def table(parent, columns, height=6):
    area = frame(parent)
    area.pack(fill="both", expand=True)
    tree = ttk.Treeview(
        area,
        columns=[c[0] for c in columns],
        show="headings",
        height=height,
        selectmode="browse",
    )
    for name, width in columns:
        tree.heading(name, text=name, anchor="w")
        tree.column(name, width=px(width), minwidth=px(34), anchor="w")
    bar = ttk.Scrollbar(area, command=tree.yview)
    tree.configure(yscrollcommand=bar.set)
    bar.pack(side="right", fill="y")
    tree.pack(fill="both", expand=True)
    return tree


class Tooltip:
    """轻量悬停提示。提示窗口不获取焦点，鼠标离开控件即关闭。"""

    def __init__(self, widget, text):
        self.widget = widget
        self.text = text
        self.window = None
        widget.bind("<Enter>", self.show, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")
        widget.bind("<Destroy>", self.hide, add="+")

    def show(self, _event=None):
        if self.window is not None or not self.widget.winfo_exists():
            return
        tip = self.window = tk.Toplevel(self.widget)
        tip.wm_overrideredirect(True)
        try:
            tip.wm_attributes("-topmost", True)
        except tk.TclError:
            pass
        skin = getattr(self.widget, "skin", None)
        color = skin.color if skin is not None else lambda value, option="bg": value
        tk.Label(
            tip,
            text=self.text,
            bg=color(CARD),
            fg=color(TEXT),
            font=font(9),
            padx=px(9),
            pady=px(5),
            bd=0,
            highlightthickness=1,
            highlightbackground=color(LINE),
        ).pack()
        tip.update_idletasks()
        width, height = tip.winfo_reqwidth(), tip.winfo_reqheight()
        x = self.widget.winfo_rootx() + self.widget.winfo_width() + px(5)
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + px(4)
        if x + width > tip.winfo_screenwidth() - px(8):
            x = self.widget.winfo_rootx() - width - px(5)
        if y + height > tip.winfo_screenheight() - px(8):
            y = self.widget.winfo_rooty() - height - px(4)
        tip.wm_geometry(f"+{max(0, x)}+{max(0, y)}")

    def hide(self, _event=None):
        if self.window is None:
            return
        try:
            self.window.destroy()
        except tk.TclError:
            pass
        self.window = None


class RowTooltip:
    """表格行悬停提示。按鼠标所在行更新文本，提示窗口不获取焦点。"""

    def __init__(self, widget, describe, hit_test=None):
        self.widget = widget
        self.describe = describe
        self.hit_test = hit_test or (lambda event: widget.identify_row(event.y))
        self.window = self.row = None
        for sequence, callback in (
            ("<Motion>", self.motion),
            ("<MouseWheel>", self.hide),
            ("<Leave>", self.hide),
            ("<ButtonPress>", self.hide),
            ("<Destroy>", self.hide),
        ):
            widget.bind(sequence, callback, add="+")

    def motion(self, event):
        row = self.hit_test(event)
        if not row:
            self.hide()
            return
        if row == self.row and self.window is not None:
            return
        self.hide()
        text = self.describe(row)
        if not text:
            return
        self.row = row
        self.show(text, event.x_root, event.y_root)

    def show(self, text, x_root, y_root):
        if self.window is not None or not self.widget.winfo_exists():
            return
        tip = self.window = tk.Toplevel(self.widget)
        tip.wm_overrideredirect(True)
        try:
            tip.wm_attributes("-topmost", True)
        except tk.TclError:
            pass
        skin = getattr(self.widget._root(), "appearance", None)
        color = skin.color if skin is not None else lambda value, option="bg": value
        tk.Label(
            tip,
            text=text,
            justify="left",
            wraplength=px(390),
            bg=color(CARD),
            fg=color(TEXT),
            font=font(9),
            padx=px(10),
            pady=px(7),
            bd=0,
            highlightthickness=1,
            highlightbackground=color(LINE),
        ).pack()
        tip.update_idletasks()
        width, height = tip.winfo_reqwidth(), tip.winfo_reqheight()
        screen_w, screen_h = tip.winfo_screenwidth(), tip.winfo_screenheight()
        x, y = x_root + px(14), y_root + px(18)
        if x + width > screen_w - px(8):
            x = x_root - width - px(12)
        if y + height > screen_h - px(8):
            y = y_root - height - px(12)
        tip.wm_geometry(f"+{max(0, x)}+{max(0, y)}")

    def hide(self, _event=None):
        self.row = None
        if self.window is None:
            return
        try:
            self.window.destroy()
        except tk.TclError:
            pass
        self.window = None
