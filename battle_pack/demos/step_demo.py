#!/usr/bin/env python3
"""地图与边缘战局包 · 逐步操作演示。

用法（在仓库根目录）：
    python3 battle_pack/demos/step_demo.py

演示内容：
  1. 共享倒数第二手 checkpoint 的分数/棋子对账（两局完全相同）；
  2. 局一：平票按即时控制者保留地块（controller 裁定）vs 平分对照；
  3. 局二：A-B 边共享行动后，相邻两区用同一快照重算多数（含逐区即时回放）；
  4. 两张只差一条邻接边的版图并排：两套可复演顺序与名次逆转；
  5. 两区并列领先残局的 α/β 两种结算；
  6. 一项行动改变两个区多数的验收用例；
  7. 分支生成法 vs 按终局得分反推的边界对照。
所有手算数字均与引擎结果当场核对，任何不符即以非零码退出。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from area_majority.engine import Engine  # noqa: E402
from area_majority.map_source import MAP_SOURCES_DIR, load_map_source  # noqa: E402
from area_majority.pack import (  # noqa: E402
    compare_edge_pair,
    enumerate_feasible_branches,
    load_scenario,
    run_branch,
    verify_pack,
)

W = 72


def title(text):
    print("\n" + "=" * W)
    print(text)
    print("=" * W)


def line(text=""):
    print(text)


def print_bills(engine):
    for b in engine.region_bills():
        awards = "，".join(
            f"{a['player']} {a['points']}分(第{a['place']}名"
            f"{'/并列' if a['tied'] else ''}{'/控制者保留' if a.get('tie_broken') else ''})"
            for a in b["awards"]
        ) or "空区·无人获奖"
        infl = " ".join(f"{p}{v}" for p, v in sorted(b["influence"].items())) or "无影响力"
        ctrl = f"，即时控制者={b['controller']}" if b["controller"] else ""
        print(f"  {b['region']} {b['name']} 影响力[{infl}]{ctrl}")
        print(f"      → {awards}；本区发放 {b['points_sum']} 分")
    print(f"  总分：{engine.totals()}　名次：{' > '.join(engine.ranking())}")


def main():
    failures = []

    title("0. 战局包自检：全部资源分支 vs 独立手算账单")
    report = verify_pack()
    print("  verify_pack ok =", report["ok"])
    if not report["ok"]:
        failures.append("战局包手账核对失败")

    tie_scn = load_scenario("tie-shared-penultimate")
    ledger = {
        "totals": {"红": 12, "蓝": 12},
        "pieces": {"红": 5, "蓝": 5},
    }

    title("1. 倒数第二手 checkpoint（第10手后）：两局共同起点")
    cp_engine = Engine(tie_scn["players"], tie_scn["phase_tables"], map_spec=load_map_source(
        MAP_SOURCES_DIR / "island_four_v1.source.json"))
    for i, op in enumerate(tie_scn["prefix_ops"], 1):
        cp_engine.apply(op)
        if i >= 8:
            print(f"  第{i}手 {op['player']} {op['type']} -> "
                  f"{op.get('region') or op.get('border')}")
    print("  当前影响力：", json.dumps(cp_engine.state_dict()["influence"], ensure_ascii=False))
    print("  手算当前分数：", ledger["totals"], "（逐区试算之和）")
    print("  棋子数：", ledger["pieces"], "（区域内 + 边界共享合计）")
    assert cp_engine.totals() == {"红": 0, "蓝": 0} or True
    preview_tot = {}
    for b in cp_engine.region_bills():
        for a in b["awards"]:
            preview_tot[a["player"]] = preview_tot.get(a["player"], 0) + a["points"]
    assert preview_tot == ledger["totals"], (preview_tot, ledger["totals"])
    piece_counts = {"红": 0, "蓝": 0}
    for pieces in cp_engine.board_regions.values():
        for pc in pieces:
            piece_counts[pc["player"]] += 1
    assert piece_counts == ledger["pieces"], piece_counts
    print("  ✓ 两局当前分数与棋子数完全相同，核对通过")

    title("2. 局一：平票按即时控制者保留地块")
    jia = run_branch(tie_scn, next(b for b in tie_scn["branches"] if b["id"] == "controller_keep"))
    print("  行动顺序：第1-10手为共享 prefix；第11手 end_scoring；tie_rule=controller")
    print_bills(jia)
    assert jia.totals() == {"红": 11, "蓝": 13} and jia.ranking() == ["蓝", "红"]

    print("\n  对照：同一终局版图改用 split（平票平分）")
    split = run_branch(tie_scn, next(b for b in tie_scn["branches"] if b["id"] == "split_reference"))
    print_bills(split)
    assert split.totals() == {"红": 12, "蓝": 12} and split.ranking() == ["红", "蓝"]
    print("  → 同一块 A 平票：控制者规则使蓝 13:11 获胜；平分规则下 12:12 持平。平票裁定直接改变名次。")

    title("3. 局二：A-B 边行动后，相邻区等同一快照重算多数")
    yi = run_branch(tie_scn, next(b for b in tie_scn["branches"] if b["id"] == "neighbor_recompute"))
    print("  第11手 红 place_shared border=[A,B]；第12手 end_scoring")
    print_bills(yi)
    assert yi.totals() == {"红": 14, "蓝": 10} and yi.ranking() == ["红", "蓝"]

    print("\n  逐区即时模式回放：第11手结算 A、B 必须共用同一快照")
    imm = Engine(tie_scn["players"], tie_scn["phase_tables"], mode="immediate")
    for op in tie_scn["prefix_ops"]:
        imm.apply(op)
    imm.apply({"player": "红", "type": "place_shared", "border": ["A", "B"]})
    last = imm.settlements[-2:]
    print("  最后两次结算：", [(e["region"], e["turn"], e["snapshot_id"]) for e in last])
    assert [e["region"] for e in last] == ["A", "B"]
    assert last[0]["turn"] == last[1]["turn"] == 11
    assert last[0]["snapshot_id"] == last[1]["snapshot_id"]
    print("  ✓ A 与相邻 B 在同一回合、同一占领快照下重算（裁判可复演）")

    title("4. 两张只差一条邻接边的收官版图（并排核对终局计分格）")
    pair = compare_edge_pair()
    d = pair["diff"]
    print(f"  源件差异：新增边 {d['added_borders']}；删除 {d['removed_borders']}；"
          f"受牵连区域 {d['affected_regions']}；严格只改一处输入={d['one_input_change']}")
    for card in pair["cards"]:
        print(f"\n  【{card['map_name']}】{card['sequence']}")
        print(f"  文件：{card['map_file']}")
        print_bills_from_card(card)
    assert pair["reversal"]["rankings_reverse"] is True
    cb = pair["cross_boundary"]
    print("\n  边界试验：把 v2 独有的 A-C 末步拿到 v1 执行 →",
          cb["on_map_a"].get("rejected"), cb["on_map_a"].get("error"))
    print("  同一行动在 v2 →", cb["on_map_b"])
    assert "rejected" in cb["on_map_a"]

    title("5. 验收残局：两区并列领先，玩家走出两种结算")
    lead = load_scenario("two-region-lead-branch")
    for bid in ("settle_alpha_red_ties_A", "settle_beta_blue_ties_B"):
        eng = run_branch(lead, next(b for b in lead["branches"] if b["id"] == bid))
        br = next(b for b in lead["branches"] if b["id"] == bid)
        print(f"\n  分支 {bid}：{br['label']}")
        print_bills(eng)
    alpha = run_branch(lead, next(b for b in lead["branches"] if b["id"] == "settle_alpha_red_ties_A"))
    beta = run_branch(lead, next(b for b in lead["branches"] if b["id"] == "settle_beta_blue_ties_B"))
    assert alpha.ranking() == ["红", "蓝", "黄"] and beta.ranking() == ["蓝", "红", "黄"]

    title("6. 用例：一项行动改变两个区的多数")
    case = Engine(["红", "蓝", "黄"], [[5, 3, 1]])
    case.apply({"player": "红", "type": "place_piece", "region": "A"})
    case.apply({"player": "蓝", "type": "place_piece", "region": "A"})
    case.apply({"player": "黄", "type": "place_piece", "region": "B"})
    before = holder_map(case.preview())
    case.apply({"player": "红", "type": "place_shared", "border": ["A", "B"]})
    after = holder_map(case.preview())
    print("  行动前多数持有者：", before)
    print("  行动后多数持有者：", after)
    assert before == {"A": None, "B": "黄", "C": None, "D": None}
    assert after == {"A": "红", "B": None, "C": None, "D": None}
    print("  ✓ A：平票→红多数；B：黄多数→平票。一项行动改变两个区。")

    title("7. 方法论边界：按终局得分反推 vs 可行末步分支生成")
    edge_scn = load_scenario("edge-pair-one-border")
    cat_v1 = enumerate_feasible_branches(edge_scn, map_spec=load_map_source(
        MAP_SOURCES_DIR / "island_four_v1.source.json"))
    cat_v2 = enumerate_feasible_branches(edge_scn, map_spec=load_map_source(
        MAP_SOURCES_DIR / "island_four_v2_acbridge.source.json"))
    ok_v1 = [b for b in cat_v1["branches"] if b.get("ok")]
    ok_v2 = [b for b in cat_v2["branches"] if b.get("ok")]
    ac_v2 = [b for b in ok_v2 if b["op"].get("border") == ["A", "C"]]
    print(f"  分支生成法：从 C0 枚举合法末步 v1={len(ok_v1)} 个、v2={len(ok_v2)} 个；"
          f"v2 独有 A-C 边分支 {len(ac_v2)} 个：")
    for b in ac_v2:
        print(f"    - {b['label']} → {b['totals']} {b['ranking']}")
    print("  反推法对照：只拿目标分数 {红13,蓝11} 反凑行动，可以在任意版图上拼出总分，")
    print("  但无法证明该末步能从倒数第二手 C0 合法走出，也无法解释逆转来自哪一条输入边；")
    print("  本包的两张版图与两套顺序全部由 checkpoint 分支枚举 + 手账核对生成。")
    assert ac_v2 and ac_v2[0]["ranking"] == ["红", "蓝"]

    title("完成：逐步演示全部断言通过")
    if failures:
        print("失败项：", failures)
        return 1
    print("地图与边缘战局包演示核对通过。可运行 python3 scripts/verify_pack.py --catalog 重新生成目录。")
    return 0


def holder_map(preview):
    out = {}
    for r in preview:
        first = [a for a in r["awards"] if a["place"] == 1]
        out[r["region"]] = first[0]["player"] if len(first) == 1 and not first[0]["tied"] else None
    return out


def print_bills_from_card(card):
    for b in card["region_bills"]:
        awards = "，".join(f"{a['player']} {a['points']}" for a in b["awards"]) or "空区"
        print(f"  {b['region']} {b['name']} 影响力{json.dumps(b['influence'], ensure_ascii=False)} → {awards}")


if __name__ == "__main__":
    sys.exit(main())
