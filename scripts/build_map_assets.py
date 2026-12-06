#!/usr/bin/env python3
"""从可编辑地图源件生成 SVG 图块稿（总图 + 分区图块）。

用法：python3 scripts/build_map_assets.py
输入：map_sources/*.source.json（唯一可编辑源件）
输出：map_sources/drafts/<map-id>.svg 与 map_sources/drafts/tiles/<map-id>_<region>.svg
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from area_majority.map_source import (  # noqa: E402
    MAP_SOURCES_DIR,
    render_region_tile_svg,
    render_svg,
    load_map_source,
)

OUT = MAP_SOURCES_DIR / "drafts"
TILES = OUT / "tiles"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    TILES.mkdir(parents=True, exist_ok=True)
    written = []
    for src in sorted(MAP_SOURCES_DIR.glob("*.source.json")):
        spec = load_map_source(src)
        full = OUT / f"{spec['id']}.svg"
        full.write_text(render_svg(spec), encoding="utf-8")
        written.append(full.relative_to(ROOT))
        for rid in spec["region_order"]:
            tile = TILES / f"{spec['id']}_{rid}.svg"
            tile.write_text(render_region_tile_svg(spec, rid), encoding="utf-8")
            written.append(tile.relative_to(ROOT))
    print("图块源稿已生成:")
    for p in written:
        print("  -", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
