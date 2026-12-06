"""区域多数结算规则：多数、同分、空区，以及战局包的两种平票裁定。

tie_policy:
- "split"（默认）：并列者平分其所占名次的分值之和（向下取整）。
- "incumbent"：平票组中的“即时控制者”独占本组首位名次分值，其余并列者
  平分本组剩余名次；即时控制者由引擎按最近一次触碰该区的影响力行动记录。
- "adjacent"：平票组的首位裁定等待联动邻区结算，取邻区独占多数持有者
  （neighbor_holder）作为裁定人；若该持有者不在平票组内，则回退平分。
"""

from __future__ import annotations


def _table_share(table, start, count):
    """分值表从 start（0 基）起取 count 个名次的分值之和，越界名次按 0 计。"""
    total = 0
    for i in range(count):
        idx = start + i
        if 0 <= idx < len(table):
            total += table[idx]
    return total


def _break_tie(group, place, k, table, breaker, tie_break):
    """平票组被 breaker 打破：breaker 取本组首位，其余人平分剩余名次。"""
    top_points = table[place - 1] if 0 <= place - 1 < len(table) else 0
    awards = [{
        "player": breaker, "points": top_points, "place": place,
        "tied": True, "tie_break": tie_break,
    }]
    rest = [p for p in group if p != breaker]
    k2 = len(rest)
    share = _table_share(table, place, k2) // k2 if k2 else 0
    for player in rest:
        awards.append({
            "player": player, "points": share, "place": place + 1,
            "tied": True, "tie_break": tie_break,
        })
    return awards


def resolve(influence, table, tie_policy="split", incumbent=None, neighbor_holder=None):
    """按已冻结分值表结算一个区域。

    influence: {玩家: 影响力}；table: 第 1..N 名分值。
    多数：影响力高者占前列名次。
    同分：默认并列者平分其所占名次的分值之和（向下取整）。
    空区：无任何影响力，无人获奖。
    """
    if tie_policy not in ("split", "incumbent", "adjacent"):
        raise ValueError(f"未知平票裁定: {tie_policy}")
    active = {p: v for p, v in influence.items() if v > 0}
    if not active:
        return {"status": "empty", "awards": []}
    groups = {}
    for player, value in active.items():
        groups.setdefault(value, []).append(player)
    awards = []
    place = 1
    for value in sorted(groups, reverse=True):
        group = groups[value]
        k = len(group)
        if k > 1 and tie_policy == "incumbent" and incumbent in group:
            awards.extend(_break_tie(group, place, k, table, incumbent, "incumbent"))
            place += k
            continue
        if k > 1 and tie_policy == "adjacent" and neighbor_holder in group:
            awards.extend(_break_tie(group, place, k, table, neighbor_holder, "adjacent"))
            place += k
            continue
        share = _table_share(table, place - 1, k) // k
        for player in group:
            awards.append({
                "player": player, "points": share, "place": place,
                "tied": k > 1, "tie_break": None,
            })
        place += k
    return {"status": "scored", "awards": awards}
