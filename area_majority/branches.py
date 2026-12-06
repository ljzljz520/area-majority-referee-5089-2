"""从倒数第二手前缀枚举合法末步分支，生成可复演的对照版图证据。

两种残局构造方法论的边界条件（详见 battle_pack/demos/methodology.md）：

1. 按终局得分反推残局（back-solve）：只给定终局总分/名次，倒推“最后一手是什么”。
   这是欠定问题——同一个分数可以由多个不同末步、甚至不同地图边产生。
2. 从可行末步分支生成对照版图（branch-first）：固定已发生的前缀（倒数第二手局面），
   枚举所有规则允许的最后一手，逐分支交给裁判复演，得到一组可复演的对照结果。

本模块对 open_at=penultimate_hand 的战局执行方法 2，并在报告中显式给出
“与目标终局同分但末步不同”的分支，作为方法 1 欠定性的实证。
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .engine import Engine, run_ops
from .mapspec import MAPS_DIR, load_map_spec

ROOT = Path(__file__).resolve().parent.parent
PACK_DIR = ROOT / "battle_pack"
SCEN_DIR = PACK_DIR / "scenarios"
BRANCH_DIR = PACK_DIR / "branches"

CLOCK = lambda: "2026-12-06T10:00:00+00:00"  # noqa: E731


@dataclass
class Branch:
    branch_id: str
    op: dict[str, Any]
    op_label: str
    totals: dict[str, int]
    ranking: list[str]
    region_awards: dict[str, list[dict[str, Any]]]
    majority_holders: dict[str, str | None]
    matches_intended: bool


def load_scenario(scenario_id: str) -> dict[str, Any]:
    for path in sorted(SCEN_DIR.glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("id") == scenario_id:
            return doc
    raise FileNotFoundError(f"战局不存在: {scenario_id}")


def _op_label(op: dict[str, Any], names: dict[str, str]) -> str:
    p = op.get("player", "?")
    kind = op["type"]
    if kind == "place_piece":
        return f"{p} 在 {names.get(op['region'], op['region'])} 放棋子"
    if kind == "place_marker":
        return f"{p} 在 {names.get(op['region'], op['region'])} 放影响标记"
    if kind == "place_shared":
        a, b = op["border"]
        return f"{p} 在 {a}-{b} 桥放共享棋子"
    if kind == "move_piece":
        return f"{p} 把棋子 {op['from_region']}→{op['to_region']} 移动"
    if kind == "remove_shared":
        a, b = op["border"]
        return f"{p} 移除 {a}-{b} 桥上的共享棋子"
    if kind == "end_scoring":
        return "不增子，直接结束计分"
    return kind


def candidate_final_ops(engine: Engine) -> list[dict[str, Any]]:
    """按当前（倒数第二手）棋盘枚举所有规则允许的最后一手候选。"""
    ops: list[dict[str, Any]] = []
    regions = engine.map.regions
    borders = engine.map.borders

    for player in engine.players:
        for region in regions:
            ops.append({"player": player, "type": "place_piece", "region": region})
            ops.append({"player": player, "type": "place_marker", "region": region})
        for a, b in borders:
            ops.append({"player": player, "type": "place_shared", "border": [a, b]})
        for src in regions:
            if any(pc["player"] == player and pc["kind"] == "piece"
                   for pc in engine.board_regions[src]):
                for dst in regions:
                    if dst != src:
                        ops.append({
                            "player": player, "type": "move_piece",
                            "from_region": src, "to_region": dst,
                        })
        for key, pieces in engine.board_borders.items():
            a, b = key.split("-")
            if any(pc["player"] == player for pc in pieces):
                ops.append({"player": player, "type": "remove_shared", "border": [a, b]})

    ops.append({"type": "end_scoring"})
    return ops


def _majority_holders(settlements: list[dict[str, Any]]) -> dict[str, str | None]:
    holders: dict[str, str | None] = {}
    by_region: dict[str, list[dict[str, Any]]] = {}
    for ev in settlements:
        by_region.setdefault(ev["region"], []).extend(ev["awards"])
    for region, awards in by_region.items():
        first = [a for a in awards if a["place"] == 1]
        holders[region] = first[0]["player"] if len(first) == 1 and not first[0]["tied"] else None
    return holders


def enumerate_branches(scenario: dict[str, Any], policy: str | None = None,
                       links: dict[str, str] | None = None) -> list[Branch]:
    """固定 scenario.prefix_ops，枚举末步并逐分支复演到终局。"""
    spec = load_map_spec(scenario["map_id"])
    players = scenario["players"]
    tables = scenario["phase_tables"]
    mode = scenario.get("mode", "frozen")
    use_policy = policy or scenario.get("tie_policy", "split")
    use_links = links if links is not None else scenario.get("adjacent_links", {})
    names = spec.names

    prefix_engine = run_ops(
        scenario["prefix_ops"], players, tables, mode, CLOCK,
        map_spec=spec, tie_policy=use_policy, adjacent_links=use_links,
    )

    intended = scenario.get("final_hand")
    intended_key = json.dumps(intended, ensure_ascii=False, sort_keys=True) if intended else None

    branches: list[Branch] = []
    for i, op in enumerate(candidate_final_ops(prefix_engine), start=1):
        seq = list(scenario["prefix_ops"]) + [op]
        if op["type"] != "end_scoring":
            seq.append({"type": "end_scoring"})
        eng = run_ops(seq, players, tables, mode, CLOCK, map_spec=spec,
                      tie_policy=use_policy, adjacent_links=use_links)
        region_awards: dict[str, list[dict[str, Any]]] = {}
        for ev in eng.settlements:
            region_awards.setdefault(ev["region"], []).extend(ev["awards"])
        op_key = json.dumps({k: v for k, v in op.items() if k != "type"} | {"type": op["type"]},
                            ensure_ascii=False, sort_keys=True)
        branches.append(Branch(
            branch_id=f"B{i:02d}",
            op=op,
            op_label=_op_label(op, names),
            totals=eng.totals(),
            ranking=eng.ranking(),
            region_awards=region_awards,
            majority_holders=_majority_holders(eng.settlements),
            matches_intended=(intended_key is not None and op_key == intended_key),
        ))
    return branches


def outcome_groups(branches: list[Branch]) -> list[dict[str, Any]]:
    groups: dict[str, dict[str, Any]] = {}
    for b in branches:
        key = json.dumps({"totals": b.totals, "ranking": b.ranking}, ensure_ascii=False, sort_keys=True)
        g = groups.setdefault(key, {
            "totals": b.totals, "ranking": b.ranking,
            "branch_ids": [], "labels": [],
        })
        g["branch_ids"].append(b.branch_id)
        g["labels"].append(b.op_label)
    return sorted(groups.values(), key=lambda g: (-sum(g["totals"].values()), g["branch_ids"][0]))


def build_scenario_report(scenario_id: str) -> dict[str, Any]:
    scenario = load_scenario(scenario_id)
    branches = enumerate_branches(scenario)
    intended_branches = [b for b in branches if b.matches_intended]
    expected = scenario.get("expect", {})
    intended_ok = False
    intended_result = None
    if intended_branches:
        ib = intended_branches[0]
        intended_result = {"totals": ib.totals, "ranking": ib.ranking}
        intended_ok = (ib.totals == expected.get("totals", ib.totals)
                       and ib.ranking == expected.get("ranking", ib.ranking))

    target_totals = expected.get("totals")
    same_score_other = []
    if target_totals:
        for b in branches:
            if b.matches_intended:
                continue
            if b.totals == target_totals:
                same_score_other.append({
                    "branch_id": b.branch_id, "op_label": b.op_label,
                    "op": b.op, "totals": b.totals, "ranking": b.ranking,
                })

    return {
        "scenario_id": scenario_id,
        "title": scenario.get("title"),
        "map_id": scenario["map_id"],
        "tie_policy": scenario.get("tie_policy", "split"),
        "adjacent_links": scenario.get("adjacent_links", {}),
        "prefix_turns": len(scenario["prefix_ops"]),
        "candidate_branches": len(branches),
        "intended_final_hand": scenario.get("final_hand"),
        "intended_branch_result": intended_result,
        "intended_matches_expect": intended_ok,
        "outcome_groups": outcome_groups(branches),
        "same_target_score_other_branches": same_score_other,
        "branches": [asdict(b) for b in branches],
    }


def build_full_report() -> dict[str, Any]:
    """为所有带 final_hand 的倒数第二手战局生成分支报告（重排场景用队列编辑器）。"""
    reports = {}
    for path in sorted(SCEN_DIR.glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("open_at") == "penultimate_hand" and doc.get("final_hand"):
            reports[doc["id"]] = build_scenario_report(doc["id"])

    # 方法论实证：平票对同一前缀在三种裁定下的三条 intended 分支结果。
    tie_evidence = []
    for sid in ("tie_keep_incumbent", "tie_wait_adjacent"):
        doc = load_scenario(sid)
        rep = build_scenario_report(sid)
        tie_evidence.append({
            "scenario_id": sid,
            "tie_policy": doc["tie_policy"],
            "adjacent_links": doc.get("adjacent_links", {}),
            "intended_result": rep["intended_branch_result"],
            "intended_matches_expect": rep["intended_matches_expect"],
        })

    # 边缘对：同一起点前缀、同一类末手（红在 AB/AC 桥放共享），仅地图一条边不同。
    edge_evidence = []
    for sid in ("edge_reroute_v1_ring", "edge_reroute_v2_reroute"):
        rep = build_scenario_report(sid)
        edge_evidence.append({
            "scenario_id": sid,
            "map_id": load_scenario(sid)["map_id"],
            "intended_result": rep["intended_branch_result"],
            "intended_matches_expect": rep["intended_matches_expect"],
        })

    return {
        "schema": "area-majority-branch-report/v1",
        "method_note": (
            "branch-first：固定前缀枚举合法末步并逐分支复演；"
            "same_target_score_other_branches 非空即证明按终局得分反推残局欠定。"
        ),
        "tie_ruling_evidence": tie_evidence,
        "edge_reroute_evidence": edge_evidence,
        "scenario_reports": reports,
    }


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="area_majority branches",
                                     description="从倒数第二手前缀枚举末步分支")
    parser.add_argument("scenario", nargs="?", help="战局 id；省略则生成全包分支报告")
    parser.add_argument("--out", default=str(BRANCH_DIR / "branch_report.json"))
    args = parser.parse_args(argv)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if args.scenario:
        report = build_scenario_report(args.scenario)
    else:
        report = build_full_report()
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.scenario:
        print(f"战局 {args.scenario}: {report['candidate_branches']} 个合法末步分支")
        print(f"  预期末手结果: {report['intended_branch_result']} "
              f"与场景 expect 一致={report['intended_matches_expect']}")
        print(f"  与目标同分的其他末步: {len(report['same_target_score_other_branches'])} 个")
        for g in report["outcome_groups"]:
            print(f"  结局 {g['totals']} 名次 {g['ranking']} -> {len(g['branch_ids'])} 分支")
    else:
        for sid, rep in report["scenario_reports"].items():
            print(f"{sid}: {rep['candidate_branches']} 分支, "
                  f"预期一致={rep['intended_matches_expect']}, "
                  f"同分异路={len(rep['same_target_score_other_branches'])}")
    print(f"分支报告已写入: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
