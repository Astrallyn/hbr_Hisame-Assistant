from dataclasses import dataclass, field, asdict
from datetime import datetime
from .catalog import ROOT, read_json, write_json
from .spiral_cards import validate_priority

CONFIG = ROOT / "settings.json"
# 关卡分组按国服光球顺序预填，可通过 orbs.json 独立修订。
ORBS = read_json(ROOT / "orbs.json")
SKIRMISH = "遭遇战刷战斗次数"
SPIRAL = "梦幻螺旋"
BY_COUNT, BY_TIME, FOREVER = LOOP_MODES = ("按次数", "按时长", "无限循环")
MODES = ("光球周回", "遭遇战计数", "单场战斗", SKIRMISH, SPIRAL)
ITEMS = ("光球BOSS入场券", "体力石", "备用体力", "体力")
SPIRAL_ITEMS = ("废域票", "体力石", "备用体力", "体力")
SPIRAL_FLOORS = tuple(range(1, 52, 5))
MAX_MULTIPLIER = "max"
SPIRAL_MULTIPLIERS = ("1", "2", "3", "4", "5", MAX_MULTIPLIER)
ORB_MAX_MULTIPLIER = 5
MULTIPLIER_OPTIONS = (*(str(n) for n in range(1, ORB_MAX_MULTIPLIER + 1)), MAX_MULTIPLIER)
STRATEGIES = ("AUTO", "战斗轴")
BASIC = "全程普攻"
SKIRMISH_STRATEGIES = (*STRATEGIES, BASIC)
ENHANCED = "增强后台消息"
RESTORE = "后台点击复位"
INPUT_MODES = ("后台消息", "前台鼠标", ENHANCED, RESTORE)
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
    axis_doc: dict | None = None
    loop_mode: str = BY_COUNT
    duration_minutes: int = 30
    # 只保存分钟数。是否关机由本次实机任务单独确认。
    shutdown_minutes: int = 60
    spiral_item: str = SPIRAL_ITEMS[0]
    spiral_multiplier: str = SPIRAL_MULTIPLIERS[0]
    spiral_start_floor: int = SPIRAL_FLOORS[0]
    spiral_card_priority: list[int] = field(default_factory=list)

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
        if self.input_mode not in INPUT_MODES:
            raise ValueError("未知输入方式")
        choices = SKIRMISH_STRATEGIES if self.is_skirmish else STRATEGIES
        if self.strategy not in choices:
            raise ValueError("请选择适用于当前任务的战斗方式")
        if self.mode not in MODES or not self.title.strip():
            raise ValueError("请填写准确的游戏窗口标题和任务类型")
        if self.is_spiral:
            validate_priority(self.spiral_card_priority)
            if self.spiral_item not in SPIRAL_ITEMS:
                raise ValueError("请选择梦幻螺旋的消耗道具")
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
        if self.is_skirmish and self.strategy != "战斗轴":
            return self
        validate_axis(self.axis, skills)
        if self.strategy == "战斗轴" and self.axis_doc is not None:
            from .axis_store import executable
            executable(self.axis_doc, skills)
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
        data["axis"] = [Action(**a) for a in data.pop("axis", [])]
        return cls(**data)
