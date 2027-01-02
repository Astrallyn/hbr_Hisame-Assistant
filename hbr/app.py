"""Tk 主线程仅负责界面。任务、截帧和数据更新使用工作线程。"""

import logging
import os
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from dataclasses import asdict
from copy import deepcopy
from datetime import datetime
from logging.handlers import RotatingFileHandler

from . import APP_ICON, APP_ID, APP_NAME, APP_VERSION, RELEASE_REPO
from .preferences import Preferences
from .appearance import Checkbutton, Text
from .ui_kit import (
    theme,
    px,
    font,
    label,
    frame,
    card,
    button,
    field,
    TEAL,
    MUTED,
    NAVY,
    CARD,
    TEXT,
    PALE,
)
from .catalog import ROOT, USER_ROOT, CACHE, read_json, sync
from .settings import (
    Settings,
    MODES,
    SKIRMISH,
    SPIRAL,
    TASK_MODES,
    BY_COUNT,
    BY_TIME,
    LOOP_MODES,
    BASIC,
    CONFIG,
    RESTORE,
    ORBS,
    KEYS,
    ITEMS,
    MULTIPLIER_OPTIONS,
    ORB_MAX_MULTIPLIER,
    INPUT_MODES,
    INPUT_NOTES,
)
from .window import Hotkeys, windows, dpi_aware, find_window, size_of, size_text, SIZE_HINT
from .extensions import build_hooks
from .runner import Control, Stopped, run
from .shutdown import ShutdownPanel, GRACE_SECONDS
from .vision import required, template_path
from .calibrate import Calibration, NAMES
from .axis_ui import AxisEditor
from .spiral_cards import ranks
from .axis_paging import paging_note
from .task_combat import TaskCombat, checked_axis
from .spiral_cards_ui import CardEditor
from .spiral_team_ui import TeamPanel
from .spiral_page import SpiralPage


class App:
    def __init__(self, root, extra_pages=()):
        self.root = root
        self.extra_pages = tuple(extra_pages)
        root.title(f"{APP_NAME} v{APP_VERSION}")
        try:
            # 同时设置主窗口和后续的增益卡、关机倒计时等子窗口。
            root.iconbitmap(default=str(APP_ICON))
            root.iconbitmap(str(APP_ICON))
        except tk.TclError as exc:
            logging.warning("无法加载应用图标 %s · %s", APP_ICON, exc)
        theme(root)
        self.jobs = queue.Queue()
        self.hotkeys = Hotkeys()
        self.control, self.busy, self.confirming = None, False, False
        self.testing = False
        self.hooks = build_hooks()
        self.cfg = Settings.load()
        if not CONFIG.exists():
            # 本机普通后台消息未能触发游戏按钮，已有配置始终优先。
            self.cfg.input_mode = RESTORE
        self.data = read_json(CACHE)
        self.vars = {
            k: tk.StringVar(value=str(v))
            for k, v in asdict(self.cfg).items()
            if k not in (
                "axis", "axis_doc", "spiral_card_priority", "spiral_combat", "spiral_order",
                "spiral_route", "spiral_fallback_items", "spiral_boss_swap", "spiral_reserve_single_use",
            )
        }
        self.spiral_priority = list(self.cfg.spiral_card_priority)
        self.status = tk.StringVar(value="待命")
        self.progress = tk.StringVar(value="0 / 1")
        self.battle_count = tk.StringVar(value="0 次")
        self.live = tk.BooleanVar(value=False)
        self.build()
        self.show(self.spiral_index if self.cfg.is_spiral else 0)
        self.update_summary()
        self.log("已载入国服技能库。默认演练模式，不连接游戏。")
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.tick_job = root.after(90, self.tick)
        root.bind("<Destroy>", self.cancel_tick, add="+")

    def build(self):
        top = frame(self.root, NAVY, padx=px(23), pady=px(13))
        top.pack(fill="x")
        label(top, "炽焰天穹", 16, CARD, True).pack(side="left")
        label(top, f"   /   {APP_NAME}  v{APP_VERSION}", 12, "#9EB5CB").pack(
            side="left"
        )
        self.preferences = Preferences(self, top)
        self.updates = self.preferences.updates
        label(top, "●", 11, "#56DAC6").pack(side="right")
        label(top, color=CARD, bold=True, textvariable=self.status).pack(
            side="right", padx=px(9)
        )
        nav = frame(self.root, CARD, padx=px(20), pady=px(8))
        nav.pack(fill="x")
        self.tabs = []
        names = ("任务控制", "战斗轴", "识别校准", SpiralPage.title)
        self.spiral_index = names.index(SpiralPage.title)
        for i, name in enumerate(names + tuple(page.title for page in self.extra_pages)):
            b = button(nav, name, lambda idx=i: self.show(idx))
            b.pack(side="left", padx=(0, px(6)))
            self.tabs.append(b)
        button(nav, "保存配置", self.save, "secondary").pack(side="right")
        label(nav, "国服   /   单窗口   /   1280 × 720", 9, MUTED).pack(
            side="right", padx=px(16)
        )
        foot = frame(self.root, CARD, padx=px(22), pady=px(12))
        foot.pack(side="bottom", fill="x")
        self.begin = button(foot, "开始演练", self.start, "primary", width=11)
        self.begin.pack(side="right")
        self.pause = button(foot, "暂停", self.toggle)
        self.pause.pack(side="right", padx=px(7))
        button(foot, "停止", self.stop, "stop").pack(side="right")
        self.live_check = Checkbutton(
            foot,
            text="实机操作",
            variable=self.live,
            font=font(10, True),
            bg=CARD,
            activebackground=CARD,
            activeforeground=TEXT,
            selectcolor=CARD,
            fg=TEXT,
            command=self.mode_change,
        )
        self.live_check.pack(side="left")
        self.notice = label(foot, "演练只验证流程，不会点击或消耗道具。", 9, MUTED)
        self.notice.pack(side="left", padx=px(10))
        host = frame(self.root, padx=px(20), pady=px(14))
        host.pack(fill="both", expand=True)
        host.rowconfigure(0, weight=1)
        host.columnconfigure(0, weight=1)
        self.pages = [frame(host) for _ in self.tabs]
        for page in self.pages:
            page.grid(row=0, column=0, sticky="nsew")
        self.dashboard(self.pages[0])
        self.spiral_page = SpiralPage(self.pages[self.spiral_index], self)
        self.axis = AxisEditor(self.pages[1], self)
        self.editors = (self.axis, *self.spiral_page.battles.editors.values())
        self.cal = Calibration(self.pages[2], self)
        self.extensions = [
            page(self.pages[index], self)
            for index, page in enumerate(self.extra_pages, start=len(names))
        ]
        for k in (
            "count",
            "mode",
            "strategy",
            "orb",
            "loop_mode",
            "duration_minutes",
            "spiral_item",
            "spiral_multiplier",
            "spiral_start_floor",
            "spiral_mob_auto",
        ):
            self.vars[k].trace_add("write", lambda *_: self.update_summary())
        self.combat.boss_swap.trace_add("write", lambda *_: self.spiral_page.refresh())

    def dashboard(self, page):
        page.columnconfigure(0, weight=55, uniform="cards")
        page.columnconfigure(1, weight=45, uniform="cards")
        page.rowconfigure(0, weight=1)
        left = card(page)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, px(12)))
        # 两个任务页共用进度、运行日志与战斗控制区，切换时保持滚动位置。
        self.runtime = right = frame(page.master)
        line = frame(left)
        line.pack(fill="x")
        label(line, "任务设置", 14, bold=True).pack(side="left")
        button(line, "刷新窗口", self.refresh_windows).pack(side="right")
        self.shutdown = ShutdownPanel(line, self)
        form = frame(left)
        form.pack(fill="x", pady=(px(3), 0))
        for i in range(6):
            form.columnconfigure(i, weight=1, uniform="inputs")

        def f(key, name, row, col, values=None, edit=False, span=3):
            return field(form, name, self.vars[key], row, col, values, edit, span)

        self.title_input = f("title", "窗口标题 · 完全匹配", 0, 0, (), True, 4)
        self.input_picker = f("input_mode", "输入方式", 0, 4, INPUT_MODES, span=2)
        self.input_picker.bind("<<ComboboxSelected>>", lambda _: self.mode_change())
        self.refresh_windows(False)
        self.task_picker = f("mode", "任务类型", 1, 0, TASK_MODES)
        self.count_input = f("count", "循环次数 · 单场固定为 1", 1, 3)
        self.loop_input = f("loop_mode", "循环方式", 1, 3, LOOP_MODES)
        self.limit_input = f("count", "循环次数", 2, 0)
        self.time_input = f("duration_minutes", "循环时长 / 分钟", 2, 0)
        self.infinite_info = label(form, "无限循环 · 手动停止", 10, TEAL, True)
        self.infinite_info.grid(row=2, column=0, columnspan=3, sticky="w", padx=px(6))
        self.loop_hint = label(form, "", 9, MUTED, wraplength=px(225), justify="left")
        self.loop_hint.grid(row=2, column=3, columnspan=3, sticky="w", padx=px(6))
        orb = f("orb", "光球类型", 2, 0, list(ORBS), span=6)
        item = f("item", "消耗道具", 3, 0, ITEMS)
        multiplier = f(
            "multiplier",
            "奖励倍率 · 数字或 max",
            3,
            3,
            MULTIPLIER_OPTIONS,
            True,
        )
        self.orb_fields = (orb.master, item.master, multiplier.master)
        self.drill_info = frame(form, PALE, padx=px(12), pady=px(6))
        self.drill_info.grid(
            row=3,
            column=0,
            columnspan=6,
            sticky="nsew",
            padx=px(5),
            pady=px(6),
        )
        label(
            self.drill_info, "难度 1   ·   最大票券消耗   ·   SKIP OFF", 10, TEAL, True
        ).pack(anchor="w")
        label(
            self.drill_info,
            "第五场直接撤退。战败自动返回难度页也计一轮。",
            9,
            TEXT,
        ).pack(anchor="w")
        f("schedule", "定时 HH:MM · 可空", 4, 0, span=2)
        f("timeout", "界面超时 / 秒", 4, 2, span=2)
        f("battle_timeout", "战斗等待 / 秒", 4, 4, span=2)
        f("start_key", "开始", 5, 0, KEYS, span=2)
        f("pause_key", "暂停 / 继续", 5, 2, KEYS, span=2)
        f("stop_key", "停止", 5, 4, KEYS, span=2)
        self.help = label(left, size=9, color=MUTED, wraplength=px(470), justify="left")
        self.help.pack(fill="x", pady=(px(9), 0))
        self.combat = TaskCombat(right, self)
        summary = card(right)
        summary.pack(fill="x")
        first = frame(summary)
        first.pack(fill="x")
        label(first, "任务进度", 13, bold=True).pack(side="left")
        self.team_panel = TeamPanel(first, self)
        label(first, size=16, color=TEAL, bold=True, textvariable=self.progress).pack(
            side="right"
        )
        self.bar = ttk.Progressbar(summary, maximum=1)
        self.bar.pack(fill="x", pady=px(10))
        self.summary = label(summary, "", 10, MUTED)
        self.summary.pack(fill="x")
        self.battle_row = frame(summary)
        label(self.battle_row, "已刷取战斗次数", 11, bold=True).pack(side="left")
        label(
            self.battle_row,
            size=14,
            color=TEAL,
            bold=True,
            textvariable=self.battle_count,
        ).pack(side="right")
        output = card(right)
        output.pack(fill="both", expand=True, pady=(px(12), 0))
        header = frame(output)
        header.pack(fill="x", pady=(0, px(10)))
        label(header, "运行日志", 13, bold=True).pack(side="left")
        if USER_ROOT != ROOT:
            open_data = button(header, "打开个人数据目录", lambda: os.startfile(USER_ROOT), "secondary")
            open_data.config(pady=px(3), padx=px(7))
            open_data.pack(side="right")
        else:
            label(header, "本地保存  ·  run.log", 9, MUTED).pack(side="right")
        self.console = Text(
            output,
            bg="#F6F9FB",
            fg=TEXT,
            insertbackground=TEXT,
            font=font(9),
            bd=0,
            relief="flat",
            padx=px(8),
            pady=px(6),
            spacing3=px(5),
            height=6,
            width=18,
            wrap="char",
            state="disabled",
        )
        self.root.log_console = self.console
        self.console.tag_configure("time", foreground=self.root.appearance.color(MUTED))
        self.console.pack(fill="both", expand=True)

    def show_spiral_maps(self):
        from .spiral_maps import catalog
        from .spiral_maps_ui import MapBrowser

        try:
            return MapBrowser(self.root, catalog())
        except (OSError, ValueError, KeyError, TypeError) as exc:
            messagebox.showerror("读取国服地图失败", str(exc), parent=self.root)

    def show_spiral_latents(self):
        from .spiral_latents_ui import LatentBrowser

        try:
            return LatentBrowser(self.root)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            messagebox.showerror("读取潜能数据库失败", str(exc), parent=self.root)

    def edit_spiral_cards(self):
        try:
            return CardEditor(self.root, self.spiral_priority, self.set_spiral_cards)
        except ValueError as exc:
            messagebox.showerror("读取增益卡失败", str(exc), parent=self.root)

    def set_spiral_cards(self, priority):
        self.spiral_priority = priority
        self.update_summary()
        self.log(
            f"梦幻螺旋 · 已应用 {len(ranks(priority))} 张优先增益卡，共 {len(priority)} 级。点击「保存配置」保留顺序。"
        )

    def mode_change(self):
        if not self.control:
            preview = (
                self.vars["mode"].get() == SPIRAL and self.hooks.spiral_round is None
            )
            self.live_check.config(state="disabled" if preview else "normal")
            self.shutdown.toggle.config(state="disabled" if preview else "normal")
            if preview:
                self.live.set(False)
                self.shutdown.enabled.set(False)
                self.shutdown.sync()
                self.begin.config(text="检查配置")
                self.notice.config(
                    text="点击「一键循环」或按开始快捷键运行，分步操作可单独使用。"
                )
                return
        live = self.live.get()
        self.begin.config(text="启动实机任务" if live else "开始演练")
        self.notice.config(
            text=INPUT_NOTES.get(self.vars["input_mode"].get(), "请选择有效的输入方式")
            if live
            else "演练只验证流程，不会点击或消耗道具。"
        )

    def refresh_windows(self, notify=True):
        matches = windows()
        names = [t for _, t in matches]
        self.title_input["values"] = names
        if hasattr(self, "spiral_page"):
            self.spiral_page.window["values"] = names
        if notify:
            title = self.vars["title"].get().strip()
            if title and names.count(title) != 1:
                try:
                    find_window(title)
                except RuntimeError as exc:
                    self.log(str(exc))
                    return
            sizes = "、".join(size_text(size_of(h)) for h, _ in matches)
            if sizes:
                self.log(f"找到 {len(names)} 个符合尺寸的窗口 · 客户区 {sizes}，请选择准确标题")
            else:
                self.log(f"未找到符合尺寸的窗口，客户区需要 {SIZE_HINT}")

    def update_summary(self):
        self.combat.refresh()
        mode = self.vars["mode"].get()
        entry = mode == SKIRMISH
        spiral = mode == SPIRAL
        self.spiral_page.refresh()
        if spiral:
            self.team_panel.launch.pack(side="left", padx=px(9))
        else:
            self.vars["last_task_mode"].set(mode)
            self.team_panel.launch.pack_forget()
        loop = self.vars["loop_mode"].get()
        for widget, visible in (
            *((box, not entry) for box in self.orb_fields),
            (self.count_input.master, not entry),
            (self.loop_input.master, entry),
            (self.drill_info, entry),
            (self.loop_hint, entry),
            (self.limit_input.master, entry and loop == BY_COUNT),
            (self.time_input.master, entry and loop == BY_TIME),
            (self.infinite_info, entry and loop not in (BY_COUNT, BY_TIME)),
        ):
            if visible:
                widget.grid()
            else:
                widget.grid_remove()
        self.loop_hint.config(
            text={
                BY_COUNT: "每轮计入票券倍率 × 已胜场数。",
                BY_TIME: "暂停不计时，到点完成当前轮后停止。",
            }.get(loop, "点击停止或按停止快捷键结束。")
        )
        if self.control:
            return
        self.mode_change()
        qty = "1" if mode == MODES[2] else self.vars["count"].get()
        if entry and loop != BY_COUNT:
            qty = (
                self.vars["duration_minutes"].get() + " 分钟"
                if loop == BY_TIME
                else "∞"
            )
        if entry:
            self.battle_row.pack(fill="x", pady=(px(6), 0))
        else:
            self.battle_row.pack_forget()
        self.battle_count.set("0 次")
        self.progress.set("待命" if spiral else "0 / " + qty)
        self.bar["value"] = 0
        orb = self.vars["orb"].get()
        name = f"BOSS {ORBS.get(orb, '')}   /   {orb}" if mode == MODES[0] else mode
        if spiral:
            reward = self.vars["spiral_multiplier"].get()
            items = " → ".join(self.spiral_page.items)
            name = (
                f"{SPIRAL} · {self.vars['spiral_start_floor'].get()}F · {items} · "
                + ("max" if reward == "max" else f"×{reward}")
            )
            if self.spiral_page.route.enabled:
                name = f"自定义路线 · 51F · {items} · 按各局倍率"
        strategy = self.vars["strategy"].get()
        active = self.axis.active
        if active and strategy == "战斗轴" and not spiral:
            strategy += " / " + active["name"][:18]
        self.summary.config(text=name if spiral else f"{name}   ·   {strategy}")
        self.help.config(
            text={
                SKIRMISH: "从主界面或演习难度页开始。每轮回到难度页后直接开始下一轮，无需返回主界面。",
                MODES[
                    0
                ]: "从主界面开始。再次挑战会重新选择道具和倍率，最后一场在询问页放弃。",
                MODES[
                    1
                ]: "从已进入的遭遇战开始，支持再次挑战弹窗。野外寻敌和路线暂未配置。",
                MODES[
                    2
                ]: "从战斗指令页开始，识别到胜利后停止。使用战斗轴前，请手动关闭 AUTO。",
            }.get(mode, "")
        )

    def show(self, index):
        if index == 1:
            self.axis.populate()
        if index == self.spiral_index:
            self.spiral_page.overview()
        if index in (0, self.spiral_index):
            mode = self.vars["mode"]
            if index == self.spiral_index and mode.get() != SPIRAL:
                self.vars["last_task_mode"].set(mode.get())
                mode.set(SPIRAL)
            elif index == 0 and mode.get() == SPIRAL:
                previous = self.vars["last_task_mode"].get()
                mode.set(previous if previous in TASK_MODES else TASK_MODES[0])
            self.combat.refresh()
        if index == 2:
            try:
                self.cal.refresh(self.snapshot())
            except Exception as exc:
                return messagebox.showerror("检查配置", str(exc))
        for i, t in enumerate(self.tabs):
            t.config(bg=PALE if i == index else CARD, fg=TEAL if i == index else MUTED)
        page = self.pages[index]
        for task_page in (self.pages[0], self.spiral_page.page):
            if task_page is page:
                task_page.grid()
            else:
                task_page.grid_remove()
        page.tkraise()
        if index in (0, self.spiral_index):
            self.runtime.grid(in_=page, row=0, column=1, sticky="nsew")
            self.runtime.tkraise()
        else:
            self.runtime.grid_forget()

    def snapshot(self):
        values = {k: v.get().strip() for k, v in self.vars.items()}
        if values["mode"] in (SKIRMISH, SPIRAL):
            # 不让隐藏的光球选项影响进场，也不覆盖用户之前有效的设置。
            if (
                (values["mode"] == SPIRAL or values["loop_mode"] != BY_COUNT)
                and (
                    not values["count"].isdecimal()
                    or not 1 <= int(values["count"]) <= 9999
                )
            ):
                values["count"] = self.cfg.count
            value = values["multiplier"]
            if value.casefold() != "max" and not (
                value.isdecimal() and 1 <= int(value) <= 99
            ):
                values["multiplier"] = self.cfg.multiplier
        try:
            values["spiral_start_floor"] = int(values["spiral_start_floor"])
        except ValueError:
            if values["mode"] == SPIRAL:
                raise ValueError("请选择梦幻螺旋的开始层数") from None
            values["spiral_start_floor"] = self.cfg.spiral_start_floor
        minutes = values["shutdown_minutes"]
        if minutes.isdecimal() and len(minutes) <= 5 and int(minutes) > 0:
            values["shutdown_minutes"] = int(minutes)
        elif self.shutdown.enabled.get() and self.live.get():
            raise ValueError("定时关机请填写 1–99999 分钟")
        else:
            values["shutdown_minutes"] = self.cfg.shutdown_minutes
        duration = values["duration_minutes"]
        if duration.isdecimal() and int(duration) > 0:
            values["duration_minutes"] = int(duration)
        elif values["mode"] == SKIRMISH and values["loop_mode"] == BY_TIME:
            raise ValueError("循环时长请填写正整数分钟")
        else:
            values["duration_minutes"] = self.cfg.duration_minutes
        for key in ("count", "timeout", "battle_timeout"):
            try:
                values[key] = int(values[key])
            except ValueError:
                raise ValueError("次数与超时时间必须填写整数") from None
        active = self.axis.active
        if values["mode"] != SPIRAL and values["strategy"] == "战斗轴":
            if active:
                active = checked_axis(active, self.data["skills"])
            elif not self.axis.actions:
                raise ValueError(
                    "请在任务控制的「战斗方式」下选择已存战斗轴，或切换到 AUTO。"
                )
        else:
            active = deepcopy(active)
        return Settings(
            **values,
            axis=list(self.axis.actions),
            axis_doc=active,
            spiral_card_priority=deepcopy(self.spiral_priority),
            spiral_combat=self.combat.spiral_profiles(),
            spiral_boss_swap=self.combat.boss_swap.get(),
            spiral_reserve_single_use=self.spiral_page.reserve_single_use.get(),
            spiral_order=deepcopy(self.spiral_page.battles.order.plan),
            spiral_route=self.spiral_page.route_snapshot(values["mode"] == SPIRAL),
            spiral_fallback_items=list(self.spiral_page.fallback_items),
        ).validate(self.data["skills"])

    def save(self):
        try:
            cfg = self.snapshot()
            cfg.save()
            self.cfg = cfg
            self.log("配置已保存" + ("，新设置下次运行生效" if self.control else ""))
            return True
        except Exception as exc:
            messagebox.showerror("保存失败", str(exc))
            return False

    def log(self, text):
        logging.info(text)
        self.console.config(state="normal")
        self.console.insert("end", datetime.now().strftime("%H:%M:%S  "), "time")
        self.console.insert("end", text + "\n")
        if int(self.console.index("end-1c").split(".")[0]) > 400:
            self.console.delete("1.0", "50.0")
        self.console.see("end")
        self.console.config(state="disabled")

    def background(self, job, success, error=None):
        def worker():
            try:
                self.jobs.put((success, job()))
            except Exception as exc:
                logging.exception("后台任务异常")
                self.jobs.put((error or self.fail, str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def fail(self, message):
        self.log(message)
        messagebox.showerror("操作未完成", message)

    def sync(self):
        if self.busy or self.control:
            return self.log("任务中暂不更新数据")
        self.busy = True
        for editor in self.editors:
            editor.refresh.config(state="disabled", text="同步中…")

        def done(data):
            self.busy = False
            for editor in self.editors:
                editor.refresh.config(state="normal", text="同步数据")
            if isinstance(data, str):
                return self.fail("同步失败，保留旧缓存。\n" + data)
            self.data = data
            for editor in self.editors:
                editor.populate()
                editor.render()
            self.log(f"同步成功，共 {len(data['skills'])} 条技能")

        self.background(sync, done, done)

    def begin_run(self, cfg, shutdown_minutes=None):
        self.running_cfg = cfg
        self.mode_at_start = self.vars["mode"].get()
        self.control = Control()
        self.shutdown.begin(shutdown_minutes)
        self.active_keys = (cfg.start_key, cfg.pause_key, cfg.stop_key)
        self.begin.config(state="disabled")
        self.input_picker.config(state="disabled")
        self.spiral_page.refresh()
        self.live_check.config(state="disabled")
        for editor in self.editors:
            editor.trial_button.config(state="disabled")
            editor.trial_picker.config(state="disabled")
            editor.axis_input.config(state="disabled")
        self.combat.refresh()
        self.team_panel.refresh()

    def start_spiral(self, action):
        from .runner import Live
        from .spiral_field import run_tool

        if self.control or self.busy or self.confirming:
            return
        self.confirming = True
        try:
            cfg = self.snapshot()
            if not cfg.is_spiral:
                return
            if action == "cycle":
                from .spiral_cycle import confirmation

                desc = confirmation(cfg, self.data["skills"])
            elif action == "enter":
                desc = "从主界面进入梦幻螺旋，停在选层页。请手动选择层数和入场消耗。"
            else:
                desc = "处理当前拾取、增益卡和饰品提示。请核对奖励倍率。"
                if action == "assist":
                    desc = f"{cfg.combat_description}\n请从设置的起始层入场后开启辅助。跑图已开时会重新选择模式。"
                    desc += f"\nBOSS 前补给 · {cfg.supply_description}\n{cfg.energy_description}\n跑图 NORMAL 按优先级选卡和替换，FULL 由游戏选卡。停止辅助不会关闭游戏 AUTO。"
                    desc += "\n根据换层画面识别 55F 起每 5 层的 BOSS，请留意首次进战时 AUTO 的切换。"
            if cfg.axis_key and action in ("cycle", "assist"):
                desc += f"\n战斗轴使用{cfg.axis_input}。{cfg.axis_note}其他流程仍使用原输入方式。"
            if not messagebox.askokcancel(
                "梦幻螺旋实机操作",
                f"{cfg.title} · {cfg.input_mode}\n{desc}\n\n{INPUT_NOTES[cfg.input_mode]}"
                f"\n{cfg.pause_key} 暂停或继续 · {cfg.stop_key} 停止",
                parent=self.root,
            ):
                return
        except Exception as exc:
            return self.fail(str(exc))
        finally:
            self.confirming = False
        if action == "cycle" and cfg.spiral_route.enabled:
            self.spiral_page.counter.start(cfg.spiral_route.legs)
        self.live.set(True)
        self.begin_run(cfg)
        self.status.set("梦幻螺旋实机运行")
        self.notice.config(text=f"螺旋实机 · {cfg.pause_key} 暂停或继续 · {cfg.stop_key} 停止")
        self.log(desc)
        journal = self.team_panel.journal(cfg.title, fresh=action == "cycle")

        def job():
            try:
                driver = Live(cfg, self.data["skills"], self.control,
                              lambda s: self.jobs.put((self.report, s)))
                driver.journal = journal
                return run_tool(driver, action, self.data["skills"],
                                lambda p: self.jobs.put((self.set_progress, p)))
            except Stopped:
                return "已手动停止 · 请核对游戏内 AUTO 状态"

        self.background(job, self.finish, lambda s: self.finish("螺旋辅助已停止 · " + s))

    def start_trial(self, doc, name, editor):
        from .axis_trial import trial_settings, run_trial

        if self.control or self.busy or self.confirming:
            return messagebox.showinfo("测试战斗轴", "已有任务运行中")
        self.confirming = True
        try:
            skills = self.data["skills"]
            values = {k: v.get() for k, v in self.vars.items()}
            values["input_mode"] = editor.trial_mode.get()
            cfg = trial_settings(doc, skills, values)
            count = len(cfg.axis_doc["turns"])
            note = INPUT_NOTES[cfg.input_mode]
            if cfg.restore_cursor:
                note = "会短暂借用鼠标，移动时跳过复位。请保持游戏非最小化，避免同时点击或拖动。"
            elif cfg.input_mode == INPUT_MODES[0]:
                note = "本机此前使用「后台消息」时未能开始行动。建议取消后改选「后台点击复位」。"
            elif cfg.use_mouse:
                note += "确认后请在 45 秒内切回游戏。"
            if cfg.axis_key:
                note = cfg.axis_note
            else:
                note += paging_note(cfg)
            if not messagebox.askokcancel(
                "测试战斗轴 · 实机操作",
                f"「{name}」共 {count} 行，使用当前编辑内容。\n"
                f"{cfg.title} · {cfg.axis_input if cfg.axis_key else cfg.input_mode}\n{note}\n\n"
                "请在可操作的指令页关闭 AUTO。确认后将实际换人、选技能、使用 OD 并开始行动。"
                "只执行当前战斗，不会保存或启用此轴。\n\n"
                f"{cfg.pause_key} 暂停或继续，{cfg.stop_key} 停止。",
                parent=self.root,
            ):
                return
        except Exception as exc:
            return messagebox.showwarning("无法测试战斗轴", str(exc), parent=self.root)
        finally:
            self.confirming = False

        self.testing = True
        self.begin_run(cfg)
        self.status.set("正在检测战斗界面")
        editor.trial_button.config(text="测试中…")
        self.notice.config(
            text=f"实机测试中  ·  {cfg.pause_key} 暂停或继续  ·  {cfg.stop_key} 停止"
        )
        self.log(f"测试战斗轴 · {name} · {count} 行 · {cfg.axis_input if cfg.axis_key else cfg.input_mode}")

        def job():
            try:
                return run_trial(
                    cfg, skills, self.control, lambda s: self.jobs.put((self.report, s))
                )
            except Stopped:
                return "已手动停止"

        def done(message, failed=False):
            self.finish(("测试已停止" if failed else "测试结束") + " · " + message)
            if failed:
                messagebox.showwarning("战斗轴测试已停止", message, parent=self.root)
            elif message != "已手动停止":
                messagebox.showinfo("战斗轴测试结束", message, parent=self.root)

        self.background(job, done, lambda s: done(s, True))

    def start(self):
        if self.control or self.busy or self.confirming:
            return
        self.confirming = True
        try:
            cfg = self.snapshot()
            if cfg.is_spiral and self.hooks.spiral_round is None:
                self.log(
                    f"配置检查通过 · {self.summary.cget('text')} · {cfg.combat_description}"
                    f" · 优先增益卡 {len(ranks(cfg.spiral_card_priority))} 张 · 未启动任务"
                )
                return
            live = self.live.get()
            minutes = (
                cfg.shutdown_minutes if live and self.shutdown.enabled.get() else None
            )
            if live:
                missing = [
                    NAMES.get(k, k)
                    for k in required(cfg)
                    if not template_path(cfg, k).exists()
                ]
                if missing:
                    self.show(2)
                    return messagebox.showwarning(
                        "先完成校准", "请框选以下目标\n" + "、".join(missing)
                    )
                desc = f"{cfg.title}  /  {cfg.mode}  /  {cfg.loop_description}  /  {cfg.combat_description}"
                if cfg.is_skirmish:
                    desc += (
                        "\n从主界面或演习页开始，每轮选择难度 1 和当前最大可选票数。"
                        "\n关闭 SKIP，打完前四场，第五场直接撤退并确认接受失败。返回难度页计一轮。"
                        "\n战败自动返回难度页也计一轮，按已胜场数 × 当轮倍率累计，再按设置继续。"
                        "\n进场操作多次未生效时会尝试返回主界面重新进入。"
                    )
                    if cfg.strategy == BASIC:
                        desc += "\n将检查并关闭 AUTO，每回合直接开始行动。为避免游戏先行使用技能，请提前关闭 AUTO。"
                    elif cfg.strategy == "AUTO":
                        desc += "\n前四场由游戏 AUTO 操作。第四场选卡时关闭 AUTO，手选第一张卡。"
                elif cfg.is_spiral:
                    desc += f"\n从第 {cfg.spiral_start_floor} 层开始 · {cfg.spiral_item_description} · 倍率 {cfg.spiral_multiplier}"
                elif cfg.mode == MODES[0]:
                    reward = (
                        f"max（每场按持有数计算，最高 {ORB_MAX_MULTIPLIER} 倍）"
                        if cfg.max_multiplier
                        else f"{cfg.multiplier} 倍"
                    )
                    desc += (
                        f"\nBOSS {ORBS[cfg.orb]} · {cfg.orb} · {cfg.item} · {reward}"
                    )
                    desc += "\n操作多次无效时会尝试返回主界面重启，保留已完成场次。重新进场可能再次消耗资源。"
                if cfg.keyboard_only:
                    desc += f"\n战斗轴使用{cfg.axis_input}。{cfg.axis_note}"
                else:
                    desc += f"\n输入方式 · {cfg.input_mode}"
                if not cfg.keyboard_only and cfg.use_mouse:
                    desc += "\n启动后 45 秒内切回游戏，保持前台无遮挡。鼠标将自动移动和点击，切出游戏即停止。"
                elif not cfg.keyboard_only:
                    desc += "\n" + INPUT_NOTES[cfg.input_mode]
                    if cfg.enhanced:
                        desc += "\n保持游戏非最小化。"
                        if not cfg.is_skirmish and not cfg.is_spiral:
                            desc += "正式任务可能消耗道具，请先核对任务设置。"
                if cfg.schedule:
                    desc += f"\n预约至下一个 {cfg.schedule}，仅运行一次"
                if not cfg.is_spiral and cfg.strategy == "战斗轴":
                    if cfg.axis_doc:
                        desc += f"\n已启用 {cfg.axis_doc['name']} · {len(cfg.axis_doc['turns'])} 行。将按轴自动换人、选择技能并触发 OD。"
                    desc += "\n请确保游戏 AUTO 已关闭且角色与技能配置正确。"
                    if not cfg.axis_key:
                        desc += paging_note(cfg)
                if cfg.axis_key and not cfg.keyboard_only and (cfg.is_spiral or cfg.strategy == "战斗轴"):
                    desc += f"\n战斗轴使用{cfg.axis_input}。{cfg.axis_note}其他流程仍使用原输入方式。"
                if minutes is not None:
                    desc += (
                        f"\n\n已勾选定时关机。运行 {minutes} 分钟后完成当前轮，"
                        f"或任务提前正常完成时，开始 {GRACE_SECONDS} 秒关机倒计时。"
                        "\n预约等待和暂停不计时。手动停止、任务异常或退出助手会取消关机。"
                        "\n请先保存工作。倒计时结束后将关闭电脑。"
                    )
                if not messagebox.askokcancel(
                    "确认实机操作",
                    desc + "\n将发送窗口输入，可能消耗游戏资源。",
                    default="cancel" if minutes is not None else "ok",
                    parent=self.root,
                ):
                    return
            cfg.save()
        except Exception as exc:
            return messagebox.showerror("启动失败", str(exc))
        finally:
            self.confirming = False
        self.cfg = cfg
        self.begin_run(cfg, minutes)
        self.show(self.spiral_index if cfg.is_spiral else 0)
        self.status.set(
            "已预约" if cfg.schedule and live else ("实机运行" if live else "演练中")
        )
        self.set_progress((0, cfg.rounds, 0))
        self.log(
            ("实机" if live else "模拟演练")
            + f" · {cfg.mode} · {cfg.loop_description} · {cfg.input_mode} · "
            + cfg.combat_description
            + (
                f" · {cfg.axis_doc['name']}"
                if not cfg.is_spiral and cfg.strategy == "战斗轴" and cfg.axis_doc
                else ""
            )
        )

        members = self.team_panel.begin(cfg.title) if cfg.is_spiral and live else ()

        def job():
            try:
                completed = run(
                    cfg,
                    self.data["skills"],
                    self.control,
                    lambda s: self.jobs.put((self.report, s)),
                    lambda i, n: self.jobs.put(
                        (self.set_progress, (i, n, self.control.battle_count))
                    ),
                    live,
                    hooks=self.hooks,
                    spiral_members=members,
                    on_traits=lambda batch: self.jobs.put(
                        (self.team_panel.receive, batch)
                    ),
                )
                if cfg.is_skirmish:
                    return (
                        f"遭遇战结束 · 已完成 {completed} 轮"
                        if live
                        else f"遭遇战演练完成 · {completed} 轮"
                    )
                return f"任务完成 · {completed} 轮"
            except Stopped:
                self.control.stop.set()
                return "已手动停止"

        self.background(job, self.task_done, lambda s: self.finish("已停止 · " + s))

    def task_done(self, message):
        if (
            self.control.shutdown_after
            and self.live.get()
            and not self.testing
            and not self.control.stop.is_set()
        ):
            self.log(message)
            try:
                self.shutdown.countdown()
            except tk.TclError as exc:
                self.finish(f"无法显示倒计时，取消关机 · {exc}")
        else:
            self.finish(message)

    def report(self, text):
        if self.testing:
            if not self.control.pause.is_set() and not self.control.stop.is_set():
                self.status.set("实机测试 · " + text[:44])
        elif (
            self.live.get()
            and not self.control.pause.is_set()
            and not text.startswith("已预约")
        ):
            self.status.set(text if text.startswith("请切回游戏") else "实机运行")
        self.log(text)

    def set_progress(self, pair):
        i, n, battles = pair
        self.completed = i
        if self.spiral_page.counter.running:
            self.spiral_page.counter.update(i, battles)
        if self.running_cfg.is_skirmish:
            self.battle_count.set(
                f"{battles} 次" if self.live.get() else "0 次（演练不计入）"
            )
        if n is None:
            if self.running_cfg.is_spiral:
                self.progress.set(f"{i} 局 / ∞")
                self.bar.config(maximum=1, value=0)
            elif self.running_cfg.loop_mode == BY_TIME:
                self.update_timer()
            else:
                self.progress.set(f"{i} 轮 / ∞")
                self.bar.config(maximum=1, value=0)
        else:
            self.progress.set(f"{i} / {n}")
            self.bar.config(maximum=n, value=i)

    def update_timer(self):
        elapsed = int(self.control.elapsed())
        limit = self.running_cfg.duration_minutes * 60
        remaining = max(0, limit - elapsed)
        clock = (
            f"剩 {remaining // 60:02}:{remaining % 60:02}"
            if remaining
            else "本轮后停止"
        )
        self.progress.set(f"{self.completed} 轮 · {clock}")
        self.bar.config(maximum=limit, value=min(elapsed, limit))

    def finish(self, message):
        if self.spiral_page.counter.running:
            self.spiral_page.counter.finish()
        if (
            not self.testing
            and self.running_cfg.is_skirmish
            and self.running_cfg.rounds is None
        ):
            self.progress.set(f"已完成 {self.completed} 轮")
        self.log(message)
        self.status.set(message.split(" · ")[0])
        self.begin.config(state="normal")
        self.input_picker.config(state="readonly")
        self.live_check.config(state="normal")
        self.pause.config(text="暂停", state="normal")
        self.control = None
        self.spiral_page.refresh()
        self.shutdown.reset()
        for editor in self.editors:
            editor.trial_button.config(state="normal", text="测试战斗轴")
            editor.refresh_trial_mode()
            editor.axis_input.config(state="readonly")
        self.combat.refresh()
        self.team_panel.refresh()
        if not self.testing:
            self.live.set(False)
        self.testing = False
        if self.vars["mode"].get() != self.mode_at_start:
            self.update_summary()
        else:
            self.mode_change()

    def toggle(self):
        if self.control and not self.shutdown.pending:
            paused = self.control.toggle()
            if self.spiral_page.counter.running:
                self.spiral_page.counter.set_paused(paused)
            self.pause.config(text="继续" if paused else "暂停")
            self.status.set(
                "已暂停"
                if paused
                else "实机测试"
                if self.testing
                else ("实机运行" if self.live.get() else "演练中")
            )
            self.log("暂停" if paused else "继续")

    def stop(self):
        if self.shutdown.pending:
            self.shutdown.cancel()
            return
        for editor in self.editors:
            editor.cancel_read.set()
        if self.control:
            self.control.stop.set()
            self.status.set("停止中")

    def cancel_tick(self, event):
        if event.widget is self.root:
            self.root.after_cancel(self.tick_job)

    def tick(self):
        try:
            while not self.jobs.empty():
                fn, data = self.jobs.get_nowait()
                fn(data)
            if (
                self.control
                and not self.testing
                and not self.shutdown.pending
                and self.running_cfg.is_skirmish
                and self.running_cfg.loop_mode == BY_TIME
            ):
                self.update_timer()
            keys = (
                self.active_keys
                if self.control
                else tuple(
                    self.vars[k].get() for k in ("start_key", "pause_key", "stop_key")
                )
            )
            if len(set(keys)) == 3 and set(keys).issubset(KEYS):
                down = self.hotkeys.poll(keys)
                if keys[2] in down:
                    self.stop()
                elif keys[1] in down:
                    self.toggle()
                elif keys[0] in down and self.root.grab_current() is None:
                    if self.vars["mode"].get() == SPIRAL:
                        if (
                            self.spiral_page.left.winfo_manager() == "grid"
                            and self.spiral_page.page.winfo_manager() == "grid"
                        ):
                            self.start_spiral("cycle")
                    else:
                        self.start()
            self.shutdown.tick()
        finally:
            self.tick_job = self.root.after(75, self.tick)

    def close(self):
        if self.updates and self.updates.updating:
            self.updates.window.lift()
            return
        if self.shutdown.pending:
            self.shutdown.cancel()
        for editor in self.editors:
            if editor.read_button["state"] == "disabled":
                editor.cancel_read.set()
                return self.log("正在停止采集，请等待后关闭并检查游戏站位。")
        if not all(editor.discard() for editor in self.editors):
            return
        self.stop()
        self.root.destroy()


def main(extra_pages=()):
    import ctypes
    from .update_install import startup_workspace, acknowledge

    work = startup_workspace(ROOT) if RELEASE_REPO else None
    dpi_aware()
    # 让任务栏按助手分组，避免沿用 pythonw 的图标。
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    USER_ROOT.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        handlers=[
            RotatingFileHandler(
                USER_ROOT / "run.log", maxBytes=1_000_000, backupCount=3, encoding="utf8"
            )
        ],
        level=logging.INFO,
        format="%(asctime)s %(message)s",
    )
    root = tk.Tk()
    try:
        App(root, extra_pages)
    except Exception as exc:
        logging.exception("启动失败")
        if work:
            root.destroy()
            return
        messagebox.showerror(
            "启动失败", f"{exc}\n请检查 settings.json 和 data/catalog.json"
        )
        root.destroy()
        return
    if work:
        root.after_idle(acknowledge, root, work)
    root.mainloop()
