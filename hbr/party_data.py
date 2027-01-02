"""将实机采集的标题条映射到角色限定的国服技能记录。"""

from pathlib import Path
from datetime import datetime
import re
import cv2
import numpy as np
from .catalog import USER_ROOT, CACHE, read_json, write_json
from .vision import recognize, recognize_line, canonical
from .skill_elements import element
from .spiral_rewards import characters as face_names, match_face

TEAMS = USER_ROOT / "teams"
ACTIVE = TEAMS / "current.json"


def current(*, spiral=False):
    # 旧版共用队伍。首次在螺旋内读取后，两个模块独立记录最近的队伍。
    pointer = TEAMS / "spiral.json" if spiral else ACTIVE
    key = read_json(pointer if pointer.exists() else ACTIVE)["team"]
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", key):
        raise ValueError("无效队伍目录")
    return read_json(TEAMS / key / "team.json")


def read_image(p):
    return cv2.imdecode(np.fromfile(str(p), np.uint8), 1)


def title(pic):
    words = recognize(cv2.resize(pic, None, fx=2, fy=2))
    if not words or min(w[2] for w in words) < 0.85:
        raise ValueError("技能名置信度不足，请检查名称截图")
    return "".join(w[0] for w in sorted(words, key=lambda w: w[1][0])).strip()


def skill_titles(db):
    """单行识别会规范化标点。只用能唯一还原成原名的标题。"""
    titles = {"通常攻击": "通常攻击"}
    for skill in db.values():
        if skill["passive"]:
            continue
        for name in (skill["name"], *skill.get("switch_forms", {})):
            key = canonical(name)
            titles[key] = name if titles.get(key, name) == name else None
    return titles


def scan_title(pic, titles):
    # 已经裁好单行标题，正常时无需再次进行整图文字检测。
    text, confidence = recognize_line(pic)
    if confidence >= 0.90 and titles.get(text):
        return titles[text]
    return title(pic)


def resolve(skills, character, names, elements=None):
    found = []
    for sid, s in skills.items():
        if s["passive"] or s["character"] not in (character, "光球"):
            continue
        forms = s.get("switch_forms", {})
        allowed = {canonical(x): x for x in [s["name"], *forms]}
        if all(canonical(x) in allowed for x in names):
            if elements is not None:
                ids = s.get("switch_elements", {})
                if len(ids) == 2 and set(elements) == set(ids):
                    found.append((sid, [
                        dict(name=f"{s['name']}（{e}）", element=e, branch_ids=[ids[e]])
                        for e in elements
                    ]))
                continue
            if len(set(forms) | {s["name"]}) > 1 and len(names) < 2:
                raise ValueError(f"{character} 的 {names[0]} 缺少切换形态")
            found.append(
                (
                    sid,
                    [
                        dict(
                            name=allowed[canonical(x)],
                            branch_ids=forms.get(allowed[canonical(x)], []),
                        )
                        for x in names
                    ],
                )
            )
    if len(found) != 1:
        raise ValueError(f"{character} 的技能 {names} 未能唯一匹配")
    return found[0]


def avatar_character(avatar):
    """只用指令页头像中心的 68 × 68 截图。旧尺寸和不确定结果沿用技能识别。"""
    if avatar is None or avatar.shape != (68, 68, 3):
        return None
    try:
        label = match_face(avatar, "style_", (21, 22, 23), inside=True)
        if label == "Karen":
            label = "KAsakura"
        return face_names().get(label) if label else None
    except (OSError, ValueError, KeyError, cv2.error):
        return None


def identify(db, names):
    candidates = None
    for title_text in names:
        matches = {
            s["character"]
            for s in db.values()
            if not s["passive"]
            and canonical(title_text)
            in {canonical(x) for x in [s["name"], *s.get("switch_forms", {})]}
        }
        if "光球" in matches:
            continue
        candidates = matches if candidates is None else candidates & matches
    if not candidates or len(candidates) != 1:
        raise ValueError("不能唯一确定角色，请复核技能名 " + "、".join(names))
    return candidates.pop()


def assemble(source, key, characters, avatars, counts, progress=lambda msg: None, *, spiral=False):
    """仅在六人全部匹配后才更新当前队伍指针。"""
    if (
        not re.fullmatch(r"[a-zA-Z0-9_-]+", key)
        or not len(characters) == len(avatars) == len(counts) == 6
    ):
        raise ValueError("队伍信息不完整")
    dest = TEAMS / key
    dest.mkdir(parents=True, exist_ok=False)
    db = read_json(CACHE)["skills"]
    all_titles = skill_titles(db)
    members = []
    for i, (character, avatar, count) in enumerate(zip(characters, avatars, counts), 1):
        if not character:
            character = avatar_character(avatar)
            progress(f"第 {i} 位 · 头像识别为 {character}" if character
                     else f"第 {i} 位 · 头像未确认，改用技能名识别")
        titles = skill_titles({
            sid: skill for sid, skill in db.items() if skill["character"] in (character, "光球")
        }) if character else all_titles

        def save(im, tag):
            path = dest / f"{i}_{tag}.png"
            cv2.imencode(".png", im)[1].tofile(str(path))
            return path.name

        def sample(tag):
            path = Path(source) / f"scan{i}_{tag}.png"
            im = read_image(path)
            try:
                name = scan_title(im, titles)
            except ValueError as exc:
                raise ValueError(f"第 {i} 位 {character or ''} · {tag} · {exc}") from exc
            if character and canonical(name) not in titles:
                raise ValueError(f"第 {i} 位 {character} 与技能「{name}」不符，请核对头像和技能名")
            save(im, tag)
            return name

        default = sample("default")
        if count < 1:
            raise ValueError("未读到技能")
        originals = [sample(f"{j:02}") for j in range(1, count + 1)]
        if not character:
            character = identify(db, originals)
        if any(m["character"] == character for m in members):
            raise ValueError(f"第 {i} 位重复识别为 {character}，请核对编队")
        member = dict(
            slot=i,
            character=character,
            avatar=save(avatar, "avatar"),
            default=default,
            skills=[],
        )
        preview = Path(source) / f"scan{i}_change.png"
        if preview.exists():
            member["change"] = True
            save(read_image(preview), "change")
        if default != "通常攻击":
            member["default_id"] = resolve(db, character, [default])[0]
        for j in range(1, count + 1):
            tag = f"{j:02}"
            names = [originals[j - 1]]
            elements = None
            if (Path(source) / f"scan{i}_{tag}_other.png").exists():
                before, other, restored = [
                    sample(tag + "_" + s) for s in ("before", "other", "restore")
                ]
                if not canonical(before) == canonical(restored) == canonical(names[0]):
                    raise ValueError(f"{character} 第 {j} 项切换或复原未确认")
                if canonical(other) == canonical(before):
                    paths = [Path(source) / f"scan{i}_{tag}_{phase}_badge.png"
                             for phase in ("before", "other", "restore")]
                    a, b, check = [element(read_image(p)) if p.exists() else None for p in paths]
                    if not a or not b or a == b or a != check:
                        raise ValueError(f"{character}「{before}」同名形态的属性切换或复原未确认")
                    elements = (a, b)
                names.append(other)
            sid, forms = resolve(db, character, names, elements)
            if elements is None and db[sid].get("switch_elements"):
                raise ValueError(f"{character}「{names[0]}」缺少切换属性，请重新读取")
            for k, f in enumerate(forms):
                f["image"] = f"{i}_{tag}" + ("_other" if k else "") + ".png"
            member["skills"].append(dict(index=j, skill=sid, forms=forms))
        members.append(member)
        progress(f"{character} 已核对 {count} 项")
    data = dict(
        key=key,
        read_at=datetime.fromtimestamp(
            max(x.stat().st_mtime for x in Path(source).glob("scan*_default.png"))
        ).isoformat(timespec="minutes"),
        members=members,
    )
    write_json(dest / "team.json", data)
    write_json(TEAMS / "spiral.json" if spiral else ACTIVE, dict(team=key))
    return data
