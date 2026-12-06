"""四区连通手绘岛图的可编辑源件、版本构建与真实载入。

源件格式（battle_pack/source/map_source.json）是作者唯一需要手改的输入：
区域几何、命名、填色与邻接边列表。tools/build_map.py 调用 build_map_doc()
导出服务器/引擎使用的载入文档（battle_pack/maps/*.json）并生成 SVG 图块源稿。

本模块不依赖 area_majority.island，避免循环导入；island.py 的内置常量是
源版 v1 的同内容兜底，测试会核对二者一致。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PACK_DIR = ROOT / "battle_pack"
SOURCE_PATH = PACK_DIR / "source" / "map_source.json"
MAPS_DIR = PACK_DIR / "maps"
TILES_DIR = PACK_DIR / "source" / "tiles"

SCHEMA_SOURCE = "area-majority-map-source/v1"
SCHEMA_MAP_DOC = "area-majority-map-doc/v1"


def edge_key(a: str, b: str) -> str:
    return "-".join(sorted((a, b)))


class MapSpecError(ValueError):
    pass


@dataclass
class MapSpec:
    """引擎与 GUI 共用的地图规格。"""

    map_id: str
    name: str
    regions: list[str]
    names: dict[str, str]
    borders: list[tuple[str, str]]
    border_points: dict[str, list[int]]
    map: dict[str, Any]
    fills: dict[str, str] = field(default_factory=dict)
    source: str | None = None

    @classmethod
    def from_doc(cls, doc: dict[str, Any]) -> "MapSpec":
        try:
            regions = list(doc["regions"])
            names = dict(doc["names"])
            borders = [(a, b) for a, b in doc["borders"]]
            render_map = doc["map"]
            border_points = {k: list(v) for k, v in render_map["borderPoints"].items()}
            fills = dict(doc.get("fills") or {r: "#d3e8d7" for r in regions})
        except KeyError as exc:
            raise MapSpecError(f"地图载入文档缺少字段: {exc}") from exc
        spec = cls(
            map_id=doc["id"],
            name=doc.get("name", doc["id"]),
            regions=regions,
            names=names,
            borders=borders,
            border_points=border_points,
            map=render_map,
            fills=fills,
            source=doc.get("source"),
        )
        spec.validate()
        return spec

    def border_keys(self) -> list[str]:
        return [edge_key(a, b) for a, b in self.borders]

    def incident(self, region: str) -> list[str]:
        return [edge_key(a, b) for a, b in self.borders if region in (a, b)]

    def neighbors(self, region: str) -> list[str]:
        out = []
        for a, b in self.borders:
            if a == region:
                out.append(b)
            elif b == region:
                out.append(a)
        return sorted(out)

    def connectivity(self) -> dict[str, Any]:
        """无向邻接图的连通性核查，返回连通分量与是否全连通。"""
        seen: set[str] = set()
        components = []
        for start in self.regions:
            if start in seen:
                continue
            stack = [start]
            comp = []
            while stack:
                cur = stack.pop()
                if cur in seen:
                    continue
                seen.add(cur)
                comp.append(cur)
                stack.extend(self.neighbors(cur))
            components.append(sorted(comp))
        return {"components": components, "connected": len(components) == 1 and len(self.regions) > 0}

    def validate(self) -> None:
        if not self.regions:
            raise MapSpecError("地图没有区域")
        if len(set(self.regions)) != len(self.regions):
            raise MapSpecError("区域 id 重复")
        for r in self.regions:
            if r not in self.names:
                raise MapSpecError(f"区域 {r} 缺少名称")
            geom = self.map.get("regions", {}).get(r)
            if not geom or "d" not in geom or "label" not in geom:
                raise MapSpecError(f"区域 {r} 缺少手绘几何 d/label")
        for a, b in self.borders:
            if a not in self.regions or b not in self.regions:
                raise MapSpecError(f"邻接边引用未知区域: {a}-{b}")
            if a == b:
                raise MapSpecError(f"邻接边不能是自环: {a}")
            key = edge_key(a, b)
            if key not in self.border_points:
                raise MapSpecError(f"邻接边 {key} 缺少桥点坐标")
        keys = self.border_keys()
        if len(set(keys)) != len(keys):
            raise MapSpecError("存在重复邻接边")
        conn = self.connectivity()
        if not conn["connected"]:
            raise MapSpecError(f"地图不连通，连通分量: {conn['components']}")

    def api_dict(self) -> dict[str, Any]:
        return {
            "id": self.map_id,
            "name": self.name,
            "source": self.source,
            "regions": self.regions,
            "names": self.names,
            "borders": [[a, b] for a, b in self.borders],
            "borderPoints": self.border_points,
            "fills": self.fills,
            "map": self.map,
            "connectivity": self.connectivity(),
        }


def load_source(path: str | Path = SOURCE_PATH) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def build_map_doc(source: dict[str, Any], patch: dict[str, Any] | None = None) -> dict[str, Any]:
    """从可编辑源件构建载入文档；patch 可只改一条邻接边（边界战局的唯一输入改动）。

    patch 形式：
    {"map_id": "...", "name": "...", "change_edge": {"old": ["A","B"],
     "new": {"a": "A", "b": "C", "point": [398, 300]}}}
    """
    if source.get("schema") != SCHEMA_SOURCE:
        raise MapSpecError(f"源件 schema 应为 {SCHEMA_SOURCE}")
    regions_src = source["regions"]
    region_ids = [r["id"] for r in regions_src]
    names = {r["id"]: r["name"] for r in regions_src}
    fills = {r["id"]: r.get("fill", "#d3e8d7") for r in regions_src}
    geom = {
        r["id"]: {"d": r["d"], "label": list(r["label"])}
        for r in regions_src
    }
    edges = [
        {"a": e["a"], "b": e["b"], "point": list(e["point"])}
        for e in source["edges"]
    ]
    map_id = source.get("map_id", "island_v1_ring")
    name = source.get("name", "四区连通手绘岛图")
    source_ref = source.get("source_ref", "battle_pack/source/map_source.json")

    if patch:
        map_id = patch.get("map_id", map_id)
        name = patch.get("name", name)
        change = patch.get("change_edge")
        if change:
            old_a, old_b = change["old"]
            old_key = edge_key(old_a, old_b)
            replaced = False
            for e in edges:
                if edge_key(e["a"], e["b"]) == old_key:
                    new = change["new"]
                    e["a"] = new["a"]
                    e["b"] = new["b"]
                    e["point"] = list(new["point"])
                    replaced = True
                    break
            if not replaced:
                raise MapSpecError(f"patch 要改的边 {old_key} 不在源件邻接表中")
            source_ref = patch.get("source_ref", source_ref + " + edge_edit")

    border_points = {edge_key(e["a"], e["b"]): e["point"] for e in edges}
    doc = {
        "schema": SCHEMA_MAP_DOC,
        "id": map_id,
        "name": name,
        "source": source_ref,
        "viewBox": source.get("viewBox", "0 0 800 600"),
        "island": source["island"],
        "regions": region_ids,
        "names": names,
        "fills": fills,
        "borders": [[e["a"], e["b"]] for e in edges],
        "map": {
            "viewBox": source.get("viewBox", "0 0 800 600"),
            "island": source["island"],
            "regions": geom,
            "borderPoints": border_points,
        },
    }
    spec = MapSpec.from_doc(doc)  # 构建即校验四区连通等约束
    doc["connectivity"] = spec.connectivity()
    return doc


def render_svg(doc: dict[str, Any]) -> str:
    """把载入文档渲染成独立手绘风 SVG 图块源稿（与网页同一真实几何数据）。"""
    m = doc["map"]
    vb = m["viewBox"]
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}" width="800" height="600">',
        '<rect width="800" height="600" fill="#bcd8e8"/>',
        f'<path d="{m["island"]}" fill="#ead9ae" stroke="#c9b787" stroke-width="3"/>',
    ]
    for key, pt in m["borderPoints"].items():
        a, b = key.split("-")
        ca = m["regions"][a]["label"]
        cb = m["regions"][b]["label"]
        parts.append(
            f'<path d="M{ca[0]},{ca[1]} Q{pt[0]},{pt[1]} {cb[0]},{cb[1]}" fill="none" '
            'stroke="#b89b5e" stroke-width="14" stroke-linecap="round" opacity="0.65"/>'
        )
    for r in doc["regions"]:
        g = m["regions"][r]
        fill = doc.get("fills", {}).get(r, "#d3e8d7")
        parts.append(
            f'<path d="{g["d"]}" fill="{fill}" stroke="#8a7a55" stroke-width="2" '
            'stroke-dasharray="7 5"/>'
        )
        parts.append(
            f'<text x="{g["label"][0]}" y="{g["label"][1]}" font-size="22" '
            'text-anchor="middle" fill="#4a3f2a" font-family="KaiTi, STKaiti, serif">'
            f'{doc["names"][r]}</text>'
        )
    for key, pt in m["borderPoints"].items():
        parts.append(
            f'<circle cx="{pt[0]}" cy="{pt[1]}" r="17" fill="#fff7e0" '
            'stroke="#8a7a55" stroke-width="2"/>'
        )
        parts.append(
            f'<text x="{pt[0]}" y="{pt[1] + 5}" font-size="13" text-anchor="middle" '
            f'fill="#6a5b3a" font-family="sans-serif">{key}</text>'
        )
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def write_json(path: str | Path, doc: dict[str, Any]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def list_map_docs(maps_dir: str | Path = MAPS_DIR) -> list[dict[str, Any]]:
    out = []
    for p in sorted(Path(maps_dir).glob("island_*.json")):
        out.append(json.loads(p.read_text(encoding="utf-8")))
    return out


def load_map_spec(map_id: str, maps_dir: str | Path = MAPS_DIR) -> MapSpec:
    for doc in list_map_docs(maps_dir):
        if doc["id"] == map_id:
            return MapSpec.from_doc(doc)
    raise MapSpecError(f"未找到地图版本: {map_id}")


def load_map_spec_file(path: str | Path) -> MapSpec:
    return MapSpec.from_doc(json.loads(Path(path).read_text(encoding="utf-8")))


def _legacy_border_point(legacy_points: dict[str, list[int]], a: str, b: str) -> list[int]:
    """兼容 island.py 历史桥点键（A-B / D-A / AB 等混排命名）。"""
    for candidate in (f"{a}-{b}", f"{b}-{a}", f"{a}{b}", f"{b}{a}", edge_key(a, b)):
        if candidate in legacy_points:
            return list(legacy_points[candidate])
    raise MapSpecError(f"邻接边 {edge_key(a, b)} 缺少桥点坐标")


def default_map_spec() -> MapSpec:
    """内置兜底规格：与 island.py 的手绘常量同内容（源版 v1）。"""
    from .island import BORDERS, MAP, REGION_NAMES, REGIONS

    legacy_points = MAP["borderPoints"]
    border_points = {
        edge_key(a, b): _legacy_border_point(legacy_points, a, b)
        for a, b in BORDERS
    }
    render_map = dict(MAP)
    render_map["borderPoints"] = border_points
    doc = {
        "id": "island_v1_ring",
        "name": "四区连通手绘岛图·环边源版",
        "regions": REGIONS,
        "names": REGION_NAMES,
        "borders": [list(b) for b in BORDERS],
        "fills": {"A": "#d3e8d7", "B": "#cfdff0", "C": "#f0dcc0", "D": "#e5d5ec"},
        "map": render_map,
    }
    return MapSpec.from_doc(doc)
