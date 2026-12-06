"""独立图形入口：python -m area_majority serve 后用浏览器打开即可操作。

路由：
  GET  /                         图形页面
  GET  /api/map                  当前地图源件规格 + 全部可编辑地图版本
  GET  /api/maps                 地图源件清单（单输入差异来源）
  GET  /api/map/source?id=       原始可编辑源件 JSON
  GET  /api/map/draft.svg?id=    由源件生成的 SVG 图块稿
  GET  /api/state                当前实时状态（含逐区复算账单与分歧对照）
  POST /api/action               对当前战局施加行动
  POST /api/mode                 切换冻结/逐区即时（本局无行动时）
  POST /api/tie_rule             切换平票裁定 split/controller
  POST /api/reset                重试入口
  POST /api/load_scenario        载入内置小样
  POST /api/map/load             切换地图源件版本（重置棋盘）
  POST /api/pack                 战局包清单
  POST /api/pack/load            从倒数第二手 checkpoint 开局
  POST /api/pack/branch          运行预置末步分支并核对手账
  POST /api/pack/verify          裁判核对全部战局包手账
  POST /api/compare/edge         两张差一条边的版图并排核对
  POST /api/acceptance/case      一项行动改变两个区多数的验收用例
  POST /api/replay/step          逐步重放
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .engine import Engine, RuleError, divergence
from .map_source import list_map_sources, load_map_by_id, render_svg
from .pack import (
    build_checkpoint_engine,
    check_bill,
    compare_edge_pair,
    checkpoint_ledger,
    load_manifest,
    load_scenario,
    run_branch,
    verify_pack,
)

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "web" / "index.html"
SCENARIO = ROOT / "scenarios" / "sample_island.json"

PLAYERS = ["红", "蓝", "黄"]
PHASE_TABLES = [[5, 3, 1], [8, 4, 2], [10, 6, 3]]

LOCK = threading.Lock()
# 本轮对局保存在内存中：本轮次序、行动日志与结算事件随重试入口重置。
ENGINE = Engine(PLAYERS, PHASE_TABLES, mode="frozen")
PACK_CTX = None


def _strip(ops):
    return [{k: v for k, v in op.items() if k != "turn"} for op in ops]


def _state():
    state = ENGINE.state_dict()
    state["divergence"] = divergence(
        _strip(ENGINE.op_log), ENGINE.players, ENGINE.phase_tables,
        map_spec=ENGINE.map_spec, tie_rule=ENGINE.tie_rule,
    )
    if PACK_CTX is not None:
        state["pack_ctx"] = PACK_CTX
    return state


def _replace_engine(engine, pack_ctx=None):
    global ENGINE, PACK_CTX
    ENGINE = engine
    PACK_CTX = pack_ctx


def _holder_map(preview):
    out = {}
    for r in preview:
        first = [a for a in r["awards"] if a["place"] == 1]
        out[r["region"]] = first[0]["player"] if len(first) == 1 and not first[0]["tied"] else None
    return out


ACCEPTANCE_OPS = [
    {"player": "红", "type": "place_piece", "region": "A"},
    {"player": "蓝", "type": "place_piece", "region": "A"},
    {"player": "黄", "type": "place_piece", "region": "B"},
]
ACCEPTANCE_ACTION = {"player": "红", "type": "place_shared", "border": ["A", "B"]}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(length) or b"{}")

    def log_message(self, *args):
        pass

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        try:
            if path == "/":
                self._send(200, INDEX.read_bytes(), "text/html; charset=utf-8")
            elif path == "/api/map":
                with LOCK:
                    self._send(200, {
                        "map": ENGINE.map_public(),
                        "maps": list_map_sources(),
                        "current_map_id": ENGINE.map_spec["id"],
                        "players": PLAYERS,
                        "tables": PHASE_TABLES,
                    })
            elif path == "/api/maps":
                self._send(200, {"maps": list_map_sources(),
                                "current_map_id": ENGINE.map_spec["id"]})
            elif path == "/api/map/source":
                map_id = query.get("id", [ENGINE.map_spec["id"]])[0]
                spec, src_path = load_map_by_id(map_id)
                self._send(200, json.loads(src_path.read_text(encoding="utf-8")))
            elif path == "/api/map/draft.svg":
                map_id = query.get("id", [ENGINE.map_spec["id"]])[0]
                spec, _ = load_map_by_id(map_id)
                self._send(200, render_svg(spec).encode("utf-8"),
                           "image/svg+xml; charset=utf-8")
            elif path == "/api/state":
                with LOCK:
                    self._send(200, _state())
            else:
                self._send(404, {"error": "not found"})
        except Exception as exc:  # 源件/地图读取错误
            self._send(400, {"error": f"{type(exc).__name__}: {exc}"})

    def do_POST(self):
        try:
            with LOCK:
                self._route(self.path, self._body())
        except RuleError as exc:
            self._send(400, {"error": str(exc)})
        except (KeyError, ValueError, IndexError, FileNotFoundError) as exc:
            self._send(400, {"error": f"请求无效: {type(exc).__name__}: {exc}"})

    def _route(self, path, body):
        if path == "/api/action":
            ENGINE.apply(body)
            self._send(200, _state())
        elif path == "/api/mode":
            if ENGINE.op_log:
                raise RuleError("本局已有行动，需先通过重试入口重置")
            if body["mode"] not in ("frozen", "immediate"):
                raise RuleError(f"未知计分方式: {body['mode']}")
            ENGINE.mode = body["mode"]
            self._send(200, _state())
        elif path == "/api/tie_rule":
            if body.get("tie_rule") not in ("split", "controller"):
                raise RuleError(f"未知平票裁定: {body.get('tie_rule')}")
            ENGINE.tie_rule = body["tie_rule"]
            self._send(200, _state())
        elif path == "/api/reset":
            ENGINE.reset()
            _replace_engine(ENGINE, None)
            self._send(200, _state())
        elif path == "/api/load_scenario":
            data = json.loads(SCENARIO.read_text(encoding="utf-8"))
            ENGINE.reset()
            for op in data["ops"]:
                ENGINE.apply(op)
            _replace_engine(ENGINE, None)
            self._send(200, _state())
        elif path == "/api/map/load":
            spec, _ = load_map_by_id(body["id"])
            engine = Engine(PLAYERS, PHASE_TABLES, mode=ENGINE.mode,
                           tie_rule=ENGINE.tie_rule, map_spec=spec)
            _replace_engine(engine, None)
            self._send(200, _state())
        elif path == "/api/pack":
            manifest = load_manifest()
            resources = []
            for entry in manifest["resources"]:
                scn = load_scenario(entry["id"])
                resources.append({
                    "id": scn["id"],
                    "name": scn["name"],
                    "description": scn.get("description", ""),
                    "checkpoint_turn": (scn.get("checkpoint") or {}).get("after_turn",
                                                                          len(scn.get("prefix_ops", []))),
                    "branches": [{"id": b["id"], "label": b.get("label", b["id"])}
                                 for b in scn.get("branches", [])],
                })
            self._send(200, {"manifest": manifest, "resources": resources,
                             "maps": list_map_sources()})
        elif path == "/api/pack/load":
            scn = load_scenario(body["id"])
            tie_rule = body.get("tie_rule") or scn.get("config", {}).get("tie_rule", "split")
            engine = build_checkpoint_engine(scn, tie_rule=tie_rule)
            ctx = {
                "scenario_id": scn["id"],
                "name": scn["name"],
                "mode": engine.mode,
                "tie_rule": engine.tie_rule,
                "checkpoint": {
                    "turn": engine.turn,
                    "provisional_totals": {p: sum(a["points"] for b in engine.region_bills()
                                                  for a in b["awards"] if a["player"] == p)
                                           for p in engine.players},
                },
                "branches": [{"id": b["id"], "label": b.get("label", b["id"])}
                             for b in scn.get("branches", [])],
                "active_branch": None,
            }
            _replace_engine(engine, ctx)
            self._send(200, _state())
        elif path == "/api/pack/branch":
            scn = load_scenario(body["id"])
            branch = next((b for b in scn.get("branches", []) if b["id"] == body["branch_id"]), None)
            if branch is None:
                raise RuleError(f"未知分支: {body['branch_id']}")
            engine = run_branch(scn, branch, tie_rule=body.get("tie_rule"))
            problems = []
            expected = branch.get("expected")
            if expected:
                problems = check_bill(engine, expected)
            cp = checkpoint_ledger(scn)
            ctx = {
                "scenario_id": scn["id"],
                "name": scn["name"],
                "mode": engine.mode,
                "tie_rule": engine.tie_rule,
                "checkpoint": {
                    "turn": cp["checkpoint_turn"],
                    "provisional_totals": cp["provisional_totals"],
                },
                "branches": [{"id": b["id"], "label": b.get("label", b["id"])}
                             for b in scn.get("branches", [])],
                "active_branch": branch["id"],
            }
            _replace_engine(engine, ctx)
            state = _state()
            state["pack_result"] = {
                "branch_id": branch["id"],
                "label": branch.get("label", branch["id"]),
                "status": "ok" if not problems else "mismatch",
                "problems": problems,
                "totals": engine.totals(),
                "ranking": engine.ranking(),
            }
            self._send(200, state)
        elif path == "/api/pack/verify":
            self._send(200, verify_pack())
        elif path == "/api/compare/edge":
            self._send(200, compare_edge_pair())
        elif path == "/api/acceptance/case":
            spec = ENGINE.map_spec
            case = Engine(["红", "蓝", "黄"], [[5, 3, 1]], map_spec=spec)
            for op in ACCEPTANCE_OPS:
                case.apply(op)
            before = _holder_map(case.preview())
            case.apply(ACCEPTANCE_ACTION)
            after = _holder_map(case.preview())
            _replace_engine(case, None)
            state = _state()
            state["acceptance"] = {
                "ops": ACCEPTANCE_OPS + [ACCEPTANCE_ACTION],
                "before_holders": before,
                "after_holders": after,
                "changes_two_regions": before["A"] != after["A"] and before["B"] != after["B"],
            }
            self._send(200, state)
        elif path == "/api/replay/step":
            ops = _strip(ENGINE.op_log)
            n = max(0, min(int(body.get("n", 0)), len(ops)))
            replay = Engine(ENGINE.players, ENGINE.phase_tables,
                            body.get("mode") or ENGINE.mode,
                            map_spec=ENGINE.map_spec, tie_rule=ENGINE.tie_rule)
            for op in ops[:n]:
                replay.apply(op)
            state = replay.state_dict()
            state["replay"] = {"n": n, "total": len(ops)}
            self._send(200, state)
        else:
            self._send(404, {"error": "not found"})


def main(port=8000):
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"区域多数图形入口已启动: http://127.0.0.1:{port}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
