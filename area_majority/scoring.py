"""区域多数结算规则：多数、同分、空区。"""


def resolve(influence, table):
    """按已冻结分值表结算一个区域。

    influence: {玩家: 影响力}；table: 第 1..N 名分值。
    多数：影响力高者占前列名次。
    同分：并列者平分其所占名次的分值之和（向下取整）。
    空区：无任何影响力，无人获奖。
    """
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
        share = sum(table[place - 1: place - 1 + k]) // k
        for player in group:
            awards.append({"player": player, "points": share, "place": place, "tied": k > 1})
        place += k
    return {"status": "scored", "awards": awards}
