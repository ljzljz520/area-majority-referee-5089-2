# 地图与边缘战局包（area-majority-battle-pack/v1）

在“区域多数 · 四区连通手绘岛图”项目上创作的可验收战局包：提供**可编辑图块源稿**、
**逐步操作演示**、可从**倒数第二手**开局的同分残局编辑资源，以及用一条邻接边改动区分的
两种平票裁定与两种残局构造方法论。所有结论都有引擎、独立手算、HTTP 验收与真实浏览器
点击四层证据。

## 快速开始

```bash
# 1) 启动区域多数服务（项目根 /workspace）
/usr/bin/python3 -m area_majority serve --port 8000
#    主入口（操作入口 + 终局计分格）：http://127.0.0.1:8000/
#    战局工作台（7 战局 / 路由 / 重排 / 并排核对）：http://127.0.0.1:8000/battle

# 2) 或用虚拟桌面启动器（有 DISPLAY 时自动开浏览器；无显示则打印无头验收命令）
bash scripts/launch_virtual_desktop.sh

# 3) 一键全量验收
bash scripts/run_all_checks.sh
```

无显示容器中的真实浏览器验收（本包开发环境即如此）：

```bash
LD_LIBRARY_PATH=/tmp/pw-libs/root/lib/aarch64-linux-gnu:/tmp/pw-libs/root/usr/lib/aarch64-linux-gnu \
PLAYWRIGHT_ROOT=/tmp/pw BASE_URL=http://127.0.0.1:8000 \
node scripts/desktop_acceptance.mjs
# 结果：battle_pack/acceptance/desktop_report.json —— 20/20，0 pageerror / 0 console.error
```

## 目录结构

```
battle_pack/
├── pack_manifest.json              # 包清单：7 战局、对照对、演示/验收索引（schema v1）
├── source/                         # ★ 可编辑图块源稿（真实载入流程的输入）
│   ├── map_source.json             #   四区手绘岛图源件：几何/标签/环边/桥点/配色
│   ├── edge_edit_AB_to_AC.json     #   唯一一处输入改动补丁（AB→AC，含新桥点）
│   └── tiles/                      #   构建产出的独立 SVG 图块源稿（v1/v2）
├── maps/                           # build_map.py 产出的地图载入文档（MapSpec 校验通过）
│   ├── island_v1_ring.json         #   环边版 AB-BC-CD-DA
│   └── island_v2_reroute.json      #   改边版 AC-BC-CD-DA（仅差一条边，仍四区连通）
├── scenarios/                      # ★ 编辑资源：7 个战局（prefix_ops 停在倒数第二手）
│   ├── tie_keep_incumbent.json     #   平票对甲：incumbent 即时控制者保留 → 红10:蓝13
│   ├── tie_wait_adjacent.json      #   平票对乙：adjacent 邻区联动重算 → 红8:蓝15
│   ├── edge_reroute_v1_ring.json   #   改边对版图一：环边 AB，末手红共享 AB → 红13:蓝10 逆转
│   ├── edge_reroute_v2_reroute.json #   改边对版图二：改边 AC，末手红共享 AC → 红8:蓝10
│   ├── two_region_lead.json        #   验收残局：A/B 两区并列领先，split/incumbent/adjacent 三路由
│   ├── two_region_double_flip.json #   一项行动改两个区多数（A 平→红、B 蓝→平）→ 红13:蓝11
│   └── action_order_reorder.json    #   终局行动重排：XY 18:11 / YX 16:13（即时计分事件账单）
├── hand_bills/                     # 与引擎互不导入的独立手算账单（逐区 formula/awards）
├── branches/branch_report.json     # 前缀枚举全量末步分支报告（34–43 分支/战局，同分异路证据）
├── demos/
│   ├── step_demo.md                # ★ 逐步操作演示（每步配独立手算与浏览器步骤号）
│   ├── walkthrough.json            # 20 步验收脚本的机器可读版本（与 desktop_acceptance.mjs 对应）
│   └── methodology.md              # 反推欠定 vs 分支生成可复演（含枚举实证数字）
└── acceptance/
    ├── pack_check_report.json      # verify_pack 三方对账 74/74
    ├── api_acceptance_report.json  # HTTP API 验收 35/35
    ├── desktop_report.json         # 无头 Chromium 真实点击验收 20/20
    └── screenshots/                # 20 张步骤截图（01..20，成功步骤无 _FAIL 后缀）
```

项目侧接线（不在本目录）：

- `area_majority/mapspec.py`：源件/补丁 → 地图文档 → `MapSpec` 校验与 SVG 渲染、`api_dict()`；
- `area_majority/engine.py`：地图规格、三种平票裁定、frozen/immediate 双计分时机、回合回滚；
- `area_majority/scoring.py`：引擎结算（split/incumbent/adjacent）；
- `area_majority/branches.py`：合法末步枚举与分支报告；
- `area_majority/server.py`：HTTP API（`/api/load_battle`、`/api/battle/route`、
  `/api/battle/reorder`、`/api/compare`、`/api/map_load`、`/api/bill`、`/api/branch_report` 等）；
- `web/index.html`：区域多数主操作入口（地图点击落子、地图版本/战局载入、裁定切换、
  末手按钮、终局计分格 `#grid`、试算格、并排核对）；
- `web/battle.html`：战局包工作台；
- `tools/build_map.py`、`tools/handcalc.py`、`tools/verify_pack.py`：构建与独立核验；
- `scripts/api_acceptance.py`、`scripts/desktop_acceptance.mjs`：两层自动验收。

## 验收要求对照

| 任务书要求 | 交付位置 | 证据 |
|---|---|---|
| 图块源稿 + 逐步操作演示解释平票对名次影响 | `source/`、`demos/step_demo.md` 第 1 节 | 步骤 07–10 截图/报告；手算账单 |
| 同分残局可从倒数第二手开局的编辑资源 | 7 个场景的 `prefix_ops` + `final_hand` | 步骤 07；API `load_battle` 只应用前缀 |
| 两局当前分数/棋子数完全相同、两种裁定 | `tie_keep_incumbent` / `tie_wait_adjacent` | 指纹 `{红:2,蓝:5}`、试算 `{红:5,蓝:15}`；10:13 vs 8:15 |
| 改一条边裁判重算受牵连区域 + 两套可复演顺序 | `source/edge_edit_AB_to_AC.json`、edge 对、`full_ops` | 步骤 02–04、14；v2 拒 AB；74/74 含边表断言 |
| 移动/落子后最终排名与独立手算账单核对 | `hand_bills/*.bill.json`、`tools/handcalc.py` | 46 区块；`/api/bill` 在工作台渲染 |
| 区分两种残局构造方法论 | `demos/methodology.md`、`branches/branch_report.json` | 同分异路 2/10/2/1/6；步骤 19 |
| 两张只差一条边的收官版图 + 重排终局行动 + 名次逆转 | edge 对 + `action_order_reorder` | 13:10 逆转 vs 8:10；XY/YX 18:11/16:13（步骤 16–18） |
| 从虚拟桌面打开四区连通手绘岛图并接回操作入口、终局计分格可直接查看 | `scripts/launch_virtual_desktop.sh`、`web/index.html` | 步骤 01、03；`#grid` 终局计分格 |
| 可编辑源件接到真实载入流程、产生新版本并在项目内交互验收、保留可继续编辑项目 | source → build → maps → `/api/map_load` → 浏览器 | 步骤 02；源件/地图/场景均为纯 JSON 可继续编辑 |
| 两区并列领先残局走出两种结算 | `two_region_lead` 三路由 | 步骤 11–13（split 13:13 各 4:4；incumbent A红5/B蓝5） |
| 总分逐区独立复算；一项行动改两个区多数；只改一处输入并排核对计分格 | handcalc、`two_region_double_flip`、compare edge | run_all 全绿；步骤 15 |

## 如何继续编辑

1. 改地图：编辑 `source/map_source.json`（或复制补丁改 `change_edge`），运行
   `python3 tools/build_map.py`；在页面“地图版本”下拉选新版本并“载入地图”。
   新边若破坏四区连通或端点/桥点校验，构建期直接报错，不会产出坏地图。
2. 改战局：编辑 `scenarios/<id>.json` 的 `prefix_ops`/`final_hand`/规则/`expect`，
   同步更新 `hand_bills/<id>.bill.json`（或用 `tools/handcalc.py` 复核），然后跑
   `python3 tools/verify_pack.py` 与 `python3 scripts/api_acceptance.py`。
3. 新增末步分支证据：`python3 -m area_majority branches <scenario_id> --out /tmp/branch.json`。
4. 前端为原生 JS + 内联 SVG，无构建步骤；改 `web/*.html` 刷新即生效（服务按请求读盘）；
   改 Python 后重启 `scripts/launch_virtual_desktop.sh`（或手动重启 serve）。

## 验收结果（2026-12-06 复跑）

- 单元测试：37/37（`python3 -m unittest discover -s tests -p 'test_*.py'`）
- 源件构建校验：通过，两版仅差 `{A,B} → {A,C}`，公共三边 B-C/C-D/D-A 不变，均 BFS 连通
- 独立手算：46 个逐区区块全部一致
- 战局包校验：74/74（`acceptance/pack_check_report.json`）
- HTTP API：35/35（`acceptance/api_acceptance_report.json`）
- 无头浏览器：20/20，控制台错误 0、页面错误 0（`acceptance/desktop_report.json`）

本环境无显示、无 CJK 字体、无 pip/root；Playwright 与用户态系统库位于 `/tmp/pw` 与
`/tmp/pw-libs`，故浏览器验收以无头方式完成并在此如实说明；功能断言基于 DOM 真实文本，
不依赖截图中的字形渲染。
