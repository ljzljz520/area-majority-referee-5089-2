#!/usr/bin/env python3
"""战局包总验收：
1. 每个场景用引擎按其配置复演 full_ops，总分/名次/计分格与场景 expect 对账；
2. 每个结算事件用 tools/handcalc.py 的独立算法按当时影响力重算（逐区独立复算）；
3. 配对战局的倒数第二手前缀逐行动相同、棋子数与试算分数相同；
4. 两张收官版图的地图文档只相差一条邻接边；
5. 所有手算账单区块通过独立核对器；
6. 源件构建出的地图与已提交载入文档一致。
结果写入 battle_pack/acceptance/pack_check_report.json。
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).parent))

import handcalc  # noqa: E402
from area_majority.engine import run_ops  # noqa: E402
from area_majority.mapspec import (  # noqa: E402
    MAPS_DIR,
    build_map_doc,
    load_map_spec,
    load_source,
)

PACK = ROOT / "battle_pack"
SCEN_DIR = PACK / "scenarios"
ACCEPT_DIR = PACK / "acceptance"
CLOCK = lambda: "2026-12-06T10:00:00+00:00"  # noqa: E731


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def grid_signature(grid):
    rows = []
    for c in grid:
        if c.get("status") == "empty":
            rows.append((c["region"], "empty", None, None, None, None, None))
        else:
            rows.append((
                c["region"], "scored", c["player"], c["points"],
                c["place"], bool(c["tied"]), c.get("tie_break"),
            ))
    return sorted(rows, key=lambda r: (r[0], r[4] or 0, str(r[2])))


def expect_signature(key):
    rows = []
    for c in key:
        if c.get("status") == "empty":
            rows.append((c["region"], "empty", None, None, None, None, None))
        else:
            rows.append((
                c["region"], "scored", c["player"], c["points"],
                c.get("place"), bool(c.get("tied")), c.get("tie_break"),
            ))
    return sorted(rows, key=lambda r: (r[0], r[4] or 0, str(r[2])))


def piece_counts(engine):
    counts = {p: 0 for p in engine.players}
    for pieces in engine.board_regions.values():
        for pc in pieces:
            counts[pc["player"]] += 1
    for pieces in engine.board_borders.values():
        for pc in pieces:
            counts[pc["player"]] += 1
    return counts


def event_recompute_problems(engine):
    problems = []
    for ev in engine.settlements:
        if ev["status"] != "scored":
            continue
        policy = ev.get("tie_policy", "split")
        expected = handcalc.independent_resolve(
            ev["influence"], ev["table"],
            incumbent=ev.get("incumbent") if policy == "incumbent" else None,
            neighbor_holder=ev.get("neighbor_holder") if policy == "adjacent" else None,
        )
        want = sorted((p, pts) for p, pts, *_ in expected)
        got = sorted((a["player"], a["points"]) for a in ev["awards"])
        if got != want:
            problems.append(
                f"{ev['region']} t{ev['turn']} 事件复算不符: 引擎 {got} vs 独立手算 {want}"
            )
    return problems


def run_scenario(doc, policy=None, links=None, ops=None):
    spec = load_map_spec(doc["map_id"])
    return run_ops(
        ops or doc["full_ops"], doc["players"], doc["phase_tables"],
        doc["mode"], CLOCK, map_spec=spec,
        tie_policy=policy or doc.get("tie_policy", "split"),
        adjacent_links=links if links is not None else doc.get("adjacent_links", {}),
    )


def main():
    report = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "checks": [], "ok": True}

    def check(name, ok, detail=""):
        report["checks"].append({"name": name, "ok": bool(ok), "detail": detail})
        if not ok:
            report["ok"] = False
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail and not ok else ""))

    manifest = load_json(PACK / "pack_manifest.json")
    scenarios = {s["id"]: load_json(SCEN_DIR / Path(s["file"]).name)
                 for s in manifest["scenarios"]}

    # 1. 账单独立核对
    bill_blocks = 0
    for bill_path in sorted((PACK / "hand_bills").glob("*.bill.json")):
        checked, problems = handcalc.check_bill(bill_path)
        bill_blocks += checked
        check(f"手算账单 {bill_path.name}", not problems, "; ".join(problems))
    report["handcalc_blocks"] = bill_blocks

    # 2. 每个场景主序列对账 + 逐事件复算
    engines = {}
    for sid, doc in scenarios.items():
        if sid == "action_order_reorder":
            continue  # 重排场景按 orders 分别复演，见第 4 组检查
        eng = run_scenario(doc)
        engines[sid] = eng
        exp = doc.get("expect", {})
        ok_tot = eng.totals() == exp.get("totals", eng.totals())
        check(f"{sid} 总分", ok_tot, f"engine={eng.totals()} expect={exp.get('totals')}")
        ok_rank = eng.ranking() == exp.get("ranking", eng.ranking())
        check(f"{sid} 名次", ok_rank, f"engine={eng.ranking()} expect={exp.get('ranking')}")
        if exp.get("grid_key"):
            ok_grid = grid_signature(eng.final_grid()) == expect_signature(exp["grid_key"])
            check(f"{sid} 终局计分格", ok_grid,
                  f"engine={grid_signature(eng.final_grid())} expect={expect_signature(exp['grid_key'])}")
        if exp.get("settlement_order"):
            order = [e["region"] for e in eng.settlements]
            check(f"{sid} 结算顺序", order == exp["settlement_order"], f"order={order}")
        probs = event_recompute_problems(eng)
        check(f"{sid} 逐事件独立复算", not probs, "; ".join(probs))
        # 总分 == 全部结算事件之和（逐区独立复算的汇总闭包）
        summed = {p: 0 for p in doc["players"]}
        for ev in eng.settlements:
            for a in ev["awards"]:
                summed[a["player"]] += a["points"]
        check(f"{sid} 总分=逐区之和", summed == eng.totals(), f"{summed} vs {eng.totals()}")

    # 3. two_region_lead 三条路由（两种结算 + 邻区联动）
    lead = scenarios["two_region_lead"]
    for route in lead["routes"]:
        eng = run_scenario(lead, policy=route["tie_policy"], links=route.get("adjacent_links", {}))
        exp = route["expect"]
        ok = eng.totals() == exp["totals"] and eng.ranking() == exp["ranking"]
        detail = f"totals={eng.totals()} ranking={eng.ranking()}"
        check(f"two_region_lead 路由 {route['route_id']}", ok, detail)
        probs = event_recompute_problems(eng)
        check(f"two_region_lead/{route['route_id']} 逐事件复算", not probs, "; ".join(probs))
        if route.get("settlement_order"):
            order = [e["region"] for e in eng.settlements]
            check(f"two_region_lead/{route['route_id']} 结算顺序",
                  order == route["settlement_order"], f"order={order}")
        for hl in route.get("cell_highlights", []):
            hit = [c for c in eng.final_grid()
                   if c["region"] == hl["region"] and c["player"] == hl["player"]
                   and c["points"] == hl["points"] and c.get("tie_break") == hl["tie_break"]]
            check(f"two_region_lead/{route['route_id']} 高亮格 {hl['region']}/{hl['player']}", bool(hit))

    # 4. action_order_reorder 两种顺序
    order_sc = scenarios["action_order_reorder"]
    for order in order_sc["orders"]:
        eng = run_scenario(order_sc, ops=order["full_ops"])
        exp = order["expect"]
        ok = eng.totals() == exp["totals"] and eng.ranking() == exp["ranking"]
        check(f"action_order {order['order_id']} 顺序账单", ok,
              f"totals={eng.totals()} ranking={eng.ranking()} expect={exp}")
        probs = event_recompute_problems(eng)
        check(f"action_order/{order['order_id']} 逐事件复算", not probs, "; ".join(probs))

    # 5. 平票裁定对：同起点指纹
    k, w = scenarios["tie_keep_incumbent"], scenarios["tie_wait_adjacent"]
    check("平票对 prefix_ops 逐行动相同", k["prefix_ops"] == w["prefix_ops"])
    check("平票对 final_hand 相同", k["final_hand"] == w["final_hand"])
    pk = run_ops(k["prefix_ops"], k["players"], k["phase_tables"], "frozen", CLOCK,
                 map_spec=load_map_spec(k["map_id"]))
    pw = run_ops(w["prefix_ops"], w["players"], w["phase_tables"], "frozen", CLOCK,
                 map_spec=load_map_spec(w["map_id"]))
    ck, cw = piece_counts(pk), piece_counts(pw)
    check("平票对 起点棋子数完全相同", ck == cw == k["start_fingerprint"]["piece_counts"],
          f"keep={ck} wait={cw} fp={k['start_fingerprint']['piece_counts']}")
    prev_k = {p: 0 for p in k["players"]}
    for r in pk.preview():
        for a in r["awards"]:
            prev_k[a["player"]] += a["points"]
    check("平票对 起点试算分数=指纹", prev_k == k["start_fingerprint"]["preview_totals_split"],
          f"preview={prev_k} fp={k['start_fingerprint']['preview_totals_split']}")
    check("平票对 两份指纹一致",
          k["start_fingerprint"]["piece_counts"] == w["start_fingerprint"]["piece_counts"]
          and k["start_fingerprint"]["preview_totals_split"] == w["start_fingerprint"]["preview_totals_split"])
    # 乙的邻区先于平票区且同一快照
    ew = engines["tie_wait_adjacent"]
    regions_order = [e["region"] for e in ew.settlements]
    idx_b, idx_a = regions_order.index("B"), regions_order.index("A")
    snap_b = next(e["snapshot_id"] for e in ew.settlements if e["region"] == "B")
    snap_a = next(e["snapshot_id"] for e in ew.settlements if e["region"] == "A")
    check("战局乙 B 先于 A 结算", idx_b < idx_a, f"order={regions_order}")
    check("战局乙 A/B 同一快照", snap_b == snap_a, f"snap={snap_b}/{snap_a}")

    # 6. 边缘改边对：同起点 + 只差一条边
    v1, v2 = scenarios["edge_reroute_v1_ring"], scenarios["edge_reroute_v2_reroute"]
    check("边缘对 prefix_ops 逐行动相同", v1["prefix_ops"] == v2["prefix_ops"])
    p1 = run_ops(v1["prefix_ops"], v1["players"], v1["phase_tables"], "frozen", CLOCK,
                 map_spec=load_map_spec(v1["map_id"]))
    p2 = run_ops(v2["prefix_ops"], v2["players"], v2["phase_tables"], "frozen", CLOCK,
                 map_spec=load_map_spec(v2["map_id"]))
    check("边缘对 起点棋子数相同", piece_counts(p1) == piece_counts(p2) == v1["start_fingerprint"]["piece_counts"])
    pv1 = {p: 0 for p in v1["players"]}
    for r in p1.preview():
        for a in r["awards"]:
            pv1[a["player"]] += a["points"]
    check("边缘对 起点试算 红5:蓝10", pv1 == {"红": 5, "蓝": 10}, f"preview={pv1}")
    doc1 = load_json(MAPS_DIR / "island_v1_ring.json")
    doc2 = load_json(MAPS_DIR / "island_v2_reroute.json")
    e1 = {tuple(e) for e in doc1["borders"]}
    e2 = {tuple(e) for e in doc2["borders"]}
    check("两版地图只替换一条边", len(e1 - e2) == 1 and len(e2 - e1) == 1
          and (e1 - e2) == {("A", "B")} and (e2 - e1) == {("A", "C")},
          f"old_only={e1 - e2} new_only={e2 - e1}")
    check("两版地图均四区连通", doc1["connectivity"]["connected"] and doc2["connectivity"]["connected"])
    # 改边后旧边行动被裁判拒绝、新边可用
    spec2 = load_map_spec("island_v2_reroute")
    from area_majority.engine import Engine, RuleError
    eng2 = Engine(v2["players"], v2["phase_tables"], "frozen", CLOCK, map_spec=spec2)
    eng2.apply(v2["prefix_ops"][0])  # 任意前置行动后边界表已建
    try:
        eng2.apply({"player": "红", "type": "place_shared", "border": ["A", "B"]})
        check("v2 拒绝已删除的 A-B 边", False)
    except RuleError:
        check("v2 拒绝已删除的 A-B 边", True)

    # 7. 源件构建结果与提交文档一致
    source = load_source()
    patch = load_json(PACK / "source" / "edge_edit_AB_to_AC.json")
    built_v1 = build_map_doc(source)
    built_v2 = build_map_doc(source, patch)
    check("源件构建 v1 与提交地图一致", built_v1 == doc1)
    check("源件+补丁构建 v2 与提交地图一致", built_v2 == doc2)

    # 8. 一项行动改变两个区多数（显式翻转断言）
    flip_doc = scenarios["two_region_double_flip"]

    def majority_holders(preview):
        holders = {}
        for r in preview:
            first = [a for a in r["awards"] if a["place"] == 1]
            holders[r["region"]] = (
                first[0]["player"] if len(first) == 1 and not first[0]["tied"] else None
            )
        return holders

    before_eng = run_ops(flip_doc["prefix_ops"], flip_doc["players"],
                         flip_doc["phase_tables"], "frozen", CLOCK,
                         map_spec=load_map_spec("island_v1_ring"))
    holder_before = majority_holders(before_eng.preview())
    check("双区翻转前 A 平票/B 蓝多数",
          holder_before["A"] is None and holder_before["B"] == "蓝", f"holders={holder_before}")
    holder_after = majority_holders(engines["two_region_double_flip"].preview())
    check("双区翻转后 A 红多数/B 平票",
          holder_after["A"] == "红" and holder_after["B"] is None, f"holders={holder_after}")

    ACCEPT_DIR.mkdir(parents=True, exist_ok=True)
    out = ACCEPT_DIR / "pack_check_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    passed = sum(1 for c in report["checks"] if c["ok"])
    print(f"\n验收 {passed}/{len(report['checks'])} 项通过；报告: {out.relative_to(ROOT)}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
