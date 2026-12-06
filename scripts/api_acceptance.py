#!/usr/bin/env python3
"""战局包 HTTP API 验收：自启 area_majority serve 子进程，对全部新旧端点做断言。

用法：
  python3 scripts/api_acceptance.py [--port 8137] [--base http://127.0.0.1:8137]
若给出 --base 则不复用/不启动子进程（用于验收已在运行的服务器）。

报告写入 battle_pack/acceptance/api_acceptance_report.json。
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORT_PATH = ROOT / "battle_pack" / "acceptance" / "api_acceptance_report.json"


class Client:
    def __init__(self, base: str):
        self.base = base.rstrip("/")

    def get(self, path: str):
        req = urllib.request.Request(self.base + path, method="GET")
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def get_text(self, path: str):
        req = urllib.request.Request(self.base + path, method="GET")
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read().decode("utf-8")

    def post(self, path: str, body: dict | None = None, expect_error: int | None = None):
        data = json.dumps(body or {}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.base + path, data=data, method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            payload = json.loads(exc.read().decode("utf-8"))
            if expect_error is not None and exc.code == expect_error:
                return exc.code, payload
            raise AssertionError(f"POST {path} 意外 HTTP {exc.code}: {payload}")


def wait_up(base: str, timeout: float = 15.0) -> None:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(base + "/api/map", timeout=2) as resp:
                if resp.status == 200:
                    return
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(0.3)
    raise RuntimeError(f"服务器未在 {timeout}s 内就绪: {last}")


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--base", default=None, help="使用已运行的服务器，不启动子进程")
    args = parser.parse_args()

    report = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "checks": [], "ok": True, "base": args.base or f"http://127.0.0.1:{args.port}"}

    def check(name, cond, detail=""):
        report["checks"].append({"name": name, "ok": bool(cond), "detail": str(detail)})
        print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))
        if not cond:
            report["ok"] = False

    proc = None
    if args.base:
        base = args.base.rstrip("/")
    else:
        port = args.port or free_port()
        base = f"http://127.0.0.1:{port}"
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        proc = subprocess.Popen(
            [sys.executable, "-m", "area_majority", "serve", "--port", str(port)],
            cwd=str(ROOT), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        report["base"] = base
        try:
            wait_up(base)
        except Exception:
            proc.kill()
            print(proc.stdout.read() if proc.stdout else "")
            raise

    c = Client(base)
    try:
        # ---- 0. 旧入口回归（全新服务器：默认 3 玩家）----
        status, html = c.get_text("/")
        check("GET / 返回主入口", status == 200 and "区域多数" in html and "终局计分格" in html)
        status, battle_html = c.get_text("/battle")
        check("GET /battle 返回战局工作台", status == 200 and "战局" in battle_html)

        _, m0 = c.get("/api/map")
        check("默认 /api/map 为 v1 环边与三玩家",
              m0["map_id"] == "island_v1_ring" and m0["players"] == ["红", "蓝", "黄"]
              and set(m0["map"]["borderPoints"]) == {"A-B", "B-C", "C-D", "A-D"},
              m0.get("map_id"))

        _, st0 = c.get("/api/state")
        check("初始状态含 preview 与 divergence", "preview" in st0 and "divergence" in st0
              and st0["turn"] == 0 and not st0["ended"])

        _, samp = c.post("/api/load_scenario", {})
        check("旧端点 /api/load_scenario 小样可用", samp["turn"] > 0 and "grid" in samp)
        _, rst = c.post("/api/reset", {})
        check("旧端点 /api/reset 清空", rst["turn"] == 0 and rst["op_log"] == [])

        # ---- 1. 地图版本与源件链路 ----
        _, maps = c.get("/api/maps")
        ids = [m["id"] for m in maps["maps"]]
        check("GET /api/maps 列出 v1/v2", ids == ["island_v1_ring", "island_v2_reroute"], ids)
        v2 = next(m for m in maps["maps"] if m["id"] == "island_v2_reroute")
        check("v2 边表为 A-C 替换 A-B 且连通",
              ["A", "C"] in v2["borders"] and ["A", "B"] not in v2["borders"]
              and v2["connectivity"]["connected"], v2["borders"])

        _, pack = c.get("/api/battle_pack")
        check("战局包清单含 7 个场景", len(pack["scenarios"]) == 7
              and pack["manifest"]["schema"] == "area-majority-battle-pack/v1",
              len(pack["scenarios"]))

        _, bill = c.get("/api/bill?scenario=tie_keep_incumbent")
        check("手算账单端点返回甲账单 10:13",
              bill["totals"] == {"红": 10, "蓝": 13} and bill["ranking"] == ["蓝", "红"])

        _, br = c.get("/api/branch_report")
        tie_ev = {e["scenario_id"]: e for e in br["tie_ruling_evidence"]}
        check("分支报告：平票对预期分支均与 expect 一致",
              all(e["intended_matches_expect"] for e in br["tie_ruling_evidence"])
              and tie_ev["tie_keep_incumbent"]["intended_result"]["totals"] == {"红": 10, "蓝": 13})

        # ---- 2. 切到 v2 后旧边行动被裁判拒绝 ----
        _, ml = c.post("/api/map_load", {"map_id": "island_v2_reroute"})
        check("/api/map_load 切到 v2", ml["map_id"] == "island_v2_reroute"
              and ml["map"]["connectivity"]["connected"])
        code, err = c.post("/api/action",
                           {"player": "红", "type": "place_shared", "border": ["A", "B"]},
                           expect_error=400)
        check("v2 裁判拒绝已删除的 A-B 边", code == 400 and "未知边界" in err["error"], err)
        _, ok_ac = c.post("/api/action",
                          {"player": "红", "type": "place_shared", "border": ["A", "C"]})
        check("v2 新边 A-C 可放共享",
              len(ok_ac["board"]["borders"].get("A-C", [])) == 1
              and ok_ac["board"]["borders"]["A-C"][0]["player"] == "红",
              ok_ac["board"]["borders"])

        # ---- 3. 平票裁定对：同起点、两种裁定 ----
        _, tk = c.post("/api/load_battle", {"scenario_id": "tie_keep_incumbent"})
        counts = {p: 0 for p in tk["players"]}
        for pieces in tk["board"]["regions"].values():
            for pc in pieces:
                counts[pc["player"]] += 1
        for pieces in tk["board"]["borders"].values():
            for pc in pieces:
                counts[pc["player"]] += 1
        prev_tot = {p: 0 for p in tk["players"]}
        for row in tk["preview"]:
            for a in row["awards"]:
                prev_tot[a["player"]] += a["points"]
        check("载入甲停在倒数第二手（7 前缀、棋子 红2蓝5、试算 红5蓝15）",
              tk["turn"] == 7 and counts == {"红": 2, "蓝": 5}
              and prev_tot == {"红": 5, "蓝": 15} and not tk["ended"],
              f"turn={tk['turn']} counts={counts} prev={prev_tot}")
        check("上下文带预定末手", tk["battle"]["final_hand"]["region"] == "A"
              and tk["battle"]["scenario_id"] == "tie_keep_incumbent")

        _, tkf = c.post("/api/battle/play_final", {"settle": True})
        check("甲执行末手+结算 → 红10:蓝13 名次蓝>红",
              tkf["totals"] == {"红": 10, "蓝": 13} and tkf["ranking"] == ["蓝", "红"],
              tkf["totals"])
        cell_a_red = [g for g in tkf["grid"] if g["region"] == "A" and g["player"] == "红"]
        check("甲 A 区红以 incumbent 取 5 分（保留地块）",
              any(c["points"] == 5 and c.get("tie_break") == "incumbent" and c["tied"]
                  for c in cell_a_red), cell_a_red)

        _, tw = c.post("/api/load_battle", {"scenario_id": "tie_wait_adjacent"})
        _, twf = c.post("/api/battle/play_final", {"settle": True})
        order = [e["region"] for e in twf["settlements"]]
        a_ev = next(e for e in twf["settlements"] if e["region"] == "A")
        check("乙 adjacent → 红8:蓝15，结算顺序 B 先 A 后且 A 记录 neighbor_holder=蓝",
              twf["totals"] == {"红": 8, "蓝": 15} and order == ["B", "A", "C", "D"]
              and a_ev["neighbor_holder"] == "蓝" and a_ev["tie_policy"] == "adjacent",
              f"totals={twf['totals']} order={order}")

        _, cmp_tie = c.post("/api/compare", {"pair": "tie"})
        check("/api/compare tie 两侧分数",
              [s["totals"] for s in cmp_tie["sides"]] == [{"红": 10, "蓝": 13}, {"红": 8, "蓝": 15}])

        # ---- 4. 改边对：两版只差一条边，名次逆转对照 ----
        _, cmp_edge = c.post("/api/compare", {"pair": "edge"})
        s1, s2 = cmp_edge["sides"]
        check("改边对 v1（AB）红13:蓝10 逆转",
              s1["totals"] == {"红": 13, "蓝": 10} and s1["ranking"] == ["红", "蓝"], s1["totals"])
        check("改边对 v2（AC）红8:蓝10 不逆转",
              s2["totals"] == {"红": 8, "蓝": 10} and s2["ranking"] == ["蓝", "红"], s2["totals"])
        check("compare 携带逆转链 起点蓝>红 → v1红>蓝 → v2蓝>红",
              cmp_edge["ranking_reversal"] == {
                  "start": ["蓝", "红"], "v1_final": ["红", "蓝"], "v2_final": ["蓝", "红"]})

        _, e1 = c.post("/api/load_battle", {"scenario_id": "edge_reroute_v1_ring"})
        _, e1f = c.post("/api/battle/play_final", {})
        check("工作台实跑 edge v1 末手 → 13:10", e1f["totals"] == {"红": 13, "蓝": 10})
        _, e2 = c.post("/api/load_battle", {"scenario_id": "edge_reroute_v2_reroute"})
        _, e2f = c.post("/api/battle/play_final", {})
        check("工作台实跑 edge v2 末手（A-C 桥）→ 8:10", e2f["totals"] == {"红": 8, "蓝": 10}
              and e2f["map_id"] == "island_v2_reroute")

        # ---- 5. 一项行动改变两个区多数 ----
        _, df = c.post("/api/compare", {"pair": "double_flip"})
        holders_before = {r["region"]: (
            (lambda fa: fa[0]["player"] if len(fa) == 1 and not fa[0]["tied"] else None)
            ([a for a in r["awards"] if a["place"] == 1]))
            for r in df["before_preview"]}
        check("双区翻转：前缀 A 平票/B 蓝多数",
              holders_before["A"] is None and holders_before["B"] == "蓝", holders_before)
        check("双区翻转：终局 红13:蓝11 且携带两处翻转",
              df["after"]["totals"] == {"红": 13, "蓝": 11}
              and {f["region"] for f in df["majority_flips"]} == {"A", "B"})

        # ---- 6. 两区并列领先：三种结算路由 ----
        c.post("/api/load_battle", {"scenario_id": "two_region_lead"})
        _, r_split = c.post("/api/battle/route", {"route_id": "split"})
        a_split = [g for g in r_split["grid"] if g["region"] == "A"]
        check("两区领先·split：13:13，A 红蓝各 4 平分",
              r_split["totals"] == {"红": 13, "蓝": 13}
              and sorted((g["player"], g["points"]) for g in a_split) == [("红", 4), ("蓝", 4)],
              f"{r_split['totals']} {a_split}")
        _, r_inc = c.post("/api/battle/route", {"route_id": "incumbent"})
        hi = {(g["region"], g["player"]): (g["points"], g.get("tie_break")) for g in r_inc["grid"]}
        check("两区领先·incumbent：A 红5/B 蓝5 保留地块，总分仍 13:13",
              r_inc["totals"] == {"红": 13, "蓝": 13}
              and hi[("A", "红")] == (5, "incumbent") and hi[("A", "蓝")] == (3, "incumbent")
              and hi[("B", "蓝")] == (5, "incumbent") and hi[("B", "红")] == (3, "incumbent"),
              hi)
        _, r_adj = c.post("/api/battle/route", {"route_id": "adjacent"})
        adj_order = [e["region"] for e in r_adj["settlements"]]
        check("两区领先·adjacent：结算顺序 D,A,C,B",
              adj_order == ["D", "A", "C", "B"], adj_order)

        # ---- 7. 终局行动重排 ----
        _, xy = c.post("/api/battle/reorder", {"scenario_id": "action_order_reorder", "order": "XY"})
        check("重排 XY → 红18:蓝11", xy["state"]["totals"] == {"红": 18, "蓝": 11},
              xy["state"]["totals"])
        _, yx = c.post("/api/battle/reorder", {"scenario_id": "action_order_reorder", "order": "YX"})
        check("重排 YX → 红16:蓝13", yx["state"]["totals"] == {"红": 16, "蓝": 13},
              yx["state"]["totals"])
        _, custom = c.post("/api/battle/reorder",
                           {"scenario_id": "action_order_reorder", "queue_order": ["Y", "X"]})
        check("自定义队列 [Y,X] 与 YX 同账", custom["state"]["totals"] == {"红": 16, "蓝": 13}
              and len(custom["event_bill"]) == 4)

        # ---- 8. 无状态序列端点 ----
        _, seq = c.post("/api/run_sequence", {
            "map_id": "island_v1_ring",
            "players": ["红", "蓝"], "phase_tables": [[5, 3]], "mode": "frozen",
            "tie_policy": "incumbent",
            "ops": [
                {"player": "蓝", "type": "place_shared", "border": ["A", "B"]},
                {"player": "蓝", "type": "place_piece", "region": "B"},
                {"player": "蓝", "type": "place_piece", "region": "B"},
                {"player": "红", "type": "place_piece", "region": "C"},
                {"player": "红", "type": "place_piece", "region": "C"},
                {"player": "蓝", "type": "place_piece", "region": "D"},
                {"player": "蓝", "type": "place_piece", "region": "D"},
                {"player": "红", "type": "place_piece", "region": "A"},
                {"type": "end_scoring"},
            ],
        })
        check("/api/run_sequence 无状态复演甲账单 10:13",
              seq["state"]["totals"] == {"红": 10, "蓝": 13})

        # ---- 9. 错误处理 ----
        code, err = c.post("/api/load_battle", {"scenario_id": "不存在"}, expect_error=400)
        check("未知战局返回 400", code == 400 and "不存在" in err["error"])

    except Exception as exc:  # noqa: BLE001
        report["ok"] = False
        report["error"] = traceback.format_exc()
        print("验收脚本异常:\n" + report["error"])

    finally:
        report["passed"] = sum(1 for x in report["checks"] if x["ok"])
        report["total"] = len(report["checks"])
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                               encoding="utf-8")
        print(f"\nAPI 验收 {report['passed']}/{report['total']} 项通过；报告: {REPORT_PATH.relative_to(ROOT)}")
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
