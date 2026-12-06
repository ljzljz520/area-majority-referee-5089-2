#!/usr/bin/env python3
"""裁判核对入口：校验战局包全部手账、生成可行末步分支目录与跨图对照。

用法：python3 scripts/verify_pack.py [--catalog]
退出码 0 表示全部资源分支与独立手算账单一致。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from area_majority.map_source import MAP_SOURCES_DIR, load_map_source  # noqa: E402
from area_majority.pack import (  # noqa: E402
    compare_edge_pair,
    enumerate_feasible_branches,
    load_scenario,
    verify_pack,
)


def main(argv=None):
    parser = argparse.ArgumentParser(description="地图与边缘战局包 · 裁判核对")
    parser.add_argument("--catalog", action="store_true",
                        help="同时枚举可行末步分支并写入 battle_pack/branch_catalog.json")
    args = parser.parse_args(argv)

    report = verify_pack()
    print(f"战局包核对：{'全部通过' if report['ok'] else '存在不一致'}")
    for res in report["resources"]:
        cp = res["checkpoint"]
        print(f"\n[{res['id']}] {res['name']}")
        print(f"  倒数第二手 checkpoint(第{cp['checkpoint_turn']}手): "
              f"当前分数 {cp['provisional_totals']} / 棋子 {cp['piece_counts']}")
        for br in res["branches"]:
            line = f"  - {br['id']}: {br['status']}"
            if br.get("totals"):
                line += f"  总分 {br['totals']} 名次 {br['ranking']}"
            print(line)
            for problem in br.get("problems", []):
                print(f"      ✗ {problem}")

    pair = compare_edge_pair()
    d = pair["diff"]
    print("\n[一条边输入差异]")
    print(f"  {d['base_id']} -> {d['edited_id']}: "
          f"新增 {d['added_borders']} / 删除 {d['removed_borders']} / "
          f"受牵连区域 {d['affected_regions']} / 仅改一处={d['one_input_change']}")
    for card in pair["cards"]:
        print(f"  并排卡片 {card['map_id']}｜{card['sequence']}")
        print(f"      总分 {card['totals']} 名次 {card['ranking']}")
    print(f"  名次逆转: {pair['reversal']['rankings_reverse']}")
    print(f"  跨边界试验: {json.dumps(pair['cross_boundary'], ensure_ascii=False)}")

    if args.catalog:
        edge_scn = load_scenario("edge-pair-one-border")
        spec_v1 = load_map_source(MAP_SOURCES_DIR / "island_four_v1.source.json")
        spec_v2 = load_map_source(MAP_SOURCES_DIR / "island_four_v2_acbridge.source.json")
        catalog = {
            "method": "从倒数第二手 checkpoint 枚举全部合法末步（分支生成法），不按终局分数反推",
            "edge_pair_v1": enumerate_feasible_branches(edge_scn, map_spec=spec_v1),
            "edge_pair_v2": enumerate_feasible_branches(edge_scn, map_spec=spec_v2),
        }
        out = ROOT / "battle_pack" / "branch_catalog.json"
        out.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n可行末步分支目录已写入: {out.relative_to(ROOT)}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
