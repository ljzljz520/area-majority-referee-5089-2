#!/usr/bin/env bash
# 地图与边缘战局包 · 全量验收：
#   1) 单元/回归测试（unittest，37 项）
#   2) 地图源件构建校验（唯一边改动 AB→AC、四区连通）
#   3) 独立手算账单复核（tools/handcalc.py，与引擎互不导入）
#   4) 战局包三方对账（tools/verify_pack.py，74 项）
#   5) HTTP API 验收（scripts/api_acceptance.py，自启临时服务，35 项）
#   6) 无头浏览器真实交互验收（scripts/desktop_acceptance.mjs，20 步；
#      仅当本机有 node 与 Playwright（默认 /tmp/pw，可用 PLAYWRIGHT_ROOT 覆盖）时执行）
#
# 用法：bash scripts/run_all_checks.sh
set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "$ROOT"

PYTHON_BIN="${PYTHON:-/usr/bin/python3}"
PLAYWRIGHT_ROOT="${PLAYWRIGHT_ROOT:-/tmp/pw}"
DESKTOP_PORT="${DESKTOP_PORT:-8011}"

FAILURES=()
stage() { printf '\n========== %s ==========\n' "$1"; }
record() { if [[ "$1" != "0" ]]; then FAILURES+=("$2"); echo "!! 阶段失败: $2"; fi; }

stage "1/6 单元测试 unittest discover"
"${PYTHON_BIN}" -m unittest discover -s tests -p 'test_*.py'
record "$?" "unittest"

stage "2/6 地图源件构建校验 build_map.py --check"
"${PYTHON_BIN}" tools/build_map.py --check
record "$?" "build_map --check"

stage "3/6 独立手算账单 handcalc.py"
"${PYTHON_BIN}" -I tools/handcalc.py
record "$?" "handcalc"

stage "4/6 战局包三方对账 verify_pack.py"
"${PYTHON_BIN}" -I tools/verify_pack.py
record "$?" "verify_pack"

stage "5/6 HTTP API 验收 api_acceptance.py（自启临时服务）"
"${PYTHON_BIN}" scripts/api_acceptance.py
record "$?" "api_acceptance"

stage "6/6 无头浏览器交互验收 desktop_acceptance.mjs"
if command -v node >/dev/null 2>&1 && [[ -d "${PLAYWRIGHT_ROOT}" ]]; then
  for lib_dir in /tmp/pw-libs/root/lib/aarch64-linux-gnu /tmp/pw-libs/root/usr/lib/aarch64-linux-gnu; do
    if [[ -d "${lib_dir}" && "${LD_LIBRARY_PATH:-}" != *"${lib_dir}"* ]]; then
      export LD_LIBRARY_PATH="${lib_dir}:${LD_LIBRARY_PATH:-}"
    fi
  done
  DESKTOP_LOG="/tmp/area_majority_desktop_${DESKTOP_PORT}.log"
  setsid nohup "${PYTHON_BIN}" -m area_majority serve --port "${DESKTOP_PORT}" \
    >"${DESKTOP_LOG}" 2>&1 < /dev/null &
  DESKTOP_PID="$!"
  cleanup_desktop() { kill "${DESKTOP_PID}" 2>/dev/null || true; }
  trap cleanup_desktop EXIT
  READY=0
  for _ in $(seq 1 50); do
    if curl -fsS -m 2 "http://127.0.0.1:${DESKTOP_PORT}/api/state" >/dev/null 2>&1; then READY=1; break; fi
    sleep 0.2
  done
  if [[ "${READY}" != "1" ]]; then
    echo "桌面验收服务未就绪，日志：${DESKTOP_LOG}"; tail -40 "${DESKTOP_LOG}" || true
    FAILURES+=("desktop-server")
  else
    PLAYWRIGHT_ROOT="${PLAYWRIGHT_ROOT}" BASE_URL="http://127.0.0.1:${DESKTOP_PORT}" \
      node scripts/desktop_acceptance.mjs
    record "$?" "desktop_acceptance"
  fi
  cleanup_desktop
  trap - EXIT
else
  echo "跳过：未找到 node 或 Playwright 目录 ${PLAYWRIGHT_ROOT}（在装有 Playwright 的环境可自动执行）"
fi

printf '\n========== 汇总 ==========\n'
if [[ ${#FAILURES[@]} -eq 0 ]]; then
  echo "全部检查阶段通过。报告："
  echo "  battle_pack/acceptance/pack_check_report.json"
  echo "  battle_pack/acceptance/api_acceptance_report.json"
  echo "  battle_pack/acceptance/desktop_report.json"
  exit 0
fi
echo "失败阶段：${FAILURES[*]}"
exit 1
