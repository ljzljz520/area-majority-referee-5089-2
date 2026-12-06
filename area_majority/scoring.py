"""区域多数结算规则：多数、同分、空区，以及两种平票裁定。

- ``split``（默认，原有规则）：并列者平分其所占名次的分值之和（向下取整）。
- ``controller``（战局包边界规则）：顶层平票时，最近一次影响该区的行动玩家
  （即时控制者）保留首名次的完整分值，其余并列者平分余下名次段。
"""


def resolve(influence, table, tie_rule="split", controller=None):
    """按已冻结分值表结算一个区域。

    influence: {玩家: 影响力}；table: 第 1..N 名分值。
    多数：影响力高者占前列名次。
    同分：按 tie_rule 裁定（split 平分 / controller 即时控制者保留头名）。
    空区：无任何影响力，无人获奖。
    """
    if tie_rule not in ("split", "controller"):
        raise ValueError(f"未知平票裁定: {tie_rule}")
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
        if tie_rule == "controller" and k > 1 and controller in group:
            # 即时控制者保留本名次段首位（table[place-1]），并解除与其余人的并列。
            leader = controller
            awards.append({
                "player": leader,
                "points": table[place - 1],
                "place": place,
                "tied": False,
                "tie_broken": True,
            })
            rest = [p for p in group if p != leader]
            if rest:
                share = sum(table[place:place + len(rest)]) // len(rest)
                rest_place = place + 1
                for player in rest:
                    awards.append({
                        "player": player,
                        "points": share,
                        "place": rest_place,
                        "tied": len(rest) > 1,
                        "tie_broken": False,
                    })
            place += k
            continue

        share = sum(table[place - 1: place - 1 + k]) // k
        for player in group:
            awards.append({"player": player, "points": share, "place": place,
                           "tied": k > 1, "tie_broken": False})
        place += k
    return {"status": "scored", "awards": awards}
