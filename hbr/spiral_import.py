"""导入国服地图导出目录。地图、资源索引与 hbr.quest 卡牌及潜能表分开维护。"""

import argparse
import csv
import re
from collections import Counter, defaultdict
from pathlib import Path

from .catalog import ROOT, read_json, write_json


def read_table(folder, name):
    with (folder / (name + ".csv")).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def xyz(row):
    return [float(row["局部" + axis]) for axis in "XYZ"]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def build_map(folder, summary, parts, edges, points):
    code = summary["地图模板"]
    require(re.fullmatch(r"JEE\d+_\w+", code), "无效模板编号")
    raw = read_json(folder / "Map" / (code + ".json"))
    require(raw["key"] == summary["包号前缀"], f"{code} 资源包不符")
    areas = {}
    for row in parts:
        key = row["区域"]
        obj = raw["areas"][key]
        pos = obj["transform"]["m_LocalPosition"]
        require(
            key not in areas
            and xyz(row) == [pos[k] for k in "xyz"]
            and row["部件名"] == obj["parts"][0]["_partsName"],
            f"{code} {key} 部件不符",
        )
        areas[key] = dict(part=row["部件名"], position=xyz(row))
    require(
        len(areas) == len(raw["areas"]) == int(summary["区域数"]), f"{code} 区域数不符"
    )

    links = []
    connections = raw["connections"]["connectionList"]
    require(
        len(edges) == len(connections) == int(summary["连接数"]), f"{code} 连接数不符"
    )
    for row, link in zip(edges, connections):
        a, b = row["区域一"], row["区域二"]
        require(
            a in areas
            and b in areas
            and row["接口一"] == link["n1"]["label"]
            and row["接口二"] == link["n2"]["label"]
            and int(row["原始连接方向"]) == link["connectionDirection"],
            f"{code} 连接不符",
        )
        links.append(
            dict(
                area1=a,
                port1=row["接口一"],
                area2=b,
                port2=row["接口二"],
                direction=link["connectionDirection"],
            )
        )

    by_label = {
        p["_label"]: (area["areaName"], p)
        for area in raw["placements"]["_areas"]
        for p in area["placements"]
    }
    require(
        len(points) == len(by_label) == int(summary["点位合计"]), f"{code} 点位数不符"
    )
    locations = []
    for row in points:
        label = row["内部标签"]
        key, p = by_label.pop(label)
        effects = [s for s in p["_masterEnchantLabels"] if s]
        require(
            key in areas
            and key == row["区域"]
            and row["位置名"] == p["_waypointName"]
            and xyz(row) == [p["position"][k] for k in "xyz"]
            and int(row["原始_spawnRate"]) == p["_spawnRate"]
            and int(row["_type"]) == p["_type"]
            and row["_masterLabel"] == p["_masterLabel"]
            and row["效果标识"] == " / ".join(effects),
            f"{code} 点位不符 · {label}",
        )
        locations.append(
            dict(
                area=key,
                kind=row["类型"],
                label=label,
                type=p["_type"],
                waypoint=p["_waypointName"],
                position=xyz(row),
                name=p["_name"],
                order=p["_order"],
                spawn_rate_raw=p["_spawnRate"],
                master_label=p["_masterLabel"],
                enchant_labels=effects,
            )
        )
    counts = Counter(p["kind"] for p in locations)
    require(
        all(int(summary[k]) == n for k, n in counts.items()), f"{code} 点位分类不符"
    )
    return dict(
        kind=summary["分类"],
        bundle=raw["key"],
        areas=areas,
        connections=links,
        points=locations,
    )


def build(folder, version):
    overview = read_table(folder, "地图总览")
    codes = {r["地图模板"] for r in overview}
    require(
        codes
        and len(codes) == len(overview)
        and codes == {p.stem for p in (folder / "Map").glob("*.json")},
        "地图总览与原始模板不一致",
    )
    groups = defaultdict(list)
    for table in ("区域部件", "区域连接", "全部点位"):
        for row in read_table(folder, table):
            code = row["地图模板"]
            require(code in codes, f"未知地图 · {code}")
            groups[code, table].append(row)
    maps = {}
    for row in overview:
        code = row["地图模板"]
        maps[code] = build_map(
            folder,
            row,
            groups[code, "区域部件"],
            groups[code, "区域连接"],
            groups[code, "全部点位"],
        )

    images = []
    for row in read_table(folder, "图片索引"):
        path = Path(row["相对路径"])
        require(
            not path.drive
            and not path.root
            and ".." not in path.parts
            and (folder / path).is_file(),
            f"缺失资源 · {path}",
        )
        images.append(
            dict(
                name=row["名称"],
                category=row["分类"],
                type=row["类型"],
                width=int(row["宽"]),
                height=int(row["高"]),
                source_path=path.as_posix(),
                asset=row["资源名"],
            )
        )
    counts = dict(
        maps=len(maps),
        areas=sum(len(m["areas"]) for m in maps.values()),
        connections=sum(len(m["connections"]) for m in maps.values()),
        points=sum(len(m["points"]) for m in maps.values()),
        point_types=dict(
            Counter(p["kind"] for m in maps.values() for p in m["points"])
        ),
        images=len(images),
    )
    return dict(
        region="CN",
        version=version,
        source=folder.name,
        counts=counts,
        note="模板编号不代表楼层。点位坐标为区域局部坐标，spawn_rate_raw 保留原值。图片路径相对原始导出目录。",
        maps=maps,
        images=images,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    result = build(args.folder, args.version)
    write_json(ROOT / "data" / "spiral" / "cn_maps.json", result)
    print(result["counts"])
