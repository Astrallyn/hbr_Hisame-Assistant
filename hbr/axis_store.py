"""排轴文档与执行器隔离。成员编号始终对应采集时的站位。"""

from datetime import datetime
from uuid import uuid4
from copy import deepcopy
from .catalog import USER_ROOT, read_json, write_json
from .settings import Action, validate_axis
from .skill_elements import display_names
from .axis_special import can_change, changes_portrait, is_tezuka

LIBRARY = USER_ROOT / "axes"
MAX_SIDE_USES = 99


def library(kind=None):
    return LIBRARY / "spiral" / kind if kind else LIBRARY


def blank(front=(0, 0, 0)):
    """0 仅表示未选位置。空行也没有预选的普通攻击。"""
    row = dict(front=list(front), moves=[], extra=False, od="")
    if not any(front):
        row["defaults"] = []
    return row


OD_OPTIONS = tuple(
    f"od{level}/Bonus{bonus}" for level in range(1, 4) for bonus in range(1, level + 1)
)
EXTRA = "追加回合"
NEXT_BONUS = {
    "od2/Bonus1": "od2/Bonus2",
    "od3/Bonus1": "od3/Bonus2",
    "od3/Bonus2": "od3/Bonus3",
}


BEFORE = "前置"
AFTER = "后置"


def pending_od(row):
    """已经选好前置或后置，尚未选择 OD 等级。"""
    return (
        bool(row.get("awaiting_od"))
        and row.get("od_position") in (BEFORE, AFTER)
        and not row.get("od")
    )


def edit_turn_field(row, field, text):
    row.pop("awaiting_od", None)
    if field == "od":
        row.pop("od_auto", None)
        row["od"] = "" if text == "无 OD" else text
        if not row["od"]:
            row.pop("od_position", None)
        return
    row["extra"] = text == EXTRA
    if not row.get("od") and text.endswith((BEFORE, AFTER)):
        row["awaiting_od"] = True
    if text.endswith(AFTER):
        row["od_position"] = AFTER
    elif text.endswith(BEFORE):
        row["od_position"] = BEFORE
    elif not row["extra"] or not row.get("od"):
        row["od"] = ""
        row.pop("od_position", None)


def after_available(turns):
    """每次普通行动开放一次后置机会。进入下一回合的前置后不能倒退。"""
    allowed = False
    for row in turns:
        yield allowed
        if row.get("od") or pending_od(row):
            allowed = False
        elif not row.get("extra"):
            allowed = True


def sync_od(turns, *, repair=False):
    """每个 OD 序列只在起点选择位置。追加行保留当前 Bonus。"""
    previous = ""
    position = BEFORE
    for i, (row, can_after) in enumerate(zip(turns, after_available(turns)), 1):
        if row.pop("od_auto", False):
            row["od"] = ""
            row.pop("od_position", None)
        forced = previous if row.get("extra") else NEXT_BONUS.get(previous, "")
        if forced or row.get("od"):
            row.pop("awaiting_od", None)
        if forced:
            row["od"] = forced
            row["od_auto"] = True
            row["od_position"] = position
        elif row.get("od"):
            position = row.get("od_position", BEFORE)
            if position not in (BEFORE, AFTER):
                raise ValueError("OD 位置应为前置或后置")
            if position == AFTER and not can_after:
                if not repair:
                    raise ValueError(
                        f"第 {i} 行不能再选后置 OD，每个普通回合最多一组后置 OD"
                    )
                position = BEFORE
            row["od_position"] = position
        elif pending_od(row):
            if (row["od_position"] == AFTER and not can_after) or row.get("extra"):
                if not repair:
                    raise ValueError(f"第 {i} 行的 OD 位置无效")
                row.pop("od_position", None)
                row.pop("awaiting_od", None)
        else:
            row.pop("od_position", None)
        previous = row.get("od", "")
    return NEXT_BONUS.get(previous, "")


def turn_options(turns):
    """已完成 n 次普通行动时，后置属于 Tn，前置属于 T(n+1)。"""
    normal = 0
    for i, row in enumerate(turns):
        extra = row.get("extra", False)
        if type(extra) is not bool or (not i and extra):
            raise ValueError("第一行必须是 T1，追加回合只能在普通回合之后")
        if row.get("od", "") not in ("", *OD_OPTIONS):
            raise ValueError(f"第 {i + 1} 行 OD 选项错误")
        turn = normal if row.get("od_position") == AFTER else normal + 1
        regular = f"T{turn}"
        yield (EXTRA if extra else regular), ((regular, EXTRA) if i else (regular,))
        if not extra and not row.get("od") and not pending_od(row):
            normal += 1


def turn_fields(turns):
    """UI 的第一项同时显示可选的 OD 位置，第二项只选择等级与 Bonus。"""
    completed = 0
    for i, can_after in enumerate(after_available(turns)):
        row = turns[i]
        normal = f"T{completed + 1}"
        before = f"{normal} · {BEFORE}"
        after = f"T{completed} · {AFTER}"
        has_od = bool(row.get("od")) or pending_od(row)
        position = after if row.get("od_position") == AFTER else before
        if row.get("od_auto"):
            # 自动接续行只能沿用当前组的位置，或插入不消耗 Bonus 的追加行。
            choices = (
                (normal,)
                if row["extra"] and row["od"] not in NEXT_BONUS
                else (position,)
            )
        else:
            choices = (normal, before) + ((after,) if can_after else ())
        label = EXTRA if row.get("extra") else (position if has_od else normal)
        yield label, choices + ((EXTRA,) if i else ())
        if not row.get("extra") and not has_od:
            completed += 1


def new_axis(team=None):
    return dict(
        version=2,
        name="",
        team=deepcopy(team) if team else {"members": []},
        turns=[blank()],
    )


def member(doc, n):
    if not 1 <= n <= len(doc["team"]["members"]):
        raise ValueError("该位置未选择角色")
    return doc["team"]["members"][n - 1]


def named_skill(person, name):
    """仅在该角色的技能中按完整显示名查找，保留同名形态的属性后缀。"""
    matches = [
        item for item in person["skills"]
        for form in item["forms"] if form["name"] == name
    ]
    if len(matches) != 1:
        reason = "技能名称重复" if matches else "未找到技能"
        raise ValueError(f"{person['character']} · {reason}「{name}」，请核对技能列表")
    return matches[0]


def change_actor(doc, index, pos, n):
    """前排互换只移动站位。换入新成员时不继承原角色的行动。"""
    if not 0 <= n <= len(doc["team"]["members"]):
        raise ValueError("角色不在当前队伍中")
    front = doc["turns"][index]["front"]
    prev = front[pos]
    if prev == n:
        return
    other = front.index(n) if n and n in front else None
    for i, row in enumerate(doc["turns"][index:], index):
        slots = row["front"]
        if slots[pos] != prev:
            break
        if other is not None:
            if slots[other] != n:
                break
            slots[pos], slots[other] = slots[other], slots[pos]
            continue
        if n and n in slots:
            break
        if i != index and (
            not n or str(prev) in row.get("default_clicks", {})
            or prev in row.get("changes", []) or str(prev) in row.get("limiters", {})
            or str(prev) in row.get("form_targets", {})
            or any(m["actor"] == prev for m in row["moves"])
        ):
            break
        clear_controls(row, prev)
        set_move(row, prev)
        slots[pos] = n


def clear_controls(row, n):
    if n in row.get("changes", []):
        row["changes"].remove(n)
    row.get("limiters", {}).pop(str(n), None)
    row.get("form_targets", {}).pop(str(n), None)


def select_default(row, n, *, click=None):
    set_move(row, n)
    if "defaults" in row:
        row["defaults"].append(n)
    if click is not None:
        row.setdefault("default_clicks", {})[str(n)] = click
        if not click:
            clear_controls(row, n)


def has_controls(row, n):
    return n in row.get("changes", []) or any(
        str(n) in row.get(k, {}) for k in ("form_targets", "limiters", "enemies")
    )


def use_preselection(row, n):
    """旧轴仅追加回合沿用游戏预选。显式选择在所有回合生效。"""
    if not is_default(row, n) or any(m["actor"] == n for m in row["moves"]):
        return False
    click = row.get("default_clicks", {}).get(str(n))
    if click is not None:
        return not click
    return row.get("extra", False) and not has_controls(row, n)


def is_default(row, n):
    # 旧轴中未指定技能即为默认行动。新建首行的默认行动需手动选择。
    return "defaults" not in row or n in row["defaults"]


def set_move(row, n, sid="", name="", target=0):
    row.get("enemies", {}).pop(str(n), None)
    if n in row.get("defaults", []):
        row["defaults"].remove(n)
    if "default_clicks" in row:
        row["default_clicks"].pop(str(n), None)
        if not row["default_clicks"]:
            del row["default_clicks"]
    old = next(
        (i for i, v in enumerate(row["moves"]) if v["actor"] == n), len(row["moves"])
    )
    # 兼容旧调用的 sid 参数，行动只绑定完整技能名。
    row["moves"][old : old + 1] = (
        [dict(actor=n, name=name, target=target)] if name else []
    )


def target_slots(kind, actor):
    """返回队伍的初始成员编号，换位不会改变技能指向。"""
    if not kind.startswith("AllySingle"):
        return ()
    return tuple(
        n for n in range(1, 7) if kind != "AllySingleWithoutSelf" or n != actor
    )


def validate(doc, db, *, allow_pending_target=False):
    if type(doc.get("dual", False)) is not bool:
        raise ValueError("双体设置无效")
    if doc["version"] != 2 or not 1 <= len(doc["turns"]) <= 99:
        raise ValueError("战斗轴需要 1 至 99 回合")
    sync_od(doc["turns"])
    members = doc["team"]["members"]
    if members and [m["slot"] for m in members] != list(range(1, 7)):
        raise ValueError("队伍站位不完整")
    # 行号只属于采集记录。轴的队伍快照保留资料库与标题截图引用。
    for person in members:
        for item in person["skills"]:
            item.pop("index", None)
    for turn, (row, _) in enumerate(zip(doc["turns"], turn_options(doc["turns"])), 1):
        front = row["front"]
        selected = [n for n in front if n]
        if (
            len(front) != 3
            or len(set(selected)) != len(selected)
            or any(type(n) is not int or not 0 <= n <= len(members) for n in front)
        ):
            raise ValueError(f"第 {turn} 行前排位置有误")
        defaults = row.get("defaults", [])
        # 兼容本地旧轴。统一在形态切换阶段执行，避免同一人重复鬼神化。
        if "kishin" in row:
            actor = row["kishin"]
            if type(actor) is not int or actor not in selected or not is_tezuka(member(doc, actor)):
                raise ValueError(f"第 {turn} 行鬼神化需要手冢咲在前排")
            changes = row.setdefault("changes", [])
            if not isinstance(changes, list):
                raise ValueError(f"第 {turn} 行切换形态的角色无效")
            if actor not in changes:
                changes.append(actor)
            del row["kishin"]
        changes = row.get("changes", [])
        if (
            not isinstance(changes, list)
            or any(
                type(n) is not int or n not in selected or not can_change(member(doc, n))
                for n in changes
            )
            or len(set(changes)) != len(changes)
        ):
            raise ValueError(f"第 {turn} 行切换形态的角色无效或重复")
        forms = row.get("form_targets", {})
        if not isinstance(forms, dict) or any(
            key not in {str(n) for n in selected}
            or int(key) in changes or not changes_portrait(member(doc, int(key)))
            or type(value) is not int or value not in (1, 2)
            for key, value in forms.items()
        ):
            raise ValueError(f"第 {turn} 行可怜的目标头像无效或与切换操作重复")
        # 早期轴使用勾选框，False/True 分别沿用 0/1 次。
        uses = row.get("side_skill", 0)
        if type(uses) not in (int, bool) or not 0 <= uses <= MAX_SIDE_USES:
            raise ValueError(f"第 {turn} 行右侧 Alt 技能次数应为 0 至 {MAX_SIDE_USES} 的整数")
        limiters = row.get("limiters", {})
        if not isinstance(limiters, dict) or any(
            key not in {str(n) for n in selected} or type(value) is not bool
            for key, value in limiters.items()
        ):
            raise ValueError(f"第 {turn} 行伤害限制器设置无效")
        targets = row.get("enemies", {})
        if not isinstance(targets, dict) or any(
            not doc.get("dual") or k not in {str(a) for a in selected}
            or type(v) is not int or v not in (1, 2)
            for k, v in targets.items()
        ):
            raise ValueError(f"第 {turn} 行的敌方目标无效")
        seen = set(defaults)
        if len(seen) != len(defaults) or not seen.issubset(selected):
            raise ValueError(f"第 {turn} 行默认行动有误")
        clicks = row.get("default_clicks", {})
        if not isinstance(clicks, dict) or any(
            key not in {str(n) for n in selected} or type(click) is not bool
            or not is_default(row, int(key))
            or (not click and has_controls(row, int(key)))
            for key, click in clicks.items()
        ):
            raise ValueError(f"第 {turn} 行默认行动/跳过设置与角色或操作冲突")
        seen.update(map(int, clicks))
        for m in row["moves"]:
            actor, target = m["actor"], m["target"]
            if actor not in selected or actor in seen:
                raise ValueError(f"T{turn} 行动角色不在前排或重复")
            seen.add(actor)
            person = member(doc, actor)
            sid = named_skill(person, m["name"])["skill"]
            if sid not in db or db[sid]["passive"]:
                raise ValueError(f"T{turn} 的技能与读取结果不匹配")
            m.pop("skill", None)  # 旧轴的动作可能带有资料库编号。
            m.pop("index", None)
            skill = db[sid]
            if str(actor) in targets and skill["target_type"] != "Single":
                raise ValueError(f"第 {turn} 行只有单体攻击能指定敌方目标")
            if skill["character"] not in (person["character"], "光球") or m[
                "name"
            ] not in display_names(skill):
                raise ValueError("技能与国服资料不符")
            slots = target_slots(skill["target_type"], actor)
            if type(target) is not int or (target and target not in slots):
                raise ValueError(f"第 {turn} 行「{m['name']}」的友方目标无效")
            if slots and not target and not allow_pending_target:
                raise ValueError(
                    f"第 {turn} 行 · {person['character']}「{m['name']}」请选择友方目标，可先保存草稿。"
                )


def executable(doc, db):
    validate(doc, db)
    if not doc["team"]["members"]:
        raise ValueError("请先读取队伍或载入上次读取的队伍")
    from .axis_plan import compile_steps

    for i, row in enumerate(doc["turns"], 1):
        if pending_od(row):
            raise ValueError(f"第 {i} 行已选{row['od_position']}，请先选择 OD 等级。")
        if 0 in row["front"]:
            raise ValueError(f"第 {i} 行还有空位，可保存草稿，启用前请选齐前排角色。")
        if any(
            not is_default(row, n) and not any(m["actor"] == n for m in row["moves"])
            for n in row["front"]
        ):
            raise ValueError(
                f"第 {i} 行还有未选行动，可保存草稿，启用前请选技能或默认行动。"
            )
    pending = sync_od(doc["turns"])
    if pending:
        raise ValueError(f"OD 尚未排完，请补上 {pending}")
    return compile_steps(doc)


def decode(doc, team, db):
    if doc["version"] == 1:
        actions = [Action(**v) for v in doc["actions"]]
        validate_axis(actions, db)
        doc = new_axis(team)
        doc["turns"] = [blank((1, 2, 3)) for _ in range(max(a.turn for a in actions))]
        for a in actions:
            if a.slot:
                set_move(
                    doc["turns"][a.turn - 1],
                    a.slot,
                    a.skill,
                    db[a.skill]["name"],
                    a.target,
                )
    validate(doc, db, allow_pending_target=True)
    for row in doc["turns"]:
        row.setdefault("extra", False)
        row.setdefault("od", "")
    return doc


def listing(folder=LIBRARY, *, dual=None):
    records = []
    for path in folder.glob("*.json"):
        try:
            doc = read_json(path)
            if (
                doc["version"] == 2
                and isinstance(doc["name"], str)
                and isinstance(doc["updated"], str)
                and (dual is None or doc.get("dual", False) is dual)
            ):
                records.append((path, doc["name"], doc["updated"], len(doc["turns"])))
        except (ValueError, OSError, KeyError, TypeError):
            continue
    return sorted(records, key=lambda item: item[2], reverse=True)


def available(kind, *, dual=None):
    """普通轴与关底 BOSS 轴可跨库选用。道中小怪仍用独立轴库。"""
    rows = listing(library(kind), dual=dual)
    if kind in (None, "boss"):
        other = "boss" if kind is None else None
        rows.extend(listing(library(other), dual=dual))
        rows.sort(key=lambda row: row[2], reverse=True)
    return rows


def record_name(record, kind):
    path, name, _, _ = record
    if path.parent == library(kind):
        return name
    source = "普通" if path.parent == library() else "BOSS"
    return f"【{source}】{name}"


def same_revision(doc, snapshot, db):
    """旧轴可能仍有 kishin 字段。迁移后内容也相同时才视作同一副本。"""
    if doc == snapshot:
        return True
    if not snapshot or any(doc.get(k) != snapshot.get(k) for k in ("name", "updated")):
        return False
    try:
        return decode(deepcopy(doc), None, db) == decode(deepcopy(snapshot), None, db)
    except (KeyError, TypeError, ValueError):
        return False


def save(doc, db, path=None, folder=LIBRARY):
    if path is not None and path.parent != folder:
        raise ValueError("其他轴库的战斗轴请另存到当前轴库")
    validate(doc, db, allow_pending_target=True)
    name = doc["name"].strip()
    if not 1 <= len(name) <= 35:
        raise ValueError("请填写 1 至 35 个字符的轴名")
    if any(
        p != path and name.casefold() == s.casefold() for p, s, _, _ in listing(folder)
    ):
        raise ValueError("同名战斗轴已存在，请换名或打开原轴编辑")
    doc["name"] = name
    doc["updated"] = datetime.now().isoformat(timespec="microseconds")
    path = path or folder / (uuid4().hex + ".json")
    write_json(path, doc)
    return path


def same_team(a, b):
    def skill_key(item):
        # 保留形态分组，忽略技能顺序和采集时朝上的形态。
        return sorted(form["name"] for form in item["forms"])

    def identity(team):
        return [
            (m["slot"], m["character"], m["default"], sorted(map(skill_key, m["skills"])))
            for m in team["members"]
        ]

    return identity(a) == identity(b)
