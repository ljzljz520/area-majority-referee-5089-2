"""独立图形入口：python -m area_majority serve 后用浏览器打开即可操作。

旧入口 /（web/index.html）保留全部原有自由对局/重放能力，并新增战局包接入：
- GET  /battle                  战局包工作台 web/battle.html
- GET  /api/maps                可编辑源件构建出的地图版本
- GET  /api/battle_pack         战局包清单与全部场景定义
- GET  /api/bill?scenario=ID    某战局的独立手算账单
- GET  /api/branch_report       倒数第二手分支枚举报告
- POST /api/map_load            按 map_id 切换地图版本（裁判按新边表重建边界校验）
- POST /api/policy              空闲对局切换平票裁定
- POST /api/load_battle         载入战局并只应用 prefix_ops（停在倒数第二手）
- POST /api/battle/play_final   执行场景预定末手（可选随后结束计分）
- POST /api/battle/route        two_region_lead 的三种结算路由
- POST /api/battle/reorder       终局队列按给定顺序复演（XY/YX 或自定义队列）
- POST /api/run_sequence        无状态复演任意行动序列
- POST /api/compare             平票对/改边对/两区三结算的并排核对数据
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .engine import Engine, RuleError, divergence, run_ops
from .mapspec import MAPS_DIR, load_map_spec

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
INDEX = WEB_DIR / "index.html"
BATTLE_PAGE = WEB_DIR / "battle.html"
SCENARIO = ROOT / "scenarios" / "sample_island.json"
PACK_DIR = ROOT / "battle_pack"
MANIFEST = PACK_DIR / "pack_manifest.json"
BRANCH_REPORT = PACK_DIR / "branches" / "branch_report.json"

PLAYERS = ["红", "蓝", "黄"]
PHASE_TABLES = [[5, 3, 1], [8, 4, 2], [10, 6, 3]]

LOCK = threading.Lock()
# 本轮对局保存在内存中：本轮次序、行动日志与结算事件随重试入口重置。
ENGINE = Engine(PLAYERS, PHASE_TABLES, mode="frozen")
# 当前载入的战局包上下文：{"scenario_id": str, "doc": dict}；自由对局为 None。
BATTLE = None


def _strip(ops):
    return [{k: v for k, v in op.items() if k != "turn"} for op in ops]


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _manifest():
    return _read_json(MANIFEST)


def _all_battle_scenarios():
    out = []
    for path in sorted((PACK_DIR / "scenarios").glob("*.json")):
        out.append(_read_json(path))
    return out


def _find_scenario(scenario_id):
    for doc in _all_battle_scenarios():
        if doc.get("id") == scenario_id:
            return doc
    raise RuleError(f"战局不存在: {scenario_id}")


def _battle_context(doc):
    """发给前端的战局上下文（场景定义本身都很小，直接给全量）。"""
    return {
        "scenario_id": doc["id"],
        "title": doc.get("title"),
        "kind": doc.get("kind"),
        "map_id": doc.get("map_id"),
        "open_at": doc.get("open_at"),
        "narrative": doc.get("narrative"),
        "players": doc.get("players"),
        "mode": doc.get("mode"),
        "tie_policy": doc.get("tie_policy", "split"),
        "adjacent_links": doc.get("adjacent_links", {}),
        "start_fingerprint": doc.get("start_fingerprint"),
        "prefix_ops": doc.get("prefix_ops", []),
        "final_hand": doc.get("final_hand"),
        "tail_ops": doc.get("tail_ops", []),
        "routes": doc.get("routes", []),
        "reorder_queue": doc.get("reorder_queue", []),
        "orders": [
            {"order_id": o["order_id"], "label": o["label"],
             "queue_order": o["queue_order"], "expect": o.get("expect"),
             "event_bill": o.get("event_bill")}
            for o in doc.get("orders", [])
        ],
        "majority_flips": doc.get("majority_flips", []),
        "recompute": doc.get("recompute", []),
        "expect": doc.get("expect"),
        "hand_bill": doc.get("hand_bill"),
    }


def _state():
    state = ENGINE.state_dict()
    state["preview"] = ENGINE.preview()
    state["divergence"] = divergence(
        _strip(ENGINE.op_log), ENGINE.players, ENGINE.phase_tables, map_spec=ENGINE.map
    )
    if BATTLE is not None:
        state["battle"] = _battle_context(BATTLE["doc"])
    return state


def _rebuild_engine(doc, policy=None, links=None, apply_prefix=True):
    """按战局文档重建全局引擎；默认只应用 prefix_ops（停在倒数第二手）。"""
    global ENGINE, BATTLE
    spec = load_map_spec(doc["map_id"])
    use_policy = policy or doc.get("tie_policy", "split")
    use_links = doc.get("adjacent_links", {}) if links is None else links
    engine = Engine(
        doc["players"], doc["phase_tables"], mode=doc.get("mode", "frozen"),
        map_spec=spec, tie_policy=use_policy, adjacent_links=use_links,
    )
    if apply_prefix:
        for op in doc.get("prefix_ops", []):
            engine.apply(op)
    ENGINE = engine
    BATTLE = {"scenario_id": doc["id"], "doc": doc}
    return engine


def _compare_pair(pair):
    """并排核对数据：同一对照关系的两侧终局计分格、总分与名次。"""
    if pair == "tie":
        ids = ["tie_keep_incumbent", "tie_wait_adjacent"]
        sides = []
        for sid in ids:
            doc = _find_scenario(sid)
            eng = run_ops(
                doc["full_ops"], doc["players"], doc["phase_tables"], doc["mode"],
                map_spec=load_map_spec(doc["map_id"]),
                tie_policy=doc.get("tie_policy", "split"),
                adjacent_links=doc.get("adjacent_links", {}),
            )
            sides.append({
                "scenario_id": sid, "title": doc["title"],
                "tie_policy": doc["tie_policy"],
                "adjacent_links": doc.get("adjacent_links", {}),
                "totals": eng.totals(), "ranking": eng.ranking(),
                "grid": eng.final_grid(),
                "settlement_order": [e["region"] for e in eng.settlements],
                "arithmetic": _bill_arithmetic(sid),
            })
        return {"pair": "tie_ruling_pair", "sides": sides,
                "identical_start": _manifest()["pairs"]["tie_ruling_pair"]["identical_start"]}

    if pair == "edge":
        ids = ["edge_reroute_v1_ring", "edge_reroute_v2_reroute"]
        sides = []
        for sid in ids:
            doc = _find_scenario(sid)
            eng = run_ops(
                doc["full_ops"], doc["players"], doc["phase_tables"], doc["mode"],
                map_spec=load_map_spec(doc["map_id"]),
            )
            sides.append({
                "scenario_id": sid, "title": doc["title"], "map_id": doc["map_id"],
                "totals": eng.totals(), "ranking": eng.ranking(),
                "grid": eng.final_grid(),
                "settlement_order": [e["region"] for e in eng.settlements],
                "arithmetic": _bill_arithmetic(sid),
            })
        return {"pair": "edge_reroute_pair", "sides": sides,
                "one_edge_diff": _manifest()["pairs"]["edge_reroute_pair"]["one_edge_diff"],
                "ranking_reversal": _manifest()["pairs"]["edge_reroute_pair"]["ranking_reversal"]}

    if pair == "two_lead":
        doc = _find_scenario("two_region_lead")
        sides = []
        for route in doc["routes"]:
            eng = run_ops(
                doc["full_ops"], doc["players"], doc["phase_tables"], doc["mode"],
                map_spec=load_map_spec(doc["map_id"]),
                tie_policy=route["tie_policy"],
                adjacent_links=route.get("adjacent_links", {}),
            )
            sides.append({
                "route_id": route["route_id"], "label": route["label"],
                "tie_policy": route["tie_policy"],
                "adjacent_links": route.get("adjacent_links", {}),
                "totals": eng.totals(), "ranking": eng.ranking(),
                "grid": eng.final_grid(),
                "settlement_order": [e["region"] for e in eng.settlements],
                "cell_highlights": route.get("cell_highlights", []),
            })
        return {"pair": "two_lead_settlements", "sides": sides}

    if pair == "double_flip":
        doc = _find_scenario("two_region_double_flip")
        before = run_ops(doc["prefix_ops"], doc["players"], doc["phase_tables"], doc["mode"],
                         map_spec=load_map_spec(doc["map_id"]))
        after = run_ops(doc["full_ops"], doc["players"], doc["phase_tables"], doc["mode"],
                        map_spec=load_map_spec(doc["map_id"]))
        return {
            "pair": "double_flip",
            "before_preview": before.preview(),
            "after": {"totals": after.totals(), "ranking": after.ranking(),
                      "grid": after.final_grid(),
                      "settlement_order": [e["region"] for e in after.settlements]},
            "majority_flips": doc.get("majority_flips", []),
        }

    raise RuleError(f"未知核对组合: {pair}")


def _bill_arithmetic(scenario_id):
    doc = _find_scenario(scenario_id)
    bill_path = PACK_DIR / doc["hand_bill"]
    if not bill_path.exists():
        return None
    bill = _read_json(bill_path)
    return {"arithmetic": bill.get("arithmetic"), "totals": bill.get("totals"),
            "ranking": bill.get("ranking")}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _file(self, path, ctype):
        data = Path(path).read_bytes()
        self._send(200, data, ctype)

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
                self._file(INDEX, "text/html; charset=utf-8")
            elif path == "/battle":
                self._file(BATTLE_PAGE, "text/html; charset=utf-8")
            elif path == "/api/map":
                with LOCK:
                    self._send(200, {
                        "map": ENGINE.map.map,
                        "regions": ENGINE.map.regions,
                        "names": ENGINE.map.names,
                        "fills": ENGINE.map.fills,
                        "players": ENGINE.players,
                        "tables": ENGINE.phase_tables,
                        "map_id": ENGINE.map.map_id,
                        "map_name": ENGINE.map.name,
                    })
            elif path == "/api/state":
                with LOCK:
                    self._send(200, _state())
            elif path == "/api/maps":
                docs = []
                for doc in sorted(MAPS_DIR.glob("island_*.json")):
                    data = _read_json(doc)
                    docs.append({
                        "id": data["id"], "name": data.get("name", data["id"]),
                        "source": data.get("source"),
                        "borders": data["borders"],
                        "connectivity": data.get("connectivity"),
                    })
                self._send(200, {"maps": docs})
            elif path == "/api/battle_pack":
                self._send(200, {"manifest": _manifest(), "scenarios": _all_battle_scenarios()})
            elif path == "/api/bill":
                sid = query.get("scenario", [""])[0]
                doc = _find_scenario(sid)
                self._send(200, _read_json(PACK_DIR / doc["hand_bill"]))
            elif path == "/api/branch_report":
                if BRANCH_REPORT.exists():
                    self._send(200, _read_json(BRANCH_REPORT))
                else:
                    self._send(404, {"error": "分支报告尚未生成：python3 -m area_majority branches"})
            else:
                self._send(404, {"error": "not found"})
        except RuleError as exc:
            self._send(400, {"error": str(exc)})
        except OSError as exc:
            self._send(404, {"error": f"资源不存在: {exc}"})
        except (KeyError, ValueError, json.JSONDecodeError) as exc:
            self._send(400, {"error": f"请求无效: {exc}"})

    def do_POST(self):
        try:
            with LOCK:
                self._route(self._body())
        except RuleError as exc:
            self._send(400, {"error": str(exc)})
        except (KeyError, ValueError, IndexError, json.JSONDecodeError) as exc:
            self._send(400, {"error": f"请求无效: {exc}"})

    def _route(self, body):
        global ENGINE, BATTLE
        path = urlparse(self.path).path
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

        elif path == "/api/policy":
            if ENGINE.op_log and BATTLE is None:
                raise RuleError("本局已有行动，需先通过重试入口重置；战局请用载入/路由切换裁定")
            policy = body.get("tie_policy", ENGINE.tie_policy)
            if policy not in ("split", "incumbent", "adjacent"):
                raise RuleError(f"未知平票裁定: {policy}")
            links = body.get("adjacent_links")
            if BATTLE is not None:
                doc = BATTLE["doc"]
                _rebuild_engine(doc, policy=policy, links=links)
            else:
                ENGINE.tie_policy = policy
                if links is not None:
                    ENGINE.adjacent_links = dict(links)
            self._send(200, _state())

        elif path == "/api/reset":
            ENGINE.reset()
            BATTLE = None
            self._send(200, _state())

        elif path == "/api/load_scenario":
            data = _read_json(SCENARIO)
            ENGINE.reset()
            for op in data["ops"]:
                ENGINE.apply(op)
            BATTLE = None
            self._send(200, _state())

        elif path == "/api/map_load":
            map_id = body["map_id"]
            spec = load_map_spec(map_id)
            ENGINE = Engine(
                ENGINE.players, ENGINE.phase_tables, mode=ENGINE.mode,
                map_spec=spec, tie_policy=ENGINE.tie_policy,
                adjacent_links=ENGINE.adjacent_links,
            )
            BATTLE = None
            self._send(200, _state())

        elif path == "/api/load_battle":
            doc = _find_scenario(body["scenario_id"])
            _rebuild_engine(
                doc,
                policy=body.get("tie_policy"),
                links=body.get("adjacent_links"),
                apply_prefix=body.get("apply_prefix", True),
            )
            self._send(200, _state())

        elif path == "/api/battle/play_final":
            if BATTLE is None:
                raise RuleError("尚未载入战局，请先选择战局并载入到倒数第二手")
            doc = BATTLE["doc"]
            final_hand = doc.get("final_hand")
            if not final_hand:
                raise RuleError(f"战局 {doc['id']} 没有预定末手（重排队列请用 /api/battle/reorder）")
            ENGINE.apply(dict(final_hand))
            if body.get("settle", True):
                for op in doc.get("tail_ops", [{"type": "end_scoring"}]):
                    ENGINE.apply(dict(op))
            self._send(200, _state())

        elif path == "/api/battle/route":
            if BATTLE is None:
                raise RuleError("尚未载入战局")
            doc = BATTLE["doc"]
            route_id = body["route_id"]
            route = next((r for r in doc.get("routes", []) if r["route_id"] == route_id), None)
            if route is None:
                raise RuleError(f"战局 {doc['id']} 没有路由 {route_id}")
            _rebuild_engine(doc, policy=route["tie_policy"],
                            links=route.get("adjacent_links", {}))
            ENGINE.apply(dict(doc["final_hand"]))
            for op in doc.get("tail_ops", [{"type": "end_scoring"}]):
                ENGINE.apply(dict(op))
            self._send(200, _state())

        elif path == "/api/battle/reorder":
            sid = body.get("scenario_id", "action_order_reorder")
            doc = _find_scenario(sid)
            queue = {q["id"]: q for q in doc.get("reorder_queue", [])}
            queue_order = body.get("queue_order")
            order_meta = None
            if body.get("order"):
                order_meta = next(o for o in doc["orders"] if o["order_id"] == body["order"])
                queue_order = order_meta["queue_order"]
            if queue_order is None:
                queue_order = [q["id"] for q in doc.get("reorder_queue", [])]
            missing = [qid for qid in queue_order if qid not in queue]
            if missing:
                raise RuleError(f"队列含未知行动 id: {missing}")
            ops = [dict(op) for op in doc["prefix_ops"]]
            for qid in queue_order:
                ops.append(dict(queue[qid]["op"]))
            for op in doc.get("tail_ops", [{"type": "end_scoring"}]):
                ops.append(dict(op))
            spec = load_map_spec(doc["map_id"])
            eng = run_ops(
                ops, doc["players"], doc["phase_tables"], doc.get("mode", "frozen"),
                map_spec=spec, tie_policy=doc.get("tie_policy", "split"),
                adjacent_links=doc.get("adjacent_links", {}),
            )
            events = [
                {"turn": ev["turn"], "region": ev["region"],
                 "influence": ev["influence"], "awards": ev["awards"]}
                for ev in eng.settlements if ev["status"] != "empty"
            ]
            self._send(200, {
                "state": eng.state_dict(),
                "queue_order": queue_order,
                "order_meta": order_meta,
                "event_bill": events,
            })

        elif path == "/api/run_sequence":
            map_id = body.get("map_id")
            spec = load_map_spec(map_id) if map_id else ENGINE.map
            eng = run_ops(
                body["ops"], body["players"], body["phase_tables"],
                body.get("mode", "frozen"), map_spec=spec,
                tie_policy=body.get("tie_policy", "split"),
                adjacent_links=body.get("adjacent_links"),
            )
            self._send(200, {"state": eng.state_dict()})

        elif path == "/api/compare":
            self._send(200, _compare_pair(body.get("pair", "")))

        elif path == "/api/replay/step":
            ops = _strip(ENGINE.op_log)
            n = max(0, min(int(body.get("n", 0)), len(ops)))
            replay = Engine(
                ENGINE.players, ENGINE.phase_tables, body.get("mode") or ENGINE.mode,
                map_spec=ENGINE.map, tie_policy=ENGINE.tie_policy,
                adjacent_links=ENGINE.adjacent_links,
            )
            for op in ops[:n]:
                replay.apply(op)
            state = replay.state_dict()
            state["replay"] = {"n": n, "total": len(ops)}
            self._send(200, state)

        else:
            self._send(404, {"error": "not found"})


def main(port=8000):
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"区域多数图形入口已启动: http://127.0.0.1:{port}/ （战局工作台 /battle）")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
