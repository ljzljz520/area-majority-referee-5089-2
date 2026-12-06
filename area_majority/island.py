"""四区连通手绘岛图：从可编辑源件 ``map_sources/island_four_v1.source.json`` 载入。

本模块保留旧的模块级常量（REGIONS / BORDERS / MAP 等），供既有测试与
``python -m area_majority`` 使用；引擎与网页的运行时地图以
``area_majority.map_source`` 加载的规范规格为准，可切换 v2 等其他源件。
"""

from .map_source import MAP_SOURCES_DIR, load_map_source

_DEFAULT_SPEC = load_map_source(MAP_SOURCES_DIR / "island_four_v1.source.json")

REGIONS = list(_DEFAULT_SPEC["region_order"])

REGION_NAMES = {r: _DEFAULT_SPEC["regions"][r]["name"] for r in REGIONS}

# 四区连通：环形邻接，每条邻接边中点是一处可放共享棋子的桥点。
BORDERS = [(b["a"], b["b"]) for b in _DEFAULT_SPEC["borders"]]


def border_key(a, b):
    return "-".join(sorted((a, b)))


def neighbors(region):
    out = []
    for x, y in BORDERS:
        if x == region:
            out.append(y)
        elif y == region:
            out.append(x)
    return sorted(out)


# 手绘岛图几何（SVG viewBox 800x600），结构与网页渲染器约定一致。
MAP = {
    "viewBox": _DEFAULT_SPEC["viewBox"],
    "island": _DEFAULT_SPEC["island"],
    "regions": {
        r: {"d": _DEFAULT_SPEC["regions"][r]["d"],
            "label": _DEFAULT_SPEC["regions"][r]["label"]}
        for r in REGIONS
    },
    "borderPoints": dict(_DEFAULT_SPEC["border_points"]),
}
