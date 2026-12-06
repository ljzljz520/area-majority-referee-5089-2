"""地图与边缘战局包的验收测试。

覆盖任务要求的全部可机检条件：
  - 可编辑地图源件 v1/v2 真实载入、四区连通、v2 严格只改一处输入（新增 A-C 边）；
  - controller 平票裁定的分值与标记；
  - 三个战局资源的全部预置分支与独立手算账单一致（verify_pack）；
  - 两个平票残局共享完全相同的倒数第二手分数与棋子数；
  - 每张终局版图的总分都等于逐区独立账单之和；
  - 一条边差异导致两套可复演顺序与名次逆转，跨图未知边被裁判拒绝；
  - 可行末步分支生成目录的数量与 v2 独有 A-C 分支结果；
  - 一项行动改变两个区多数；
  - 新 HTTP 操作入口（地图版本、战局包开局/分支/核对、并排核对、验收用例、SVG 稿）。
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from area_majority import server as server_mod  # noqa: E402
from area_majority.engine import Engine, RuleError  # noqa: E402
from area_majority.map_source import (  # noqa: E402
    MAP_SOURCES_DIR,
    diff_sources,
    load_map_source,
    list_map_sources,
    normalize,
    render_region_tile_svg,
    render_svg,
)
from area_majority.pack import (  # noqa: E402
    compare_edge_pair,
    enumerate_feasible_branches,
    load_scenario,
    run_branch,
    verify_pack,
    verify_scenario,
)
from area_majority.scoring import resolve  # noqa: E402

V1 = MAP_SOURCES_DIR / "island_four_v1.source.json"
V2 = MAP_SOURCES_DIR / "island_four_v2_acbridge.source.json"


def post_json(url, payload):
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def get_url(url):
    with urllib.request.urlopen(url, timeout=10) as resp:
        return resp.status, resp.headers.get("Content-Type", ""), resp.read()


class TestMapSources(unittest.TestCase):
    def test_both_versions_load_and_connected(self):
        v1 = load_map_source(V1)
        v2 = load_map_source(V2)
        self.assertEqual(v1["region_order"], ["A", "B", "C", "D"])
        self.assertEqual(v2["region_order"], ["A", "B", "C", "D"])
        self.assertTrue(all(r["d"] and r["label"] for r in v1["regions"].values()))
        self.assertTrue(all(r["d"] and r["label"] for r in v2["regions"].values()))
        self.assertEqual(v1["id"], "island-four-v1-ring")
        self.assertEqual(v2["id"], "island-four-v2-acbridge")

    def test_canonical_border_keys(self):
        v1 = load_map_source(V1)
        # 源件里 D-A 以 a=D,b=A 书写，规范化后必须是排序键 A-D。
        self.assertEqual(v1["border_keys"], ["A-B", "B-C", "C-D", "A-D"])
        self.assertIn("A-D", v1["border_points"])
        v2 = load_map_source(V2)
        self.assertEqual(v2["border_keys"], ["A-B", "B-C", "C-D", "A-D", "A-C"])
        self.assertEqual(v2["border_points"]["A-C"], [392.0, 306.0])

    def test_v2_is_exactly_one_input_change(self):
        diff = diff_sources(load_map_source(V1), load_map_source(V2))
        self.assertTrue(diff["one_input_change"], diff)
        self.assertEqual(diff["added_borders"], ["A-C"])
        self.assertEqual(diff["removed_borders"], [])
        self.assertEqual(diff["point_moved"], [])
        self.assertEqual(diff["region_changes"], [])
        self.assertFalse(diff["island_changed"])
        self.assertEqual(diff["affected_regions"], ["A", "C"])

    def test_source_catalog_and_svg_assets(self):
        ids = {m["id"] for m in list_map_sources()}
        self.assertIn("island-four-v1-ring", ids)
        self.assertIn("island-four-v2-acbridge", ids)
        svg1 = render_svg(load_map_source(V1))
        svg2 = render_svg(load_map_source(V2))
        self.assertTrue(svg1.startswith('<svg xmlns="http://www.w3.org/2000/svg"'))
        self.assertNotIn("A-C", svg1)
        self.assertIn("A-C", svg2)
        tile = render_region_tile_svg(load_map_source(V2), "A")
        self.assertIn("<svg", tile)
        self.assertIn("北岬", tile)

    def test_invalid_source_rejected(self):
        bad = {
            "schema": "area-majority-map-source/1",
            "id": "bad", "name": "坏图", "viewBox": "0 0 800 600",
            "island": "M0 0 Z",
            "regions": {"A": {"name": "甲", "d": "M0,0 Z", "label": [10, 10]}},
            "borders": [],
        }
        with self.assertRaises(Exception):
            normalize(bad)


class TestControllerTieRule(unittest.TestCase):
    def test_controller_keeps_top_place(self):
        res = resolve({"红": 2, "蓝": 2}, [5, 3, 1], "controller", "蓝")
        awards = res["awards"]
        leader = next(a for a in awards if a["player"] == "蓝")
        runner = next(a for a in awards if a["player"] == "红")
        self.assertEqual((leader["points"], leader["place"]), (5, 1))
        self.assertFalse(leader["tied"])
        self.assertTrue(leader["tie_broken"])
        self.assertEqual((runner["points"], runner["place"]), (3, 2))
        self.assertFalse(runner["tie_broken"])

    def test_controller_not_in_tied_group_falls_back_to_split(self):
        res = resolve({"红": 1, "蓝": 1}, [5, 3, 1], "controller", "黄")
        self.assertEqual(sorted(a["points"] for a in res["awards"]), [4, 4])
        self.assertTrue(all(a["tied"] for a in res["awards"]))

    def test_invalid_tie_rule(self):
        with self.assertRaises(ValueError):
            resolve({"红": 1}, [5, 3, 1], "magic", "红")
        with self.assertRaises(ValueError):
            Engine(["红"], [[5, 3, 1]], tie_rule="magic")

    def test_controller_for_c0_is_blue_in_a(self):
        scn = load_scenario("tie-shared-penultimate")
        eng = run_branch(scn, {"ops": [{"type": "end_scoring"}]}, tie_rule="controller")
        self.assertEqual(eng.controller_for("A"), "蓝")
        # 第 10 手蓝在 A 落子是最近一次影响 A 的行动；B/C 的最近行动分别是蓝 B 第6手、蓝 C 第9手。
        self.assertEqual(eng.controller_for("B"), "蓝")
        self.assertEqual(eng.controller_for("C"), "蓝")


class TestPackBills(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = verify_pack()
        cls.tie = load_scenario("tie-shared-penultimate")
        cls.edge = load_scenario("edge-pair-one-border")
        cls.lead = load_scenario("two-region-lead-branch")

    def test_verify_pack_all_ok(self):
        self.assertTrue(self.report["ok"], json.dumps(self.report, ensure_ascii=False, indent=2))
        branch_count = 0
        for res in self.report["resources"]:
            rep = verify_scenario(load_scenario(res["id"]))
            for br in rep["branches"]:
                branch_count += 1
                self.assertEqual(br["status"], "ok", f"{res['id']}/{br['id']}: {br.get('problems')}")
        self.assertEqual(branch_count, 9)

    def test_shared_checkpoint_identical_ledger(self):
        from area_majority.pack import checkpoint_ledger
        ledger_tie = checkpoint_ledger(self.tie)
        ledger_edge = checkpoint_ledger(self.edge)
        self.assertEqual(self.tie["prefix_ops"], self.edge["prefix_ops"])
        self.assertEqual(ledger_tie["checkpoint_turn"], 10)
        self.assertEqual(ledger_tie["provisional_totals"], {"红": 12, "蓝": 12})
        self.assertEqual(ledger_tie["piece_counts"], {"红": 5, "蓝": 5})
        self.assertEqual(ledger_tie["influence"], {
            "A": {"红": 2, "蓝": 2}, "B": {"红": 1, "蓝": 2},
            "C": {"红": 2, "蓝": 1}, "D": {}})
        self.assertEqual(
            {k: ledger_tie[k] for k in ("provisional_totals", "piece_counts", "influence")},
            {k: ledger_edge[k] for k in ("provisional_totals", "piece_counts", "influence")},
        )

    def test_tie_game_two_settlements_numbers(self):
        ctrl = run_branch(self.tie, next(b for b in self.tie["branches"] if b["id"] == "controller_keep"))
        split = run_branch(self.tie, next(b for b in self.tie["branches"] if b["id"] == "split_reference"))
        cascade = run_branch(self.tie, next(b for b in self.tie["branches"] if b["id"] == "neighbor_recompute"))
        self.assertEqual(ctrl.totals(), {"红": 11, "蓝": 13})
        self.assertEqual(ctrl.ranking(), ["蓝", "红"])
        self.assertEqual(split.totals(), {"红": 12, "蓝": 12})
        self.assertEqual(split.ranking(), ["红", "蓝"])
        self.assertEqual(cascade.totals(), {"红": 14, "蓝": 10})
        self.assertEqual(cascade.ranking(), ["红", "蓝"])

    def test_every_final_total_equals_region_bill_sum(self):
        """总分可逐区独立复算：每个已核对分支的 region_bills 奖项之和 == 引擎总分。"""
        for scn in (self.tie, self.edge, self.lead):
            for branch in scn["branches"]:
                expected = branch.get("expected")
                if not expected or "totals" not in expected:
                    continue
                tie_rule = expected.get("tie_rule") or branch.get("tie_rule") or "split"
                eng = run_branch(scn, branch, tie_rule=tie_rule)
                bill_sum = {p: 0 for p in eng.players}
                for bill in eng.region_bills():
                    for award in bill["awards"]:
                        bill_sum[award["player"]] += award["points"]
                self.assertEqual(bill_sum, eng.totals(),
                                 f"{scn['id']}/{branch['id']} 逐区账单无法复算总分")
                self.assertEqual(eng.totals(), expected["totals"])

    def test_immediate_neighbor_cascade_same_snapshot(self):
        eng = Engine(self.tie["players"], self.tie["phase_tables"], mode="immediate")
        for op in self.tie["prefix_ops"]:
            eng.apply(op)
        eng.apply({"player": "红", "type": "place_shared", "border": ["A", "B"]})
        last = eng.settlements[-2:]
        self.assertEqual([e["region"] for e in last], ["A", "B"])
        self.assertEqual([e["turn"] for e in last], [11, 11])
        self.assertEqual(last[0]["snapshot_id"], last[1]["snapshot_id"])

    def test_two_region_lead_two_settlements_reverse(self):
        alpha = run_branch(self.lead, next(b for b in self.lead["branches"]
                                           if b["id"] == "settle_alpha_red_ties_A"))
        beta = run_branch(self.lead, next(b for b in self.lead["branches"]
                                          if b["id"] == "settle_beta_blue_ties_B"))
        self.assertEqual(alpha.totals(), {"红": 9, "蓝": 7, "黄": 5})
        self.assertEqual(alpha.ranking(), ["红", "蓝", "黄"])
        self.assertEqual(beta.totals(), {"红": 7, "蓝": 9, "黄": 5})
        self.assertEqual(beta.ranking(), ["蓝", "红", "黄"])
        self.assertEqual(alpha.ranking()[0], "红")
        self.assertEqual(beta.ranking()[0], "蓝")


class TestEdgePairComparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pair = compare_edge_pair()

    def test_diff_and_reversal(self):
        d = self.pair["diff"]
        self.assertTrue(d["one_input_change"])
        self.assertEqual(d["added_borders"], ["A-C"])
        self.assertTrue(self.pair["reversal"]["rankings_reverse"])
        self.assertEqual(self.pair["reversal"]["map_a_ranking"], ["蓝", "红"])
        self.assertEqual(self.pair["reversal"]["map_b_ranking"], ["红", "蓝"])
        self.assertEqual([c["totals"] for c in self.pair["cards"]],
                         [{"红": 11, "蓝": 13}, {"红": 13, "蓝": 11}])
        self.assertEqual([c["map_id"] for c in self.pair["cards"]],
                         ["island-four-v1-ring", "island-four-v2-acbridge"])

    def test_cross_boundary_rejected_on_v1_accepted_on_v2(self):
        cross = self.pair["cross_boundary"]
        self.assertIn("rejected", cross["on_map_a"])
        self.assertEqual(cross["on_map_a"]["rejected"], "RuleError")
        self.assertIn("未知边界", cross["on_map_a"]["error"])
        self.assertIn("'A', 'C'", cross["on_map_a"]["error"])
        self.assertEqual(cross["on_map_b"], {"totals": {"红": 13, "蓝": 11},
                                             "ranking": ["红", "蓝"]})

    def test_preset_edge_branches_match_hand_bill(self):
        scn = load_scenario("edge-pair-one-border")
        for bid in ("ring_s1_blue_A", "ac_bridge_s2_red"):
            branch = next(b for b in scn["branches"] if b["id"] == bid)
            eng = run_branch(scn, branch)
            self.assertEqual(eng.totals(), branch["expected"]["totals"])
            self.assertEqual(eng.ranking(), branch["expected"]["ranking"])

    def test_feasible_branch_catalog(self):
        scn = load_scenario("edge-pair-one-border")
        cat_v1 = enumerate_feasible_branches(scn, map_spec=load_map_source(V1))
        cat_v2 = enumerate_feasible_branches(scn, map_spec=load_map_source(V2))
        ok_v1 = [b for b in cat_v1["branches"] if b.get("ok")]
        ok_v2 = [b for b in cat_v2["branches"] if b.get("ok")]
        # 动作空间：区域放子/标记各 8、边共享 v1=8/v2=10、10 枚已有棋子各 3 个移动目标 = 30。
        self.assertEqual(len(cat_v1["branches"]), 54)
        self.assertEqual(len(cat_v2["branches"]), 56)
        self.assertEqual(len(ok_v1), 54)
        self.assertEqual(len(ok_v2), 56)
        ac_red = [b for b in ok_v2
                  if b["op"].get("type") == "place_shared" and b["op"].get("border") == ["A", "C"]
                  and b["op"].get("player") == "红"]
        self.assertEqual(len(ac_red), 1)
        self.assertEqual(ac_red[0]["totals"], {"红": 13, "蓝": 11})
        self.assertEqual(ac_red[0]["ranking"], ["红", "蓝"])
        # v1 目录中不存在 A-C 边动作。
        self.assertFalse([b for b in ok_v1 if b["op"].get("border") == ["A", "C"]])


class TestOneActionTwoRegionsCase(unittest.TestCase):
    def test_holder_flip(self):
        eng = Engine(["红", "蓝", "黄"], [[5, 3, 1]])
        eng.apply({"player": "红", "type": "place_piece", "region": "A"})
        eng.apply({"player": "蓝", "type": "place_piece", "region": "A"})
        eng.apply({"player": "黄", "type": "place_piece", "region": "B"})

        def holders():
            out = {}
            for bill in eng.preview():
                first = [a for a in bill["awards"] if a["place"] == 1]
                out[bill["region"]] = first[0]["player"] if len(first) == 1 and not first[0]["tied"] else None
            return out

        before = holders()
        eng.apply({"player": "红", "type": "place_shared", "border": ["A", "B"]})
        after = holders()
        self.assertEqual(before, {"A": None, "B": "黄", "C": None, "D": None})
        self.assertEqual(after, {"A": "红", "B": None, "C": None, "D": None})


class TestHandBillLedgerFile(unittest.TestCase):
    def test_hand_bills_json_present_and_consistent(self):
        ledger_path = ROOT / "battle_pack" / "hand_bills.json"
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        self.assertIn("rules", ledger)
        text = ledger_path.read_text(encoding="utf-8")
        self.assertIn("= 14", text)  # 局二红总分算术式
        self.assertTrue((ROOT / "battle_pack" / "pack_manifest.json").exists())
        self.assertTrue((ROOT / "battle_pack" / "demos" / "step_demo.py").exists())
        self.assertTrue((ROOT / "scripts" / "verify_pack.py").exists())
        self.assertTrue((ROOT / "scripts" / "build_map_assets.py").exists())

        # 独立手账中的每个数字账单必须与可复演场景分支的 expected 一致。
        scenarios = {s["id"]: s for s in (
            load_scenario("tie-shared-penultimate"),
            load_scenario("edge-pair-one-border"),
            load_scenario("two-region-lead-branch"),
        )}
        for bill in ledger["bills"]:
            scn = scenarios[bill["resource"]]
            branch = next(b for b in scn["branches"] if b["id"] == bill["branch"])
            self.assertEqual(bill["totals"], branch["expected"]["totals"],
                             f"手账 {bill['resource']}/{bill['branch']} 总分与分支预期不符")
            self.assertEqual(bill["ranking"], branch["expected"]["ranking"],
                             f"手账 {bill['resource']}/{bill['branch']} 名次与分支预期不符")
        c0 = ledger["shared_checkpoint_C0"]
        self.assertEqual(c0["provisional_bill_split"]["totals"], {"红": 12, "蓝": 12})
        self.assertEqual(c0["piece_counts"], {"红": 5, "蓝": 5})


class TestFrontendSourceGuards(unittest.TestCase):
    def test_index_contains_pack_entry_points(self):
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        for marker in ('id="packSelect"', 'id="btnPackLoad"', 'id="btnCompare"',
                      'id="btnAccept"', 'id="regionBills"', 'id="compareWrap"',
                      "/api/pack/branch", "/api/compare/edge", "/api/acceptance/case",
                      "/api/map/load", "/api/tie_rule", "/api/map/draft.svg"):
            self.assertIn(marker, html, f"前端缺少入口 {marker}")

    @unittest.skipUnless(shutil.which("node"), "环境无 node，跳过内联 JS 语法检查")
    def test_inline_js_syntax(self):
        import re
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        script = re.search(r"<script>(.*)</script>", html, re.S).group(1)
        tmp = Path("/tmp/ui_inline_check.js")
        tmp.write_text(script, encoding="utf-8")
        proc = subprocess.run(["node", "--check", str(tmp)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)


class TestHTTPEntry(unittest.TestCase):
    """起一个随机端口的真实 HTTP 服务，验证接回操作入口的全部新路由。"""

    server = None
    thread = None
    base = None

    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), server_mod.Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def test_01_page_and_map_payload(self):
        status, ctype, body = get_url(self.base + "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn("区域多数".encode("utf-8"), body)
        status, _, body = get_url(self.base + "/api/map")
        self.assertEqual(status, 200)
        data = json.loads(body.decode("utf-8"))
        self.assertEqual(data["map"]["id"], "island-four-v1-ring")
        self.assertEqual(data["map"]["region_order"], ["A", "B", "C", "D"])
        self.assertIn("A-D", data["map"]["borderPoints"])
        self.assertGreaterEqual(len(data["maps"]), 2)

    def test_02_pack_catalog_load_and_branch(self):
        status, rep = post_json(self.base + "/api/pack", {})
        self.assertEqual(status, 200)
        ids = {r["id"] for r in rep["resources"]}
        self.assertEqual(ids, {"tie-shared-penultimate", "edge-pair-one-border",
                               "two-region-lead-branch"})
        tie_res = next(r for r in rep["resources"] if r["id"] == "tie-shared-penultimate")
        self.assertEqual(tie_res["checkpoint_turn"], 10)
        self.assertEqual(len(tie_res["branches"]), 3)

        status, state = post_json(self.base + "/api/pack/load",
                                  {"id": "tie-shared-penultimate", "tie_rule": "split"})
        self.assertEqual(status, 200)
        self.assertEqual(state["turn"], 10)
        self.assertEqual(state["pack_ctx"]["checkpoint"]["turn"], 10)
        self.assertEqual(state["pack_ctx"]["checkpoint"]["provisional_totals"],
                         {"红": 12, "蓝": 12})
        self.assertEqual(state["totals"], {"红": 0, "蓝": 0})  # 尚未终局结算

        status, result = post_json(self.base + "/api/pack/branch",
                                   {"id": "tie-shared-penultimate",
                                    "branch_id": "controller_keep"})
        self.assertEqual(status, 200)
        self.assertEqual(result["pack_result"]["status"], "ok")
        self.assertEqual(result["pack_result"]["problems"], [])
        self.assertEqual(result["pack_result"]["totals"], {"红": 11, "蓝": 13})
        self.assertEqual(result["pack_result"]["ranking"], ["蓝", "红"])
        self.assertTrue(result["ended"])
        self.assertTrue(any(c.get("tie_broken") for c in result["grid"]))

        status, result = post_json(self.base + "/api/pack/branch",
                                   {"id": "tie-shared-penultimate",
                                    "branch_id": "neighbor_recompute"})
        self.assertEqual(result["pack_result"]["totals"], {"红": 14, "蓝": 10})

    def test_03_pack_verify_route(self):
        status, rep = post_json(self.base + "/api/pack/verify", {})
        self.assertEqual(status, 200)
        self.assertTrue(rep["ok"])

    def test_04_compare_edge_route(self):
        status, cmp = post_json(self.base + "/api/compare/edge", {})
        self.assertEqual(status, 200)
        self.assertTrue(cmp["diff"]["one_input_change"])
        self.assertTrue(cmp["reversal"]["rankings_reverse"])
        self.assertEqual(cmp["cards"][0]["totals"], {"红": 11, "蓝": 13})
        self.assertEqual(cmp["cards"][1]["totals"], {"红": 13, "蓝": 11})

    def test_05_acceptance_route(self):
        status, state = post_json(self.base + "/api/acceptance/case", {})
        self.assertEqual(status, 200)
        acc = state["acceptance"]
        self.assertTrue(acc["changes_two_regions"])
        self.assertEqual(acc["before_holders"], {"A": None, "B": "黄", "C": None, "D": None})
        self.assertEqual(acc["after_holders"], {"A": "红", "B": None, "C": None, "D": None})

    def test_06_map_load_real_flow_and_boundary_enforcement(self):
        status, state = post_json(self.base + "/api/map/load", {"id": "island-four-v2-acbridge"})
        self.assertEqual(status, 200)
        self.assertIn("A-C", state["map"]["borderPoints"])
        status, action = post_json(self.base + "/api/action",
                                   {"player": "红", "type": "place_shared", "border": ["A", "C"]})
        self.assertEqual(status, 200, action)
        self.assertEqual(len(action["board"]["borders"]["A-C"]), 1)

        status, _ = post_json(self.base + "/api/map/load", {"id": "island-four-v1-ring"})
        self.assertEqual(status, 200)
        status, err = post_json(self.base + "/api/action",
                                {"player": "红", "type": "place_shared", "border": ["A", "C"]})
        self.assertEqual(status, 400)
        self.assertIn("未知边界", err["error"])

    def test_07_draft_svg_route(self):
        status, ctype, body = get_url(
            self.base + "/api/map/draft.svg?id=island-four-v2-acbridge")
        self.assertEqual(status, 200)
        self.assertIn("image/svg+xml", ctype)
        self.assertIn(b"A-C", body)

    def test_08_tie_rule_route_and_reset(self):
        status, state = post_json(self.base + "/api/tie_rule", {"tie_rule": "controller"})
        self.assertEqual(status, 200)
        self.assertEqual(state["tie_rule"], "controller")
        status, state = post_json(self.base + "/api/reset", {})
        self.assertEqual(status, 200)
        self.assertEqual(state["turn"], 0)
        self.assertEqual(state["tie_rule"], "controller")  # reset 保留裁定配置
        status, err = post_json(self.base + "/api/tie_rule", {"tie_rule": "bogus"})
        self.assertEqual(status, 400)
        self.assertIn("平票裁定", err["error"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
