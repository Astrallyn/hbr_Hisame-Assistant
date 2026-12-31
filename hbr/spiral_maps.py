"""国服地图查询。点位用内部标签定位，同一区域可复用同一接口。"""

from functools import lru_cache

from .catalog import ROOT, read_json


@lru_cache(maxsize=1)
def catalog():
    folder = ROOT / "data" / "spiral"
    filename = read_json(folder / "spiral.json")["cn"]["database"]
    data = read_json(folder / filename)
    if data["region"] != "CN" or len(data["maps"]) != data["counts"]["maps"]:
        raise ValueError("国服地图索引与模板数量不符")
    for template in data["maps"].values():
        template["roads"] = road_index(template)
    return data


def road_index(template):
    """按国服区域接口建索引。保留原始坐标，区分直行口和分岔口。"""
    areas = template["areas"]
    roads = {}
    for name, area in areas.items():
        part = area["part"]
        ports = {}
        for port, dest, _ in connections(template, name):
            dx = areas[dest]["position"][0] - area["position"][0]
            branch = "Branch" in part and port == "GatePoint_2"
            ports[port] = (-1 if dx < 0 else 1, branch)
        roads[name] = ports
    return roads


def points(template, kind=None, area=None):
    return [
        p
        for p in template["points"]
        if (kind is None or kind == p["kind"]) and (area is None or area == p["area"])
    ]


def connections(template, area):
    """返回本区域接口、相邻区域和对侧接口，不推断通行方向。"""
    if area not in template["areas"]:
        raise KeyError(area)
    for link in template["connections"]:
        if link["area1"] == area:
            yield link["port1"], link["area2"], link["port2"]
        elif link["area2"] == area:
            yield link["port2"], link["area1"], link["port1"]
