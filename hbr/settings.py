from copy import deepcopy
from dataclasses import dataclass, field, asdict, replace
from datetime import datetime
from .catalog import ROOT, USER_ROOT, read_json, write_json
from .spiral_cards import validate_priority
from .spiral_order import SpiralOrder
from .spiral_route import Route

CONFIG = USER_ROOT / "settings.json"
# 关卡分组按国服光球顺序预填，可通过 orbs.json 独立修订。
ORBS = read_json(ROOT / "orbs.json")
SKIRMISH = "遭遇战刷战斗次数"
SPIRAL = "梦幻螺旋"
BY_COUNT, BY_TIME, FOREVER = LOOP_MODES = ("按次数", "按时长", "无限循环")
MODES = ("光球周回", "遭遇战计数", "单场战斗", SKIRMISH, SPIRAL)
TASK_MODES = tuple(mode for mode in MODES if mode != SPIRAL)
ITEMS = ("光球BOSS入场券", "体力石", "备用体力", "体力")
SPIRAL_ITEMS = ("废域票", "体力石", "备用体力", "体力")
SPIRAL_FLOORS = tuple(range(1, 52, 5))
MAX_MULTIPLIER = "max"
SPIRAL_MULTIPLIERS = ("1", "2", "3", "4", "5", MAX_MULTIPLIER)
ORB_MAX_MULTIPLIER = 5
MULTIPLIER_OPTIONS = (*(str(n) for n in range(1, ORB_MAX_MULTIPLIER + 1)), MAX_MULTIPLIER)
STRATEGIES = ("AUTO", "战斗轴")
SPIRAL_BATTLES = {"mob": "道中小怪", "boss": "关底 BOSS"}
SPIRAL_AUTO_MODES = ("NORMAL", "FULL")
ENERGY_CONTINUE, ENERGY_STOP, ENERGY_RETREAT = SPIRAL_ENERGY_ACTIONS = (
    "按计划继续", "停在地图", "撤退结算"
)
SPIRAL_SUPPLIES = ("能量回复+5", "DP全回复（有击破修复）", "技能使用次数回复3次")
BASIC = "全程普攻"
SKIRMISH_STRATEGIES = (*STRATEGIES, BASIC)
ENHANCED = "增强后台消息"
RESTORE = "后台点击复位"
INPUT_MODES = ("后台消息", "前台鼠标", ENHANCED, RESTORE)
AXIS_KEYS = {
    "前台键盘 · Enter": "Enter", "前台键盘 · Space": "Space",
}
LEGACY_AXIS_KEYS = {
    "后台键盘 · Enter": "前台键盘 · Enter",
    "后台键盘 · Space": "前台键盘 · Space",
}
AXIS_INPUTS = ("跟随输入方式", *AXIS_KEYS)
INPUT_NOTES = {
    INPUT_MODES[0]: "后台不移动鼠标。本机先前未响应普通后台消息。",
    INPUT_MODES[1]: "前台模式会移动鼠标，切走游戏即停止。实机会消耗资源。",
    ENHANCED: "实验模式。发送激活通知和窗口消息，不移动光标。",
    RESTORE: "会短暂借用鼠标。受干扰时保留鼠标位置，核对未生效后自动重试。",
}
KEYS = tuple(f"F{i}" for i in range(1, 13))


@dataclass(frozen=True)
class Action:
    turn: int
    slot: int = 0  # 0 表示保留默认攻击，整回合不选技能
    skill: str = ""
    target: int = 0


def validate_axis(actions, skills):
    occupied, previous = set(), 0
    for a in actions:
        if not 1 <= a.turn <= 99 or a.turn not in (previous, previous + 1):
            raise ValueError("请从第 1 回合开始连续编排，空回合可加入普通攻击")
        if not 0 <= a.slot <= 3 or not 0 <= a.target <= 6:
            raise ValueError("仅支持前排 1–3 号位和友方 1–6 号目标")
        if a.turn != previous:
            occupied.clear()
        if a.slot in occupied or 0 in occupied or (not a.slot and occupied):
            raise ValueError(f"第 {a.turn} 回合位置重复，或普通攻击与技能重叠")
        if a.slot:
            if a.skill not in skills:
                raise ValueError(f"未找到技能 ID {a.skill}，请检查数据")
            skill = skills[a.skill]
            if skill.get("passive"):
                raise ValueError("被动技能无法加入战斗轴")
            if skill["target_type"] == "AllySingleWithoutSelf" and a.target == a.slot:
                raise ValueError("此技能不能选择自身")
            if a.target and not skill["target_type"].startswith("AllySingle"):
                raise ValueError("只有单体友方技能需要选取友方目标，其他技能请填 0")
            if skill["target_type"].startswith("AllySingle") and not a.target:
                raise ValueError("请选择单体友方技能的目标")
        elif a.skill or a.target:
            raise ValueError("普通攻击行不能带技能或目标")
        occupied.add(a.slot)
        previous = a.turn


@dataclass
class SpiralBattle:
    strategy: str = "AUTO"
    axis_doc: dict | None = None
    auto_mode: str = "NORMAL"

    @property
    def description(self):
        if self.strategy == "AUTO":
            return f"AUTO {self.auto_mode}"
        return self.axis_doc["name"] if self.axis_doc else "待选战斗轴"


@dataclass
class Settings:
    title: str = "HeavenBurnsRed"
    mode: str = MODES[0]
    count: int = 1
    orb: str = "暴击光球"
    item: str = "光球BOSS入场券"
    multiplier: str = "1"
    strategy: str = STRATEGIES[0]
    timeout: int = 20
    battle_timeout: int = 300
    schedule: str = ""
    start_key: str = "F8"
    pause_key: str = "F9"
    stop_key: str = "F10"
    axis: list[Action] = field(default_factory=list)
    input_mode: str = INPUT_MODES[0]
    axis_input: str = AXIS_INPUTS[0]
    axis_doc: dict | None = None
    loop_mode: str = BY_COUNT
    duration_minutes: int = 30
    # 只保存分钟数。是否关机由本次实机任务单独确认。
    shutdown_minutes: int = 60
    spiral_item: str = SPIRAL_ITEMS[0]
    spiral_fallback_items: list[str] = field(default_factory=list)
    spiral_multiplier: str = SPIRAL_MULTIPLIERS[0]
    spiral_start_floor: int = SPIRAL_FLOORS[-1]
    spiral_mob_auto: str = SPIRAL_AUTO_MODES[0]
    spiral_supply: str = SPIRAL_SUPPLIES[0]
    spiral_boss_swap: bool = False
    spiral_reserve_single_use: bool = True
    spiral_energy_before: str = ENERGY_CONTINUE
    spiral_energy_after: str = ENERGY_CONTINUE
    spiral_card_priority: list[int | list[int]] = field(default_factory=list)
    spiral_combat: dict[str, SpiralBattle] = field(
        default_factory=lambda: {key: SpiralBattle() for key in SPIRAL_BATTLES}
    )

    last_task_mode: str = MODES[0]
    spiral_order: SpiralOrder = field(default_factory=SpiralOrder)
    spiral_route: Route = field(default_factory=Route)

    @property
    def spiral_items(self):
        """旧配置只有首选道具，未勾选的道具不能自动启用。"""
        if not isinstance(self.spiral_fallback_items, list):
            raise ValueError("梦幻螺旋道具顺序格式错误，请重新选择")
        items = (self.spiral_item, *self.spiral_fallback_items)
        if any(i not in SPIRAL_ITEMS for i in items) or len(items) != len(set(items)):
            raise ValueError("梦幻螺旋消耗道具无效或重复，请重新选择")
        return items

    @property
    def spiral_item_description(self):
        return " → ".join(self.spiral_items)

    @property
    def active_order(self):
        order = self.spiral_order
        if not order.enabled or self.spiral_combat["mob"].strategy != "AUTO" or not order.has_mob:
            return order
        # 道中切回 AUTO 保留已保存的编排，BOSS 和专用轴独立使用。
        rules = [r for r in order.rules if r.get("kind") != "mob"]
        return replace(order, opening=[], loop=[], rules=rules, enabled=bool(order.boss or rules))

    def spiral_default(self, kind):
        profile = self.spiral_combat[kind]
        if kind == "mob" and self.active_order.enabled and self.active_order.has_mob:
            # 有循环轴时没有空档，不校验或运行旧的单轴副本。
            if self.spiral_order.loop or not profile.axis_doc:
                return SpiralBattle(auto_mode=profile.auto_mode)
        return profile

    @property
    def supply_description(self):
        return self.spiral_supply + (" · 换掉落卡为储备战斗卡" if self.spiral_boss_swap else "")

    @property
    def energy_description(self):
        return f"能量用尽 · BOSS 前{self.spiral_energy_before} · BOSS 战及之后{self.spiral_energy_after}"

    @property
    def combat_description(self):
        if self.is_spiral:
            order = self.active_order
            plan = order.description() + " · " if order.enabled else ""
            mob = "战斗编排" if order.enabled and order.has_mob else ""
            if mob and not order.loop:
                mob += "，空档用" + self.spiral_default("mob").description
            return f"跑图 AUTO {self.spiral_mob_auto} · " + plan + " · ".join(
                f"{name} / {mob if key == 'mob' and mob else self.spiral_combat[key].description}"
                for key, name in SPIRAL_BATTLES.items()
            )
        return self.strategy

    def for_spiral_battle(self, kind, override=None):
        """为单场战斗生成独立配置，避免沿用普通任务的轴或上场的站位。"""
        if not self.is_spiral or kind not in SPIRAL_BATTLES:
            raise ValueError("请选择梦幻螺旋的战斗类型")
        profile = SpiralBattle("战斗轴", override) if override else self.spiral_default(kind)
        if profile.strategy not in STRATEGIES:
            raise ValueError("请选择 AUTO 或自定义战斗轴")
        doc = None
        if profile.strategy == "战斗轴":
            if not profile.axis_doc:
                raise ValueError("请选择已存战斗轴")
            doc = deepcopy(profile.axis_doc)
        return replace(
            self,
            mode=MODES[2],
            count=1,
            schedule="",
            axis=[],
            strategy=profile.strategy,
            axis_doc=doc,
        )

    @property
    def is_spiral(self):
        return self.mode == SPIRAL

    @property
    def is_skirmish(self):
        return self.mode == SKIRMISH

    @property
    def max_multiplier(self):
        return self.multiplier.strip().casefold() == MAX_MULTIPLIER

    @property
    def axis_key(self):
        return AXIS_KEYS.get(self.axis_input)

    @property
    def keyboard_only(self):
        return self.mode == MODES[2] and self.strategy == "战斗轴" and bool(self.axis_key)

    @property
    def foreground_keys(self):
        return self.axis_input in AXIS_KEYS

    @property
    def axis_note(self):
        if self.foreground_keys:
            return (
                "发键前会请求切回游戏并使用前台扫描码；助手在前台时可自动切换，"
                "否则请按提示手动切回。请保持游戏非最小化。"
            )
        return "仅向前台游戏发送按键。请保持游戏在前台，并核对确定键设置。"

    @property
    def use_mouse(self):
        return self.input_mode == INPUT_MODES[1]

    @property
    def enhanced(self):
        return self.input_mode in (ENHANCED, RESTORE)

    @property
    def restore_cursor(self):
        return self.input_mode == RESTORE

    @property
    def guarded_clicks(self):
        return self.use_mouse or self.enhanced

    def validate(self, skills):
        if self.axis_input not in AXIS_INPUTS:
            raise ValueError("未知战斗轴执行方式")
        if self.input_mode not in INPUT_MODES:
            raise ValueError("未知输入方式")
        choices = SKIRMISH_STRATEGIES if self.is_skirmish else STRATEGIES
        if not self.is_spiral and self.strategy not in choices:
            raise ValueError("请选择适用于当前任务的战斗方式")
        if self.mode not in MODES or not self.title.strip():
            raise ValueError("请填写准确的游戏窗口标题和任务类型")
        if self.is_spiral:
            if type(self.spiral_reserve_single_use) is not bool:
                raise ValueError("一次性增益卡强制储备开关无效")
            if type(self.spiral_boss_swap) is not bool:
                raise ValueError("BOSS 前换卡开关无效")
            if self.spiral_mob_auto != "FULL" or self.spiral_boss_swap:
                validate_priority(self.spiral_card_priority)
            for key, label in SPIRAL_BATTLES.items():
                if self.spiral_combat[key].auto_mode not in SPIRAL_AUTO_MODES:
                    raise ValueError(f"{label}战斗 AUTO 请选择 NORMAL 或 FULL")
            self.active_order.validate(skills)
            self.spiral_route.validate()
            if self.spiral_mob_auto not in SPIRAL_AUTO_MODES:
                raise ValueError("跑图 AUTO 请选择 NORMAL 或 FULL")
            if self.spiral_supply not in SPIRAL_SUPPLIES:
                raise ValueError("请选择 BOSS 前的补给方式")
            if any(action not in SPIRAL_ENERGY_ACTIONS for action in (
                self.spiral_energy_before, self.spiral_energy_after
            )):
                raise ValueError("请选择 BOSS 前后的能量用尽处理方式")
            self.spiral_items  # 同时检查备用顺序
            if (
                type(self.spiral_start_floor) is not int
                or self.spiral_start_floor not in SPIRAL_FLOORS
            ):
                raise ValueError("请选择梦幻螺旋的开始层数")
            self.spiral_multiplier = str(self.spiral_multiplier).strip().casefold()
            if self.spiral_multiplier not in SPIRAL_MULTIPLIERS:
                raise ValueError("梦幻螺旋奖励倍率仅支持 1–5 或 max")
        if self.orb not in ORBS or self.item not in ITEMS:
            raise ValueError("请检查光球和消耗道具")
        if self.max_multiplier:
            self.multiplier = MAX_MULTIPLIER
        elif not self.multiplier.isdecimal() or not 1 <= int(self.multiplier) <= 99:
            raise ValueError("奖励倍率请填写 1–99 或 max")
        if self.is_skirmish and self.loop_mode not in LOOP_MODES:
            raise ValueError("请选择循环方式")
        if self.is_skirmish and self.loop_mode == BY_TIME and (
            not isinstance(self.duration_minutes, int) or self.duration_minutes < 1
        ):
            raise ValueError("循环时长请填写正整数分钟")
        if type(self.shutdown_minutes) is not int or not 1 <= self.shutdown_minutes <= 99999:
            raise ValueError("关机时长请填写 1–99999 分钟")
        if not 1 <= self.count <= 9999:
            raise ValueError("次数范围 1–9999")
        if not 3 <= self.timeout <= 180 or not 15 <= self.battle_timeout <= 3600:
            raise ValueError("界面超时范围 3–180 秒，战斗超时范围 15–3600 秒")
        if self.schedule:
            try:
                datetime.strptime(self.schedule, "%H:%M")
            except ValueError as exc:
                raise ValueError("定时请填写 24 小时时间，例如 21:30") from exc
        keys = {self.start_key, self.pause_key, self.stop_key}
        if len(keys) != 3 or not keys.issubset(KEYS):
            raise ValueError("三个快捷键需各不相同，限 F1–F12")
        if self.is_spiral:
            from .axis_store import executable

            for key, name in SPIRAL_BATTLES.items():
                try:
                    battle = self.for_spiral_battle(key)
                    if battle.axis_doc is not None:
                        executable(battle.axis_doc, skills)
                except (ValueError, KeyError, TypeError) as exc:
                    raise ValueError(f"{name} · {exc}") from exc
            return self
        if self.is_skirmish and self.strategy != "战斗轴":
            return self
        validate_axis(self.axis, skills)
        if self.strategy == "战斗轴" and self.axis_doc is not None:
            from .axis_store import executable
            executable(self.axis_doc, skills)
        elif self.strategy == "战斗轴" and self.axis_key:
            raise ValueError("纯键盘需要在战斗轴页面载入完整队伍并启用战斗轴")
        elif self.strategy == "战斗轴" and not self.axis:
            raise ValueError("尚未编排战斗轴，可切换到 AUTO")
        return self

    @property
    def rounds(self):
        if self.is_skirmish and self.loop_mode != BY_COUNT:
            return None
        return 1 if self.mode == MODES[2] else self.count

    @property
    def loop_description(self):
        if self.rounds is not None:
            return f"{self.rounds} 次"
        if self.loop_mode == BY_TIME:
            return f"{self.duration_minutes} 分钟（到点完成当前轮）"
        return "无限循环，直到手动停止"

    def save(self):
        write_json(CONFIG, asdict(self))

    @classmethod
    def load(cls):
        if not CONFIG.exists():
            return cls()
        data = read_json(CONFIG)
        if data.get("axis_input") in LEGACY_AXIS_KEYS:
            data["axis_input"] = LEGACY_AXIS_KEYS[data["axis_input"]]
        data["axis"] = [Action(**a) for a in data.pop("axis", [])]
        profiles = data.get("spiral_combat", {})
        data["spiral_order"] = SpiralOrder(**data.get("spiral_order", {}))
        data["spiral_route"] = Route.load(data.get("spiral_route", {}))
        if (
            "spiral_combat" not in data
            and data.get("mode") == SPIRAL
            and data.get("axis_doc")
            and data.get("strategy") == "战斗轴"
        ):
            profiles = {
                key: dict(strategy="战斗轴", axis_doc=deepcopy(data["axis_doc"]))
                for key in SPIRAL_BATTLES
            }
        # 兼容本地旧版独立的小怪 AUTO 选项，跑图模式仍单独保存。
        legacy_mode = data.pop("spiral_mob_battle_auto", None)
        if legacy_mode in SPIRAL_AUTO_MODES:
            profiles.setdefault("mob", {}).setdefault("auto_mode", legacy_mode)
        data["spiral_combat"] = {
            key: SpiralBattle(**profiles.get(key, {})) for key in SPIRAL_BATTLES
        }
        return cls(**data)
