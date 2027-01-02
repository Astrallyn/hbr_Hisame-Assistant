"""窗口配色和本地背景。独立于任务配置，不改变游戏截图或窗口透明度。"""

import logging
import os
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox
from weakref import WeakSet

from PIL import Image, ImageOps, ImageTk

from .catalog import USER_ROOT, read_json, write_json

# 使用原有色值作为界面颜色标识，保留新建控件和运行时更新所用的语义。
BG = "#F1F4F7"
CARD = "#FFFFFF"
NAVY = "#16283C"
TEXT = "#182E42"
MUTED = "#576D80"
TEAL = "#007969"
PALE = "#DDF3EC"
RED = "#AB3844"
LINE = "#D9E2E9"
FIELD = "#F8FAFC"
CUSTOM = "自定义图片"
OPACITIES = (15, 25, 35, 45)


def palette(base, card, top, accent, pale, field, border, normal, hover):
    return {
        BG: base,
        CARD: card,
        NAVY: top,
        TEAL: accent,
        PALE: pale,
        FIELD: field,
        LINE: border,
        "#E9EFF4": normal,
        "#DCE5ED": hover,
        "#C6EBDF": hover,
        "#F6F9FB": field,
        "#F4F7FA": field,
        "#005C51": top,
        "#E9F6F3": pale,
        "#F0F3F8": normal,
    }


PALETTES = {
    "白色": palette(
        "#FFFFFF", "#FFFFFF", NAVY, TEAL, PALE, FIELD, LINE, "#E9EFF4", "#CDE7E5"
    ),
    "黑色": {
        **palette(
            "#080A0E",
            "#181C23",
            "#10131A",
            "#5DE1C6",
            "#163D3D",
            "#242A34",
            "#394454",
            "#2C3541",
            "#354756",
        ),
        TEXT: "#EFF4FA",
        MUTED: "#BAC8D9",
        RED: "#FFABB3",
        "#FDEBED": "#502936",
        "#FBD8DD": "#66313D",
        "#AC6423": "#FFBE7B",
        "#005C51": "#00665D",
    },
    "浅蓝色": palette(
        "#DFEEFC",
        "#F1F8FF",
        "#284D71",
        "#2464A0",
        "#D4E9FF",
        "#FAFCFF",
        "#BBD5EB",
        "#DFEDFC",
        "#C3DEF8",
    ),
    "浅粉色": palette(
        "#FCE4EE",
        "#FFF3F8",
        "#684056",
        "#993C67",
        "#FAD9E8",
        "#FFFAFC",
        "#EDC7D8",
        "#FBE4EE",
        "#F4CCDF",
    ),
}


def read_wallpaper(path):
    with Image.open(path) as source:
        if source.width * source.height > 48_000_000:
            raise ValueError("背景图超过 4800 万像素，请换一张较小的图片。")
        source.thumbnail((3840, 3840), Image.Resampling.LANCZOS)
        return ImageOps.exif_transpose(source).convert("RGBA")


def backdrop(image, size, opacity):
    fitted = ImageOps.fit(image, size, method=Image.Resampling.LANCZOS)
    base = Image.new("RGB", size, "white")
    base.paste(fitted, mask=fitted.getchannel("A").point(lambda x: x * opacity / 100))
    return base


class Appearance:
    def __init__(self, root, style, directory=None):
        self.root, self.style = root, style
        folder = Path(directory) if directory else USER_ROOT
        self.settings = folder / "appearance.json"
        self.picture = folder / "background.png"
        self.widgets = WeakSet()
        self.mode, self.opacity = "白色", 25
        self.image = self.sheet = self.pending = None
        self.revision = 0
        self.popup = None
        self.selected_mode = tk.StringVar(root)
        self.selected_opacity = tk.IntVar(root)
        if self.settings.is_file():
            try:
                data = read_json(self.settings)
                if data.get("opacity") in OPACITIES:
                    self.opacity = data["opacity"]
                name = data.get("mode")
                if name == CUSTOM:
                    self.image = read_wallpaper(self.picture)
                    self.mode = name
                elif name in PALETTES:
                    self.mode = name
            except (
                OSError,
                ValueError,
                TypeError,
                AttributeError,
                SyntaxError,
                Image.DecompressionBombError,
            ):
                logging.warning("无法加载背景设置，已使用白色背景")
        self.caption = tk.StringVar(root)
        self.apply()
        root.bind("<Configure>", self.on_resize, add="+")
        root.bind("<Destroy>", self.on_close, add="+")

    def color(self, token, option="bg"):
        if token == CARD and option in (
            "fg",
            "activeforeground",
            "disabledforeground",
            "selectforeground",
        ):
            return "#FFFFFF"
        if (
            self.mode == "黑色"
            and token == TEAL
            and option in ("bg", "selectbackground")
        ):
            return "#00786D"
        if self.mode == CUSTOM and token in (MUTED, TEAL):
            return "#243B50" if token == MUTED else "#005248"
        return PALETTES.get(self.mode, PALETTES["白色"]).get(token, token)

    def apply(self):
        self.caption.set(f"{self.mode} ▾")
        self.sheet = None
        if self.pending is not None:
            self.root.after_cancel(self.pending)
            self.pending = None
        self.root.configure(bg=self.color(BG))
        self.style(self.root, self.color)
        for widget in list(self.widgets):
            widget.recolor()
        self.schedule()

    def choose(self, name, path=None, opacity=None):
        if name not in PALETTES and name != CUSTOM:
            raise ValueError("不支持的配色")
        alpha = self.opacity if opacity is None else opacity
        if alpha not in OPACITIES:
            raise ValueError("图片不透明度无效")
        image = None
        if name == CUSTOM:
            image = read_wallpaper(path or self.picture)
            if path:
                # 仅保存本地副本，用户移动原文件后仍可加载。
                with tempfile.NamedTemporaryFile(
                    dir=self.picture.parent, delete=False
                ) as f:
                    temp = Path(f.name)
                try:
                    image.save(temp, format="PNG")
                    os.replace(temp, self.picture)
                finally:
                    temp.unlink(missing_ok=True)
        write_json(self.settings, {"mode": name, "opacity": alpha})
        self.mode, self.opacity, self.image = name, alpha, image
        self.apply()

    def menu(self, anchor):
        parent = anchor.winfo_toplevel()

        def select(mode, *, upload=False, opacity=None):
            path = None
            if upload:
                path = filedialog.askopenfilename(
                    parent=parent,
                    title="选择本地背景图",
                    filetypes=[
                        ("图片", "*.png *.jpg *.jpeg *.webp *.bmp"),
                        ("所有文件", "*.*"),
                    ],
                )
                if not path:
                    return
            try:
                self.choose(mode, path, opacity)
            except (
                OSError,
                ValueError,
                SyntaxError,
                Image.DecompressionBombError,
            ) as exc:
                messagebox.showwarning("无法设置背景", str(exc), parent=parent)

        if self.popup is not None:
            self.popup.destroy()
        self.popup = popup = tk.Menu(anchor, tearoff=False)
        mode, alpha = self.selected_mode, self.selected_opacity
        mode.set(self.mode)
        alpha.set(self.opacity)
        for name in PALETTES:
            popup.add_radiobutton(
                label=name, variable=mode, value=name, command=lambda n=name: select(n)
            )
        popup.add_separator()
        popup.add_command(
            label="选择背景图片…", command=lambda: select(CUSTOM, upload=True)
        )
        if self.picture.is_file():
            popup.add_radiobutton(
                label="使用上次的图片",
                variable=mode,
                value=CUSTOM,
                command=lambda: select(CUSTOM),
            )
            options = tk.Menu(popup, tearoff=False)
            for value in OPACITIES:
                options.add_radiobutton(
                    label=f"{value}%",
                    variable=alpha,
                    value=value,
                    command=lambda v=value: select(CUSTOM, opacity=v),
                )
            popup.add_cascade(label="图片不透明度", menu=options)
        popup.tk_popup(
            anchor.winfo_rootx(), anchor.winfo_rooty() + anchor.winfo_height()
        )

    def on_close(self, event):
        if event.widget is self.root and self.pending is not None:
            self.root.after_cancel(self.pending)
            self.pending = None

    def on_resize(self, event):
        if event.widget is self.root:
            self.schedule()

    def schedule(self, event=None):
        if self.image is not None and self.pending is None:
            self.pending = self.root.after(65, self.paint)

    def paint(self):
        self.pending = None
        size = self.root.winfo_width(), self.root.winfo_height()
        if self.image is None or min(size) <= 1:
            return
        if self.sheet is None or self.sheet.size != size:
            self.sheet = backdrop(self.image, size, self.opacity)
            self.revision += 1
        origin = self.root.winfo_rootx(), self.root.winfo_rooty()
        for w in list(self.widgets):
            if w.wallpaper and w.winfo_ismapped():
                w.paint(self.sheet, self.revision, origin)


class Themed:
    """保留原始颜色标识，换色无需销毁控件或重载未保存的战斗轴。"""

    def __init__(self, parent, **kw):
        self.skin = parent._root().appearance
        self.colors = {}
        self.layer = self.photo = self.stamp = None
        self.trace = None
        self.wallpaper = (
            isinstance(self, (tk.Frame, tk.Label))
            and kw.get("bg") in (BG, CARD)
            and not kw.get("image")
            and not isinstance(parent, tk.Canvas)
            and getattr(parent, "wallpaper", True)
        )
        super().__init__(parent, **self.translate(kw))
        self.skin.widgets.add(self)
        if self.wallpaper:
            self.bind("<Configure>", self.skin.schedule, add="+")
            self.bind("<Map>", self.skin.schedule, add="+")
            variable = kw.get("textvariable")
            if isinstance(variable, tk.Variable):
                self.trace = (
                    variable,
                    variable.trace_add("write", lambda *_: self.text_changed(variable)),
                )
            self.skin.schedule()

    def text_changed(self, variable):
        # 计时器每次刷新都会写入，即使实际秒数没有变化。
        if self.stamp is None or self.stamp[5] != variable.get():
            self.skin.schedule()

    def destroy(self):
        if self.trace:
            variable, name = self.trace
            variable.trace_remove("write", name)
            self.trace = None
        if isinstance(self, tk.Label) and self.layer is not None:
            self.layer.destroy()
        self.skin.widgets.discard(self)
        super().destroy()

    def translate(self, kw):
        for k in (
            "bg",
            "fg",
            "activebackground",
            "activeforeground",
            "selectbackground",
            "selectforeground",
            "disabledforeground",
            "highlightbackground",
            "insertbackground",
            "selectcolor",
        ):
            if k in kw:
                self.colors[k] = kw[k]
                kw[k] = self.skin.color(kw[k], k)
        return kw

    def configure(self, cnf=None, **kw):
        if self.wallpaper and kw and self.skin.image:
            self.skin.schedule()
        return super().configure(cnf, **self.translate(kw))

    config = configure

    def recolor(self):
        super().configure(**self.translate(self.colors.copy()))
        if self.layer is not None and not self.skin.image:
            self.layer.destroy()
            self.layer = self.photo = self.stamp = None

    def paint(self, sheet, revision, origin):
        # Tk 的 Frame 和 Label 都会遮住父容器。按窗口坐标裁取同一张底图，
        # 只在非交互区域绘制，输入框、战斗头像及识别校准画布保持原样。
        if self["cursor"]:
            return
        edge = int(self["highlightthickness"])
        x, y = (
            self.winfo_rootx() - origin[0] + edge,
            self.winfo_rooty() - origin[1] + edge,
        )
        w, h = self.winfo_width() - 2 * edge, self.winfo_height() - 2 * edge
        if w < 1 or h < 1:
            return
        text = self["text"] if isinstance(self, tk.Label) else ""
        stamp = (revision, x, y, w, h, text, self.cget("fg") if text else "")
        if self.layer is None or not self.layer.winfo_exists():
            is_label = isinstance(self, tk.Label)
            self.layer = tk.Canvas(
                self.master if is_label else self,
                bd=0,
                highlightthickness=0,
                takefocus=False,
            )
            self.layer.place(
                in_=self,
                x=edge,
                y=edge,
                relwidth=1,
                relheight=1,
                width=-2 * edge,
                height=-2 * edge,
                bordermode="outside",
            )
            if is_label:
                self.tk.call("raise", self.layer._w, self._w)
            else:
                self.tk.call("lower", self.layer._w)
            self.stamp = None
        if self.stamp == stamp:
            return
        self.stamp = stamp
        self.layer.delete("all")
        self.photo = ImageTk.PhotoImage(sheet.crop((x, y, x + w, y + h)), master=self)
        self.layer.create_image(0, 0, image=self.photo, anchor="nw")
        if text:
            self.layer.create_text(
                int(self["padx"]) + int(self["bd"]),
                h // 2,
                anchor="w",
                text=text,
                font=self["font"],
                fill=self["fg"],
                width=self["wraplength"],
                justify=self["justify"],
            )


class Frame(Themed, tk.Frame):
    pass


class Label(Themed, tk.Label):
    pass


class Button(Themed, tk.Button):
    pass


class Text(Themed, tk.Text):
    pass


class Checkbutton(Themed, tk.Checkbutton):
    pass


class Listbox(Themed, tk.Listbox):
    pass


class Canvas(Themed, tk.Canvas):
    pass
