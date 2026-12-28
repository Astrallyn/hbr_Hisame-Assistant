"""项目扩展入口。可在本文件注册自定义进场、重开及战斗策略。"""

from .flow import Hooks


def build_hooks() -> Hooks:
    # 例如先定义生成器 enter(cfg)，再返回 Hooks(encounter_start=enter)。
    # encounter_start 只用于「遭遇战计数」。演习进场由 skirmish_start 单独处理。
    # 梦幻螺旋后续注册 Hooks(spiral_round=...)，每轮读取 cfg.spiral_item、
    # cfg.spiral_multiplier 和 cfg.spiral_start_floor，max 由实机进场时解析。
    # 选卡时调用 spiral_cards.preferred_card(cfg.spiral_card_priority, 可选卡ID列表)。
    return Hooks()
