"""从已启用的队伍快照生成战斗步骤。普通回合编号与轴行序号分开。"""

from collections import deque
from dataclasses import dataclass
from .axis_special import changes_portrait, form_label
from .axis_store import AFTER, BEFORE, EXTRA, NEXT_BONUS, member, turn_options


@dataclass(frozen=True)
class AxisStep:
    kind: str
    label: str
    turn: int = 0
    front: tuple = ()
    actor: int = 0
    skill: str = ""
    name: str = ""
    target: int = 0
    level: int = 0
    battle: bool = True
    enemy: int = 0
    limiter: bool | None = None
    form_target: int = 0
    advance_to: int = 0


def swaps(current, front):
    """仅使用已在客户端验证过的前后排交换。前前互换暂借一个后排位。"""
    current, front = tuple(current), tuple(front)
    if (
        sorted(current) != [1, 2, 3, 4, 5, 6]
        or len(set(front)) != 3
        or not set(front) <= set(current)
    ):
        raise ValueError("无法确认队伍顺序")
    queue = deque([(current, ())])
    visited = {current}
    while queue:
        state, path = queue.popleft()
        if state[:3] == front:
            return path
        for i in range(3):
            for j in range(3, 6):
                nxt = list(state)
                nxt[i], nxt[j] = nxt[j], nxt[i]
                nxt = tuple(nxt)
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append((nxt, path + ((i, j, nxt),)))
    raise ValueError("无法排出指定前排")


def starts(row):
    if row.get("od") and not row.get("od_auto"):
        return int(row["od"][2])
    return 0


def compile_steps(doc):
    rows = doc["turns"]
    steps = []
    normal = 0
    for i, (label, _) in enumerate(turn_options(rows)):
        row = rows[i]
        level = starts(row)
        if level and not row["od"].endswith("Bonus1"):
            raise ValueError(f"第 {i + 1} 行缺少 OD 起点，请从 Bonus1 开始")
        front = tuple(row["front"])
        prefix = (f"第 {i + 1} 行 · {label} " + row.get("od", "")).strip()
        ordinary = label != EXTRA and not row.get("od")
        if ordinary:
            normal = int(label[1:])
        if level:
            if row["od_position"] == BEFORE:
                steps.append(
                    AxisStep(
                        "pre",
                        f"{prefix} · 打开前置 OD{level}",
                        turn=int(label[1:]) if label != EXTRA else 0,
                        level=level,
                    )
                )
            steps.append(
                AxisStep("choose", f"{prefix} · 等待菜单并选择 OD{level}", level=level)
            )
        steps.append(
            AxisStep(
                "ready",
                f"{prefix} · 等待我方指令并核对站位",
                turn=int(label[1:]) if ordinary else 0,
                front=front,
            )
        )
        # 先确认换位，再执行不占用行动的操作。它们不参与回合或 OD 计数。
        for actor in front:
            target = row.get("form_targets", {}).get(str(actor), 0)
            if target or actor in row.get("changes", []):
                person = member(doc, actor)
                if changes_portrait(person) and not target:
                    raise ValueError(f"{prefix} · 可怜的旧切换操作需重新选择目标头像或保持")
                action = f"目标头像 {target}" if target else form_label(person)
                steps.append(AxisStep("change", f"{prefix} · {person['character']} · {action}",
                                      front=front, actor=actor, form_target=target))
        uses = int(row.get("side_skill", 0))
        for i_use in range(1, uses + 1):
            steps.append(AxisStep("side", f"{prefix} · 右侧技能 Alt {i_use}/{uses}", front=front))
        enemies = row.get("enemies", {})
        limiters = row.get("limiters", {})
        for move in row["moves"]:
            actor, target = move["actor"], move["target"]
            enemy = enemies.get(str(actor), 0)
            who = member(doc, actor)["character"]
            dest = " → " + member(doc, target)["character"] if target else ""
            if enemy:
                dest = f" → 敌方 {enemy}"
            steps.append(
                AxisStep(
                    "skill",
                    f"{prefix} · {who} · {move['name']}{dest}",
                    front=front,
                    actor=actor,
                    skill=move["skill"],
                    name=move["name"],
                    target=target,
                    enemy=enemy,
                    limiter=limiters.get(str(actor)),
                )
            )
        for actor in front:
            enemy = enemies.get(str(actor), 0)
            limiter = limiters.get(str(actor))
            if (enemy or limiter is not None) and not any(move["actor"] == actor for move in row["moves"]):
                who = member(doc, actor)["character"]
                dest = f" → 敌方 {enemy}" if enemy else ""
                steps.append(AxisStep("default", f"{prefix} · {who} · 默认行动{dest}",
                                      actor=actor, enemy=enemy, front=front, limiter=limiter))
        following = rows[i + 1] if i + 1 < len(rows) else {}
        post = starts(following) if following.get("od_position") == AFTER else 0
        # 只有本组最后一次行动才允许用 TURN 递增补确认。前置 OD 结束后仍是原回合。
        same_turn = (
            post or following.get("extra") or following.get("od_auto")
            or row.get("od_position") == BEFORE or row.get("od") in NEXT_BONUS
        )
        suffix = f"并预约后置 OD{post}" if post else ""
        steps.append(
            AxisStep("attack", f"{prefix} · 开始行动{suffix}", front=front, level=post,
                     advance_to=normal + 1 if normal and not same_turn else 0)
        )
    return steps
