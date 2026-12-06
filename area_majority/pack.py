"""地图与边缘战局包：可编辑残局资源、倒数第二手 checkpoint、分支运行、
独立手账核对，以及"只差一条邻接边"的跨图对照与可行末步分支生成。

战局包资源全部是 ``battle_pack/scenarios/*.json`` 源件，不依赖任何反推结果；
本模块只负责把源件接到引擎操作入口并产出可复演的行动顺序与账单。
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from .engine import Engine, normalize_cells
from .map_source import (
    MAP_SOURCES_DIR,
    REPO_ROOT,
    diff_sources,
    list_map_sources,
    load_map_by_id,
    load_raw,
    normalize,
)

PACK_DIR = REPO_ROOT / "battle_pack"
SCENARIO_DIR = PACK_DIR / "scenarios"
MANIFEST = PACK_DIR / "pack_manifest.json"


class PackError(ValueError):
    pass


def load_manifest():
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def resolve_map_ref(ref):
    """场景里的 map_source 可以是仓库相对路径、map_sources 文件名或地图 id。"""
    if isinstance(ref, dict):
        return normalize(copy.deepcopy(ref)), None
    text = str(ref)
    candidate = Path(text)
    if not candidate.is_absolute():
        repo_candidate = REPO_ROOT / text
        if repo_candidate.exists():
            candidate = repo_candidate
        else:
            candidate = MAP_SOURCES_DIR / text
    if candidate.exists() and candidate.suffix == ".json":
        data = load_raw(candidate)
        if data.get("schema", "").startswith("area-majority-map-source"):
            return normalize(data), candidate
    spec, path = load_map_by_id(text)
    return spec, path


def load_scenario(scenario_id_or_path):
    path = Path(scenario_id_or_path)
    if not path.is_absolute() and not path.exists():
        direct = SCENARIO_DIR / f"{scenario_id_or_path}.json"
        if direct.exists():
            path = direct
        elif (SCENARIO_DIR / scenario_id_or_path).exists():
            path = SCENARIO_DIR / scenario_id_or_path
    if not path.exists():
        hits = [p for p in SCENARIO_DIR.glob("*.json")
                if json.loads(p.read_text(encoding="utf-8")).get("id") == scenario_id_or_path]
        if not hits:
            raise PackError(f"找不到战局资源: {scenario_id_or_path}")
        path = hits[0]
    return json.loads(path.read_text(encoding="utf-8"))


def scenario_map_spec(scn):
    ref = scn.get("map_source") or scn.get("map") or "island_four_v1.source.json"
    spec, _ = resolve_map_ref(ref)
    return spec


def checkpoint_turn(scn):
    """倒数第二手 checkpoint：prefix_ops 即停在末步待走的局面。"""
    cp = scn.get("checkpoint") or {}
    return int(cp.get("after_turn", len(scn.get("prefix_ops", []))))


def build_checkpoint_engine(scn, tie_rule=None, mode=None, map_spec=None):
    cfg = scn.get("config", {})
    spec = map_spec or scenario_map_spec(scn)
    engine = Engine(
        scn["players"],
        scn["phase_tables"],
        mode=mode or cfg.get("mode", "frozen"),
        tie_rule=tie_rule or cfg.get("tie_rule", "split"),
        map_spec=spec,
    )
    for op in scn.get("prefix_ops", []):
        engine.apply({k: v for k, v in op.items() if k != "turn"})
    return engine


def run_branch(scn, branch, tie_rule=None, mode=None, map_spec=None):
    if map_spec is None and branch.get("map_source"):
        map_spec, _ = resolve_map_ref(branch["map_source"])
    if tie_rule is None:
        tie_rule = branch.get("tie_rule")
    if mode is None:
        mode = branch.get("mode")
    engine = build_checkpoint_engine(scn, tie_rule=tie_rule, mode=mode, map_spec=map_spec)
    for op in branch.get("ops", []):
        engine.apply({k: v for k, v in op.items() if k != "turn"})
    return engine


def checkpoint_ledger(scn):
    """倒数第二手局面的当前分数与棋子数对账（两局共享同一 checkpoint 时应完全相同）。"""
    engine = build_checkpoint_engine(scn)
    snap = engine.snapshot()
    provisional = {p: 0 for p in engine.players}
    for bill in engine.region_bills():
        for a in bill["awards"]:
            provisional[a["player"]] += a["points"]
    piece_counts = {p: 0 for p in engine.players}
    for pieces in engine.board_regions.values():
        for pc in pieces:
            piece_counts[pc["player"]] += 1
    for pieces in engine.board_borders.values():
        for pc in pieces:
            piece_counts[pc["player"]] += 1
    influence = {r: snap.influence(r) for r in engine.regions}
    return {
        "checkpoint_turn": checkpoint_turn(scn),
        "provisional_totals": provisional,
        "piece_counts": piece_counts,
        "influence": influence,
        "turn": engine.turn,
    }


def check_bill(engine, expected):
    """把引擎结果与资源内人工手算账单核对，返回不一致项。"""
    problems = []
    if engine.totals() != expected["totals"]:
        problems.append(
            f"总分不符: 引擎 {engine.totals()} != 手账 {expected['totals']}"
        )
    if engine.ranking() != expected["ranking"]:
        problems.append(
            f"名次不符: 引擎 {engine.ranking()} != 手账 {expected['ranking']}"
        )
    if "cells" in expected:
        if normalize_cells(engine.final_grid()) != normalize_cells(expected["cells"]):
            problems.append("终局计分格与手账不一致")
    if "region_totals" in expected:
        for region, want in expected["region_totals"].items():
            got = {a["player"]: a["points"] for b in engine.region_bills()
                   if b["region"] == region for a in b["awards"]}
            if got != want:
                problems.append(f"区域 {region} 逐区账单不符: 引擎 {got} != 手账 {want}")
    return problems


def verify_scenario(scn):
    """核对一个资源的 checkpoint 与全部预置分支的手账。"""
    report = {"id": scn["id"], "name": scn["name"], "checkpoint": None, "branches": []}
    report["checkpoint"] = checkpoint_ledger(scn)
    for branch in scn.get("branches", []):
        expected = branch.get("expected")
        item = {"id": branch["id"], "label": branch.get("label", branch["id"])}
        if expected is None:
            item["status"] = "no-bill"
        else:
            tie_rule = expected.get("tie_rule") or branch.get("tie_rule") or scn.get("config", {}).get("tie_rule", "split")
            mode = expected.get("mode") or branch.get("mode") or scn.get("config", {}).get("mode", "frozen")
            engine = run_branch(scn, branch, tie_rule=tie_rule, mode=mode)
            problems = check_bill(engine, expected)
            item["status"] = "ok" if not problems else "mismatch"
            item["problems"] = problems
            item["totals"] = engine.totals()
            item["ranking"] = engine.ranking()
        report["branches"].append(item)
    return report


def verify_pack():
    manifest = load_manifest()
    reports = []
    all_ok = True
    for entry in manifest["resources"]:
        scn = load_scenario(entry["id"])
        rep = verify_scenario(scn)
        reports.append(rep)
        if any(b["status"] == "mismatch" for b in rep["branches"]):
            all_ok = False
    return {"ok": all_ok, "resources": reports, "maps": list_map_sources()}


def compare_edge_pair(scn=None):
    """两张只差一条邻接边的收官版图：各自的可复演顺序 + 同序列跨图边界试验。"""
    scn = scn or load_scenario("edge-pair-one-border")
    pair = scn["edge_pair"]
    spec_a, path_a = resolve_map_ref(pair["map_a_source"])
    spec_b, path_b = resolve_map_ref(pair["map_b_source"])
    diff = diff_sources(spec_a, spec_b)

    seq_a = {"ops": pair["sequence_a_ops"]}
    seq_b = {"ops": pair["sequence_b_ops"]}
    engine_a = run_branch(scn, seq_a, map_spec=spec_a)
    engine_b = run_branch(scn, seq_b, map_spec=spec_b)

    # 边界试验：把 B 图独有的末步原样拿到 A 图执行，裁判必须拒绝未知边。
    cross_op = pair["cross_boundary_ops"]
    cross = {"on_map_a": None, "on_map_b": None}
    try:
        cross["on_map_a"] = run_branch(scn, {"ops": cross_op}, map_spec=spec_a).totals()
    except Exception as exc:  # 预期 RuleError
        cross["on_map_a"] = {"rejected": type(exc).__name__, "error": str(exc)}
    try:
        eng = run_branch(scn, {"ops": cross_op}, map_spec=spec_b)
        cross["on_map_b"] = {"totals": eng.totals(), "ranking": eng.ranking()}
    except Exception as exc:
        cross["on_map_b"] = {"rejected": type(exc).__name__, "error": str(exc)}

    def card(engine, spec, path, sequence_name):
        return {
            "map_id": spec["id"],
            "map_name": spec["name"],
            "map_file": str(path.relative_to(REPO_ROOT)) if path else None,
            "sequence": sequence_name,
            "totals": engine.totals(),
            "ranking": engine.ranking(),
            "grid": engine.final_grid(),
            "region_bills": engine.region_bills(),
            "map": engine.map_public(),
        }

    return {
        "diff": diff,
        "cards": [
            card(engine_a, spec_a, path_a, pair["sequence_a_name"]),
            card(engine_b, spec_b, path_b, pair["sequence_b_name"]),
        ],
        "cross_boundary": cross,
        "reversal": {
            "map_a_ranking": engine_a.ranking(),
            "map_b_ranking": engine_b.ranking(),
            "rankings_reverse": engine_a.ranking() == list(reversed(engine_b.ranking())),
        },
    }


def enumerate_feasible_branches(scn, map_spec=None):
    """从倒数第二手 checkpoint 枚举所有可行末步（分支生成法，而非按分数反推）。"""
    spec = map_spec or scenario_map_spec(scn)
    base = build_checkpoint_engine(scn, map_spec=spec)
    players = scn["players"]
    actions = []
    for r in spec["region_order"]:
        for p in players:
            actions.append({"kind": "place_piece", "label": f"{p} 在{spec['regions'][r]['name']}({r})放棋子",
                            "op": {"player": p, "type": "place_piece", "region": r}})
            actions.append({"kind": "place_marker", "label": f"{p} 在{spec['regions'][r]['name']}({r})放标记",
                            "op": {"player": p, "type": "place_marker", "region": r}})
    for bd in spec["borders"]:
        for p in players:
            actions.append({"kind": "place_shared",
                            "label": f"{p} 在邻接边 {bd['key']} 放共享棋子",
                            "op": {"player": p, "type": "place_shared",
                                   "border": [bd["a"], bd["b"]]}})
    for src, pieces in base.board_regions.items():
        for pc in pieces:
            if pc["kind"] != "piece":
                continue
            for dst in spec["region_order"]:
                if dst == src:
                    continue
                actions.append({"kind": "move_piece",
                                "label": f"{pc['player']} 移动棋子 {src}→{dst}",
                                "op": {"player": pc["player"], "type": "move_piece",
                                       "from_region": src, "to_region": dst}})

    catalog = []
    for action in actions:
        try:
            engine = run_branch(scn, {"ops": [action["op"], {"type": "end_scoring"}]},
                                map_spec=spec)
            catalog.append({
                "label": action["label"], "op": action["op"],
                "totals": engine.totals(), "ranking": engine.ranking(),
                "affected": engine.op_affected_regions(action["op"]),
                "ok": True,
            })
        except Exception as exc:
            catalog.append({"label": action["label"], "op": action["op"],
                            "ok": False, "error": f"{type(exc).__name__}: {exc}"})
    return {"map_id": spec["id"], "map_name": spec["name"], "branches": catalog}
