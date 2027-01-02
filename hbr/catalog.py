"""Seraph Database 国服公开 JSON 的唯一入口。仅保存排轴字段。"""

from datetime import datetime
import json
import os
import sys
from pathlib import Path
import tempfile
from concurrent.futures import ThreadPoolExecutor

if __package__:
    from . import PROFILE_DIR
else:
    PROFILE_DIR = None  # 支持单独运行 catalog.py 同步数据库。

# 程序资源与个人记录分开定位，均不依赖启动时的工作目录。
ROOT = (
    Path(sys.executable).resolve().parent / "助手数据"
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent.parent
)
USER_ROOT = PROFILE_DIR or ROOT
CACHE = ROOT / "data/catalog.json"
SOURCE = "https://master.hbr.quest/v1/cn/"
TABLES = ("characters", "styles", "skills")


def write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def fetch(table):
    import requests

    for attempt in range(2):
        try:
            r = requests.get(SOURCE + table + ".json", timeout=(6, 30))
            r.raise_for_status()
            return json.loads(r.content)
        except (requests.RequestException, ValueError):
            if attempt:
                raise


def switch_forms(row):
    """只收录 SkillSwitch 的具名分支，同名条件分支合并。"""
    groups = {}
    for part in row.get("parts") or []:
        if part.get("skill_type") != "SkillSwitch":
            continue
        for sub in part.get("strval") or []:
            if isinstance(sub, dict) and sub.get("name") and sub.get("id"):
                groups.setdefault(sub["name"], []).append(str(sub["id"]))
    return groups


def switch_elements(row):
    """仅为同名且能由属性唯一区分的分支保存属性与分支 ID。"""
    labels = {"Dark": "暗", "Fire": "火", "Ice": "冰", "Thunder": "雷", "Light": "光"}
    branches = [
        sub for part in row.get("parts") or [] if part.get("skill_type") == "SkillSwitch"
        for sub in part.get("strval") or [] if isinstance(sub, dict) and sub.get("id")
    ]
    if len(branches) != 2 or any(b.get("name") != row["name"] for b in branches):
        return {}
    result = {}
    for sub in branches:
        tags = {labels[e] for part in sub.get("parts") or []
                for e in part.get("elements") or [] if e in labels}
        if len(tags) != 1:
            return {}
        result[tags.pop()] = str(sub["id"])
    return result if len(result) == 2 else {}


def normalize(characters, styles, skills):
    for rows in (characters, styles, skills):
        if not isinstance(rows, list) or not rows or len({i["id"] for i in rows}) != len(rows):
            raise ValueError("数据为空或 ID 有重复，保留旧缓存")
    names = {c["label"]: c["name"].split(" —")[0].strip() for c in characters}
    cards = {}
    for row in styles:
        cards[row["id"]] = dict(
            character=names[row["chara_label"]],
            name=row["name"],
            tier=row["tier"],
            skills=[s["id"] for s in row["skills"]],
        )
    records = {}
    for row in skills:
        item = {
            k: row[k]
            for k in ("name", "target_type", "sp_cost", "consume_type", "use_count", "hit_count", "desc")
        }
        item["style"] = row.get("style", "大师技能")
        item["passive"] = bool(row.get("passive")) or "PassiveSkill" in row["label"]
        item["character"] = row.get("chara", "").split(" —")[0].strip() or "光球"
        if not item["name"] or not isinstance(item["sp_cost"], int):
            raise ValueError("技能格式变化，保留旧缓存")
        if forms := switch_forms(row):
            item["switch_forms"] = forms
            if elements := switch_elements(row):
                item["switch_elements"] = elements
        records[str(row["id"])] = item
    if any(str(i) not in records for card in cards.values() for i in card["skills"]):
        raise ValueError("风格引用了未知技能，保留旧缓存")
    return dict(
        source=SOURCE,
        synced=datetime.now().isoformat(timespec="minutes"),
        characters=names,
        styles=cards,
        skills=records,
    )


def sync():
    with ThreadPoolExecutor(max_workers=3) as pool:
        data = normalize(*pool.map(fetch, TABLES))
    write_json(CACHE, data)
    return data


def cost(row):
    n = row["sp_cost"]
    return f"{row['consume_type'].upper()} {n if n >= 0 else '可变'}"


if __name__ == "__main__":
    data = sync()
    print(data["synced"], {k: len(data[k]) for k in TABLES})
