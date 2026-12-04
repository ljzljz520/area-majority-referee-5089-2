"""独立图形入口：python -m area_majority serve 后用浏览器打开即可操作。"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .engine import Engine, RuleError, divergence
from .island import MAP, REGION_NAMES, REGIONS

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "web" / "index.html"
SCENARIO = ROOT / "scenarios" / "sample_island.json"

PLAYERS = ["红", "蓝", "黄"]
PHASE_TABLES = [[5, 3, 1], [8, 4, 2], [10, 6, 3]]

LOCK = threading.Lock()
# 本轮对局保存在内存中：本轮次序、行动日志与结算事件随重试入口重置。
ENGINE = Engine(PLAYERS, PHASE_TABLES, mode="frozen")


def _strip(ops):
    return [{k: v for k, v in op.items() if k != "turn"} for op in ops]


def _state():
    state = ENGINE.state_dict()
    state["divergence"] = divergence(_strip(ENGINE.op_log), ENGINE.players, ENGINE.phase_tables)
    return state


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
        if self.path == "/":
            self._send(200, INDEX.read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/api/map":
            self._send(200, {
                "map": MAP,
                "regions": REGIONS,
                "names": REGION_NAMES,
                "players": PLAYERS,
                "tables": PHASE_TABLES,
            })
        elif self.path == "/api/state":
            with LOCK:
                self._send(200, _state())
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        try:
            with LOCK:
                self._route(self._body())
        except RuleError as exc:
            self._send(400, {"error": str(exc)})
        except (KeyError, ValueError, IndexError) as exc:
            self._send(400, {"error": f"请求无效: {exc}"})

    def _route(self, body):
        if self.path == "/api/action":
            ENGINE.apply(body)
            self._send(200, _state())
        elif self.path == "/api/mode":
            if ENGINE.op_log:
                raise RuleError("本局已有行动，需先通过重试入口重置")
            if body["mode"] not in ("frozen", "immediate"):
                raise RuleError(f"未知计分方式: {body['mode']}")
            ENGINE.mode = body["mode"]
            self._send(200, _state())
        elif self.path == "/api/reset":
            ENGINE.reset()
            self._send(200, _state())
        elif self.path == "/api/load_scenario":
            data = json.loads(SCENARIO.read_text(encoding="utf-8"))
            ENGINE.reset()
            for op in data["ops"]:
                ENGINE.apply(op)
            self._send(200, _state())
        elif self.path == "/api/replay/step":
            ops = _strip(ENGINE.op_log)
            n = max(0, min(int(body.get("n", 0)), len(ops)))
            replay = Engine(ENGINE.players, ENGINE.phase_tables, body.get("mode") or ENGINE.mode)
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
