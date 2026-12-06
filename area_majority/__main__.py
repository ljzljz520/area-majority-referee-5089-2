"""命令行入口：serve 启动图形入口；derive 独立推导参照值；verify 校验小样。"""

import argparse
import json
import sys
from pathlib import Path

from .engine import divergence, normalize_cells, run_ops


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _check(data):
    """用场景内人工标注的参照值校验引擎，返回不一致项列表。"""
    expected = data["expected"]
    problems = []
    for mode in ("frozen", "immediate"):
        engine = run_ops(data["ops"], data["players"], data["phase_tables"], mode)
        exp = expected[mode]
        if engine.totals() != exp["totals"]:
            problems.append(f"{mode} 总分不符: 推导 {engine.totals()} != 参照 {exp['totals']}")
        if engine.ranking() != exp["ranking"]:
            problems.append(f"{mode} 名次不符: 推导 {engine.ranking()} != 参照 {exp['ranking']}")
        if normalize_cells(engine.final_grid()) != normalize_cells(exp["cells"]):
            problems.append(f"{mode} 终局计分格与参照值不符")
    rep = divergence(data["ops"], data["players"], data["phase_tables"])
    exp_div = expected["divergence"]
    if rep["first_divergence_turn"] != exp_div["first_divergence_turn"]:
        problems.append(
            f"分歧点不符: 推导 {rep['first_divergence_turn']} != 参照 {exp_div['first_divergence_turn']}"
        )
    if rep["rankings_differ"] != exp_div["rankings_differ"]:
        problems.append(f"名次分歧不符: 推导 {rep['rankings_differ']} != 参照 {exp_div['rankings_differ']}")
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(prog="area_majority", description="区域多数 · 四区连通手绘岛图")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("serve", help="启动独立图形入口")
    p.add_argument("--port", type=int, default=8000)

    p = sub.add_parser("derive", help="按场景独立推导终局计分格（参照值）")
    p.add_argument("scenario")
    p.add_argument("--mode", choices=["frozen", "immediate"], default="frozen")

    p = sub.add_parser("verify", help="用场景内人工标注的参照值校验引擎")
    p.add_argument("scenario")

    p = sub.add_parser("branches", help="从倒数第二手前缀枚举合法末步分支并生成对照报告")
    p.add_argument("scenario", nargs="?", help="战局 id；省略则生成战局包全量分支报告")
    p.add_argument("--out", default=None)

    args = parser.parse_args(argv)

    if args.cmd == "serve":
        from .server import main as serve_main

        serve_main(args.port)
    elif args.cmd == "branches":
        from .branches import main as branches_main

        branch_argv = []
        if args.scenario:
            branch_argv.append(args.scenario)
        if args.out:
            branch_argv.extend(["--out", args.out])
        return branches_main(branch_argv)
    elif args.cmd == "derive":
        data = _load(args.scenario)
        engine = run_ops(data["ops"], data["players"], data["phase_tables"], args.mode)
        out = {
            "mode": args.mode,
            "totals": engine.totals(),
            "ranking": engine.ranking(),
            "cells": engine.final_grid(),
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
    elif args.cmd == "verify":
        data = _load(args.scenario)
        problems = _check(data)
        if problems:
            print("校验失败:")
            for line in problems:
                print(f"  - {line}")
            return 1
        print(f"校验通过: {data['name']}（两种计分方式的终局计分格与参照值一致）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
