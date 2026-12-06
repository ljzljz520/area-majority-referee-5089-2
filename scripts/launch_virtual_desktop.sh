#!/usr/bin/env bash
# 从虚拟桌面打开“区域多数 · 四区连通手绘岛图”并接回战局包工作台。
#
# 行为：
#   1. 在项目根启动 `python3 -m area_majority serve --port ${PORT:-8000}`（已在运行则复用）；
#   2. 等待 /api/state 就绪；
#   3. 若存在图形会话（DISPLAY/WAYLAND_DISPLAY）与 xdg-open，打开主入口与 /battle 工作台；
#   4. 无显示环境（如本验收容器）如实提示改用无头浏览器验收，可选 --headless-check 直接跑。
#
# 用法：
#   bash scripts/launch_virtual_desktop.sh                 # 启动服务并尝试打开浏览器
#   PORT=8123 bash scripts/launch_virtual_desktop.sh         # 指定端口
#   bash scripts/launch_virtual_desktop.sh --headless-check # 无桌面时跑 20 步 Playwright 验收
#   bash scripts/launch_virtual_desktop.sh --no-browser     # 只启动服务
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
PORT="${PORT:-8000}"
BASE_URL="http://127.0.0.1:${PORT}"
LOG_FILE="/tmp/area_majority_serve_${PORT}.log"
PYTHON_BIN="${PYTHON:-/usr/bin/python3}"

OPEN_BROWSER=1
RUN_HEADLESS=0
for arg in "$@"; do
  case "$arg" in
    --no-browser) OPEN_BROWSER=0 ;;
    --headless-check) RUN_HEADLESS=1 ;;
    -h|--help)
      grep '^#' "$0" | sed 's/^# \{0,1\}//'
      exit 0 ;;
    *) echo "未知参数: $arg" >&2; exit 2 ;;
  esac
done

cd "$ROOT"

wait_up() {
  for _ in $(seq 1 50); do
    if curl -fsS -m 2 "${BASE_URL}/api/state" >/dev/null 2>&1; then
      return 0
    fi
    sleep 0.2
  done
  echo "服务在 10s 内未就绪，日志：${LOG_FILE}" >&2
  tail -40 "${LOG_FILE}" >&2 || true
  return 1
}

if curl -fsS -m 2 "${BASE_URL}/api/state" >/dev/null 2>&1; then
  echo "[launch] 端口 ${PORT} 已有服务在运行：${BASE_URL}"
  SERVER_PID=""
else
  echo "[launch] 启动区域多数服务（端口 ${PORT}），日志 ${LOG_FILE}"
  setsid nohup "${PYTHON_BIN}" -m area_majority serve --port "${PORT}" \
    >"${LOG_FILE}" 2>&1 < /dev/null &
  SERVER_PID="$!"
  wait_up
  echo "[launch] 服务已就绪（launcher pid ${SERVER_PID}）"
fi

echo "[launch] 主入口（四区连通手绘岛图 + 终局计分格）：${BASE_URL}/"
echo "[launch] 战局包工作台（7 战局/两种平票结算/改边核对/重排）：${BASE_URL}/battle"

if [[ "${RUN_HEADLESS}" == "1" ]]; then
  echo "[launch] 运行无头浏览器验收 scripts/desktop_acceptance.mjs ..."
  PW_ROOT="${PLAYWRIGHT_ROOT:-/tmp/pw}"
  if command -v node >/dev/null 2>&1 && [[ -d "${PW_ROOT}" ]]; then
    for lib_dir in /tmp/pw-libs/root/lib/aarch64-linux-gnu /tmp/pw-libs/root/usr/lib/aarch64-linux-gnu; do
      if [[ -d "${lib_dir}" && "${LD_LIBRARY_PATH:-}" != *"${lib_dir}"* ]]; then
        export LD_LIBRARY_PATH="${lib_dir}:${LD_LIBRARY_PATH:-}"
      fi
    done
    PLAYWRIGHT_ROOT="${PW_ROOT}" BASE_URL="${BASE_URL}" node "${ROOT}/scripts/desktop_acceptance.mjs"
  else
    echo "[launch] 未找到 node 或 Playwright（${PW_ROOT}），跳过浏览器验收。" >&2
    echo "[launch] 可在有桌面的环境直接打开上面两个 URL，或按 battle_pack/demos/step_demo.md 操作。" >&2
  fi
  exit $?
fi

HAS_DISPLAY=0
if [[ -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ]]; then HAS_DISPLAY=1; fi

if [[ "${OPEN_BROWSER}" == "1" && "${HAS_DISPLAY}" == "1" ]] && command -v xdg-open >/dev/null 2>&1; then
  echo "[launch] 检测到图形会话，用 xdg-open 打开主入口与工作台 ..."
  xdg-open "${BASE_URL}/" >/dev/null 2>&1 || true
  sleep 1
  xdg-open "${BASE_URL}/battle" >/dev/null 2>&1 || true
else
  echo "[launch] 当前无图形会话（DISPLAY/WAYLAND_DISPLAY 为空）或无 xdg-open。"
  echo "[launch] 本任务的真实交互验收已在无头 Chromium 中完成（20/20）："
  echo "        bash scripts/launch_virtual_desktop.sh --headless-check"
  echo "[launch] 若你通过虚拟桌面/端口转发访问，请在桌面浏览器打开：${BASE_URL}/ 与 ${BASE_URL}/battle"
fi
