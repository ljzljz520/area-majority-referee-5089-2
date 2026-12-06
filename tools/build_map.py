#!/usr/bin/env python3
"""从可编辑源件构建四区连通手绘岛图的载入文档与 SVG 图块源稿。

用法：
    python3 tools/build_map.py            # 构建 v1 环边版 + v2 改边版 + SVG
    python3 tools/build_map.py --check    # 只校验源件与补丁，不写文件

真实载入流程：battle_pack/source/map_source.json
    --(本脚本)--> battle_pack/maps/island_v1_ring.json / island_v2_reroute.json
    --(server /api/maps、Engine(map_spec=...))--> 虚拟桌面中的区域多数项目
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from area_majority.mapspec import (  # noqa: E402
    MAPS_DIR,
    SOURCE_PATH,
    TILES_DIR,
    build_map_doc,
    load_source,
    render_svg,
    write_json,
)

PATCH_PATH = ROOT / "battle_pack" / "source" / "edge_edit_AB_to_AC.json"


def build_all(check_only=False):
    source = load_source(SOURCE_PATH)
    patch = json.loads(PATCH_PATH.read_text(encoding="utf-8"))

    v1 = build_map_doc(source)
    v2 = build_map_doc(source, patch)

    v1_svg = render_svg(v1)
    v2_svg = render_svg(v2)

    print(f"源件: {SOURCE_PATH.relative_to(ROOT)}")
    print(f"  v1 {v1['id']}: edges={v1['borders']} connected={v1['connectivity']['connected']}")
    print(f"  v2 {v2['id']}: edges={v2['borders']} connected={v2['connectivity']['connected']}")

    old_edges = {tuple(e) for e in v1["borders"]}
    new_edges = {tuple(e) for e in v2["borders"]}
    old_only = old_edges - new_edges
    new_only = new_edges - old_edges
    assert len(old_only) == 1 and len(new_only) == 1, (
        f"两版应只替换一条邻接边，实际删除 {old_only}、新增 {new_only}"
    )
    print(f"  唯一邻接边输入改动: {sorted(old_only)} -> {sorted(new_only)}")

    if check_only:
        print("--check 通过：源件、补丁与连通性约束全部有效")
        return 0

    MAPS_DIR.mkdir(parents=True, exist_ok=True)
    TILES_DIR.mkdir(parents=True, exist_ok=True)
    write_json(MAPS_DIR / "island_v1_ring.json", v1)
    write_json(MAPS_DIR / "island_v2_reroute.json", v2)
    (TILES_DIR / "island_v1_ring.svg").write_text(v1_svg, encoding="utf-8")
    (TILES_DIR / "island_v2_reroute.svg").write_text(v2_svg, encoding="utf-8")
    print(f"已写出载入文档: {MAPS_DIR.relative_to(ROOT)}/island_v1_ring.json, island_v2_reroute.json")
    print(f"已写出图块源稿: {TILES_DIR.relative_to(ROOT)}/island_v1_ring.svg, island_v2_reroute.svg")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="构建手绘岛图版本与 SVG 图块")
    parser.add_argument("--check", action="store_true", help="只校验不写出")
    args = parser.parse_args()
    sys.exit(build_all(check_only=args.check))
