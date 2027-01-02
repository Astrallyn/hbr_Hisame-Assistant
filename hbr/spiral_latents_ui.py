"""梦幻螺旋潜能数据库的只读查询窗口。"""

from collections import Counter
import os
from pathlib import Path
import tkinter as tk
from tkinter import font as tkfont, ttk

from PIL import Image, ImageDraw, ImageFont, ImageTk

from .spiral_latents import RANKS, abilities, fallback_ids, search
from .ui_kit import (
    BG,
    CARD,
    LINE,
    MUTED,
    TEAL,
    TEXT,
    RowTooltip,
    button,
    font,
    frame,
    label,
    px,
)

_RANK_COLORS = {
    "SSR": ((250, 237, 211), (130, 80, 9)),
    "SR": ((238, 234, 253), (97, 69, 150)),
    "R": ((223, 237, 252), (87, 109, 128)),
}
_EXCLUSIVE_COLORS = ((252, 229, 233), (151, 51, 83))


def _badge_image(text, fill, ink):
    width, height = px(52), px(24)
    factor = 4
    image = Image.new("RGBA", (width * factor, height * factor), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    radius = max(px(4), round(height * 0.24)) * factor
    draw.rounded_rectangle(
        (0, 0, width * factor - 1, height * factor - 1),
        radius=radius,
        fill=fill,
    )
    fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    font_path = next(
        (
            fonts / name
            for name in ("msyhbd.ttc", "segoeuib.ttf", "arialbd.ttf")
            if (fonts / name).is_file()
        ),
        None,
    )
    text_font = (
        ImageFont.truetype(str(font_path), max(10, round(height * 0.56)) * factor)
        if font_path
        else ImageFont.load_default()
    )
    left, top, right, bottom = draw.textbbox((0, 0), text, font=text_font)
    text_width, text_height = right - left, bottom - top
    draw.text(
        (
            (width * factor - text_width) // 2 - left,
            (height * factor - text_height) // 2 - top,
        ),
        text,
        font=text_font,
        fill=ink,
    )
    return image.resize((width, height), Image.Resampling.LANCZOS)


def badge_image(rank):
    return _badge_image(rank, *_RANK_COLORS[rank])


def exclusive_badge_image():
    return _badge_image("专属", *_EXCLUSIVE_COLORS)


class LatentBrowser(tk.Toplevel):
    def __init__(self, root):
        self.database = abilities()
        self.fallback = fallback_ids()
        super().__init__(root)
        self.wallpaper = False
        self.title("梦幻螺旋 · 潜能数据库")
        self.transient(root)
        self.geometry(f"{px(1100)}x{px(710)}")
        self.minsize(px(1100), px(520))
        self.bind("<Escape>", lambda _: self.destroy())
        skin = getattr(root, "appearance", None)
        color = skin.color if skin is not None else lambda value, option="bg": value
        header_bg, card_bg = color(BG), color(CARD)
        self.text_color = color(TEXT)
        self.muted_color = color(MUTED)
        self.line_color = color(LINE)
        self.row_height = px(30)
        self.text_font = tkfont.Font(root=self, font=font())
        self.heading_font = tkfont.Font(root=self, font=font(9, True))

        body = frame(self, CARD, padx=px(18), pady=px(14))
        body.pack(fill="both", expand=True)
        heading = frame(body)
        heading.pack(fill="x")
        label(heading, "潜能数据库", 14, bold=True).pack(side="left")
        counts = Counter(row["rank"] for row in self.database.values())
        label(
            heading,
            f"共 {len(self.database)} 项   ·   "
            + "   ·   ".join(f"{rank} {counts[rank]}" for rank in RANKS),
            10,
            TEAL,
            True,
        ).pack(side="right")
        label(
            body,
            "按稀有度排列，可按名称、效果或角色搜索；稀有度与专属以徽章显示，效果列直接显示。悬停可查看分行效果。带（参考）的条目国服尚未收录。",
            9,
            MUTED,
        ).pack(fill="x", pady=(px(4), px(8)))

        filters = frame(body)
        filters.pack(fill="x")
        label(filters, "搜索", 10, bold=True).pack(side="left")
        self.query = tk.StringVar(self)
        self.entry = ttk.Entry(filters, textvariable=self.query, font=font(), width=22)
        self.entry.pack(side="left", fill="x", expand=True, padx=px(9))
        self.rarity = ttk.Combobox(
            filters,
            state="readonly",
            width=11,
            font=font(),
            values=("全部稀有度", *RANKS),
        )
        self.kind = ttk.Combobox(
            filters,
            state="readonly",
            width=10,
            font=font(),
            values=("全部类型", "通用", "专属"),
        )
        for picker in (self.rarity, self.kind):
            picker.current(0)
            picker.pack(side="left", padx=(0, px(8)))
            picker.bind("<<ComboboxSelected>>", self.filter_rows)
        button(filters, "重置筛选", self.reset).pack(side="left")
        self.summary = label(filters, "", 9, MUTED)
        self.summary.pack(side="right", padx=(px(8), 0))

        table = frame(body)
        table.pack(fill="both", expand=True)
        table.columnconfigure(0, weight=1)
        table.rowconfigure(1, weight=1)
        self.header = tk.Canvas(
            table, height=self.row_height, bg=header_bg, highlightthickness=0
        )
        self.header.grid(row=0, column=0, sticky="ew")
        self.canvas = tk.Canvas(
            table,
            bg=card_bg,
            highlightthickness=0,
            yscrollincrement=self.row_height,
        )
        self.canvas.grid(row=1, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(table, command=self.canvas.yview)
        scroll.grid(row=1, column=1, sticky="ns")
        self.canvas.configure(yscrollcommand=scroll.set)
        self.badges = {
            rank: ImageTk.PhotoImage(badge_image(rank), master=self)
            for rank in RANKS
        }
        self.exclusive_badge = ImageTk.PhotoImage(
            exclusive_badge_image(), master=self
        )
        self.visible = {}
        self.visible_order = []
        self._width = 0
        self.tooltip = RowTooltip(self.canvas, self.describe, hit_test=self.hit_row)
        self.canvas.bind("<Configure>", self.resize)
        self.canvas.bind("<MouseWheel>", self.wheel, add="+")
        self.query.trace_add("write", self.filter_rows)
        self.filter_rows()
        self.entry.focus_set()

    def reset(self):
        self.rarity.current(0)
        self.kind.current(0)
        self.query.set("")
        self.filter_rows()

    def owner(self, row):
        if not row["unique"]:
            return "通用"
        name = row.get("character_cn") or "—"
        return name + "（参考）" if row["id"] in self.fallback else name

    def describe(self, key):
        row = self.visible.get(key)
        if not row:
            return ""
        text = f"{row['name']}\n\n效果：{row['effect_cn']}"
        if row["id"] in self.fallback:
            text += "\n\n日服参考 · 国服尚未收录"
        return text

    def columns(self, width=None):
        if width is None:
            width = self._width or self.canvas.winfo_width()
        if width <= 1:
            width = sum(px(value) for value in (78, 280, 218, 465))
        fixed = sum(px(value) for value in (78, 280, 218))
        return px(78), px(280), px(218), max(px(240), width - fixed)

    def fit(self, text, width):
        text = str(text)
        if self.text_font.measure(text) <= width:
            return text
        mark = "…"
        while text and self.text_font.measure(text + mark) > width:
            text = text[:-1]
        return text.rstrip() + mark if text else ""

    def draw_header(self, widths):
        header = self.header
        header.delete("all")
        y = self.row_height // 2
        x = 0
        header.create_text(
            widths[0] // 2,
            y,
            text="稀有度",
            anchor="center",
            font=self.heading_font,
            fill=self.muted_color,
            tags=("heading",),
        )
        x += widths[0]
        for title, width in zip(("潜能", "类型 / 角色", "效果"), widths[1:]):
            header.create_text(
                x + px(6),
                y,
                text=title,
                anchor="w",
                font=self.heading_font,
                fill=self.muted_color,
                tags=("heading",),
            )
            x += width
        header.create_line(
            0,
            self.row_height - 1,
            sum(widths),
            self.row_height - 1,
            fill=self.line_color,
        )

    def draw(self):
        widths = self.columns()
        total = sum(widths)
        self.draw_header(widths)
        canvas = self.canvas
        canvas.delete("all")
        x_name = widths[0] + px(6)
        x_kind = widths[0] + widths[1]
        x_effect = widths[0] + widths[1] + widths[2]
        badge_width = self.exclusive_badge.width()
        gap = px(5)
        for index, key in enumerate(self.visible_order):
            row = self.visible[key]
            middle = index * self.row_height + self.row_height // 2
            canvas.create_image(
                widths[0] // 2,
                middle,
                image=self.badges[row["rank"]],
                tags=("rank_badge",),
            )
            canvas.create_text(
                x_name,
                middle,
                anchor="w",
                text=self.fit(row["name"], widths[1] - px(10)),
                font=self.text_font,
                fill=self.text_color,
                tags=("name_text",),
            )
            if row["unique"]:
                canvas.create_image(
                    x_kind + px(6) + badge_width // 2,
                    middle,
                    image=self.exclusive_badge,
                    tags=("exclusive_badge",),
                )
                role_x = x_kind + px(6) + badge_width + gap
                canvas.create_text(
                    role_x,
                    middle,
                    anchor="w",
                    text=self.fit(
                        self.owner(row), widths[2] - (role_x - x_kind) - px(4)
                    ),
                    font=self.text_font,
                    fill=self.text_color,
                    tags=("role_text",),
                )
            else:
                canvas.create_text(
                    x_kind + px(6),
                    middle,
                    anchor="w",
                    text=self.owner(row),
                    font=self.text_font,
                    fill=self.text_color,
                    tags=("role_text",),
                )
            canvas.create_text(
                x_effect + px(6),
                middle,
                anchor="w",
                text=self.fit(
                    " ".join(row["effect_cn"].split()), widths[3] - px(10)
                ),
                font=self.text_font,
                fill=self.text_color,
                tags=("effect_text",),
            )
        canvas.configure(
            scrollregion=(
                0,
                0,
                total,
                max(1, len(self.visible_order) * self.row_height),
            )
        )

    def resize(self, event):
        if event.width > 1 and event.width != self._width:
            self._width = event.width
            self.draw()

    def wheel(self, event):
        if event.delta:
            self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
        return "break"

    def row_at(self, y):
        if y < 0:
            return None
        index = int(y // self.row_height)
        return self.visible_order[index] if index < len(self.visible_order) else None

    def hit_row(self, event):
        return self.row_at(self.canvas.canvasy(event.y))

    def filter_rows(self, *_):
        self.tooltip.hide()
        rank_index = self.rarity.current()
        rank = RANKS[rank_index - 1] if rank_index > 0 else None
        unique = (None, False, True)[self.kind.current()]
        rows = search(self.query.get(), rank, unique)
        self.visible_order = [str(row["id"]) for row in rows]
        self.visible = {str(row["id"]): row for row in rows}
        self.draw()
        self.canvas.yview_moveto(0)
        self.summary.config(
            text=f"显示 {len(rows)} / {len(self.database)}"
            if rows
            else f"无匹配结果 · 共 {len(self.database)} 项"
        )
