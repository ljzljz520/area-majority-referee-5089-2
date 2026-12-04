"""区域多数引擎：行动、占领快照、冻结版图/逐区即时两种计分、回放与分歧点。"""

from __future__ import annotations

import copy
from datetime import datetime, timezone

from .island import BORDERS, REGIONS, border_key
from .scoring import resolve

INFLUENCE_OPS = {"place_piece", "place_marker", "place_shared", "remove_shared", "move_piece"}

CELL_KEYS = ("region", "status", "player", "points", "place", "tied", "public_turn")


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
    def __init__(self, players, phase_tables, mode="frozen", clock=None):
        if mode not in ("frozen", "immediate"):
            raise ValueError(f"未知计分方式: {mode}")
        self.players = list(players)
        self.phase_tables = [list(t) for t in phase_tables]
        self.mode = mode
        self._clock = clock or _utcnow
        self.reset()

    def reset(self):
        """重试入口：清空棋盘、日志与结算，保留玩家、分值表与计分方式配置。"""
        self.board_regions = {r: [] for r in REGIONS}
        self.board_borders = {border_key(*b): [] for b in BORDERS}
        self.phase = 1
        self.frozen_tables = {1: list(self.phase_tables[0])}
        self.turn = 0
        self.turn_order = []
        self.op_log = []
        self.settlements = []
        self.ended = False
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
        affected = handler(op) or []
        record = {"turn": self.turn, **op}
        self.op_log.append(record)
        if kind in INFLUENCE_OPS:
            self.turn_order.append(op["player"])
            if self.mode == "immediate":
                snap = self.snapshot()
                for region in affected:
                    self._settle(region, snap)
        return record

    def _check_player(self, player):
        if player not in self.players:
            raise RuleError(f"未知玩家: {player}")

    def _check_region(self, region):
        if region not in REGIONS:
            raise RuleError(f"未知区域: {region}")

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
        key = border_key(*op["border"])
        if key not in self.board_borders:
            raise RuleError(f"未知边界: {op['border']}")
        self.board_borders[key].append({"player": op["player"], "kind": "shared"})
        return sorted(op["border"])

    def _do_remove_shared(self, op):
        self._check_player(op["player"])
        key = border_key(*op["border"])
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
            for region in REGIONS:
                self._settle(region, snap)
        else:
            # 逐区即时：为空区补记终局状态，使终局计分格覆盖全部四区。
            for region in REGIONS:
                if not any(snap.influence(region).values()):
                    self._settle(region, snap)
        return []

    # ---- 结算 ----

    def _settle(self, region, snap):
        table = self.current_table()
        result = resolve(snap.influence(region), table)
        event = {
            "region": region,
            "phase": self.phase,
            "table": table,
            "turn": self.turn,
            "public_turn": self.turn,
            "public_time": self._clock(),
            "snapshot_id": snap.sid,
            "status": result["status"],
            "awards": result["awards"],
        }
        self.settlements.append(event)
        return event

    def preview(self):
        """按当前版图试算全部四区（不记录），用于手算前后对照。"""
        snap = self.snapshot()
        return [
            {"region": r, **resolve(snap.influence(r), self.current_table())}
            for r in REGIONS
        ]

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
                    })
        return cells

    def state_dict(self):
        return {
            "mode": self.mode,
            "phase": self.phase,
            "table": self.current_table(),
            "turn": self.turn,
            "ended": self.ended,
            "players": list(self.players),
            "board": {
                "regions": copy.deepcopy(self.board_regions),
                "borders": copy.deepcopy(self.board_borders),
            },
            "influence": {r: self.board_influence(r) for r in REGIONS},
            "turn_order": list(self.turn_order),
            "op_log": list(self.op_log),
            "settlements": copy.deepcopy(self.settlements),
            "grid": self.final_grid(),
            "totals": self.totals(),
            "ranking": self.ranking(),
        }


def _strip_turn(ops):
    return [{k: v for k, v in op.items() if k != "turn"} for op in ops]


def run_ops(ops, players, phase_tables, mode, clock=None):
    engine = Engine(players, phase_tables, mode, clock)
    for op in _strip_turn(ops):
        engine.apply(op)
    return engine


def replay_steps(ops, players, phase_tables, mode, clock=None):
    """重放：逐步应用行动并记录每步状态，供重试入口逐步查看终局计分格。"""
    engine = Engine(players, phase_tables, mode, clock)
    steps = [engine.state_dict()]
    for op in _strip_turn(ops):
        engine.apply(op)
        steps.append(engine.state_dict())
    return engine, steps


def _awards_key(awards):
    return sorted((a["player"], a["points"]) for a in awards)


def divergence(ops, players, phase_tables, clock=None):
    """同一行动序列在冻结版图与逐区即时下的结果对照及分歧点。

    分歧点：逐区即时中第一个与冻结版图终局结果不一致的结算所在回合。
    """
    ops = _strip_turn(ops)
    if not any(op["type"] == "end_scoring" for op in ops):
        ops = ops + [{"type": "end_scoring"}]
    frozen = run_ops(ops, players, phase_tables, "frozen", clock)
    immediate = run_ops(ops, players, phase_tables, "immediate", clock)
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
