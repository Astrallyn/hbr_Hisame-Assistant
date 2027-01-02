"""任务页战斗方式选择。选择已存版本时不触碰编辑器中的草稿。"""

from copy import deepcopy
from tkinter import ttk, messagebox

from . import axis_store, party_data
from .appearance import Canvas
from .catalog import read_json
from .settings import (
    BASIC,
    SKIRMISH_STRATEGIES,
    SKIRMISH,
    SPIRAL,
    SPIRAL_BATTLES,
    SPIRAL_AUTO_MODES,
    SPIRAL_ENERGY_ACTIONS,
    SPIRAL_SUPPLIES,
)
from .ui_kit import BG, card, button, frame, label, font, px, TEAL, CARD, PALE, MUTED


def checked_axis(doc, skills, *, spiral=False):
    """绑定独立副本，防止任务执行过程中被编辑、另存或切换。"""
    snapshot = deepcopy(doc)
    axis_store.executable(snapshot, skills)
    if not axis_store.same_team(snapshot["team"], party_data.current(spiral=spiral)):
        raise ValueError("所选轴与最近读取的队伍不一致，请核对角色与技能。")
    return snapshot


def load_record(record):
    path, name, updated, _ = record
    doc = read_json(path)
    if doc["name"] != name or doc["updated"] != updated:
        raise ValueError("列表已变化，请重新选择战斗轴。")
    return doc


class SpiralPicker:
    def __init__(self, parent, app, key, column):
        self.app = app
        self.key = key
        self.name = SPIRAL_BATTLES[key]
        self.profile = deepcopy(app.cfg.spiral_combat[key])
        self.records = []
        box = frame(parent)
        box.grid(row=0, column=column, sticky="ew", padx=(px(10 * column), 0))
        parent.columnconfigure(column, weight=1, uniform="battles")
        label(box, self.name, 11, bold=True).pack(fill="x")
        self.mode = ttk.Combobox(
            box,
            values=(*(f"AUTO {mode}" for mode in SPIRAL_AUTO_MODES), "自定义战斗轴"),
            state="readonly",
            width=10,
            font=font(),
        )
        self.mode.pack(fill="x", pady=px(5))
        self.mode.bind("<<ComboboxSelected>>", self.switch)
        self.picker = ttk.Combobox(
            box, width=10, font=font(), state="disabled", postcommand=self.reload
        )
        self.picker.pack(fill="x")
        self.picker.bind("<<ComboboxSelected>>", self.choose)

    def reload(self):
        self.records = axis_store.available(self.key, dual=False)
        self.picker["values"] = [axis_store.record_name(r, self.key) for r in self.records]

    def switch(self, event=None):
        if self.app.control:
            return self.refresh()
        index = self.mode.current()
        if 0 <= index < len(SPIRAL_AUTO_MODES):
            self.profile.strategy = "AUTO"
            self.profile.auto_mode = SPIRAL_AUTO_MODES[index]
            return self.app.update_summary()
        if self.key == "mob":
            self.profile.strategy = "战斗轴"
            order = self.app.spiral_page.battles.order
            if order.plan.has_mob:
                order.enabled.set(True)
                order.change()
            else:
                self.app.update_summary()
                self.app.spiral_page.edit_battle("order")
            return
        if not self.profile.axis_doc:
            self.reload()
            if not self.records:
                self.refresh()
                return self.app.spiral_page.edit_battle(self.key)
        self.profile.strategy = "战斗轴"
        self.app.update_summary()

    def choose(self, event=None):
        idx = self.picker.current()
        if self.app.control or not 0 <= idx < len(self.records):
            return self.refresh()
        try:
            doc = load_record(self.records[idx])
            if doc.get("dual"):
                raise ValueError("请在「战斗顺序 → 双体 BOSS」中选择双体专用轴。")
            axis_store.executable(doc, self.app.data["skills"])
        except Exception as exc:
            self.refresh()
            return messagebox.showwarning(self.name, str(exc), parent=self.app.root)
        self.profile.axis_doc = doc
        self.app.spiral_page.battles.load_profile(self.key)
        self.app.log(f"{self.name} · 已选择「{doc['name']}」· {len(doc['turns'])} 行")
        self.app.update_summary()

    def refresh(self):
        locked = self.app.control is not None
        auto = self.profile.strategy == "AUTO"
        self.mode.configure(state="disabled" if locked else "readonly")
        self.mode.set(self.profile.description if auto else "自定义战斗轴")
        self.picker.configure(state="disabled" if locked or auto else "readonly")
        if auto:
            self.picker.pack_forget()
            self.picker.set("游戏内 AUTO")
            return
        self.picker.pack(fill="x")
        order = self.app.spiral_page.battles.order.plan
        if self.key == "mob" and order.enabled and order.has_mob and order.loop:
            self.picker.configure(state="disabled")
            self.picker.set("按战斗编排执行")
            return
        self.reload()
        doc = self.profile.axis_doc
        if doc:
            for i, (_, name, updated, _) in enumerate(self.records):
                if (name, updated) == (doc["name"], doc.get("updated")):
                    self.picker.current(i)
                    return
            self.picker.set("已选副本 · " + doc["name"])
        else:
            self.picker.set("请选择已存战斗轴" if self.records else "暂无已存战斗轴")


class TaskCombat:
    def __init__(self, parent, app):
        self.app = app
        self.strategy = app.vars["strategy"]
        self.records = []
        self.skirmish = (
            app.cfg.last_task_mode if app.cfg.is_spiral else app.cfg.mode
        ) == SKIRMISH
        self.choices = {False: "AUTO", True: "AUTO"}
        holder = frame(parent)
        holder.pack(fill="x", pady=(0, px(12)))
        # 梦幻螺旋的战斗设置比普通任务高，窗口较矮时会挤掉下方日志。
        # 将设置区限制为可滚动视口，日志按自身请求高度显示。
        self.viewport = Canvas(
            holder, highlightthickness=0, bd=0, bg=BG, height=px(160)
        )
        scroll = ttk.Scrollbar(holder, command=self.viewport.yview)
        scroll.pack(side="right", fill="y")
        self.viewport.pack(side="left", fill="both", expand=True)
        self.viewport.config(yscrollcommand=scroll.set)
        container = card(self.viewport)
        self.card = container
        window = self.viewport.create_window((0, 0), window=container, anchor="nw")
        self.viewport.bind(
            "<Configure>", lambda e: self.viewport.itemconfig(window, width=e.width)
        )
        container.bind(
            "<Configure>",
            lambda e: self.viewport.config(scrollregion=self.viewport.bbox("all")),
        )
        self.spiral = frame(container)
        self.pickers = {
            key: SpiralPicker(self.spiral, app, key, i)
            for i, key in enumerate(SPIRAL_BATTLES)
        }
        route = frame(self.spiral)
        route.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(px(7), 0))
        label(route, "跑图 AUTO", 10, bold=True).pack(side="left")
        self.auto_mode = ttk.Combobox(
            route,
            values=SPIRAL_AUTO_MODES,
            textvariable=app.vars["spiral_mob_auto"],
            width=9,
            font=font(),
            state="readonly",
        )
        self.auto_mode.pack(side="left", padx=px(7))
        label(route, "补给", 10, bold=True).pack(side="left")
        self.supply = ttk.Combobox(
            route,
            values=SPIRAL_SUPPLIES,
            textvariable=app.vars["spiral_supply"],
            width=17,
            font=font(9),
            state="readonly",
        )
        self.supply.pack(side="left", fill="x", expand=True, padx=(px(4), 0))
        from .spiral_route_ui import toggle

        swap = frame(self.spiral)
        swap.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(px(5), 0))
        self.boss_swap, swap_button = toggle(
            swap, "BOSS 前用储备战斗卡替换掉落卡", app.cfg.spiral_boss_swap
        )
        energy = frame(self.spiral)
        energy.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(px(5), 0))
        label(energy, "能量用尽", 10, bold=True).pack(side="left")
        self.energy_choices = []
        for text, key in (("BOSS 前", "spiral_energy_before"), ("BOSS 后", "spiral_energy_after")):
            label(energy, text, 9, MUTED).pack(side="left", padx=(px(7), px(3)))
            choice = ttk.Combobox(
                energy, values=SPIRAL_ENERGY_ACTIONS, textvariable=app.vars[key],
                width=6, font=font(9), state="readonly",
            )
            choice.pack(side="left", fill="x", expand=True)
            self.energy_choices.append(choice)
        self.spiral_note = label(self.spiral, "", 9, MUTED)
        self.spiral_note.grid(
            row=4, column=0, columnspan=2, sticky="ew", pady=(px(6), 0)
        )
        self.actions = [swap_button]
        self.regular = box = frame(container)
        bar = frame(box)
        bar.pack(fill="x")
        label(bar, "战斗方式", 13, bold=True).pack(side="left")
        self.buttons = {}
        self.options = frame(bar)
        self.options.pack(side="right")
        for index, name in enumerate(SKIRMISH_STRATEGIES):
            b = button(self.options, name, lambda value=name: self.strategy.set(value))
            b.grid(row=0, column=index, padx=(px(4), 0))
            self.buttons[name] = b
        self.picker = ttk.Combobox(
            box, state="readonly", font=font(), width=12, postcommand=self.reload
        )
        self.picker.pack(fill="x", pady=(px(9), px(4)))
        self.picker.bind("<<ComboboxSelected>>", self.choose)
        self.note = label(box, "", 9, MUTED)
        self.note.pack(fill="x")
        self.bind_wheel(self.viewport)

    def bind_wheel(self, widget):
        def wheel(event):
            if self.card.winfo_height() > self.viewport.winfo_height():
                self.viewport.yview_scroll(-1 if event.delta > 0 else 1, "units")
            return "break"

        widget.bind("<MouseWheel>", wheel, add="+")
        for child in widget.winfo_children():
            self.bind_wheel(child)

    def reload(self):
        self.records = axis_store.listing()
        self.picker["values"] = [
            f"{name}  ·  {count} 行" for _, name, _, count in self.records
        ]

    def spiral_profiles(self):
        return {key: deepcopy(row.profile) for key, row in self.pickers.items()}

    def refresh(self):
        axis = self.app.axis
        active = axis.active
        strategy = self.strategy.get()
        skirmish = self.app.vars["mode"].get() == SKIRMISH
        if self.app.vars["mode"].get() != SPIRAL and skirmish != self.skirmish:
            self.choices[self.skirmish] = strategy
            self.skirmish = skirmish
            strategy = self.choices[skirmish]
            self.strategy.set(strategy)
        if self.app.vars["mode"].get() == SPIRAL:
            self.regular.pack_forget()
            self.spiral.pack(fill="x")
            self.auto_mode.configure(
                state="disabled" if self.app.control else "readonly"
            )
            self.supply.configure(state="disabled" if self.app.control else "readonly")
            for choice in self.energy_choices:
                choice.configure(state="disabled" if self.app.control else "readonly")
            for row in self.pickers.values():
                row.refresh()
            for btn in self.actions:
                btn.config(state="disabled" if self.app.control else "normal")
            note = self.team_note()
            order = self.app.spiral_page.battles.order.plan
            if order.enabled:
                info = order.description()
                if order.has_mob and self.pickers["mob"].profile.strategy == "AUTO":
                    info = "道中 AUTO · 已暂停道中编排"
                note = info + ("\n" + note if note else "")
            if note:
                self.spiral_note.config(text=note)
                self.spiral_note.grid()
            else:
                self.spiral_note.grid_remove()
            return
        self.spiral.pack_forget()
        self.regular.pack(fill="x")
        if skirmish:
            self.buttons[BASIC].grid()
        else:
            self.buttons[BASIC].grid_remove()
        self.buttons["战斗轴"].config(text="自定义战斗轴" if skirmish else "战斗轴")
        locked = self.app.control is not None
        for name, btn in self.buttons.items():
            selected = strategy == name
            btn.config(
                bg=TEAL if selected else PALE,
                fg=CARD if selected else TEAL,
                disabledforeground=CARD if selected else MUTED,
                state="disabled" if locked else "normal",
            )
        auto = strategy == "AUTO"
        self.picker.config(
            state="disabled" if locked or strategy != "战斗轴" else "readonly"
        )
        if strategy == BASIC:
            self.picker.set("全程普攻")
            self.note.config(
                text="关闭 AUTO，每个我方回合直接开始行动，不换人、不选技能。"
            )
            return
        if auto:
            self.picker.set("游戏内 AUTO")
            self.note.config(
                text="前四场 AUTO，第四场选卡时关闭 AUTO，手选第一张卡。"
                if skirmish
                else "进入战斗后自动开启 AUTO，无需选择战斗轴。"
            )
            return
        self.reload()
        if active:
            idx = next(
                (
                    i
                    for i, (_, name, updated, _) in enumerate(self.records)
                    if name == active["name"] and updated == active.get("updated")
                ),
                None,
            )
            if idx is None:
                self.picker.set(
                    f"已选副本  ·  {active['name']}  ·  {len(active['turns'])} 行"
                )
                self.note.config(text="原轴已更新或移除。可在下拉框重新选择已存版本。")
                return
            self.picker.current(idx)
        elif axis.actions:
            self.picker.set("旧版战斗轴  ·  已保存的配置")
        else:
            self.picker.set("请选择已存战斗轴" if self.records else "暂无已存战斗轴")
            self.note.config(text="请从列表选择，或到「战斗轴」页新建并保存。")
            return
        self.note.config(
            text="前四场分别从第 1 行执行。请先关闭游戏内 AUTO。"
            if skirmish
            else "每场从第 1 行执行。请先关闭游戏内 AUTO。"
        )

    def team_note(self):
        order = self.app.spiral_page.battles.order.plan
        selected = [
            row
            for row in self.pickers.values()
            if row.profile.strategy == "战斗轴" and row.profile.axis_doc
            and not (row.key == "mob" and order.enabled and order.loop)
        ]
        if not selected:
            return ""
        try:
            team = party_data.current(spiral=True)
            different = [
                row.name
                for row in selected
                if not axis_store.same_team(row.profile.axis_doc["team"], team)
            ]
        except (OSError, ValueError, KeyError, TypeError):
            return "尚未读取战斗队伍，执行前需核对角色与技能。"
        if different:
            return "、".join(different) + " · 与最近读取的战斗队伍不符"
        return "已核对最近读取的战斗队伍，实机执行前需再次确认。"

    def choose(self, event=None):
        idx = self.picker.current()
        if self.app.control or idx < 0 or idx >= len(self.records):
            return self.refresh()
        name = self.records[idx][1]
        try:
            doc = load_record(self.records[idx])
            selected = checked_axis(doc, self.app.data["skills"])
        except Exception as exc:
            self.refresh()
            return messagebox.showwarning(
                "无法选择战斗轴", f"「{name}」未选中。{exc}", parent=self.app.root
            )
        self.app.axis.active = selected
        self.app.axis.actions = []
        self.strategy.set("战斗轴")
        self.app.log(f"已选择战斗轴 · {name} · {len(selected['turns'])} 行")
