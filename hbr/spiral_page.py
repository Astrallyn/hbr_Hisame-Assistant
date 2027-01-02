"""梦幻螺旋独立页。窗口、输入、超时和快捷键与助手共用。"""

from copy import deepcopy
from tkinter import StringVar, messagebox, ttk

from . import axis_store
from .axis_ui import AxisEditor, compact
from .catalog import read_json
from .spiral_order_ui import OrderEditor
from .spiral_route_ui import RouteEditor, toggle
from .spiral_counter import RouteCounter
from .spiral_cards import ranks
from .settings import (
    INPUT_MODES,
    KEYS,
    SPIRAL,
    SPIRAL_BATTLES,
    SPIRAL_AUTO_MODES,
    SPIRAL_FLOORS,
    SPIRAL_MULTIPLIERS,
    SpiralBattle,
)
from .ui_kit import CARD, MUTED, PALE, TEAL, button, card, field, font, frame, label, px


class SpiralPage:
    title = SPIRAL

    def __init__(self, parent, app):
        self.app = app
        self.route = deepcopy(app.cfg.spiral_route)
        self.fallback_items = list(app.cfg.spiral_fallback_items)
        self.page = parent
        parent.columnconfigure(0, weight=55, uniform="cards")
        parent.columnconfigure(1, weight=45, uniform="cards")
        parent.rowconfigure(0, weight=1)
        self.left = left = card(parent)
        left.config(pady=px(6))
        left.grid(row=0, column=0, sticky="nsew", padx=(0, px(12)))
        heading = frame(left)
        heading.pack(fill="x")
        label(heading, self.title, 14, bold=True).pack(side="left")
        button(heading, "刷新窗口", app.refresh_windows).pack(side="right")
        self.battle_button = button(heading, "战斗编排", self.edit_battle, "secondary")
        self.battle_button.pack(side="right", padx=px(8))
        route_button = button(heading, "路线编辑", self.edit_route, "secondary")
        route_button.pack(side="right")
        button(heading, "潜能数据库", app.show_spiral_latents, "secondary").pack(
            side="right", padx=(0, px(8))
        )
        app.combat.actions.append(route_button)

        form = frame(left)
        form.pack(fill="x", pady=(px(3), 0))
        for i in range(6):
            form.columnconfigure(i, weight=1, uniform="inputs")

        def control(key, text, row, col, options=None, span=2, edit=False):
            return field(form, text, app.vars[key], row, col, options, edit, span)

        self.window = control("title", "窗口标题 · 完全匹配", 0, 0, (), 4, True)
        self.window["values"] = app.title_input["values"]
        self.input = control("input_mode", "输入方式", 0, 4, INPUT_MODES)
        self.input.bind("<<ComboboxSelected>>", lambda _: app.mode_change())
        items = frame(form)
        items.grid(row=1, column=0, columnspan=2, sticky="ew", padx=px(5))
        label(items, "道具消耗顺序", 9, MUTED).pack(fill="x", pady=(0, px(3)))
        self.item_button = button(items, "", self.edit_items, "secondary")
        self.item_button.config(padx=px(3), pady=px(3))
        self.item_button.pack(fill="x")
        app.combat.actions.append(self.item_button)
        control("spiral_multiplier", "奖励倍率 · 最高 5 倍", 1, 2, SPIRAL_MULTIPLIERS)
        control("spiral_start_floor", "开始层数", 1, 4, SPIRAL_FLOORS)
        self.cards = button(form, "选择优先增益卡", app.edit_spiral_cards, "secondary")
        self.cards.grid(
            row=2, column=0, columnspan=3, sticky="ew", padx=px(5)
        )
        button(form, "国服地图", app.show_spiral_maps, "secondary").grid(
            row=2, column=3, columnspan=3, sticky="ew", padx=px(5)
        )
        reserve = frame(form)
        reserve.grid(row=3, column=0, columnspan=6, sticky="ew", padx=px(5))
        self.reserve_single_use, reserve_button = toggle(
            reserve, "一次性增益卡强制储备", app.cfg.spiral_reserve_single_use
        )
        app.combat.actions.append(reserve_button)
        label(reserve, "关闭后，命中优先列表的一次性卡按普通卡处理。", 9, MUTED).pack(
            side="left", padx=(px(6), 0)
        )
        control("timeout", "界面超时 / 秒", 4, 0)
        control("battle_timeout", "战斗等待 / 秒", 4, 2)
        repeats = frame(form)
        repeats.grid(row=4, column=4, columnspan=2, sticky="ew", padx=px(5))
        label(repeats, "循环次数 · 常规", 9, MUTED).pack(fill="x", pady=(0, px(3)))
        self.repeat_var = StringVar(parent)
        self.repeat_input = ttk.Entry(repeats, textvariable=self.repeat_var, width=5, font=font())
        self.repeat_input.pack(side="left", fill="x", expand=True, padx=(0, px(4)))
        self.infinite, self.infinite_button = toggle(repeats, "无限循环", self.route.infinite)
        control("start_key", "开始", 5, 0, KEYS)
        control("pause_key", "暂停 / 继续", 5, 2, KEYS)
        control("stop_key", "停止", 5, 4, KEYS)

        # 保留最小窗口下的路线说明和操作按钮。
        for widget in form.grid_slaves():
            widget.grid_configure(pady=px(1))

        actions = frame(left)
        actions.pack(side="bottom", fill="x", pady=(px(3), 0))
        for i, (key, name) in enumerate(
            (("cycle", "一键循环"), ("enter", "进入选层页"), ("assist", "道中辅助"), ("pickup", "当前拾取"))
        ):
            actions.columnconfigure(i, weight=1, uniform="action")
            btn = button(
                actions,
                name,
                lambda k=key: app.start_spiral(k),
                "primary" if key == "cycle" else "secondary",
            )
            btn.config(padx=px(3), pady=px(6))
            btn.grid(row=0, column=i, sticky="ew", padx=(px(4) if i else 0, 0))
            app.combat.actions.append(btn)

        guide = frame(left, PALE, padx=px(10), pady=px(3))
        guide.pack(fill="x", pady=(px(3), 0))
        self.counter = RouteCounter(app.root)
        self.count_button = button(guide, "自动记战", self.counter.show, "primary")
        self.count_button.config(padx=px(9), pady=px(4))
        self.route_title = label(guide, "", 10, TEAL, True)
        self.route_title.pack(anchor="w")
        self.route_help = label(guide, "", 9, MUTED)
        self.route_help.pack(anchor="w")
        self.battles = SpiralBattles(parent, app)
        self.repeat_var.trace_add("write", self.update_repeat)
        self.infinite.trace_add("write", self.update_repeat)
        self.set_route(self.route)

    def set_route(self, route):
        infinite, repeats = route.infinite, route.repeats
        self.route = route
        if not route.enabled and self.counter.window is not None:
            self.counter.window.withdraw()
        self.repeat_var.set(str(repeats))
        self.infinite.set(infinite)

    def update_repeat(self, *_):
        locked = self.route.enabled or self.app.control is not None
        self.infinite_button.config(state="disabled" if locked else "normal")
        self.repeat_input.config(state="disabled" if locked or self.infinite.get() else "normal")
        if not self.route.enabled:
            self.route.infinite = self.infinite.get()
            if self.route.infinite:
                if self.repeat_var.get() != str(self.route.repeats):
                    self.repeat_var.set(str(self.route.repeats))
            else:
                value = self.repeat_var.get().strip()
                if not (1 <= len(value) <= 4 and value.isdecimal() and int(value) > 0):
                    self.route_title.config(text="请填写 1–9999 次或勾选无限循环")
                    return False
                self.route.repeats = int(value)
        self.route_title.config(text=self.route.description())
        return True

    def route_snapshot(self, spiral):
        if spiral and not self.update_repeat():
            raise ValueError("梦幻螺旋循环次数请填写 1–9999 或勾选无限循环")
        return deepcopy(self.route)

    @property
    def items(self):
        return [self.app.vars["spiral_item"].get(), *self.fallback_items]

    def edit_items(self):
        from .spiral_items_ui import ItemEditor

        if not self.app.control and not self.app.confirming:
            return ItemEditor(self)

    def edit_route(self):
        if not self.app.control and not self.app.confirming:
            return RouteEditor(self)

    def edit_battle(self, key=None):
        self.left.grid_remove()
        self.app.runtime.grid_forget()
        self.battles.page.grid(row=0, column=0, columnspan=2, sticky="nsew")
        self.battles.select(key or self.battles.key)

    def overview(self):
        self.battles.page.grid_remove()
        self.left.grid()

    def refresh(self):
        extra = f" +{len(self.fallback_items)}" if self.fallback_items else ""
        self.item_button.config(text=f"{self.items[0]}{extra}  ▾")
        self.update_repeat()
        if self.route.enabled and self.counter.legs:
            self.count_button.pack(side="right", before=self.route_title)
        else:
            self.count_button.pack_forget()
        self.route_help.config(text=(
            "一键循环从 51F 出击，按各局倍率执行并自动弹出记战窗口。"
            if self.route.enabled else "手动填写局数或勾选无限循环。每局战斗场数可在「路线编辑」中调整。"
        ))
        if self.app.vars["spiral_mob_auto"].get() == "FULL" and not self.app.combat.boss_swap.get():
            self.cards.config(text="优先级 · FULL 不生效")
        else:
            count = len(ranks(self.app.spiral_priority))
            self.cards.config(text=f"优先增益卡 · {count}" if count else "选择优先增益卡")
        self.input.config(state="disabled" if self.app.control else "readonly")
        self.battles.refresh()


class SpiralBattles:
    """两个编辑页各自保留草稿，只有明确启用时才替换对应战斗配置。"""

    def __init__(self, parent, app):
        self.app = app
        self.key = "order"
        self.page = frame(parent)
        header = frame(self.page, CARD, padx=px(10), pady=px(5))
        header.pack(fill="x", pady=(0, px(8)))
        self.back = compact(
            header, "‹ 返回螺旋设置", lambda: app.show(app.spiral_index)
        )
        self.back.pack(side="left", padx=(0, px(14)))
        self.tabs = {}
        self.panels = {}
        self.editors = {}
        for key, name in {"order": "战斗顺序", **SPIRAL_BATTLES}.items():
            tab = compact(header, name, lambda k=key: self.select(k))
            tab.pack(side="left", padx=px(3))
            self.tabs[key] = tab
            panel = self.panels[key] = frame(self.page)
            if key == "order":
                self.order = OrderEditor(panel, app)
            else:
                self.editors[key] = AxisEditor(panel, app, kind=key)
        self.auto = {
            mode: compact(header, "AUTO " + mode, lambda m=mode: self.apply(self.key, None, m), "secondary")
            for mode in SPIRAL_AUTO_MODES
        }
        self.save = compact(header, "保存配置", app.save, "primary")
        self.status = label(header, "", 10, TEAL, True)
        self.status.pack(side="left", fill="x", expand=True, padx=px(14))
        self.loaded = set()

    def select(self, key):
        self.key = key
        for kind, panel in self.panels.items():
            if kind == key:
                panel.pack(fill="both", expand=True)
            else:
                panel.pack_forget()
            self.tabs[kind].config(
                bg=TEAL if kind == key else PALE, fg=CARD if kind == key else TEAL
            )
        for option in self.auto.values():
            option.pack_forget()
        self.save.pack_forget()
        if key == "order":
            self.order.show()
            self.save.pack(side="right", before=self.status)
        else:
            for option in reversed(self.auto.values()):
                option.pack(side="right", before=self.status, padx=px(2))
        if key != "order" and key not in self.loaded:
            self.load_profile(key)
        if key != "order":
            self.editors[key].populate()
        self.refresh()

    def load_profile(self, key):
        self.loaded.add(key)
        doc = self.app.combat.pickers[key].profile.axis_doc
        editor = self.editors[key]
        if not doc or editor.dirty:
            return
        try:
            # 跨库轴只可另存。旧配置保留的不同版本仍按独立副本打开。
            path = next(
                (
                    record[0]
                    for record in axis_store.available(key)
                    if record[1:3] == (doc["name"], doc.get("updated"))
                    and axis_store.same_revision(read_json(record[0]), doc, editor.db)
                ),
                None,
            )
            # 和从轴库打开时一样，在绘制形态勾选框前迁移旧版鬼神化字段。
            editor.display(axis_store.decode(deepcopy(doc), doc["team"], editor.db), path)
            if not path:
                editor.status.config(text="已选副本 · 保存到本页轴库")
        except (KeyError, ValueError, OSError, TypeError) as exc:
            messagebox.showwarning(
                SPIRAL_BATTLES[key],
                f"无法载入已选轴，请检查队伍和头像。\n{exc}",
                parent=self.page,
            )

    def refresh(self):
        if self.key == "order":
            self.status.config(
                text="每趟从头执行" if self.order.plan.enabled else "使用默认战斗方式"
            )
            return
        profile = self.app.combat.pickers[self.key].profile
        if self.key == "mob" and profile.strategy == "战斗轴" and self.order.plan.enabled and self.order.plan.has_mob:
            self.status.config(text="按战斗编排执行")
        else:
            self.status.config(text="默认  ·  " + profile.description)
        for mode, option in self.auto.items():
            selected = profile.strategy == "AUTO" and profile.auto_mode == mode
            option.config(state="disabled" if self.app.control or selected else "normal")

    def apply(self, key, doc, mode=None):
        if self.app.control or self.app.confirming:
            return
        if doc and doc.get("dual"):
            if key != "boss":
                return messagebox.showwarning("双体战斗轴", "请在关底 BOSS 页编辑并启用双体轴。")
            previous = self.order.plan.special.copy()
            self.order.plan.special["dual"] = deepcopy(doc)
            if self.app.save():
                self.app.log(f"双体 BOSS · 已启用「{doc['name']}」，保留原单体设置")
            else:
                self.order.plan.special = previous
            self.order.refresh_special("dual")
            self.app.update_summary()
            return
        picker = self.app.combat.pickers[key]
        old = picker.profile
        picker.profile = (
            SpiralBattle("战斗轴", deepcopy(doc), old.auto_mode)
            if doc
            else SpiralBattle("AUTO", old.axis_doc, mode or old.auto_mode)
        )
        if self.app.save():
            self.app.log(f"{picker.name} · 已启用「{picker.profile.description}」")
        else:
            picker.profile = old
        self.app.update_summary()
