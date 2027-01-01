"""从静态文件或目标客户区取帧。只读测试与运行共用 Detector。"""

from tkinter import ttk, filedialog, messagebox
from .ui_kit import frame, label, button, card, px, font, NAVY, MUTED, TEXT
from .appearance import Text, Canvas
from .vision import labels, required, template_path, save_template, Detector, recognize
from .window import GameWindow, SIZE_HINT, normalize_frame

NAMES = dict(
    home="强化 / 养成",
    orb_menu="光球 BOSS",
    boss="BOSS 组别",
    orb="光球类型",
    challenge="挑战",
    ok="确认 OK",
    item="道具按钮",
    item_selected="道具选中标记",
    multiplier_selected="倍率选中标记",
    deploy="出击",
    auto_on="AUTO 已开启",
    auto_off="AUTO 未开启",
    attack="攻击按钮",
    result="战斗胜利",
    next="结算继续",
    prompt="再次挑战吗",
    again="再次挑战按钮",
    quit="放弃",
    slot_1="前排 1",
    slot_2="前排 2",
    slot_3="前排 3",
    blocked="异常提示",
    orb_detail="目标详情",
    challenge_notice="挑战确认页",
    team_screen="出击前队伍页",
    multiplier_page="奖励倍率页",
    cost_checked="消耗与结余一致",
    increase="增加倍率",
    decrease="减少倍率",
    item_page="选择道具页",
    orb_left="前一张",
    orb_right="后一张",
)


NAMES.update({f"target_{i}":f"友方目标位置 {i}" for i in range(1,7)})

class Calibration:
    def __init__(self, parent, app):
        self.app, self.image, self.box = app, None, None
        self.start = self.rect = self.words = None
        self.scale = 1
        main = card(parent)
        main.pack(fill="both", expand=True)
        bar = frame(main)
        bar.pack(fill="x")
        label(bar, "画面识别", 14, bold=True).pack(side="left")
        button(bar, "后台截图", self.capture, "primary").pack(side="right")
        self.visible_button = button(bar, "前台只读 · 延时 4 秒", self.delayed)
        self.visible_button.pack(side="right", padx=(px(8), 0))
        button(bar, "打开本地截图", self.open).pack(side="right", padx=px(8))
        self.report = label(main, "请提供 1280 × 720 客户区画面，截图仅在本地处理。", 9, MUTED)
        self.report.pack(fill="x", pady=px(7))
        body = frame(main)
        body.pack(fill="both", expand=True)
        panel = frame(body, width=px(260))
        panel.pack(side="right", fill="y", padx=(px(14), 0))
        panel.pack_propagate(False)
        label(panel, "识别目标", 10, bold=True).pack(fill="x")
        self.keys = {}
        self.combo = ttk.Combobox(panel, state="readonly", font=font(9), width=24)
        self.combo.pack(fill="x", pady=px(6))
        self.combo.bind("<<ComboboxSelected>>", self.describe)
        self.hint = label(panel, "", 9, MUTED, justify="left", wraplength=px(247), height=4)
        self.hint.pack(fill="x")
        row = frame(panel)
        row.pack(fill="x", pady=px(5))
        button(row, "保存框选", self.save, "secondary").pack(side="left")
        button(row, "清除模板", self.clear).pack(side="right")
        label(panel, "当前识别结果", 10, bold=True).pack(fill="x", pady=px(6))
        self.output = Text(
            panel,
            font=font(9),
            bg="#F4F7FA",
            fg=TEXT,
            insertbackground=TEXT,
            bd=0,
            wrap="word",
            padx=px(7),
            pady=px(6),
            height=3,
            state="disabled",
        )
        self.output.pack(fill="both", expand=True)
        self.canvas = Canvas(
            body, bg=NAVY, highlightthickness=0, cursor="crosshair", width=100, height=90
        )
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self.paint)
        self.canvas.bind("<ButtonPress-1>", self.down)
        self.canvas.bind("<B1-Motion>", self.drag)
        self.canvas.bind("<ButtonRelease-1>", self.drag)
        label(
            main,
            "拖动框选固定位置的小图标或按钮。标有 * 的项目必须校准，其他项目优先使用已保存模板。"
            "  按钮以框选中心为点击点。",
            9,
            MUTED,
        ).pack(fill="x", pady=(px(9), 0))

    def refresh(self, cfg):
        old = self.keys.get(self.combo.get())
        self.cfg = cfg
        need = required(cfg)
        self.keys = {}
        for key, names in labels(cfg, self.app.data["skills"]).items():
            saved = template_path(cfg, key).is_file()
            title = NAMES.get(key, (names[0] if names else key))
            title = ("* " if key in need else "") + title + ("  ✓" if saved else "")
            if title in self.keys:
                title += " " + key
            self.keys[title] = key
        self.combo["values"] = list(self.keys)
        missing = [k for k in need if not template_path(cfg, k).exists()]
        first = old if old in self.keys.values() else (missing or ["home"])[0]
        self.combo.current(list(self.keys.values()).index(first))
        self.report.config(
            text="待校准   "
            + (
                "   /   ".join(NAMES.get(k, k) for k in missing)
                or "无需另填必选模板，请用截图核对对应页面的识别结果"
            )
        )
        self.describe()
        if self.image is not None and self.words is not None:
            self.evaluate()

    def describe(self, *_):
        key = self.keys[self.combo.get()]
        names = labels(self.cfg, self.app.data["skills"])[key]
        info = "、".join(names) or "内置布局识别，可额外校准模板"
        if key.startswith("target_"):
            info = "需框选目标选择页的友方头像"
        self.hint.config(text=f"{key}\n{info}")

    def delayed(self):
        title = self.cfg.title
        self.visible_button.config(state="disabled")
        self.report.config(text="请在 4 秒内切回游戏，保持窗口无遮挡，读取完成后切回助手查看。")

        def get_frame():
            self.visible_button.config(state="normal")
            self.report.config(text="前台只读校准，不发送窗口消息。")
            self.app.background(lambda: GameWindow(title).visible_frame(), self.show)

        self.canvas.after(4000, get_frame)

    def capture(self):
        self.app.background(lambda: GameWindow(self.cfg.title).capture(), self.show)

    def open(self):
        path = filedialog.askopenfilename(filetypes=[("图片", "*.png *.jpg *.jpeg *.bmp")])
        if path:
            import cv2
            import numpy as np

            self.show(cv2.imdecode(np.fromfile(path, np.uint8), 1))

    def show(self, bgr):
        if bgr is None:
            return messagebox.showwarning("截图读取失败", f"请使用 {SIZE_HINT} 的客户区截图")
        try:
            bgr = normalize_frame(bgr)
        except ValueError as exc:
            return messagebox.showwarning("尺寸不符", f"{exc}，不包含标题栏")
        self.image, self.words, self.box, self.start = bgr, None, None, None
        self.paint()
        self.write("识别中…")

        def done(words):
            if self.image is bgr:
                self.words = words
                self.evaluate()

        self.app.background(lambda: recognize(bgr), done)

    def write(self, text):
        self.output.config(state="normal")
        self.output.delete("1.0", "end")
        self.output.insert("end", text)
        self.output.config(state="disabled")

    def evaluate(self):
        try:
            screen = Detector(self.cfg, self.app.data["skills"]).scan(self.image, self.words)
            hits = "\n".join(f"{NAMES.get(k, k)}  ({x}, {y})" for k, (x, y) in screen.hits.items())
            self.write(
                (("停止 · " + screen.warning + "\n") if screen.warning else "")
                + "命中  "
                + (hits or "无")
                + "\n\n"
                + "\n".join(f"{s:.0%}  {w}" for w, _, s in self.words)
            )
        except Exception as exc:
            self.write(str(exc))

    def paint(self, *_):
        from PIL import Image, ImageTk

        c = self.canvas
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if self.image is None:
            c.create_text(
                w // 2, h // 2, text="等待游戏截图   ·   1280 × 720", fill="#B4C9DF", font=font(12)
            )
            return
        self.scale = min(w / 1280, h / 720)
        sw, sh = max(1, int(1280 * self.scale)), max(1, int(720 * self.scale))
        self.ox, self.oy = (w - sw) // 2, (h - sh) // 2
        self.photo = ImageTk.PhotoImage(Image.fromarray(self.image[:, :, ::-1]).resize((sw, sh)))
        c.create_image(self.ox, self.oy, image=self.photo, anchor="nw")
        self.draw_box()

    def point(self, e):
        return (
            min(1280, max(0, round((e.x - self.ox) / self.scale))),
            min(720, max(0, round((e.y - self.oy) / self.scale))),
        )

    def down(self, e):
        if self.image is not None:
            self.start = self.point(e)
            self.box = None
            self.draw_box()

    def drag(self, e):
        if self.start is not None:
            x, y = self.point(e)
            x0, y0 = self.start
            self.box = min(x, x0), min(y, y0), abs(x - x0), abs(y - y0)
            self.draw_box()

    def draw_box(self):
        self.canvas.delete("region")
        if self.box:
            x, y, w, h = self.box
            a, b = self.ox + x * self.scale, self.oy + y * self.scale
            self.canvas.create_rectangle(
                a, b, a + w * self.scale, b + h * self.scale, tags="region", outline="#39FFD1", width=2
            )

    def save(self):
        if not self.box:
            return messagebox.showinfo("模板", "先在图片上拖动框选目标")
        try:
            save_template(self.cfg, self.keys[self.combo.get()], self.image, self.box)
            self.refresh(self.cfg)
        except Exception as exc:
            messagebox.showerror("校准失败", str(exc))

    def clear(self):
        path = template_path(self.cfg, self.keys[self.combo.get()])
        if path.exists() and messagebox.askyesno("清除模板", "删除当前目标的校准截图？"):
            path.unlink()
            path.with_suffix(".png").unlink(missing_ok=True)
            self.refresh(self.cfg)
