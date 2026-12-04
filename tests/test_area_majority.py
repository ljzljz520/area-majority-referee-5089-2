import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from area_majority.engine import (  # noqa: E402
    Engine,
    divergence,
    normalize_cells,
    replay_steps,
    run_ops,
)
from area_majority.island import REGIONS  # noqa: E402
from area_majority.scoring import resolve  # noqa: E402

SCENARIO = json.loads((ROOT / "scenarios" / "sample_island.json").read_text(encoding="utf-8"))
PLAYERS = SCENARIO["players"]
TABLES = SCENARIO["phase_tables"]
OPS = SCENARIO["ops"]
EXPECTED = SCENARIO["expected"]
CLOCK = lambda: "2026-12-04T12:00:00+00:00"  # noqa: E731


def run(mode):
    return run_ops(OPS, PLAYERS, TABLES, mode, CLOCK)


def preview_totals(preview):
    tot = {}
    for region in preview:
        for a in region["awards"]:
            tot[a["player"]] = tot.get(a["player"], 0) + a["points"]
    return tot


def majority_holder(region_result):
    first = [a for a in region_result["awards"] if a["place"] == 1]
    if len(first) == 1 and not first[0]["tied"]:
        return first[0]["player"]
    return None


class TestReferenceSample(unittest.TestCase):
    """小样：终局计分格与人工标注的参照值一致（两种计分方式）。"""

    def test_frozen_matches_reference(self):
        engine = run("frozen")
        exp = EXPECTED["frozen"]
        self.assertEqual(engine.totals(), exp["totals"])
        self.assertEqual(engine.ranking(), exp["ranking"])
        self.assertEqual(normalize_cells(engine.final_grid()), normalize_cells(exp["cells"]))

    def test_immediate_matches_reference(self):
        engine = run("immediate")
        exp = EXPECTED["immediate"]
        self.assertEqual(engine.totals(), exp["totals"])
        self.assertEqual(engine.ranking(), exp["ranking"])
        self.assertEqual(normalize_cells(engine.final_grid()), normalize_cells(exp["cells"]))

    def test_sample_divergence_point(self):
        rep = divergence(OPS, PLAYERS, TABLES, CLOCK)
        exp = EXPECTED["divergence"]
        self.assertEqual(rep["first_divergence_turn"], exp["first_divergence_turn"])
        self.assertEqual(rep["rankings_differ"], exp["rankings_differ"])
        self.assertEqual(rep["frozen"]["totals"], EXPECTED["frozen"]["totals"])
        self.assertEqual(rep["immediate"]["totals"], EXPECTED["immediate"]["totals"])


class TestCrossRegionDivergence(unittest.TestCase):
    """同一共享棋子触发跨区奖励：两种计分方式得到不同名次，并给出分歧点。"""

    OPS = [
        {"player": "红", "type": "place_shared", "border": ["A", "B"]},
        {"player": "蓝", "type": "place_piece", "region": "A"},
        {"player": "蓝", "type": "place_piece", "region": "A"},
        {"player": "蓝", "type": "place_piece", "region": "B"},
        {"player": "蓝", "type": "place_piece", "region": "B"},
        {"type": "end_scoring"},
    ]

    def test_rankings_diverge(self):
        rep = divergence(self.OPS, ["红", "蓝"], TABLES, CLOCK)
        # 冻结版图：蓝 10 : 红 6；逐区即时：红 24 : 蓝 18。
        self.assertEqual(rep["frozen"]["totals"], {"红": 6, "蓝": 10})
        self.assertEqual(rep["immediate"]["totals"], {"红": 24, "蓝": 18})
        self.assertEqual(rep["frozen"]["ranking"], ["蓝", "红"])
        self.assertEqual(rep["immediate"]["ranking"], ["红", "蓝"])
        self.assertTrue(rep["rankings_differ"])
        # 分歧点：第 1 回合共享棋子的跨区即时奖励与冻结终局不一致。
        self.assertEqual(rep["first_divergence_turn"], 1)


class TestSharedRemovalSameSnapshot(unittest.TestCase):
    """拿走共享棋子立即触发邻区结算，用同一回合快照核查本区与邻区奖励人。"""

    def test_neighbor_settlement_shares_snapshot(self):
        engine = Engine(PLAYERS, TABLES, "immediate", CLOCK)
        engine.apply({"player": "红", "type": "place_shared", "border": ["A", "B"]})
        engine.apply({"player": "蓝", "type": "place_piece", "region": "A"})
        engine.apply({"player": "黄", "type": "place_piece", "region": "B"})
        engine.apply({"player": "红", "type": "remove_shared", "border": ["A", "B"]})

        last_two = engine.settlements[-2:]
        self.assertEqual([e["region"] for e in last_two], ["A", "B"])
        # 同一回合、同一占领快照。
        self.assertEqual(last_two[0]["turn"], 4)
        self.assertEqual(last_two[0]["turn"], last_two[1]["turn"])
        self.assertEqual(last_two[0]["snapshot_id"], last_two[1]["snapshot_id"])
        # 本区与邻区奖励人：A 区只剩蓝，B 区只剩黄。
        self.assertEqual([(a["player"], a["points"]) for a in last_two[0]["awards"]], [("蓝", 5)])
        self.assertEqual([(a["player"], a["points"]) for a in last_two[1]["awards"]], [("黄", 5)])


class TestMarkersAndEndScoring(unittest.TestCase):
    """放置影响标记并结束计分，读出终局计分格（含所属玩家与公开时点）。"""

    def test_marker_counts_and_grid_readable(self):
        engine = Engine(PLAYERS, TABLES, "frozen", CLOCK)
        engine.apply({"player": "红", "type": "place_piece", "region": "A"})
        engine.apply({"player": "黄", "type": "place_marker", "region": "A"})
        engine.apply({"type": "end_scoring"})
        self.assertTrue(engine.ended)
        grid = engine.final_grid()
        a_cells = [c for c in grid if c["region"] == "A"]
        # 影响标记计入多数：红 1 对黄 1，并列平分 (5+3)//2 = 4。
        self.assertEqual(
            sorted((c["player"], c["points"], c["tied"]) for c in a_cells),
            [("红", 4, True), ("黄", 4, True)],
        )
        for cell in a_cells:
            self.assertEqual(cell["public_turn"], 3)
            self.assertEqual(cell["public_time"], "2026-12-04T12:00:00+00:00")


class TestResolveRules(unittest.TestCase):
    """按区域分别处理多数、同分及空区。"""

    def test_majority(self):
        res = resolve({"红": 2, "蓝": 1}, [5, 3, 1])
        self.assertEqual(res["status"], "scored")
        self.assertEqual(
            [(a["player"], a["points"], a["place"]) for a in res["awards"]],
            [("红", 5, 1), ("蓝", 3, 2)],
        )

    def test_tie_splits_occupied_places(self):
        res = resolve({"红": 1, "蓝": 1}, [5, 3, 1])
        self.assertEqual(sorted(a["points"] for a in res["awards"]), [4, 4])
        self.assertTrue(all(a["tied"] for a in res["awards"]))

    def test_three_way_tie(self):
        res = resolve({"红": 1, "蓝": 1, "黄": 1}, [5, 3, 1])
        self.assertEqual([a["points"] for a in res["awards"]], [3, 3, 3])

    def test_empty_region(self):
        self.assertEqual(resolve({}, [5, 3, 1])["status"], "empty")
        self.assertEqual(resolve({"红": 0}, [5, 3, 1])["status"], "empty")


class TestOneActionChangesTwoRegions(unittest.TestCase):
    """一项行动改变两个区的多数。"""

    def test_shared_piece_flips_two_regions(self):
        engine = Engine(PLAYERS, TABLES, "frozen", CLOCK)
        engine.apply({"player": "红", "type": "place_piece", "region": "A"})
        engine.apply({"player": "蓝", "type": "place_piece", "region": "A"})
        engine.apply({"player": "黄", "type": "place_piece", "region": "B"})
        before = {r["region"]: majority_holder(r) for r in engine.preview()}
        self.assertEqual(before, {"A": None, "B": "黄", "C": None, "D": None})

        engine.apply({"player": "红", "type": "place_shared", "border": ["A", "B"]})
        after = {r["region"]: majority_holder(r) for r in engine.preview()}
        # A 区由平票变为红多数，B 区由黄多数变为平票。
        self.assertEqual(after["A"], "红")
        self.assertIsNone(after["B"])
        self.assertNotEqual(before["A"], after["A"])
        self.assertNotEqual(before["B"], after["B"])


class TestPerRegionRecompute(unittest.TestCase):
    """总分可逐区独立复算。"""

    def test_total_equals_sum_of_independent_regions(self):
        engine = run("frozen")
        snap = engine.snapshot()
        table = engine.frozen_tables[1]
        recomputed = {p: 0 for p in PLAYERS}
        for region in REGIONS:
            result = resolve(snap.influence(region), table)
            for a in result["awards"]:
                recomputed[a["player"]] += a["points"]
        self.assertEqual(recomputed, engine.totals())
        self.assertEqual(sum(recomputed.values()), sum(engine.totals().values()))


class TestMoveFromTieToEmpty(unittest.TestCase):
    """把一名棋子从平票区移往空区，手算前后两次结算的净得分变化。"""

    def test_net_change(self):
        engine = Engine(PLAYERS, TABLES, "frozen", CLOCK)
        engine.apply({"player": "红", "type": "place_piece", "region": "A"})
        engine.apply({"player": "蓝", "type": "place_piece", "region": "A"})

        before = preview_totals(engine.preview())
        # 手算：A 区平票各得 (5+3)//2=4，D 空区无奖，合计 8。
        self.assertEqual((before.get("红", 0), before.get("蓝", 0)), (4, 4))

        engine.apply({"player": "红", "type": "move_piece", "from_region": "A", "to_region": "D"})
        after = preview_totals(engine.preview())
        # 手算：A 区蓝独占 5，D 区红独占 5，合计 10。
        self.assertEqual((after.get("红", 0), after.get("蓝", 0)), (5, 5))

        # 净得分变化：红 +1，蓝 +1，总发放 +2。
        self.assertEqual(after.get("红", 0) - before.get("红", 0), 1)
        self.assertEqual(after.get("蓝", 0) - before.get("蓝", 0), 1)
        self.assertEqual(sum(after.values()) - sum(before.values()), 2)


class TestPhaseTablesFrozen(unittest.TestCase):
    """不同阶段采用各自已冻结的分值表。"""

    def test_phase_tables_are_frozen_on_advance(self):
        engine = Engine(PLAYERS, [[5, 3, 1], [8, 4, 2]], "immediate", CLOCK)
        engine.apply({"player": "红", "type": "place_piece", "region": "A"})
        self.assertEqual(engine.settlements[-1]["table"], [5, 3, 1])
        self.assertEqual(engine.settlements[-1]["awards"][0]["points"], 5)

        engine.apply({"type": "advance_phase"})
        # 阶段冻结后修改配置表，不影响本阶段结算。
        engine.phase_tables[1][0] = 100
        engine.apply({"player": "蓝", "type": "place_piece", "region": "A"})
        event = engine.settlements[-1]
        self.assertEqual(event["phase"], 2)
        self.assertEqual(event["table"], [8, 4, 2])
        self.assertEqual(sorted(a["points"] for a in event["awards"]), [6, 6])


class TestTurnOrderAndGridAnnotations(unittest.TestCase):
    """内存记录本轮次序；终局计分格标出所属玩家及公开时点。"""

    def test_turn_order_and_cells(self):
        engine = run("frozen")
        self.assertEqual(
            engine.turn_order,
            ["红", "蓝", "红", "蓝", "黄", "蓝", "黄", "黄", "黄"],
        )
        grid = engine.final_grid()
        self.assertTrue(grid)
        for cell in grid:
            self.assertEqual(cell["public_turn"], 10)
            self.assertEqual(cell["public_time"], "2026-12-04T12:00:00+00:00")
            if cell["status"] == "scored":
                self.assertIn(cell["player"], PLAYERS)
        empty = [c for c in grid if c["status"] == "empty"]
        self.assertEqual([c["region"] for c in empty], ["D"])


class TestReplayRetryEntry(unittest.TestCase):
    """关键操作存作回放，用重试入口逐步查看终局计分格。"""

    def test_replay_reproduces_grid(self):
        reference = run("frozen")
        engine, steps = replay_steps(OPS, PLAYERS, TABLES, "frozen", CLOCK)
        self.assertEqual(len(steps), len(OPS) + 1)
        for i, state in enumerate(steps):
            self.assertEqual(state["turn"], i)
        self.assertEqual(steps[-1]["grid"], reference.final_grid())

        # 重试入口：重置后重放同一日志，终局计分格不变。
        engine.reset()
        self.assertEqual(engine.turn_order, [])
        for op in OPS:
            engine.apply(op)
        self.assertEqual(engine.final_grid(), reference.final_grid())
        self.assertEqual(engine.totals(), EXPECTED["frozen"]["totals"])


if __name__ == "__main__":
    unittest.main()
