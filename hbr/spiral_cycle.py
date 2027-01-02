"""从主界面进入迷宫。每局核对出击与结算，结束后才记入进度。"""

from .settings import ENERGY_RETREAT, MAX_MULTIPLIER
from .spiral_bosses import BOSSES
from .spiral_combat import Combat, battle_kind, fast_route_auto
from .spiral_entry import Actions, deploy, retreat
from .spiral_field import assist, enter
from .spiral_motion import arrow_side, exit_side, walk


def confirmation(cfg, skills):
    from .task_combat import checked_axis

    route = cfg.spiral_route
    route.validate()
    order = cfg.active_order
    for key, doc in order.special.items():
        checked_axis(doc, skills, spiral=True)
    for key, doc in order.boss_axes.items():
        checked_axis(doc, skills, spiral=True)
    special = "".join(
        f"{name} · {order.special[k]['name']}\n"
        for k, name in (("dual", "双体 BOSS"), ("gold", "黄金跳虫")) if k in order.special
    )
    if order.boss_advanced:
        special += "".join(
            f"BOSS · {BOSSES[key]['name']} · {doc['name']}\n"
            for key, doc in order.boss_axes.items()
        )
    for kind in cfg.spiral_combat:
        profile = cfg.spiral_default(kind)
        if profile.strategy == "战斗轴":
            checked_axis(profile.axis_doc, skills, spiral=True)
    if order.enabled:
        for row in order.opening + order.loop + order.boss + order.rules:
            checked_axis(row["axis"], skills, spiral=True)
    if route.enabled:
        lines = [
            f"第 {i} 局 · {leg.describe()}" for i, leg in enumerate(route.legs[:5], 1)
        ]
        if len(route.legs) > 5:
            lines.append(f"另有 {len(route.legs) - 5} 局，详见路线编辑。")
        summary = "51F · 按各局倍率，跳过数量不足的道具\n" + "\n".join(lines)
    else:
        summary = f"{cfg.spiral_start_floor}F · ×{cfg.spiral_multiplier} · 达到设定战斗场数后撤退"
        summary += "\n不足指定倍率时先用完剩余道具，下一局再换。"
    energy = cfg.energy_description
    if ENERGY_RETREAT in (cfg.spiral_energy_before, cfg.spiral_energy_after):
        energy += "。提前撤退也计一局，按计划进入下一局。"
    return (
        f"一键循环 · 消耗顺序 {cfg.spiral_item_description} · {route.description()}\n{summary}\n"
        f"{cfg.combat_description}\n{special}BOSS 前补给 · {cfg.supply_description}\n"
        f"{energy}\n"
        "从主界面或选层页开始。将用当前队伍自动出击，撤退并结算。停止助手不会关闭游戏 AUTO。"
    )


class Trip(Combat):
    def __init__(self, driver, skills, leg, *, on_battle=None):
        self.on_battle = on_battle
        self.leg = leg
        self.total = leg.total if leg else driver.cfg.spiral_route.battles
        self.boss = leg.before + 1 if leg and leg.boss else None
        self.actions = Actions(driver)
        self.done = self.side = self.steps = 0
        self.last_stop = -2
        self.since = driver.control.elapsed()
        self.early_retreat = False
        super().__init__(driver, skills)
        # deploy 已确认局内画面。
        self.armed = True

    def returned_to_field(self):
        if getattr(self, "started", None) is not None:
            self.done += 1
            if self.on_battle is not None:
                self.on_battle(self.done)
            self.driver.log(f"已返回迷宫 · 本局 {self.done}/{self.total} 战")
            self.since = self.driver.control.elapsed()
            self.steps = 0
        super().returned_to_field()

    def check_battle(self, boss):
        n = self.done + 1
        if n > self.total or (self.leg and boss != (n == self.boss)):
            raise RuntimeError(f"第 {n} 战与路线不符，请核对 BOSS 前场数和所在楼层")
        if self.prepare_needed(n):
            raise RuntimeError(f"第 {n} 战前的准备未完成，停止执行")

    def transition(self, target, now):
        entering = target and not self.transition_read
        super().transition(target, now)
        if entering:
            self.side = self.steps = 0
            if self.leg:
                self.leg.check_entry(target, self.done)
        if target and self.leg and battle_kind(target) == "boss" and not self.finished:
            if target != 55 or self.done + 1 != self.boss:
                raise RuntimeError(
                    f"已到 {target}F，完成 {self.done} 战，与计划的 BOSS 场次不符"
                )

    @property
    def finished(self):
        return self.early_retreat or self.done >= self.total

    def prepare_needed(self, number):
        return False

    def prepare(self, number):
        """按局扩展战前准备。"""

    def missing(self):
        return self.leg.missing(self.floor, self.done) if self.leg else 0

    def must_stop(self):
        return self.finished or self.side or self.prepare_needed(self.done + 1)

    def poll(self, frame, version):
        d = self.driver
        now = d.control.elapsed()
        if now - self.since > max(d.cfg.battle_timeout * 2, 180):
            raise RuntimeError("迷宫长时间没有战斗进度，请核对当前位置")
        final = self.started is not None and (
            self.done + 1 >= self.total or self.prepare_needed(self.done + 2)
        )
        if self.started is not None or self.must_stop():
            self.route_verified = False
        # 过渡画面和战斗中不操作跑图按钮。接近出口时先做局部识别。
        if self.transition_read is None and (
            self.missing() or self.must_stop() or final
        ):
            state = fast_route_auto(frame)
            if state:
                self.fast_until = 0
                self.returned_to_field()
                if self.missing() and not self.side:
                    self.side = exit_side(frame) or arrow_side(frame)
                if (
                    self.must_stop()
                    and state == "autoon"
                    and now - self.last_stop > 0.85
                ):
                    d.control.wait()
                    if version == d.control.version and self.actions.click(
                        "暂停跑图", (464, 55), 0.15
                    ):
                        self.last_stop = now
                    return True
                if self.missing() and not self.must_stop() and state == "autoon":
                    return True
        return super().poll(frame, version)

    def extra(self, frame):
        side = arrow_side(frame)
        if side:
            self.side, self.steps = side, 0
        # 先离开箭头，再向内多走一小步。画面仍有箭头时绝不朝出口走。
        inward = self.steps == 0 or self.steps % 2 == 1
        key = "A" if (self.side == 1) == inward else "D"
        if not self.steps:
            self.driver.log(f"{self.floor}F · 远离换层点，还需补 {self.missing()} 战")
        walk(self.driver, key, 0.42 if not self.steps else 0.22)
        self.steps += 1

    def handle(self, scene, frame, screen):
        d = self.driver
        if scene.kind == "supply":
            self.returned_to_field()
            self.check_battle(True)
            return
        if scene.kind != "field":
            return
        self.returned_to_field()
        if not self.missing():
            self.side = 0
        elif not self.side:
            self.side = exit_side(frame) or arrow_side(frame)
        if self.must_stop():
            self.reset_route_request()
            self.route_verified = False
            if scene.auto == "on":
                if d.control.elapsed() - self.last_stop > 0.8:
                    self.actions.click("暂停跑图", (464, 55))
                return "handled"
            if scene.auto == "menu":
                self.actions.click("收起跑图选项", (464, 55))
                return "handled"
            if scene.auto != "off":
                return "handled"
            if self.finished:
                retreat(d)
                return "done"
            if self.prepare_needed(self.done + 1):
                self.prepare(self.done + 1)
            else:
                self.extra(frame)
            return "handled"
        if scene.auto in ("off", "menu") and self.waiting_for_mode(scene.auto):
            return "handled"
        if scene.auto == "on":
            if not self.mode_selected:
                self.actions.click("先关闭原有跑图 AUTO，重新选择模式", (464, 55))
                return "handled"
            self.route_verified = True
            self.reset_route_request()
            self.actions.last = None
        elif scene.auto == "off":
            self.route_verified = False
            self.actions.click("展开跑图选项", (464, 55))
        elif scene.auto == "menu":
            mode = d.cfg.spiral_mob_auto
            if self.actions.click(
                "跑图 " + mode, (596 if mode == "NORMAL" else 711, 55)
            ):
                self.requested_mode()
        return "handled"


def execute(driver, skills, progress):
    cfg = driver.cfg
    route = cfg.spiral_route
    route.validate()
    initial = cfg.spiral_start_floor, cfg.spiral_multiplier
    completed = 0
    progress((0, route.count, 0))
    try:
        if route.enabled:
            cfg.spiral_start_floor = 51
        enter(driver)
        while route.count is None or completed < route.count:
            driver.control.wait()
            leg = route.legs[completed] if route.enabled else None
            target = leg.multiplier if leg else initial[1]
            label = (
                leg.describe()
                if leg
                else f"共 {route.battles} 战（含 BOSS）· ×{target}"
            )
            driver.log(f"第 {completed + 1} 局 · {label}")
            amount = deploy(
                driver, target if target == MAX_MULTIPLIER else int(target),
                strict=leg is not None,
            )
            cfg.spiral_multiplier = str(amount)
            # 已结算局数只在撤退确认后推进，第三项是当前局实际战斗数。
            trip = Trip(
                driver, skills, leg,
                on_battle=(lambda done, i=completed: progress((i, route.count, done)))
                if leg else None,
            )
            stopped = assist(driver, skills=skills, combat=trip, handle_scene=trip.handle)
            if stopped:
                return f"{stopped} · 已结算 {completed} 局，本局 {trip.done} 战"
            if not trip.finished:
                raise RuntimeError("本局未完成，停止下一局")
            completed += 1
            driver.log(
                f"已结算第 {completed} 局 · 本局 {trip.done} 战 · 实际倍率 ×{amount}"
            )
            progress((completed, route.count, 0))
    finally:
        cfg.spiral_start_floor, cfg.spiral_multiplier = initial
    return f"梦幻螺旋完成 · 已结算 {completed} 局"
