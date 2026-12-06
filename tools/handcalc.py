#!/usr/bin/env python3
"""独立手算账单核对器：不导入 area_majority.scoring，用本文件自己的名次算法
复核 battle_pack/hand_bills/*.bill.json 中每一个“影响力 → 颁奖”区块。

这是与引擎相互独立的第二本账：引擎用 area_majority/scoring.py，这里用
下面的 independent_resolve；两边一致才算手算账单通过。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BILLS_DIR = ROOT / "battle_pack" / "hand_bills"


def independent_resolve(influence, table, incumbent=None, neighbor_holder=None):
    """独立实现：返回 {玩家: (分值, 名次, 是否并列, 打破方式)} 列表。"""
    active = {p: v for p, v in influence.items() if v and v > 0}
    if not active:
        return []
    tiers = {}
    for player, value in active.items():
        tiers.setdefault(value, []).append(player)
    out = []
    place = 1
    for value in sorted(tiers, reverse=True):
        group = tiers[value]
        k = len(group)
        breaker = None
        kind = None
        if k > 1 and incumbent in group:
            breaker, kind = incumbent, "incumbent"
        elif k > 1 and neighbor_holder in group:
            breaker, kind = neighbor_holder, "adjacent"
        if breaker is not None:
            top = table[place - 1] if place - 1 < len(table) else 0
            out.append((breaker, top, place, True, kind))
            rest = [p for p in group if p != breaker]
            pool = sum(table[place + i] for i in range(len(rest)) if place + i < len(table))
            share = pool // len(rest) if rest else 0
            for p in rest:
                out.append((p, share, place + 1, True, kind))
            place += k
        else:
            pool = sum(table[place - 1 + i] for i in range(k) if place - 1 + i < len(table))
            share = pool // k
            for p in group:
                out.append((p, share, place, k > 1, None))
            place += k
    return out


def _award_pairs(awards):
    return sorted((a["player"], a["points"]) for a in awards if a.get("player"))


def iter_region_blocks(obj, path=""):
    """递归找出同时声明 influence 与 awards 的区块。"""
    if isinstance(obj, dict):
        if isinstance(obj.get("influence"), dict) and isinstance(obj.get("awards"), list):
            yield path, obj
        for key, value in obj.items():
            yield from iter_region_blocks(value, f"{path}.{key}")
    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            yield from iter_region_blocks(value, f"{path}[{i}]")


def check_bill(path: Path):
    bill = json.loads(path.read_text(encoding="utf-8"))
    table = bill.get("table") or [5, 3]
    problems = []
    checked = 0
    for where, block in iter_region_blocks(bill):
        expected = independent_resolve(
            block["influence"], table,
            incumbent=block.get("incumbent"),
            neighbor_holder=block.get("neighbor_holder"),
        )
        got = _award_pairs(block["awards"])
        want = sorted((p, pts) for p, pts, *_ in expected)
        checked += 1
        if got != want:
            problems.append(
                f"{path.name}{where}: 账单 {got} != 独立手算 {want} "
                f"(influence={block['influence']})"
            )
    return checked, problems


def main():
    total_blocks = 0
    all_problems = []
    for path in sorted(BILLS_DIR.glob("*.bill.json")):
        checked, problems = check_bill(path)
        total_blocks += checked
        all_problems.extend(problems)
        print(f"[handcalc] {path.name}: 复核 {checked} 个逐区区块")
    if all_problems:
        print("\n手算账单核对失败:")
        for p in all_problems:
            print("  -", p)
        return 1
    print(f"\n独立手算账单全部通过：{total_blocks} 个逐区区块与独立算法一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())
