"""战局包回归测试：源件构建、地图版本、平票裁定对、改边对、双区翻转、
两区三路由、行动重排与分支枚举的关键不变量。

运行：python3 -m unittest discover -s tests -p 'test_*.py'
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from area_majority import server as server_mod  # noqa: E402
from area_majority.branches import build_scenario_report, build_full_report  # noqa: E402
from area_majority.engine import Engine, RuleError, run_ops  # noqa: E402
from area_majority.mapspec import (  # noqa: E402
    MAPS_DIR,
    build_map_doc,
    default_map_spec,
    load_map_spec,
    load_source,
)
from area_majority.scoring import resolve  # noqa: E402

PACK = ROOT / "battle_pack"
SCEN_DIR = PACK / "scenarios"
CLOCK = lambda: "2026-12-06T10:00:00+00:00"  # noqa: E731


def load_sid(sid):
    for path in sorted(SCEN_DIR.glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("id") == sid:
            return doc
    raise KeyError(sid)


def run_doc(doc, policy=None, links=None, ops=None):
    spec = load_map_spec(doc["map_id"])
    return run_ops(
        ops or doc["full_ops"], doc["players"], doc["phase_tables"],
        doc.get("mode", "frozen"), CLOCK, map_spec=spec,
        tie_policy=policy or doc.get("tie_policy", "split"),
        adjacent_links=links if links is not None else doc.get("adjacent_links", {}),
    )


def totals_of(engine):
    return engine.totals()


class TestMapSourceAndVersions(unittest.TestCase):
    def test_source_build_matches_committed_docs(self):
        source = load_source()
        patch = json.loads((PACK / "source" / "edge_edit_AB_to_AC.json").read_text(encoding="utf-8"))
        v1 = build_map_doc(source)
        v2 = build_map_doc(source, patch)
        committed_v1 = json.loads((MAPS_DIR / "island_v1_ring.json").read_text(encoding="utf-8"))
        committed_v2 = json.loads((MAPS_DIR / "island_v2_reroute.json").read_text(encoding="utf-8"))
        self.assertEqual(v1, committed_v1)
        self.assertEqual(v2, committed_v2)
        self.assertTrue(v1["connectivity"]["connected"])
        self.assertTrue(v2["connectivity"]["connected"])

    def test_two_versions_differ_by_exactly_one_edge(self):
        v1 = json.loads((MAPS_DIR / "island_v1_ring.json").read_text(encoding="utf-8"))
        v2 = json.loads((MAPS_DIR / "island_v2_reroute.json").read_text(encoding="utf-8"))
        e1 = {tuple(e) for e in v1["borders"]}
        e2 = {tuple(e) for e in v2["borders"]}
        self.assertEqual(e1 - e2, {("A", "B")})
        self.assertEqual(e2 - e1, {("A", "C")})
        self.assertEqual(e1 & e2, {("B", "C"), ("C", "D"), ("D", "A")})

    def test_default_spec_matches_island_constants(self):
        from area_majority.island import BORDERS, MAP, REGIONS, REGION_NAMES

        spec = default_map_spec()
        self.assertEqual(spec.map_id, "island_v1_ring")
        self.assertEqual(spec.regions, REGIONS)
        self.assertEqual(spec.names, REGION_NAMES)
        self.assertEqual([tuple(b) for b in spec.borders], list(BORDERS))
        self.assertEqual(set(spec.border_points), {"A-B", "B-C", "C-D", "A-D"})
        self.assertEqual(spec.border_points["A-D"], MAP["borderPoints"]["D-A"])
        self.assertEqual(spec.map["regions"]["A"]["d"], MAP["regions"]["A"]["d"])

    def test_v2_rejects_deleted_ab_edge(self):
        spec2 = load_map_spec("island_v2_reroute")
        doc = load_sid("edge_reroute_v2_reroute")
        eng = Engine(doc["players"], doc["phase_tables"], "frozen", CLOCK, map_spec=spec2)
        eng.apply(doc["prefix_ops"][0])
        with self.assertRaises(RuleError):
            eng.apply({"player": "红", "type": "place_shared", "border": ["A", "B"]})
        eng.apply({"player": "红", "type": "place_shared", "border": ["A", "C"]})
        self.assertIn("A-C", eng.board_borders)


class TestTieRulingPair(unittest.TestCase):
    def setUp(self):
        self.keep = load_sid("tie_keep_incumbent")
        self.wait = load_sid("tie_wait_adjacent")

    def test_identical_penultimate_start(self):
        self.assertEqual(self.keep["prefix_ops"], self.wait["prefix_ops"])
        self.assertEqual(self.keep["final_hand"], self.wait["final_hand"])
        pk = run_ops(self.keep["prefix_ops"], self.keep["players"], self.keep["phase_tables"],
                     "frozen", CLOCK, map_spec=load_map_spec("island_v1_ring"))
        counts = {p: 0 for p in self.keep["players"]}
        for buckets in (pk.board_regions.values(), pk.board_borders.values()):
            for pieces in buckets:
                for pc in pieces:
                    counts[pc["player"]] += 1
        self.assertEqual(counts, {"红": 2, "蓝": 5})
        preview_tot = {p: 0 for p in self.keep["players"]}
        for row in pk.preview():
            for a in row["awards"]:
                preview_tot[a["player"]] += a["points"]
        self.assertEqual(preview_tot, {"红": 5, "蓝": 15})
        self.assertEqual(self.keep["start_fingerprint"]["preview_totals_split"], preview_tot)
        self.assertEqual(self.wait["start_fingerprint"]["preview_totals_split"], preview_tot)

    def test_incumbent_ruling_keeps_a_for_red(self):
        eng = run_doc(self.keep)
        self.assertEqual(totals_of(eng), {"红": 10, "蓝": 13})
        self.assertEqual(eng.ranking(), ["蓝", "红"])
        a_red = [c for c in eng.final_grid() if c["region"] == "A" and c["player"] == "红"][0]
        self.assertEqual((a_red["points"], a_red["place"], a_red["tie_break"]), (5, 1, "incumbent"))
        a_blue = [c for c in eng.final_grid() if c["region"] == "A" and c["player"] == "蓝"][0]
        self.assertEqual((a_blue["points"], a_blue["tie_break"]), (3, "incumbent"))

    def test_adjacent_ruling_settles_b_first_same_snapshot(self):
        eng = run_doc(self.wait)
        self.assertEqual(totals_of(eng), {"红": 8, "蓝": 15})
        order = [e["region"] for e in eng.settlements]
        self.assertEqual(order, ["B", "A", "C", "D"])
        snap = {e["region"]: e["snapshot_id"] for e in eng.settlements}
        self.assertEqual(snap["A"], snap["B"])
        a_ev = next(e for e in eng.settlements if e["region"] == "A")
        self.assertEqual(a_ev["neighbor_holder"], "蓝")
        self.assertEqual(a_ev["tie_policy"], "adjacent")


class TestEdgeReroutePair(unittest.TestCase):
    def test_v1_reversal_v2_no_reversal(self):
        v1 = load_sid("edge_reroute_v1_ring")
        v2 = load_sid("edge_reroute_v2_reroute")
        self.assertEqual(v1["prefix_ops"], v2["prefix_ops"])
        e1 = run_doc(v1)
        e2 = run_doc(v2)
        self.assertEqual(e1.totals(), {"红": 13, "蓝": 10})
        self.assertEqual(e1.ranking(), ["红", "蓝"])
        self.assertEqual(e2.totals(), {"红": 8, "蓝": 10})
        self.assertEqual(e2.ranking(), ["蓝", "红"])

    def test_final_action_targets_map_specific_bridge(self):
        v1 = load_sid("edge_reroute_v1_ring")
        v2 = load_sid("edge_reroute_v2_reroute")
        self.assertEqual(v1["final_hand"]["border"], ["A", "B"])
        self.assertEqual(v2["final_hand"]["border"], ["A", "C"])


class TestDoubleFlip(unittest.TestCase):
    def test_one_action_flips_two_regions(self):
        doc = load_sid("two_region_double_flip")
        before = run_ops(doc["prefix_ops"], doc["players"], doc["phase_tables"], "frozen", CLOCK,
                         map_spec=load_map_spec("island_v1_ring"))

        def holders(engine):
            out = {}
            for row in engine.preview():
                first = [a for a in row["awards"] if a["place"] == 1]
                out[row["region"]] = first[0]["player"] if len(first) == 1 and not first[0]["tied"] else None
            return out

        self.assertEqual(holders(before), {"A": None, "B": "蓝", "C": None, "D": None})
        after = run_doc(doc)
        self.assertEqual(after.totals(), {"红": 13, "蓝": 11})
        grid = after.final_grid()
        b_tie = sorted((c["player"], c["points"]) for c in grid if c["region"] == "B" and c["status"] == "scored")
        self.assertEqual(b_tie, [("红", 4), ("蓝", 4)])
        self.assertTrue(any(c["region"] == "D" and c["status"] == "empty" for c in grid))


class TestTwoRegionLeadRoutes(unittest.TestCase):
    def setUp(self):
        self.doc = load_sid("two_region_lead")

    def test_split_route_equal_totals_and_four_four_cells(self):
        eng = run_doc(self.doc, policy="split", links={})
        self.assertEqual(eng.totals(), {"红": 13, "蓝": 13})
        for region in ("A", "B"):
            cells = sorted((c["player"], c["points"]) for c in eng.final_grid()
                           if c["region"] == region and c["status"] == "scored")
            self.assertEqual(cells, [("红", 4), ("蓝", 4)])

    def test_incumbent_route_keeps_control(self):
        eng = run_doc(self.doc, policy="incumbent", links={})
        hi = {(c["region"], c["player"]): (c["points"], c.get("tie_break")) for c in eng.final_grid()}
        self.assertEqual(hi[("A", "红")], (5, "incumbent"))
        self.assertEqual(hi[("A", "蓝")], (3, "incumbent"))
        self.assertEqual(hi[("B", "蓝")], (5, "incumbent"))
        self.assertEqual(hi[("B", "红")], (3, "incumbent"))
        self.assertEqual(eng.totals(), {"红": 13, "蓝": 13})

    def test_adjacent_route_order(self):
        route = next(r for r in self.doc["routes"] if r["route_id"] == "adjacent")
        eng = run_doc(self.doc, policy="adjacent", links=route["adjacent_links"])
        self.assertEqual([e["region"] for e in eng.settlements], ["D", "A", "C", "B"])


class TestReorder(unittest.TestCase):
    def test_xy_and_yx_bills(self):
        doc = load_sid("action_order_reorder")
        xy = next(o for o in doc["orders"] if o["order_id"] == "XY")
        yx = next(o for o in doc["orders"] if o["order_id"] == "YX")
        e_xy = run_doc(doc, ops=xy["full_ops"])
        e_yx = run_doc(doc, ops=yx["full_ops"])
        self.assertEqual(e_xy.totals(), {"红": 18, "蓝": 11})
        self.assertEqual(e_yx.totals(), {"红": 16, "蓝": 13})
        # 即时模式下四个落子各产生一次 A 区计分事件，入账序列与 event_bill 同构
        a_events_xy = [e for e in e_xy.settlements if e["region"] == "A" and e["status"] != "empty"]
        self.assertEqual([sum(a["points"] for a in ev["awards"] if a["player"] == "红")
                          for ev in a_events_xy], [5, 4, 5, 4])
        self.assertEqual([sum(a["points"] for a in ev["awards"] if a["player"] == "蓝")
                          for ev in a_events_xy], [0, 4, 3, 4])


class TestBranches(unittest.TestCase):
    def test_tie_prefix_enumerates_intended_and_alternatives(self):
        rep = build_scenario_report("tie_keep_incumbent")
        self.assertEqual(rep["candidate_branches"], 35)
        self.assertTrue(rep["intended_matches_expect"])
        self.assertEqual(rep["intended_branch_result"]["totals"], {"红": 10, "蓝": 13})
        # 同一目标分数存在不同末步（反推欠定的实证）
        labels = [b["op_label"] for b in rep["same_target_score_other_branches"]]
        self.assertTrue(any("影响标记" in x or "移动" in x for x in labels), labels)

    def test_full_report_evidence(self):
        report = build_full_report()
        self.assertEqual({e["scenario_id"] for e in report["tie_ruling_evidence"]},
                         {"tie_keep_incumbent", "tie_wait_adjacent"})
        for ev in report["tie_ruling_evidence"] + report["edge_reroute_evidence"]:
            self.assertTrue(ev["intended_matches_expect"])
        self.assertIn("edge_reroute_v2_reroute", report["scenario_reports"])


class TestScoringCompatibility(unittest.TestCase):
    def test_default_split_legacy_behavior(self):
        out = resolve({"红": 1, "蓝": 1}, [5, 3])
        self.assertEqual(sorted((a["player"], a["points"]) for a in out["awards"]),
                         [("红", 4), ("蓝", 4)])
        self.assertTrue(all(a["tie_break"] is None for a in out["awards"]))

    def test_incumbent_breaks_tie(self):
        out = resolve({"红": 1, "蓝": 1}, [5, 3], tie_policy="incumbent", incumbent="红")
        self.assertEqual([(a["player"], a["points"], a["place"], a["tie_break"]) for a in out["awards"]],
                         [("红", 5, 1, "incumbent"), ("蓝", 3, 2, "incumbent")])

    def test_adjacent_holder_breaks_tie(self):
        out = resolve({"红": 1, "蓝": 1}, [5, 3], tie_policy="adjacent", neighbor_holder="蓝")
        self.assertEqual(out["awards"][0]["player"], "蓝")
        self.assertEqual(out["awards"][0]["points"], 5)


class TestServerCompareWiring(unittest.TestCase):
    def test_compare_pairs(self):
        tie = server_mod._compare_pair("tie")
        self.assertEqual([s["totals"] for s in tie["sides"]],
                         [{"红": 10, "蓝": 13}, {"红": 8, "蓝": 15}])
        edge = server_mod._compare_pair("edge")
        self.assertEqual([s["totals"] for s in edge["sides"]],
                         [{"红": 13, "蓝": 10}, {"红": 8, "蓝": 10}])
        lead = server_mod._compare_pair("two_lead")
        self.assertEqual(len(lead["sides"]), 3)
        flip = server_mod._compare_pair("double_flip")
        self.assertEqual(flip["after"]["totals"], {"红": 13, "蓝": 11})

    def test_state_includes_preview_and_map(self):
        state = server_mod._state()
        self.assertIn("preview", state)
        self.assertEqual(state["map_id"], "island_v1_ring")
        self.assertTrue(state["map"]["connectivity"]["connected"])


if __name__ == "__main__":
    unittest.main()
