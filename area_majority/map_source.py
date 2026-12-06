"""四区连通手绘岛图的可编辑源件：真实载入、校验、单输入差异与 SVG 图块稿生成。

源件是 ``map_sources/*.source.json``：岛轮廓、四个区域路径（图块源稿）、
标签坐标与邻接边（含桥点）全部是可手工编辑的 JSON 输入。
``island.py``、图形服务与战局包都通过本模块读取同一份源件，不另存硬编码几何。
"""

from __future__ import annotations

import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
MAP_SOURCES_DIR = REPO_ROOT / "map_sources"
DEFAULT_MAP_ID = "island-four-v1-ring"

SCHEMA = "area-majority-map-source/1"


class MapSourceError(ValueError):
    pass


def border_key(a, b):
    return "-".join(sorted((str(a), str(b))))


def load_raw(path):
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise MapSourceError(f"地图源件不存在: {path}") from exc
    except json.JSONDecodeError as exc:
        raise MapSourceError(f"地图源件 JSON 无法解析 {path}: {exc}") from exc
    return data


def normalize(data):
    """把源件投影为引擎/渲染共用的规范地图规格。"""
    if not isinstance(data, dict):
        raise MapSourceError("地图源件必须是 JSON 对象")
    if data.get("schema") != SCHEMA:
        raise MapSourceError(f"地图源件 schema 应为 {SCHEMA}")
    regions_raw = data.get("regions")
    borders_raw = data.get("borders")
    if not isinstance(regions_raw, dict) or not regions_raw:
        raise MapSourceError("源件缺少 regions")
    if not isinstance(borders_raw, list) or not borders_raw:
        raise MapSourceError("源件缺少 borders")

    region_order = list(regions_raw.keys())
    regions = {}
    for rid in region_order:
        r = regions_raw[rid]
        if not isinstance(r, dict) or not r.get("d") or not r.get("label"):
            raise MapSourceError(f"区域 {rid} 缺少 d 或 label")
        label = r["label"]
        if not (isinstance(label, list) and len(label) == 2):
            raise MapSourceError(f"区域 {rid} 的 label 必须是 [x, y]")
        regions[rid] = {
            "name": r.get("name", rid),
            "d": r["d"],
            "label": [float(label[0]), float(label[1])],
            "fill": r.get("fill", "#d3e8d7"),
        }

    borders = []
    seen = set()
    border_points = {}
    for i, b in enumerate(borders_raw):
        if not isinstance(b, dict) or not b.get("a") or not b.get("b"):
            raise MapSourceError(f"第 {i + 1} 条边缺少 a/b")
        a, c = str(b["a"]), str(b["b"])
        if a not in regions or c not in regions:
            raise MapSourceError(f"边 {a}-{c} 引用了不存在的区域")
        if a == c:
            raise MapSourceError(f"边 {a}-{c} 不能自环")
        key = border_key(a, c)
        if key in seen:
            raise MapSourceError(f"邻接边重复: {key}")
        seen.add(key)
        pt = b.get("point")
        if not (isinstance(pt, list) and len(pt) == 2):
            raise MapSourceError(f"边 {key} 缺少 point=[x,y] 桥点")
        point = [float(pt[0]), float(pt[1])]
        borders.append({"key": key, "a": a, "b": c, "point": point,
                        "id": b.get("id", key), "edit": b.get("edit")})
        border_points[key] = point

    spec = {
        "id": data.get("id", "unnamed-map"),
        "name": data.get("name", data.get("id", "未命名岛图")),
        "version": data.get("version", 1),
        "description": data.get("description", ""),
        "viewBox": data.get("viewBox", "0 0 800 600"),
        "island": data.get("island", ""),
        "regions": regions,
        "region_order": region_order,
        "borders": borders,
        "border_keys": [b["key"] for b in borders],
        "border_points": border_points,
    }
    validate_connectivity(spec)
    return spec


def load_map_source(path):
    return normalize(load_raw(path))


def load_map_by_id(map_id):
    for path in sorted(MAP_SOURCES_DIR.glob("*.source.json")):
        raw = load_raw(path)
        if raw.get("id") == map_id:
            return normalize(raw), path
    raise MapSourceError(f"找不到地图源件 id: {map_id}")


def list_map_sources():
    out = []
    for path in sorted(MAP_SOURCES_DIR.glob("*.source.json")):
        raw = load_raw(path)
        spec = normalize(raw)
        out.append({
            "id": spec["id"],
            "name": spec["name"],
            "version": spec["version"],
            "file": str(path.relative_to(REPO_ROOT)),
            "regions": spec["region_order"],
            "border_count": len(spec["borders"]),
            "border_keys": spec["border_keys"],
            "description": spec["description"],
        })
    return out


def default_map_spec():
    return load_map_source(MAP_SOURCES_DIR / "island_four_v1.source.json")


def adjacency(spec):
    adj = {r: set() for r in spec["region_order"]}
    for b in spec["borders"]:
        adj[b["a"]].add(b["b"])
        adj[b["b"]].add(b["a"])
    return adj


def is_connected(spec):
    order = spec["region_order"]
    if not order:
        return False
    adj = adjacency(spec)
    seen = {order[0]}
    stack = [order[0]]
    while stack:
        cur = stack.pop()
        for nxt in adj[cur]:
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen == set(order)


def validate_connectivity(spec):
    if not is_connected(spec):
        raise MapSourceError(f"地图 {spec['id']} 的区域不连通")
    return True


def diff_sources(base, edited):
    """对比两个规范地图；返回输入差异，用于'只改一处输入'的裁判重算。"""
    base_keys = set(base["border_keys"])
    edit_keys = set(edited["border_keys"])
    added = sorted(edit_keys - base_keys)
    removed = sorted(base_keys - edit_keys)

    region_changes = []
    for r in base["region_order"]:
        if r not in edited["regions"]:
            region_changes.append({"region": r, "change": "removed"})
            continue
        if base["regions"][r]["d"] != edited["regions"][r]["d"]:
            region_changes.append({"region": r, "change": "path"})
        if base["regions"][r]["label"] != edited["regions"][r]["label"]:
            region_changes.append({"region": r, "change": "label"})
    for r in edited["region_order"]:
        if r not in base["regions"]:
            region_changes.append({"region": r, "change": "added"})

    island_changed = base["island"] != edited["island"]
    point_changes = []
    for key in sorted(base_keys & edit_keys):
        if base["border_points"][key] != edited["border_points"][key]:
            point_changes.append(key)

    affected_regions = sorted({
        x for key in added + removed for x in key.split("-")
    })
    one_input = (
        len(added) + len(removed) + len(region_changes) + len(point_changes)
        + (1 if island_changed else 0) == 1
        and len(added) == 1 and not removed
    )
    return {
        "base_id": base["id"],
        "edited_id": edited["id"],
        "added_borders": added,
        "removed_borders": removed,
        "point_moved": point_changes,
        "region_changes": region_changes,
        "island_changed": island_changed,
        "affected_regions": affected_regions,
        "one_input_change": one_input,
    }


def _esc(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def render_svg(spec, width=800, height=600, title=None):
    """从源件生成独立 SVG 图块稿（与网页渲染同一套几何数据）。"""
    vb = spec["viewBox"]
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{_esc(vb)}" '
        f'width="{width}" height="{height}" font-family="KaiTi, STKaiti, serif">',
        '<rect width="100%" height="100%" fill="#bcd8e8"/>',
        f'<path d="{spec["island"]}" fill="#ead9ae" stroke="#c9b787" stroke-width="3"/>',
    ]
    for b in spec["borders"]:
        ca = spec["regions"][b["a"]]["label"]
        cb = spec["regions"][b["b"]]["label"]
        pt = b["point"]
        parts.append(
            f'<path d="M{ca[0]},{ca[1]} Q{pt[0]},{pt[1]} {cb[0]},{cb[1]}" '
            f'fill="none" stroke="#b89b5e" stroke-width="14" stroke-linecap="round" opacity="0.65"/>'
        )
    for r in spec["region_order"]:
        g = spec["regions"][r]
        parts.append(
            f'<path d="{g["d"]}" fill="{g["fill"]}" stroke="#8a7a55" '
            f'stroke-width="2" stroke-dasharray="7 5"/>'
        )
        parts.append(
            f'<text x="{g["label"][0]}" y="{g["label"][1]}" font-size="22" '
            f'text-anchor="middle" fill="#4a3f2a">{_esc(g["name"])} {r}</text>'
        )
    for b in spec["borders"]:
        pt = b["point"]
        parts.append(
            f'<circle cx="{pt[0]}" cy="{pt[1]}" r="17" fill="#fff7e0" '
            f'stroke="#8a7a55" stroke-width="2"/>'
        )
        parts.append(
            f'<text x="{pt[0]}" y="{pt[1] + 5}" font-size="13" text-anchor="middle" '
            f'fill="#6a5b3a">{_esc(b["key"])}</text>'
        )
    parts.append("</svg>")
    return "\n".join(parts)


def render_region_tile_svg(spec, region_id, size=320):
    """单个区域的图块源稿 SVG（只含该区域路径与名称）。"""
    g = spec["regions"][region_id]
    minx = miny = 10 ** 9
    maxx = maxy = -10 ** 9
    nums = [float(x) for x in g["d"].replace("C", " ").replace("M", " ").replace("Z", " ")
            .replace(",", " ").split()]
    xs, ys = nums[0::2], nums[1::2]
    minx, maxx = min(xs) - 20, max(xs) + 20
    miny, maxy = min(ys) - 20, max(ys) + 20
    w, h = maxx - minx, maxy - miny
    scale = min(size / w, size / h)
    tw, th = w * scale, h * scale
    ox = (size - tw) / 2 - minx * scale
    oy = (size - th) / 2 - miny * scale
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
        f'viewBox="0 0 {size} {size}" font-family="KaiTi, STKaiti, serif">'
        f'<rect width="{size}" height="{size}" fill="#f4efe3"/>'
        f'<g transform="translate({ox:.1f},{oy:.1f}) scale({scale:.4f})">'
        f'<path d="{g["d"]}" fill="{g["fill"]}" stroke="#8a7a55" stroke-width="2" '
        f'stroke-dasharray="7 5"/>'
        f'<text x="{g["label"][0]}" y="{g["label"][1]}" font-size="22" '
        f'text-anchor="middle" fill="#4a3f2a">{_esc(g["name"])} {region_id}</text>'
        f'</g></svg>'
    )
