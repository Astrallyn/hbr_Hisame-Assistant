"""增益卡优先度的命名预设，独立于任务配置保存。"""

from copy import deepcopy
from datetime import datetime

from .catalog import USER_ROOT, read_json, write_json
from .spiral_cards import priority_groups, validate_priority

PRESETS = USER_ROOT / "spiral_card_presets.json"
VERSION = 1
NAME_LIMIT = 24


def clean_name(value):
    if not isinstance(value, str):
        raise ValueError(f"预设名称需填写 1–{NAME_LIMIT} 个字符")
    name = value.strip()
    if not 1 <= len(name) <= NAME_LIMIT:
        raise ValueError(f"预设名称需填写 1–{NAME_LIMIT} 个字符")
    if any(ord(char) < 32 or ord(char) == 127 for char in name):
        raise ValueError("预设名称不能包含换行或控制字符")
    return name


def _groups(priority):
    if not isinstance(priority, list):
        raise ValueError("增益卡预设的优先列表格式错误")
    groups = priority_groups(priority)
    ids = [i for group in groups for i in group]
    if (
        any(not group or any(type(i) is not int for i in group) for group in groups)
        or len(ids) != len(set(ids))
    ):
        raise ValueError("增益卡预设的优先列表格式错误")
    return [group.copy() for group in groups]


def _read():
    try:
        data = read_json(PRESETS)
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        raise ValueError(f"无法读取增益卡预设 {PRESETS.name}：{exc}") from exc
    if (
        not isinstance(data, dict)
        or data.get("version") != VERSION
        or not isinstance(data.get("presets"), list)
    ):
        raise ValueError(f"增益卡预设 {PRESETS.name} 格式错误，原文件未改动")
    rows = []
    seen = set()
    for index, row in enumerate(data["presets"], 1):
        if not isinstance(row, dict):
            raise ValueError(f"增益卡预设第 {index} 项格式错误")
        try:
            name = clean_name(row.get("name"))
            priority = _groups(row.get("priority"))
        except ValueError as exc:
            raise ValueError(f"增益卡预设第 {index} 项：{exc}") from exc
        key = name.casefold()
        if key in seen:
            raise ValueError(f"增益卡预设名称重复：{name}")
        seen.add(key)
        updated = row.get("updated", "")
        if not isinstance(updated, str):
            raise ValueError(f"增益卡预设第 {index} 项的保存时间格式错误")
        rows.append(dict(name=name, priority=priority, updated=updated))
    return rows


def _write(rows):
    write_json(
        PRESETS,
        {
            "version": VERSION,
            "presets": [
                dict(
                    name=row["name"],
                    priority=[group.copy() for group in row["priority"]],
                    updated=row["updated"],
                )
                for row in rows
            ],
        },
    )


def listing():
    return [
        deepcopy(row)
        for row in sorted(_read(), key=lambda row: row["name"].casefold())
    ]


def save(name, priority):
    name = clean_name(name)
    validate_priority(priority)
    groups = _groups(priority)
    if not groups:
        raise ValueError("请先选择要保存的增益卡")
    rows = _read()
    row = dict(
        name=name, priority=groups, updated=datetime.now().isoformat(timespec="seconds")
    )
    for index, existing in enumerate(rows):
        if existing["name"].casefold() == name.casefold():
            rows[index] = row
            break
    else:
        rows.append(row)
    _write(rows)
    return deepcopy(row)


def load(name):
    name = clean_name(name)
    for row in _read():
        if row["name"].casefold() == name.casefold():
            validate_priority(row["priority"])
            return deepcopy(row)
    raise ValueError(f"找不到增益卡预设「{name}」，可能已被删除")


def remove(name):
    name = clean_name(name)
    rows = _read()
    kept = [row for row in rows if row["name"].casefold() != name.casefold()]
    if len(kept) == len(rows):
        return False
    _write(kept)
    return True
