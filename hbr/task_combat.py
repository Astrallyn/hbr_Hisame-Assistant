"""任务页战斗方式选择。选择已存版本时不触碰编辑器中的草稿。"""

from copy import deepcopy
from tkinter import ttk, messagebox

from . import axis_store, party_data
from .catalog import read_json
from .settings import BASIC, SKIRMISH_STRATEGIES, SKIRMISH
from .ui_kit import card, button, frame, label, font, px, TEAL, CARD, PALE, MUTED


def checked_axis(doc, skills):
    """绑定独立副本，防止任务执行过程中被编辑、另存或切换。"""
    snapshot = deepcopy(doc)
    axis_store.executable(snapshot, skills)
    if not axis_store.same_team(snapshot["team"], party_data.current()):
        raise ValueError("所选轴与最近读取的队伍不一致，请核对角色与技能。")
    return snapshot


class TaskCombat:
    def __init__(self, parent, app):
        self.app = app
        self.strategy = app.vars["strategy"]
        self.records = []
        self.skirmish = app.vars["mode"].get() == SKIRMISH
        self.choices = {False: "AUTO", True: "AUTO"}
        box = card(parent)
        box.pack(fill="x", pady=(0, px(12)))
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

    def reload(self):
        self.records = axis_store.listing()
        self.picker["values"] = [
            f"{name}  ·  {count} 行" for _, name, _, count in self.records
        ]

    def refresh(self):
        axis = self.app.axis
        active = axis.active
        strategy = self.strategy.get()
        skirmish = self.app.vars["mode"].get() == SKIRMISH
        if skirmish != self.skirmish:
            self.choices[self.skirmish] = strategy
            self.skirmish = skirmish
            strategy = self.choices[skirmish]
            self.strategy.set(strategy)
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

    def choose(self, event=None):
        idx = self.picker.current()
        if self.app.control or idx < 0 or idx >= len(self.records):
            return self.refresh()
        path, name, updated, _ = self.records[idx]
        try:
            doc = read_json(path)
            if doc["name"] != name or doc["updated"] != updated:
                raise ValueError("列表已变化，请重新选择战斗轴。")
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
