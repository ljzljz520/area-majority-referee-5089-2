"""区域多数引擎：行动、占领快照、冻结版图/逐区即时两种计分、回放与分歧点。

战局包扩展（向后兼容，默认值与旧行为完全一致）：
- map_spec：可编辑源件构建出的地图规格（区域/邻接边/手绘几何），缺省用
  island.py 的四区环边内置图（与 battle_pack/maps/island_v1_ring.json 同内容）。
- tie_policy：split（平分，默认）/ incumbent（即时控制者保留地块）/
  adjacent（等联动邻区结算后重算多数）。
- adjacent_links：{平票区: 联动邻区}，adjacent 裁定按此顺序先结算邻区。
"""

from __future__ import annotations

import copy
from datetime import datetime, timezone

from .island import border_key
from .mapspec import MapSpec, default_map_spec
from .scoring import resolve

INFLUENCE_OPS = {"place_piece", "place_marker", "place_shared", "remove_shared", "move_piece"}

CELL_KEYS = ("region", "status", "player", "points", "place", "tied", "public_turn")

TIE_POLICIES = ("split", "incumbent", "adjacent")


class RuleError(Exception):
    pass


def _utcnow():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_cells(cells):
    """把终局计分格投影为可比较的规范行，用于参照值校验。"""
    rows = [tuple(c.get(k) for k in CELL_KEYS) for c in cells]
    return sorted(rows, key=lambda r: (r[0] or "", r[6] or 0, r[4] or 0, r[1] or "", str(r[2])))


class Snapshot:
    """某回合的占领快照：区域棋子与边界共享棋子的不可变副本。"""

    def __init__(self, sid, turn, regions, borders):
        self.sid = sid
        self.turn = turn
        self.regions = regions
        self.borders = borders

    def influence(self, region):
        inf = {}
        for piece in self.regions[region]:
            inf[piece["player"]] = inf.get(piece["player"], 0) + 1
        for key, pieces in self.borders.items():
            if region in key.split("-"):
                for piece in pieces:
                    inf[piece["player"]] = inf.get(piece["player"], 0) + 1
        return inf


class Engine:
    def __init__(self, players, phase_tables, mode="frozen", clock=None,
                 map_spec=None, tie_policy="split", adjacent_links=None):
        if mode not in ("frozen", "immediate"):
            raise ValueError(f"未知计分方式: {mode}")
        if tie_policy not in TIE_POLICIES:
            raise ValueError(f"未知平票裁定: {tie_policy}")
        self.players = list(players)
        self.phase_tables = [list(t) for t in phase_tables]
        self.mode = mode
        self.map = map_spec or default_map_spec()
        self.tie_policy = tie_policy
        self.adjacent_links = dict(adjacent_links or {})
        self._clock = clock or _utcnow
        self.reset()

    @property
    def regions(self):
        return self.map.regions

    @property
    def borders(self):
        return self.map.borders

    def reset(self):
        """重试入口：清空棋盘、日志与结算，保留玩家、分值表、地图与规则配置。"""
        self.board_regions = {r: [] for r in self.map.regions}
        self.board_borders = {border_key(*b): [] for b in self.map.borders}
        self.phase = 1
        self.frozen_tables = {1: list(self.phase_tables[0])}
        self.turn = 0
        self.turn_order = []
        self.op_log = []
        self.settlements = []
        self.ended = False
        self.last_control = {r: None for r in self.map.regions}
        self._snap = 0

    # ---- 快照与分值表 ----

    def snapshot(self):
        self._snap += 1
        return Snapshot(
            self._snap,
            self.turn,
            copy.deepcopy(self.board_regions),
            copy.deepcopy(self.board_borders),
        )

    def current_table(self):
        return list(self.frozen_tables[self.phase])

    def board_influence(self, region):
        inf = {}
        for piece in self.board_regions[region]:
            inf[piece["player"]] = inf.get(piece["player"], 0) + 1
        for key, pieces in self.board_borders.items():
            if region in key.split("-"):
                for piece in pieces:
                    inf[piece["player"]] = inf.get(piece["player"], 0) + 1
        return inf

    # ---- 行动 ----

    def apply(self, op):
        if self.ended:
            raise RuleError("计分已结束，请使用重试入口重新开始")
        kind = op["type"]
        handler = getattr(self, "_do_" + kind, None)
        if handler is None:
            raise RuleError(f"未知行动: {kind}")
        self.turn += 1
        try:
            affected = handler(op) or []
        except Exception:
            self.turn -= 1
            raise
        record = {"turn": self.turn, **op}
        self.op_log.append(record)
        if kind in INFLUENCE_OPS:
            self.turn_order.append(op["player"])
            for region in affected:
                self.last_control[region] = {"turn": self.turn, "player": op["player"]}
            if self.mode == "immediate":
                snap = self.snapshot()
                for region in affected:
                    self._settle(region, snap)
        return record

    def _check_player(self, player):
        if player not in self.players:
            raise RuleError(f"未知玩家: {player}")

    def _check_region(self, region):
        if region not in self.map.regions:
            raise RuleError(f"未知区域: {region}")

    def _check_border(self, border):
        key = border_key(*border)
        if key not in self.board_borders:
            raise RuleError(f"未知边界: {list(border)}（本地图版本 {self.map.map_id} 没有这条邻接边）")
        return key

    def _do_place_piece(self, op):
        self._check_player(op["player"])
        self._check_region(op["region"])
        self.board_regions[op["region"]].append({"player": op["player"], "kind": "piece"})
        return [op["region"]]

    def _do_place_marker(self, op):
        self._check_player(op["player"])
        self._check_region(op["region"])
        self.board_regions[op["region"]].append({"player": op["player"], "kind": "marker"})
        return [op["region"]]

    def _do_place_shared(self, op):
        self._check_player(op["player"])
        key = self._check_border(op["border"])
        self.board_borders[key].append({"player": op["player"], "kind": "shared"})
        return sorted(op["border"])

    def _do_remove_shared(self, op):
        self._check_player(op["player"])
        key = self._check_border(op["border"])
        pieces = self.board_borders.get(key, [])
        for i, piece in enumerate(pieces):
            if piece["player"] == op["player"]:
                pieces.pop(i)
                return sorted(op["border"])
        raise RuleError("边界上没有该玩家的共享棋子")

    def _do_move_piece(self, op):
        self._check_player(op["player"])
        src, dst = op["from_region"], op["to_region"]
        self._check_region(src)
        self._check_region(dst)
        for i, piece in enumerate(self.board_regions[src]):
            if piece["player"] == op["player"] and piece["kind"] == "piece":
                self.board_regions[dst].append(self.board_regions[src].pop(i))
                return [src, dst]
        raise RuleError("起点区域没有该玩家可移动的棋子")

    def _do_advance_phase(self, op):
        if self.phase >= len(self.phase_tables):
            raise RuleError("没有更多阶段")
        self.phase += 1
        # 进入新阶段即冻结其分值表，之后对配置的修改不影响本阶段。
        self.frozen_tables[self.phase] = list(self.phase_tables[self.phase - 1])
        return []

    def _do_end_scoring(self, op):
        self.ended = True
        snap = self.snapshot()
        if self.mode == "frozen":
            # 冻结版图：终局一次性按同一快照结算全部四区。
            if self.tie_policy == "adjacent":
                for region in self._adjacent_order():
                    self._settle(region, snap)
            else:
                for region in self.map.regions:
                    self._settle(region, snap)
        else:
            # 逐区即时：为空区补记终局状态，使终局计分格覆盖全部四区。
            for region in self.map.regions:
                if not any(snap.influence(region).values()):
                    self._settle(region, snap)
        return []

    def _adjacent_order(self):
        """邻区联动结算顺序：联动邻区先于等待它的平票区。"""
        order = []
        visited = set()

        def visit(region):
            if region in visited:
                return
            visited.add(region)
            neighbor = self.adjacent_links.get(region)
            if neighbor and neighbor in self.map.regions:
                visit(neighbor)
            order.append(region)

        for region in self.map.regions:
            visit(region)
        return order

    def _neighbor_holder(self, region, snap):
        """adjacent 裁定所需的联动邻区独占多数持有者。

        优先取同一快照下已记录的邻区结算事件（保证“先结算邻区”可复演）；
        否则按当前快照独立试算。邻区本身平票/空区时返回 None（回退平分）。
        """
        neighbor = self.adjacent_links.get(region)
        if not neighbor:
            # 未显式配置时，取该区域带共享棋子的第一条邻接边的另一端。
            for key in self.map.border_keys():
                a, b = key.split("-")
                if region not in (a, b):
                    continue
                other = b if a == region else a
                if snap.borders.get(key):
                    neighbor = other
                    break
        if not neighbor:
            return None
        for ev in reversed(self.settlements):
            if ev["region"] == neighbor and ev["snapshot_id"] == snap.sid:
                first = [a for a in ev["awards"] if a["place"] == 1]
                if len(first) == 1 and not first[0]["tied"]:
                    return first[0]["player"]
                return None
        result = resolve(snap.influence(neighbor), self.current_table())
        first = [a for a in result["awards"] if a["place"] == 1]
        if len(first) == 1 and not first[0]["tied"]:
            return first[0]["player"]
        return None

    # ---- 结算 ----

    def _settle(self, region, snap):
        table = self.current_table()
        incumbent = None
        lc = self.last_control.get(region)
        if self.tie_policy == "incumbent" and lc:
            incumbent = lc["player"]
        neighbor_holder = None
        if self.tie_policy == "adjacent":
            neighbor_holder = self._neighbor_holder(region, snap)
        result = resolve(
            snap.influence(region), table,
            tie_policy=self.tie_policy,
            incumbent=incumbent,
            neighbor_holder=neighbor_holder,
        )
        event = {
            "region": region,
            "phase": self.phase,
            "table": table,
            "turn": self.turn,
            "public_turn": self.turn,
            "public_time": self._clock(),
            "snapshot_id": snap.sid,
            "influence": snap.influence(region),
            "tie_policy": self.tie_policy,
            "incumbent": incumbent,
            "neighbor_holder": neighbor_holder,
            "status": result["status"],
            "awards": result["awards"],
        }
        self.settlements.append(event)
        return event

    def preview(self):
        """按当前版图试算全部区域（不记录），用于手算前后对照。"""
        snap = self.snapshot()
        out = []
        for region in self.map.regions:
            incumbent = None
            lc = self.last_control.get(region)
            if self.tie_policy == "incumbent" and lc:
                incumbent = lc["player"]
            neighbor_holder = None
            if self.tie_policy == "adjacent":
                neighbor_holder = self._neighbor_holder(region, snap)
            out.append({
                "region": region,
                "influence": snap.influence(region),
                **resolve(
                    snap.influence(region), self.current_table(),
                    tie_policy=self.tie_policy,
                    incumbent=incumbent,
                    neighbor_holder=neighbor_holder,
                ),
            })
        return out

    # ---- 读出 ----

    def totals(self):
        tot = {p: 0 for p in self.players}
        for ev in self.settlements:
            for a in ev["awards"]:
                tot[a["player"]] += a["points"]
        return tot

    def ranking(self):
        tot = self.totals()
        return sorted(self.players, key=lambda p: (-tot[p], self.players.index(p)))

    def final_grid(self):
        cells = []
        for ev in self.settlements:
            base = {
                "region": ev["region"],
                "phase": ev["phase"],
                "public_turn": ev["public_turn"],
                "public_time": ev["public_time"],
            }
            if ev["status"] == "empty":
                cells.append({**base, "status": "empty"})
            else:
                for a in ev["awards"]:
                    cells.append({
                        **base,
                        "status": "scored",
                        "player": a["player"],
                        "points": a["points"],
                        "place": a["place"],
                        "tied": a["tied"],
                        "tie_break": a.get("tie_break"),
                    })
        return cells

    def state_dict(self):
        return {
            "mode": self.mode,
            "tie_policy": self.tie_policy,
            "adjacent_links": dict(self.adjacent_links),
            "map_id": self.map.map_id,
            "map": self.map.api_dict(),
            "phase": self.phase,
            "table": self.current_table(),
            "turn": self.turn,
            "ended": self.ended,
            "players": list(self.players),
            "board": {
                "regions": copy.deepcopy(self.board_regions),
                "borders": copy.deepcopy(self.board_borders),
            },
            "influence": {r: self.board_influence(r) for r in self.map.regions},
            "last_control": copy.deepcopy(self.last_control),
            "turn_order": list(self.turn_order),
            "op_log": list(self.op_log),
            "settlements": copy.deepcopy(self.settlements),
            "grid": self.final_grid(),
            "totals": self.totals(),
            "ranking": self.ranking(),
        }


def _strip_turn(ops):
    return [{k: v for k, v in op.items() if k != "turn"} for op in ops]


def run_ops(ops, players, phase_tables, mode, clock=None, map_spec=None,
            tie_policy="split", adjacent_links=None):
    engine = Engine(
        players, phase_tables, mode, clock,
        map_spec=map_spec, tie_policy=tie_policy, adjacent_links=adjacent_links,
    )
    for op in _strip_turn(ops):
        engine.apply(op)
    return engine


def replay_steps(ops, players, phase_tables, mode, clock=None, map_spec=None,
                 tie_policy="split", adjacent_links=None):
    """重放：逐步应用行动并记录每步状态，供重试入口逐步查看终局计分格。"""
    engine = Engine(
        players, phase_tables, mode, clock,
        map_spec=map_spec, tie_policy=tie_policy, adjacent_links=adjacent_links,
    )
    steps = [engine.state_dict()]
    for op in _strip_turn(ops):
        engine.apply(op)
        steps.append(engine.state_dict())
    return engine, steps


def _awards_key(awards):
    return sorted((a["player"], a["points"]) for a in awards)


def divergence(ops, players, phase_tables, clock=None, map_spec=None):
    """同一行动序列在冻结版图与逐区即时下的结果对照及分歧点。

    分歧点：逐区即时中第一个与冻结版图终局结果不一致的结算所在回合。
    两种对照都使用默认平分裁定，以隔离“计分时机”这一个变量。
    """
    ops = _strip_turn(ops)
    if not any(op["type"] == "end_scoring" for op in ops):
        ops = ops + [{"type": "end_scoring"}]
    frozen = run_ops(ops, players, phase_tables, "frozen", clock, map_spec=map_spec)
    immediate = run_ops(ops, players, phase_tables, "immediate", clock, map_spec=map_spec)
    frozen_final = {}
    for ev in frozen.settlements:
        frozen_final[ev["region"]] = ev["awards"]
    first_turn = None
    for ev in immediate.settlements:
        ref = frozen_final.get(ev["region"], [])
        if _awards_key(ev["awards"]) != _awards_key(ref):
            first_turn = ev["turn"]
            break
    return {
        "frozen": {"totals": frozen.totals(), "ranking": frozen.ranking()},
        "immediate": {"totals": immediate.totals(), "ranking": immediate.ranking()},
        "first_divergence_turn": first_turn,
        "rankings_differ": frozen.ranking() != immediate.ranking(),
    }
