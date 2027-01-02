"""实机队伍与本地轴库。未启用的草稿不参与实际任务。"""

import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from threading import Event
from copy import deepcopy
import re
from PIL import Image, ImageTk, ImageDraw

from . import axis_store as store
from .appearance import Button, Canvas, Checkbutton, Listbox
from . import party_data
from .axis_special import KAREN_FORMS, can_change, changes_portrait, form_label
from .settings import AXIS_INPUTS, INPUT_MODES, RESTORE, SPIRAL, SPIRAL_BATTLES
from .task_combat import checked_axis
from .catalog import read_json, write_json
from .ui_kit import (
    frame,
    button,
    label,
    font,
    px,
    NAVY,
    TEAL,
    PALE,
    CARD,
    MUTED,
    TEXT,
    BG,
    RED,
    Tooltip,
)

SKIP_DEFAULT = "默认行动/跳过"
AXIS_GLOBAL_HINT = "只使用键盘，更加稳定，但需要保持前台"


def clear(parent):
    for w in parent.winfo_children():
        w.destroy()


def compact(parent, text, command, kind="normal"):
    b = button(parent, text, command, kind)
    b.config(padx=px(9), pady=px(5), font=font(9, True))
    return b


class AxisEditor:
    def __init__(self, parent, app, *, kind=None):
        self.app = app
        self.kind = kind
        self.library = store.library(kind)
        self.actions = [] if kind else list(app.cfg.axis)
        self.active = None if kind else deepcopy(app.cfg.axis_doc)
        self.path = None
        self.doc = None
        self.dirty = False
        self.latest = True
        self.query = tk.StringVar()
        self.name = tk.StringVar()
        self.name.trace_add("write", self.changed)
        self.query.trace_add("write", lambda *_: self.populate())
        sidebar = frame(
            parent, NAVY, width=px(206), padx=px(13), pady=px(7 if kind else 14)
        )
        sidebar.pack(side="left", fill="y", padx=(0, px(12)))
        sidebar.pack_propagate(False)
        (compact if kind else button)(
            sidebar, "＋  新建战斗轴", self.new, "primary"
        ).pack(fill="x")
        bar = frame(sidebar)
        bar.pack(fill="x", pady=(px(6 if kind else 14), px(4)))
        label(bar, "已存战斗轴", 11, CARD, True).pack(side="left")
        self.sort = Button(
            bar,
            text="最新 ↓",
            command=self.sort_by,
            bg=NAVY,
            fg="#91DACA",
            bd=0,
            font=font(9),
            cursor="hand2",
        )
        self.sort.pack(side="right")
        if not kind:
            label(sidebar, "按轴名搜索", 9, "#B6C6D5").pack(fill="x")
        else:
            label(sidebar, "搜索轴名", 9, "#B6C6D5").pack(anchor="w")
        ttk.Entry(sidebar, textvariable=self.query, font=font(10)).pack(
            fill="x", pady=(px(3), px(9))
        )
        tools = frame(sidebar)
        tools.pack(side="bottom", fill="x", pady=(px(9), 0))
        compact(tools, "导入", self.load).pack(side="left")
        self.refresh = compact(tools, "同步数据", app.sync)
        self.refresh.pack(side="right")
        self.cancel_read = Event()
        checks = frame(sidebar) if kind else sidebar
        if kind:
            checks.pack(side="bottom", fill="x", pady=(px(5), 0))
        self.read_button = compact(
            checks, "读取队伍" if kind else "读取当前队伍", self.read_team, "secondary"
        )
        self.od_check = compact(
            checks, "检测 OD" if kind else "检测 OD 可用等级", self.inspect_od
        )
        if kind:
            self.read_button.pack(side="left")
            self.od_check.pack(side="right")
        else:
            self.read_button.pack(side="bottom", fill="x", pady=(px(7), 0))
            self.od_check.pack(side="bottom", fill="x", pady=(px(7), 0))
        self.trial_button = compact(sidebar, "测试战斗轴", self.test_axis, "primary")
        self.trial_button.pack(side="bottom", fill="x", pady=(px(9), px(3)))
        # 测试单独选输入方式，不改动正式周回的配置。
        initial = app.cfg.input_mode
        self.trial_mode = tk.StringVar(
            value=RESTORE if initial == INPUT_MODES[0] else initial
        )
        self.trial_picker = ttk.Combobox(
            sidebar,
            textvariable=self.trial_mode,
            values=INPUT_MODES,
            state="readonly",
            font=font(10),
            width=12,
        )
        self.trial_picker.pack(side="bottom", fill="x")
        label(sidebar, "测试输入方式", 9, "#B6C6D5").pack(
            side="bottom", fill="x", pady=(px(9), px(3))
        )
        self.axis_input = ttk.Combobox(
            sidebar, textvariable=app.vars["axis_input"], values=AXIS_INPUTS,
            state="readonly", font=font(10), width=12,
        )
        self.axis_input.pack(side="bottom", fill="x")
        app.vars["axis_input"].trace_add("write", self.refresh_trial_mode)
        self.refresh_trial_mode()
        hint_row = frame(sidebar, NAVY)
        hint_row.pack(side="bottom", fill="x", pady=(px(6), px(3)))
        label(hint_row, "战斗轴执行 · 全局", 9, "#B6C6D5").pack(side="left")
        hint = label(
            hint_row, "？", 9, "#91DACA", True,
            cursor="question_arrow", takefocus=False,
        )
        hint.pack(side="left", padx=(px(3), 0))
        Tooltip(hint, AXIS_GLOBAL_HINT)
        self.listing = Listbox(
            sidebar,
            bd=0,
            highlightthickness=0,
            bg=NAVY,
            fg=CARD,
            selectbackground=TEAL,
            selectforeground=CARD,
            activestyle="none",
            font=font(10),
            exportselection=False,
            cursor="hand2",
        )
        self.listing.pack(fill="both", expand=True)
        self.listing.bind("<<ListboxSelect>>", self.open_selected)
        self.body = frame(parent, CARD, padx=px(15), pady=px(12))
        self.body.pack(fill="both", expand=True)
        self.new()

    def refresh_trial_mode(self, *_):
        follows = self.app.vars["axis_input"].get() == AXIS_INPUTS[0]
        self.trial_picker.config(state="readonly" if follows and not self.app.control else "disabled")

    @property
    def db(self):
        return self.app.data["skills"]

    def changed(self, *args):
        self.dirty = True
        if hasattr(self, "status") and self.status.winfo_exists():
            self.status.config(text="●  尚未保存", fg="#AC6423")

    def discard(self):
        scope = SPIRAL_BATTLES.get(self.kind, "普通任务")
        return not self.dirty or messagebox.askyesno(
            "未保存的战斗轴",
            f"{scope} · {self.name.get() or '未命名战斗轴'}\n离开后将丢弃当前修改，是否继续？",
        )

    def test_axis(self):
        self.app.start_trial(self.doc, self.name.get().strip() or "未命名战斗轴", self)

    def inspect_od(self):
        from .overdrive import inspect_window

        app = self.app
        if app.busy or app.control or app.confirming:
            return messagebox.showinfo("检测 OD", "已有任务运行中")
        title = app.vars["title"].get().strip()
        app.busy = True
        self.cancel_read.clear()
        self.od_check.config(state="disabled", text="只读检测中…")
        app.status.set("请切回游戏的 OD 菜单")

        def done(msg):
            app.busy = False
            app.status.set("待命")
            self.od_check.config(
                state="normal", text="检测 OD" if self.kind else "检测 OD 可用等级"
            )
            if not self.cancel_read.is_set():
                app.log(msg)
                messagebox.showinfo("OD 只读检测", msg)

        app.background(
            lambda: inspect_window(title, self.cancel_read.is_set), done, done
        )

    def read_team(self):
        app = self.app
        if app.busy or app.control or app.confirming:
            return messagebox.showinfo("读取队伍", "已有任务运行中")
        if not messagebox.askokcancel(
            "读取当前队伍",
            "请在手动战斗指令页关闭 AUTO。确认后请在 70 秒内切回游戏，保持前台且不要操作键鼠。\n\n"
            "将实际操作队伍换位、技能切换和向下键，短暂移动并复位鼠标，不会点击开始行动。按 F10 可停止。异常中断后请检查站位和技能形态。",
        ):
            return
        from .party_pages import scan

        title = app.vars["title"].get().strip()
        app.busy = True
        self.cancel_read.clear()
        self.read_button.config(state="disabled", text="读取中…")
        app.status.set("等候切回游戏")

        def report(msg):
            app.jobs.put((app.log, msg))
            if "站位已复原" in msg:
                app.jobs.put((app.status.set, "正在核对头像和技能"))
            elif "可见行" in msg:
                app.jobs.put((app.status.set, "正在读取队伍"))

        def done(result):
            app.busy = False
            app.status.set("待命")
            self.read_button.config(
                state="normal", text="读取队伍" if self.kind else "读取当前队伍"
            )
            if isinstance(result, str):
                return app.fail(result + "\n上次完整队伍已保留。请核对站位与技能形态。")
            if store.same_team(self.doc["team"], result):
                app.log("读取完成，队伍与当前轴匹配，技能顺序变化不影响执行")
            elif self.doc["team"]["members"]:
                messagebox.showinfo(
                    "读取完成",
                    "站位已复原。新建战斗轴后点「载入上次读取」可使用本次队伍，当前轴保持不变。",
                )
            else:
                self.attach_team(result)
                app.log("读取完成，已载入队伍，回合站位由你选择")

        app.background(
            lambda: scan(
                title, report, self.cancel_read.is_set, spiral=bool(self.kind)
            ),
            done,
            done,
        )

    def new(self):
        if self.discard():
            self.display(store.new_axis(), None)

    def attach_team(self, team=None):
        """保留空白草稿的轴名及已编排的回合、OD。"""
        if self.doc["team"]["members"]:
            return
        try:
            doc = deepcopy(self.doc)
            doc["team"] = deepcopy(
                team if team is not None else party_data.current(spiral=bool(self.kind))
            )
            typed_name = self.name.get()
            store.validate(doc, self.db, allow_pending_target=True)
            self.display(doc, self.path)
            self.name.set(typed_name)
            self.changed()
        except Exception as exc:
            messagebox.showwarning("载入队伍失败", str(exc))

    def sort_by(self):
        self.latest = not self.latest
        self.sort.config(text="最新 ↓" if self.latest else "最早 ↑")
        self.populate()

    def populate(self):
        rows = store.available(self.kind)
        q = self.query.get().strip().casefold()
        self.records = [
            r for r in (rows if self.latest else reversed(rows)) if q in r[1].casefold()
        ]
        self.listing.delete(0, "end")
        for i, record in enumerate(self.records):
            path, _, _, count = record
            name = store.record_name(record, self.kind)
            self.listing.insert("end", f"{count}行  ·  {name}")
            if path == self.path:
                self.listing.selection_set(i)
                self.listing.see(i)
        if not self.records:
            self.listing.insert("end", "无匹配结果" if q else "保存后可在这里打开")
            self.listing.itemconfig(0, fg="#A3B5C5")

    def open_selected(self, _=None):
        sel = self.listing.curselection()
        if not sel or not self.records:
            return
        path = self.records[sel[0]][0]
        if path == self.path:
            return
        if not self.discard():
            return self.populate()
        self.open_path(path, True)

    def open_path(self, path, internal=False):
        try:
            data = read_json(path)
            team = (
                party_data.current(spiral=bool(self.kind))
                if data["version"] == 1
                else None
            )
            doc = store.decode(data, team, self.db)
            if not internal:
                doc["name"] = doc.get("name") or path.stem
            self.display(doc, path if internal else None)
            if not internal:
                self.changed()
        except Exception as e:
            self.populate()
            messagebox.showerror("打开失败", str(e))

    def photo(self, team, m, size, *, alternate=False):
        k = team["key"]
        if (
            not re.fullmatch("[A-Za-z0-9_-]+", k)
            or m["avatar"] != f"{m['slot']}_avatar.png"
        ):
            raise ValueError("头像路径不正确")
        filename = f"{m['slot']}_change.png" if alternate else m["avatar"]
        with Image.open(party_data.TEAMS / k / filename) as src:
            im = src.convert("RGB").resize(
                (px(size), px(size)), Image.Resampling.LANCZOS
            )
        mask = Image.new("L", im.size)
        ImageDraw.Draw(mask).ellipse((0, 0, im.width - 1, im.height - 1), fill=255)
        im.putalpha(mask)
        return ImageTk.PhotoImage(im)

    def display(self, doc, path):
        team = doc["team"]
        images = {
            (m["slot"], sz): self.photo(team, m, sz)
            for m in team["members"]
            for sz in (54, 30)
        }
        self.images = images
        self.form_images = {}
        for person in team["members"]:
            actor = person["slot"]
            if changes_portrait(person) and (
                party_data.TEAMS / team["key"] / f"{actor}_change.png"
            ).is_file():
                self.form_images[actor] = (
                    images[actor, 30], self.photo(team, person, 30, alternate=True)
                )
        self.doc, self.path = doc, path
        borrowed = path is not None and path.parent != self.library
        self.name.set(doc["name"])
        self.dirty = False
        clear(self.body)
        bar = frame(self.body)
        bar.pack(fill="x")
        label(bar, "轴名", 10, TEXT, True).pack(side="left")
        ttk.Entry(bar, textvariable=self.name, font=font(), width=17).pack(
            side="left", padx=px(8), fill="x", expand=True
        )
        actions = [("启用副本" if borrowed else "保存并启用", self.enable, "primary")]
        if borrowed:
            actions.append(("另存到本库", self.copy, "secondary"))
        else:
            actions.extend([
                ("覆盖原轴" if path else "保存", self.save, "secondary"),
                ("另存为新轴" if path else "另存为", self.copy, "normal"),
            ])
        actions.append(("导出", self.export, "normal"))
        for title, fn, kind in actions:
            compact(bar, title, fn, kind).pack(side="right", padx=(px(4), 0))
        info = frame(self.body)
        info.pack(fill="x", pady=(px(8), px(6)))
        label(info, "实机队伍", 10, TEAL, True).pack(side="left")
        label(
            info,
            ("  " + team["read_at"].replace("T", "  ") + "    ·    点击头像查看技能")
            if team["members"]
            else "  尚未载入",
            9,
            MUTED,
        ).pack(side="left")
        status = "已存战斗轴" if path else "新建战斗轴"
        if borrowed:
            status = "来自普通轴库" if self.kind else "来自关底 BOSS 轴库"
        self.status = label(info, status, 9, TEAL)
        self.status.pack(side="right")
        people = frame(self.body)
        people.pack(fill="x")
        if not team["members"]:
            empty = frame(people, BG, pady=px(14), padx=px(16))
            empty.pack(fill="x")
            label(empty, "选择队伍来源", 12, TEXT, True).pack(anchor="w")
            actions = frame(empty)
            actions.pack(fill="x", pady=(px(7), 0))
            compact(actions, "读取当前队伍", self.read_team, "primary").pack(
                side="left"
            )
            compact(actions, "载入上次读取", self.attach_team, "secondary").pack(
                side="left", padx=px(8)
            )
            label(actions, "载入后，手动选择 T1 的角色和技能。", 9, MUTED).pack(
                side="left"
            )
        for idx, m in enumerate(team["members"]):
            n = idx + 1
            people.columnconfigure(idx, weight=1, uniform="party")
            color = "#E9F6F3" if idx < 3 else "#F0F3F8"
            tile = frame(people, color, pady=px(6))
            tile.grid(row=0, column=idx, padx=px(2), sticky="nsew")
            face = label(tile, image=images[n, 54])
            face.pack()
            label(tile, m["character"], 9, TEXT, True).pack()
            label(
                tile,
                ("前排" if idx < 3 else "后排") + f" {n}   ·   {len(m['skills'])} 技能",
                8,
                TEAL if idx < 3 else MUTED,
            ).pack()
            for w in (tile, *tile.winfo_children()):
                w.config(cursor="hand2")
                w.bind("<Button-1>", lambda e, who=n: self.preview(who, e))
        strip = frame(self.body)
        strip.pack(fill="x", pady=(px(10), px(6)))
        self.counter = label(strip, "", 12, TEXT, True)
        self.counter.pack(side="left")
        self.dual = tk.BooleanVar(strip, value=doc.get("dual", False))
        Checkbutton(strip, text="双体 · 左 1 / 右 2", variable=self.dual,
                    command=self.toggle_dual, font=font(9, True), bg=CARD, fg=TEAL,
                    activebackground=CARD, selectcolor=CARD, cursor="hand2").pack(side="left", padx=px(12))
        compact(strip, "＋ 添加回合", self.append, "secondary").pack(side="right")
        compact(strip, "复制末回合", lambda: self.append(True)).pack(
            side="right", padx=px(5)
        )
        bottom = frame(self.body)
        bottom.pack(side="bottom", fill="x", pady=(px(5), 0))
        self.hint = label(bottom, "", 9, MUTED)
        self.hint.pack(side="left")
        if path and not borrowed:
            compact(bottom, "移入回收站", self.remove, "stop").pack(side="right")
        holder = frame(self.body)
        holder.pack(fill="both", expand=True)
        self.canvas = Canvas(holder, highlightthickness=0, bg=CARD, height=px(100))
        scroll = ttk.Scrollbar(holder, command=self.canvas.yview)
        scroll.pack(side="right", fill="y")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.config(yscrollcommand=scroll.set)
        self.grid = frame(self.canvas, CARD)
        win = self.canvas.create_window((0, 0), window=self.grid, anchor="nw")
        self.canvas.bind(
            "<Configure>", lambda e: self.canvas.itemconfig(win, width=e.width)
        )
        self.grid.bind(
            "<Configure>",
            lambda e: self.canvas.config(scrollregion=self.canvas.bbox("all")),
        )
        self.populate()
        self.render()
        self.canvas.yview_moveto(0)

    def preview(self, n, event):
        m = store.member(self.doc, n)
        popup = tk.Menu(self.body, tearoff=False, font=font(10))
        popup.add_command(
            label=m["character"] + "   /   " + m["default"], state="disabled"
        )
        popup.add_separator()
        for item in m["skills"]:
            popup.add_command(
                label="  ⇄  ".join(f["name"] for f in item["forms"])
            )
        popup.tk_popup(event.x_root, event.y_root)

    def append(self, duplicate=False):
        turns = self.doc["turns"]
        if len(turns) >= 99:
            return messagebox.showinfo("回合", "最多 99 回合")
        turns.append(
            deepcopy(turns[-1]) if duplicate else store.blank(turns[-1]["front"])
        )
        self.changed()
        self.render()
        self.canvas.update_idletasks()
        self.canvas.yview_moveto(1)

    def drop(self, i):
        turns = self.doc["turns"]
        if len(turns) > 1:
            turns.pop(i)
            turns[0]["extra"] = False
        else:
            turns[0] = store.blank()
        self.changed()
        self.render()

    def turn_fields(self, i, row, selection, choices):
        area = frame(self.grid)
        area.grid(row=i, column=0, sticky="ns", padx=(0, px(4)), pady=px(3))

        def choose(e, field):
            text = e.widget.get()
            store.edit_turn_field(row, field, text)
            self.changed()
            self.render()

        pending_od = store.pending_od(row)
        od_value = "请选择 OD" if pending_od else row.get("od") or "无 OD"
        levels = (
            tuple(v for v in store.OD_OPTIONS if v.endswith("Bonus1"))
            if pending_od
            else store.OD_OPTIONS
        )
        for k, (field, value, values) in enumerate(
            (
                ("extra", selection, choices),
                ("od", od_value, ("无 OD", *levels)),
            )
        ):
            box = ttk.Combobox(
                area,
                width=11,
                values=values,
                state="readonly",
                font=font(9, True),
                justify="center",
                style="Axis.TCombobox",
                takefocus=True,
            )
            box.set(value)
            box.pack(fill="x", expand=True, pady=(px(2) if k else 0, 0))
            box.bind("<<ComboboxSelected>>", lambda e, f=field: choose(e, f))
            box.bind("<MouseWheel>", lambda e: "break")
            if k == 1 and row.get("od_auto"):
                box.state(["disabled"])

        line = frame(area, CARD)
        line.pack(fill="x", pady=(px(2), 0))
        label(line, "Alt 次数", 9, TEAL, True).pack(side="left")
        side = tk.StringVar(line, value=str(int(row.get("side_skill", 0))))

        def choose_side(*_):
            value = side.get()
            if not value or (
                value.isdecimal() and len(value) <= 2 and int(value) <= store.MAX_SIDE_USES
            ):
                row["side_skill"] = int(value or 0)
                self.changed()
            else:
                side.set(str(int(row.get("side_skill", 0))))

        trace = side.trace_add("write", choose_side)
        count = ttk.Spinbox(
            line, from_=0, to=store.MAX_SIDE_USES, textvariable=side,
            width=3, justify="center", font=font(9, True),
        )
        count.pack(side="right", fill="x", expand=True)
        count.bind("<Destroy>", lambda _: side.trace_remove("write", trace))
        count.bind("<FocusOut>", lambda _: side.set("0") if not side.get() else None)
        count.bind("<MouseWheel>", lambda _: "break")

    def change_field(self, cell, row, actor):
        if changes_portrait(store.member(self.doc, actor)):
            self.portrait_field(cell, row, actor)
            return
        active = tk.BooleanVar(cell, value=actor in row.get("changes", []))

        def toggle():
            changes = row.setdefault("changes", [])
            if active.get():
                changes.append(actor)
            else:
                changes.remove(actor)
            self.changed()
            self.render()

        Checkbutton(
            cell, text=form_label(store.member(self.doc, actor)), variable=active, command=toggle,
            font=font(9, True), fg=TEAL, bg=cell.cget("bg"), activebackground=CARD,
            selectcolor=CARD, cursor="hand2",
        ).pack()

    def portrait_field(self, cell, row, actor):
        key = str(actor)
        legacy = actor in row.get("changes", [])
        current = row.get("form_targets", {}).get(key, 0)
        choices = frame(cell)
        choices.pack(fill="x", pady=px(2))
        label(choices, "目标形态", 9, TEAL).pack(side="left")

        def choose(target):
            if actor in row.get("changes", []):
                row["changes"].remove(actor)
            if target:
                row.setdefault("form_targets", {})[key] = target
            else:
                row.get("form_targets", {}).pop(key, None)
            self.changed()
            self.render()

        portraits = self.form_images.get(actor, ())
        for index, icon in enumerate((None, *portraits)):
            selected = not legacy and current == index
            b = button(
                choices, "保持" if not index else str(index), lambda n=index: choose(n),
                "primary" if selected else "normal",
            )
            b.config(font=font(9, selected), padx=px(4), pady=px(2))
            if icon:
                b.config(image=icon, compound="left")
            b.pack(side="left", padx=(px(3), 0))
        if not portraits:
            label(cell, "缺少形态头像，请重新读取队伍", 8, MUTED).pack()
        elif legacy:
            label(cell, "旧轴请重选目标形态", 9, TEAL, True).pack()

    def show_people(self, i, pos, w):
        event = tk.Event()
        event.x_root = w.winfo_rootx()
        event.y_root = w.winfo_rooty() + w.winfo_height()
        self.popup(event, i, pos, True)

    def popup(self, event, i, pos, swap=False):
        row = self.doc["turns"][i]
        actor = row["front"][pos]
        p = tk.Menu(self.body, tearoff=False, font=font(10))
        if swap or not actor:
            p.add_command(label=f"选择前排 {pos + 1} 的角色", state="disabled")
            for m in self.doc["team"]["members"]:
                n = m["slot"]
                if n == actor:
                    continue
                if n in row["front"]:
                    prefix = (
                        f"与前排 {row['front'].index(n) + 1} 互换"
                        if actor
                        else f"从前排 {row['front'].index(n) + 1} 移入"
                    )
                else:
                    prefix = "换入" if actor else "选择"
                p.add_command(
                    label=f"{prefix}    {m['character']}",
                    command=lambda who=n: self.swap(i, pos, who),
                )
            if actor:
                p.add_separator()
                p.add_command(label="清空此位置", command=lambda: self.swap(i, pos, 0))
        else:
            person = store.member(self.doc, actor)
            p.add_command(label=SKIP_DEFAULT, command=lambda: self.default(row, actor, False))
            p.add_command(label=person["default"], command=lambda: self.default(row, actor, True))
            if "defaults" in row:
                p.add_command(label="清空行动", command=lambda: self.pick(row, actor))
            p.add_separator()
            for v in person["skills"]:
                for j, f in enumerate(v["forms"]):
                    name = f["name"]
                    title = ("    ⇄  " if j else "") + name
                    if changes_portrait(person) and name in KAREN_FORMS:
                        title += f"  · 自动切至{KAREN_FORMS[name]}"
                    p.add_command(
                        label=title,
                        command=lambda t=name: self.pick(row, actor, t),
                    )
            if any(v["actor"] == actor for v in row["moves"][1:]):
                p.add_separator()
                p.add_command(
                    label="设为本回合第一个操作", command=lambda: self.first(row, actor)
                )
        p.tk_popup(event.x_root, event.y_root)

    def first(self, row, actor):
        row["moves"].sort(key=lambda m: m["actor"] != actor)
        self.changed()
        self.render()

    def swap(self, i, pos, n):
        store.change_actor(self.doc, i, pos, n)
        self.changed()
        self.render()

    def default(self, row, actor, click):
        store.select_default(row, actor, click=click)
        self.changed()
        self.render()

    def pick(self, row, actor, name="", target=0):
        store.set_move(row, actor, name=name, target=target)
        self.changed()
        self.render()

    def toggle_dual(self):
        self.doc["dual"] = self.dual.get()
        if not self.dual.get():
            for row in self.doc["turns"]:
                row.pop("enemies", None)
        self.changed()
        self.render()

    def limiter_field(self, cell, row, actor):
        key = str(actor)
        field = frame(cell)
        field.pack(fill="x", padx=(0, px(5)), pady=(px(3), 0))
        label(field, "伤害限制器", 9, TEAL).pack(side="left", padx=(0, px(4)))
        box = ttk.Combobox(
            field, width=4, font=font(9), style="Axis.TCombobox",
            state="readonly", values=("保持", "开启", "关闭"),
        )
        box.pack(side="left", fill="x", expand=True)
        box.current((None, True, False).index(row.get("limiters", {}).get(key)))

        def choose(event):
            index = box.current()
            if index in (1, 2):
                row.setdefault("limiters", {})[key] = index == 1
            else:
                row.get("limiters", {}).pop(key, None)
            self.changed()
            if store.use_preselection(row, actor):
                self.render()

        box.bind("<<ComboboxSelected>>", choose)
        box.bind("<MouseWheel>", lambda e: "break")

    def target_field(self, cell, row, move, actor):
        kind = ""
        if move:
            item = store.named_skill(store.member(self.doc, actor), move["name"])
            kind = self.db[item["skill"]]["target_type"]
        enemy = self.doc.get("dual") and (
            kind == "Single" if move else store.is_default(row, actor)
        )
        slots = store.target_slots(kind, actor)
        if not slots and not enemy:
            return
        field = frame(cell)
        field.pack(fill="x", padx=(0, px(5)), pady=(px(3), 0))
        label(field, "敌方" if enemy else "目标", 9, TEAL).pack(
            side="left", padx=(0, px(5))
        )
        box = ttk.Combobox(
            field,
            width=5,
            font=font(9),
            style="Axis.TCombobox",
            state="readonly",
            values=["默认", "1 · 左", "2 · 右"] if enemy else ["", *(store.member(self.doc, n)["character"] for n in slots)],
        )
        box.pack(side="left", fill="x", expand=True)
        box.bind("<MouseWheel>", lambda e: "break")
        if enemy:
            key = str(actor)
            box.current(row.get("enemies", {}).get(key, 0))

            def choose_enemy(event):
                number = box.current()
                if number in (1, 2):
                    row.setdefault("enemies", {})[key] = number
                else:
                    row.get("enemies", {}).pop(key, None)
                self.changed()
                if store.use_preselection(row, actor):
                    self.render()

            box.bind("<<ComboboxSelected>>", choose_enemy)
            return
        ids = (0, *slots)
        box.current(ids.index(move["target"]))

        def choose(event):
            index = event.widget.current()
            if index >= 0 and ids[index] != move["target"]:
                self.pick(row, move["actor"], move["name"], ids[index])

        box.bind("<<ComboboxSelected>>", choose)

    def render(self):
        if self.doc is None:
            return
        scroll_top = self.canvas.yview()[0]
        turns = self.doc["turns"]
        pending = store.sync_od(turns, repair=True)
        self.counter.config(text=f"回合编排   /   {len(turns)} 行")
        clear(self.grid)
        for j in (1, 2, 3):
            self.grid.columnconfigure(j, weight=1, uniform="front")

        def wheel(e):
            if self.grid.winfo_height() > self.canvas.winfo_height():
                self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")

        for i, (selection, options) in enumerate(store.turn_fields(turns)):
            row = turns[i]
            self.turn_fields(i, row, selection, options)
            for pos, actor in enumerate(row["front"]):
                if not actor:
                    b = button(self.grid, f"＋  选择角色  {pos + 1}", None)
                    b.grid(row=i, column=pos + 1, padx=px(2), pady=px(2), sticky="nsew")
                    if self.doc["team"]["members"]:
                        b.config(
                            command=lambda t=i, k=pos, w=b: self.show_people(t, k, w)
                        )
                    else:
                        b.config(state="disabled", disabledforeground=MUTED)
                    continue
                person = store.member(self.doc, actor)
                move = next((m for m in row["moves"] if m["actor"] == actor), None)
                cell = frame(self.grid, PALE if move else BG, pady=px(6))
                cell.grid(row=i, column=pos + 1, padx=px(2), pady=px(2), sticky="nsew")
                pic = label(cell, image=self.images[actor, 30], cursor="hand2")
                pic.pack(side="left", padx=px(5))
                pic.bind("<Button-1>", lambda e, t=i, k=pos: self.popup(e, t, k, True))
                desc = person["character"]
                if move:
                    desc = f"{row['moves'].index(move) + 1}  " + desc
                top = label(cell, desc, 8, MUTED)
                top.pack(fill="x")
                skip = store.use_preselection(row, actor)
                if move:
                    action = move["name"]
                elif skip:
                    action = SKIP_DEFAULT
                elif store.is_default(row, actor):
                    action = person["default"]
                else:
                    action = "＋ 选择技能"
                bottom = label(cell, action, 10, TEAL if move else TEXT, True)
                bottom.pack(fill="x")
                if skip:
                    Tooltip(bottom, "不打开行动面板。能行动时沿用游戏预选，不能行动时直接跳过。")
                elif not move and store.is_default(row, actor):
                    Tooltip(bottom, "打开行动面板，主动选择「" + person["default"] + "」。")
                if not skip:
                    if can_change(person):
                        self.change_field(cell, row, actor)
                    self.target_field(cell, row, move, actor)
                    self.limiter_field(cell, row, actor)
                for w in (cell, top, bottom):
                    w.config(cursor="hand2")
                    w.bind("<Button-1>", lambda e, t=i, k=pos: self.popup(e, t, k))
            compact(self.grid, "×", lambda t=i: self.drop(t)).grid(
                row=i, column=4, padx=(px(4), 0)
            )
        for w in (self.canvas, self.grid, *self.grid.winfo_children()):
            w.bind("<MouseWheel>", wheel)
            for child in w.winfo_children():
                if not isinstance(child, ttk.Combobox):
                    child.bind("<MouseWheel>", wheel)
        try:
            store.executable(self.doc, self.db)
            self.hint.config(text="换位后先切形态，再用右侧 Alt 技能（0 次跳过），最后按顺序选技能。", fg=MUTED)
        except ValueError as e:
            self.hint.config(
                text=str(e),
                fg=MUTED
                if not self.doc["team"]["members"]
                or any(0 in r["front"] for r in turns)
                else RED,
            )
        waiting = next((i for i, r in enumerate(turns, 1) if store.pending_od(r)), None)
        if waiting:
            self.hint.config(
                text=f"第 {waiting} 行已选{turns[waiting - 1]['od_position']}，请在第二项选择 OD 等级，选「无 OD」可取消。",
                fg=TEAL,
            )
        elif pending:
            self.hint.config(
                text=f"下一非追加行将自动接续 {pending}，排完后可启用。",
                fg=MUTED,
            )
        # 重建行控件时 Canvas 会因临时清空内容把视口推向顶部；恢复编辑前的位置。
        self.canvas.update_idletasks()
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self.canvas.yview_moveto(scroll_top)

    def persist(self, name, path):
        # 先保存独立副本，失败或取消都不会改写当前文档的身份。
        try:
            candidate = deepcopy(self.doc)
            candidate["name"] = name.strip()
            saved = store.save(candidate, self.db, path, folder=self.library)
            self.query.set("")
            self.display(candidate, saved)
            self.status.config(text="已保存  ·  " + candidate["updated"][11:16])
            return True
        except Exception as e:
            messagebox.showwarning("保存失败", str(e))
            return False

    def save(self):
        if self.path and self.path.parent != self.library:
            return self.copy()
        if self.path:
            if not messagebox.askyesno(
                "覆盖原轴",
                f"将当前修改写入「{self.doc['name']}」？\n如需保留原轴，请取消后点「另存为新轴」。",
                parent=self.body,
            ):
                return False
        return self.persist(self.name.get(), self.path)

    def copy(self):
        from tkinter.simpledialog import askstring

        current = self.name.get().strip()
        suggested = current if current != self.doc["name"] else current[:32] + " 副本"
        name = askstring(
            "另存为新轴", "新战斗轴名称", initialvalue=suggested, parent=self.body
        )
        return self.persist(name, None) if name else False

    def remove(self):
        if not self.path or self.path.parent != self.library or not messagebox.askyesno(
            "移入回收站", "将当前轴移入本轴库的回收站？已启用的任务配置会保留。"
        ):
            return
        try:
            trash = self.path.parent / "回收站"
            trash.mkdir(exist_ok=True)
            self.path.rename(trash / self.path.name)
            self.dirty = False
            self.new()
        except Exception as e:
            messagebox.showerror("移除失败", str(e))

    def enable(self):
        if self.app.control or self.app.confirming:
            return messagebox.showinfo("保存并启用", "请等当前任务结束后再切换战斗轴。")
        try:
            if self.kind:
                store.executable(deepcopy(self.doc), self.db)
            else:
                checked_axis(self.doc, self.db)
        except Exception as e:
            return messagebox.showwarning("无法启用", str(e))
        if (not self.path or self.dirty) and not self.save():
            return
        if self.kind:
            return self.app.spiral_page.battles.apply(self.kind, self.doc)
        if self.app.vars["mode"].get() == SPIRAL:
            self.app.show(0)
        prev = self.actions, self.app.vars["strategy"].get(), self.active
        self.actions = []
        self.active = deepcopy(self.doc)
        self.app.vars["strategy"].set("战斗轴")
        if self.app.save():
            self.app.show(0)
            self.app.log("已启用战斗轴  ·  " + self.doc["name"])
        else:
            self.actions, self.active = prev[0], prev[2]
            self.app.vars["strategy"].set(prev[1])
            self.app.show(1)

    def export(self):
        try:
            store.validate(self.doc, self.db, allow_pending_target=True)
            path = filedialog.asksaveasfilename(
                defaultextension=".json", filetypes=[("战斗轴", "*.json")]
            )
            if path:
                write_json(
                    Path(path),
                    dict(self.doc, name=self.name.get().strip() or Path(path).stem),
                )
        except Exception as e:
            messagebox.showerror("导出失败", str(e))

    def load(self):
        path = filedialog.askopenfilename(filetypes=[("战斗轴", "*.json")])
        if path and self.discard():
            self.open_path(Path(path))
