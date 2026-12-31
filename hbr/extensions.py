"""项目扩展入口。可在本文件注册自定义进场、重开及战斗策略。"""

from .flow import Hooks


def build_hooks() -> Hooks:
    # 例如先定义生成器 enter(cfg)，再返回 Hooks(encounter_start=enter)。
    # encounter_start 只用于「遭遇战计数」。演习进场由 skirmish_start 单独处理。
    # 梦幻螺旋后续注册 Hooks(spiral_round=...)，每轮读取 cfg.spiral_item、
    # cfg.spiral_multiplier 和 cfg.spiral_start_floor，max 由实机进场时解析。
    # 选卡时调用 spiral_cards.preferred_card(cfg.spiral_card_priority, 可选卡ID列表)。
    # 在 spiral_round 内 yield SpiralFight("mob") 或 SpiralFight("boss")，
    # 得到单场战斗结果。两个步骤类均从 .spiral_team 导入。
    # spiral_scan_team(title) 返回初始站位顺序的六个角色名。
    # 在获得潜能的画面 yield ReadTraits()，驱动截帧并调用
    # spiral_read_traits(frame, members)，返回 [(初始位置 1–6, latent ID), ...]。
    # 同一轮同一角色的相同 ID 只记一次。未扫描、未接入或演练时返回空元组。
    return Hooks()
