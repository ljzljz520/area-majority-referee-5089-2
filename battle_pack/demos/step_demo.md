# 地图与边缘战局包 · 逐步操作演示

本演示对应 `demos/walkthrough.json` 的 20 个浏览器步骤与 `scripts/desktop_acceptance.mjs` 的真实点击验收。
所有分数都有两份独立凭据：引擎 `area_majority/scoring.py` 的结算结果，与 `tools/handcalc.py`
（与引擎互不导入）对 `battle_pack/hand_bills/*.bill.json` 的逐区手算复核；74 项包校验、
35 项 HTTP 验收、20 步无头浏览器验收全部通过。

- 项目根：`/workspace`
- 启动服务：`/usr/bin/python3 -m area_majority serve --port 8000`（或 `bash scripts/launch_virtual_desktop.sh`）
- 主入口（区域多数操作入口，终局计分格在右侧直接可见）：<http://127.0.0.1:8000/>
- 战局工作台（本包全部残局/路由/重排/并排核对）：<http://127.0.0.1:8000/battle>

> 环境如实说明：本交付容器没有显示桌面，也没有安装 CJK 字体。验收用无头 Chromium + Playwright
> 真实打开页面、真实点击/下拉，断言读取的是 DOM 中的真实中文文本（不是截图 OCR）；截图
> （`battle_pack/acceptance/screenshots/`）用于核对版式、手绘地图、配色与表格结构，中文在截图里
> 可能显示为方框。在有桌面与中文字体的机器上运行 `scripts/launch_virtual_desktop.sh` 即为
> “从虚拟桌面打开”的真实载入流程。

---

## 0. 地图源稿 → 图块 → 真实载入链路

可编辑源件只有一处地图输入：

- `battle_pack/source/map_source.json`：四区（A 北岬 / B 东湾 / C 南礁 / D 西林）手绘岛图
  的路径几何、区域标签点、环边 `A-B、B-C、C-D、D-A` 与四个桥点坐标、配色。
- `battle_pack/source/edge_edit_AB_to_AC.json`：**唯一一处输入改动**补丁
  `change_edge: old=[A,B] → new={a:A,b:C,point:[398,300]}`。

构建（同时做 MapSpec 校验：区域/几何/边端点/桥点/重复边/BFS 四区连通）：

```bash
python3 tools/build_map.py            # 写出 maps/island_v1_ring.json、island_v2_reroute.json 与两张 SVG 图块
python3 tools/build_map.py --check    # 只校验不写盘
```

产物：

- 载入文档 `battle_pack/maps/island_v1_ring.json`（环边版）、`island_v2_reroute.json`（改边版）；
- 图块源稿 `battle_pack/source/tiles/island_v1_ring.svg`、`island_v2_reroute.svg`。

真实载入链路：源件 → `tools/build_map.py` → 地图文档 → `area_majority/mapspec.py:MapSpec.from_doc`
→ Engine / Server / 前端同一数据链路。主入口顶部“地图版本”下拉（`#mapSelect`）选择版本后点
“载入地图”（`POST /api/map_load`）即重建引擎；v2 下旧边 `A-B` 的行动会被裁判以
`未知边界: ['A','B']（本地图版本 island_v2_reroute 没有这条邻接边）` 拒绝，而 `A-C` 可以落子
（浏览器验收步骤 02 与 API 验收均断言）。

**继续编辑**：改 `map_source.json` 或补丁后重跑 `build_map.py`，再在页面重新“载入地图”即可；
地图 JSON 每次载入都从磁盘读取，无需重启服务。战局 JSON、手算账单同理（按请求读盘）；只有改动
`area_majority/*.py` 后才需要重启 8000 服务。

---

## 1. 演示主线一：同一个倒数第二手，两种平票裁定（任务验收核心）

两个战局 `tie_keep_incumbent`（甲）与 `tie_wait_adjacent`（乙）的 `prefix_ops` 7 手**逐行动
相同**，`final_hand` 也相同（红在 A 放一枚棋子），因此停在倒数第二手时：

- 棋子数完全相同：红 2（C 区两枚）、蓝 5（A-B 桥共享 1 + B 区 2 + D 区 2）；
- split 试算总分完全相同：**红 5 : 蓝 15**。

第 7 手后的影响力（共享子对桥两端各计 1）：

| 区域 | 影响力 | 第 7 手后试算（split 分值表 [5,3]） |
|---|---|---|
| A 北岬 | 蓝 1（A-B 桥共享） | 蓝独占 → 蓝 5 |
| B 东湾 | 蓝 2 区域子 + 蓝 1 桥共享 = 蓝 3 | 蓝独占 → 蓝 5 |
| C 南礁 | 红 2 区域子 | 红独占 → 红 5 |
| D 西林 | 蓝 2 区域子 | 蓝独占 → 蓝 5 |

合计 红 5、蓝 15，与两个场景的 `start_fingerprint.preview_totals_split` 一致
（`tests/test_battle_pack.py::test_identical_penultimate_start` 断言）。

### 操作路径（工作台 /battle，步骤 07–09）

1. 下拉选 `战局甲 · 平票按即时控制者保留地块`（`tie_keep_incumbent`），点“载入到倒数第二手”。
   状态栏出现“已停在倒数第二手：前缀 7 步”，指纹卡显示
   `棋子数 {"红":2,"蓝":5}；split 试算总分 {"红":5,"蓝":15}`（步骤 07）。
2. 点“执行末手并裁判结算”（等价于先执行 `final_hand` 红在 A 放棋子，再执行 `end_scoring`
   同一快照一次结算四区）。

### 1.1 甲：incumbent —— 即时控制者保留地块

第 8 手红在 A 落子后，A 影响力变成 **红 1（区域子）: 蓝 1（A-B 桥共享）= 1:1 平票**。
`last_control[A]` 记录最近触碰 A 的玩家为第 8 手的红方；`tie_policy=incumbent` 让平票组的
首位 5 分归即时控制者：

- A：红（即时控制者）第 1 名 **5**，蓝第 2 名 **3**，裁定标记 `incumbent`；
- B：蓝 3 独占 → 蓝 **5**；C：红 2 → 红 **5**；D：蓝 2 → 蓝 **5**。

独立手算账单 `hand_bills/tie_keep_incumbent.bill.json`：

> 红 = A5 + C5 = **10**；蓝 = A3 + B5 + D5 = **13** → 名次 蓝 > 红。

浏览器步骤 08 断言 `#totalsBox` 为 10/13、`#gridBox` 含“即时控制者保留”与北岬行、
`#billBox` 展示同一手算汇总。

### 1.2 乙：adjacent —— 等相邻区结算后重算多数

乙配置 `adjacent_links: {"A": "B"}`，即 A 平票时先结算联动邻区 B，并取**同一快照**下 B 的
独占多数持有者破平。冻结结算顺序由 `Engine._adjacent_order()` 给出：**B → A → C → D**
（步骤 09 断言东湾行排在北岬行之前，且 A、B 结算事件 `snapshot_id` 相同）。

1. 先结算 B：影响力蓝 3 → 蓝独占 5，记录邻区持有者 = **蓝**；
2. 再重算 A：仍是 红 1 : 蓝 1 平票；邻区 B 的独占多数持有者蓝恰在平票组内 →
   蓝取首位 **5**，红取次位 **3**，裁定标记 `adjacent`、`neighbor_holder=蓝`；
3. C 红 2 → 红 5；D 蓝 2 → 蓝 5。

独立手算账单 `hand_bills/tie_wait_adjacent.bill.json`：

> 红 = A3 + C5 = **8**；蓝 = A5 + B5 + D5 = **15** → 名次 蓝 > 红。

### 1.3 平票如何影响“名次”

| 同一棋盘/同一末手 | A 区第 1 名归属 | A 区 红/蓝 得分 | 总分 红:蓝 | 总名次 |
|---|---|---|---|---|
| 甲 incumbent（即时控制者） | 红（第 8 手刚控制 A） | 5 / 3 | **10 : 13** | 蓝 > 红 |
| 乙 adjacent（先结 B 再重算 A） | 蓝（邻区 B 多数持有者） | 3 / 5 | **8 : 15** | 蓝 > 红 |

平票裁定没有改变这局的总名次顺序，但**翻转了 A 区的名次归属**，并使红方总分相差 2 分
（10 vs 8）。这正是“解释平票对名次的影响”的可复演边界：输入完全相同，唯一变量是裁判规则。
工作台“平票裁定对”按钮（步骤 10，主入口步骤 05）把两张四区计分格与手算算术并排展示。

---

## 2. 演示主线二：两区并列领先的残局，玩家走出两种结算（指定验收步骤）

场景 `two_region_lead`：前缀 7 手为
`蓝 A 子、红 A 子、红 B 子、蓝 B 子、蓝 C 子×2、红 D 子`，末手第 8 手 `红在 D 放棋子`。
本残局没有任何共享子，终局各区影响力：

- A 北岬：红 1 : 蓝 1（平票；最近控制 A 的是第 2 手红）；
- B 东湾：红 1 : 蓝 1（平票；最近控制 B 的是第 4 手蓝）；
- C 南礁：蓝 2（蓝独占 5）；
- D 西林：红 1（前缀）+ 红 1（末手）= 红 2（红独占 5）。

在 /battle 载入该场景后，`#routeCard` 给出三个路由按钮，都从**同一倒数第二手前缀**重建、
执行同一末手：

| 路由 | 规则 | A 格 | B 格 | 总分 | 浏览器步骤 |
|---|---|---|---|---|---|
| split 结算一 | 平分所占名次分值和向下取整：1:1 各 `(5+3)//2=4` | 红4/蓝4（并列） | 红4/蓝4（并列） | **红 13 : 蓝 13** | 11 |
| incumbent 结算二 | 即时控制者保留首位 5 | 红5 / 蓝3（红最后触 A） | 蓝5 / 红3（蓝最后触 B） | **红 13 : 蓝 13** | 12 |
| adjacent 结算三 | 链接 `{A:D, B:C}`，顺序 D→A→C→B，用邻区持有者破平 | 红5 / 蓝3（D 持红） | 蓝5 / 红3（C 持蓝） | **红 13 : 蓝 13** | 13 |

注意 split 与 incumbent 的**总分都是 13:13、总名次并列**，但终局计分格的逐区归属完全不同
（split 下 A/B 各两个 4 分并列单元格；incumbent 下 A 红 5、B 蓝 5）。这就是任务要求的
“制作一个两区并列领先的残局，让玩家能走出两种结算”：玩家点击不同路由即可亲眼看到同一残局
在两种裁判规则下的计分格差异，并用右侧/工作台的终局计分格直接核对。单元测试
`TestTwoRegionLeadRoutes` 锁定三路由的总分、单元格与结算顺序。

主入口顶部“平票裁定”下拉也可在载入战局后切换规则并重新载入同一前缀（`POST /api/policy`
或带 `tie_policy` 的 `/api/load_battle`）；带路由链接的 adjacent 三结算请使用 /battle 的
路由按钮（路由链接保存在场景 `routes` 中）。

---

## 3. 演示主线三：作者改一条邻接边，裁判重算受牵连区域 + 两套可复演序列

两个收官版图 `edge_reroute_v1_ring`（环边 A-B）与 `edge_reroute_v2_reroute`（唯一改动
A-B → A-C，新桥点 [398,300]）共享同一 4 手前缀：
`蓝在 A 放子×2、红在 C 放子、蓝在 D 放子`（棋子 红 1 蓝 3）。
区别只在预定末手：v1 是 `红在 A-B 桥放共享子`；v2 是 `红在 A-C 桥放共享子`
（末手必须落在本地图版本真实存在的边上）。

### 3.1 环边版 v1（序列一：`edge_reroute_v1_ring.full_ops`）

红在 A-B 桥的共享子对 **A、B 两端各计 1**：

- A：蓝 2 区域子 vs 红 1 桥共享 → 蓝第 1 名 5，红第 2 名 3；
- B：原本空区，现仅红 1 桥共享 → 红独占 5；
- C：红 1 区域子 → 红 5；D：蓝 1 → 蓝 5。

账单 `edge_reroute_v1_ring.bill.json`：**红 = A3+B5+C5 = 13；蓝 = A5+D5 = 10 → 名次 红 > 蓝**。
起点试算为 红 5（C）: 蓝 10（A+D），末手后红完成**名次逆转**（蓝 > 红 → 红 > 蓝）。

### 3.2 改边版 v2（序列二：`edge_reroute_v2_reroute.full_ops`）

同一只手改落在 A-C 桥：

- A 是 A-B 与 A-C 的公共端点，影响力不变：蓝 2 vs 红 1（现在来自 A-C 桥）→ 蓝 5 / 红 3；
- C：红 1 区域子 + 红 1 新桥共享 = 红 2 → 红仍独占 5（分值不变）；
- B：A-B 边已从地图删除，B 既无区域子也无任何邻边共享 → **空区，无人获奖**；
- D：蓝 1 → 蓝 5。

账单 `edge_reroute_v2_reroute.bill.json`：**红 = A3+C5 = 8；蓝 = A5+D5 = 10 → 名次 蓝 > 红**，
不发生逆转。

### 3.3 裁判重算与并排核对

- 改边后构建期 `MapSpec.from_doc` 校验通过且 BFS 四区连通（v1/v2 均连通）；
- 运行期 `Engine._check_border` 对 v2 上的 `A-B` 行动抛 `RuleError` 并回滚回合号
  （`Engine.apply` 在 handler 异常时回滚 `turn`，不会污染计数）；
- 每次 `place_shared` 返回 `sorted(border)` 作为受影响区，结算只重算这些区；终局
  `end_scoring` 在同一快照结算四区。
- /battle“改一条边两版图”（步骤 14）与主入口同名按钮（步骤 04）调用 `POST /api/compare
  {"pair":"edge"}`，返回两侧终局计分格、总分、名次、独立算术与
  `ranking_reversal={start:[蓝,红], v1_final:[红,蓝], v2_final:[蓝,红]}`、
  `one_edge_diff={old:[A,B], new:[A,C]}`，前端渲染逆转链与唯一输入改动行。

两套行动顺序都可用 `python3 -m area_majority replay`/`/api/replay/step` 逐步重放，或用
`python3 -m area_majority branches edge_reroute_v1_ring` 复现分支枚举；独立手算账单是
最终排名的第三方核对（`tools/handcalc.py` 46 个逐区区块全部一致）。

---

## 4. 附加用例：一项行动同时改变两个区的多数

`two_region_double_flip`：前缀终局前 A 为 红1:蓝1 平票、B 为 红1:蓝2（蓝独占多数）、
C 为 红1:蓝1 平票、D 空。末手 `红在 A-B 桥放共享子`，同一共享子对桥两端各计 1：

- A：红1区域 + 红桥子 = 红2 : 蓝1 → 由平票变为**红独占**（红 5 / 蓝 3）；
- B：红1区域 + 红桥子 = 红2 : 蓝2 → 由**蓝独占**（蓝5/红3）变为平票（各 4）；
- C 维持 1:1（各 4）；D 空区。

账单：**红 = A5+B4+C4 = 13；蓝 = A3+B4+C4 = 11 → 红 > 蓝**。
工作台步骤 15 实跑并打开“一项行动改两区”对照，面板明确写出两个区的多数翻转链。
这满足虚拟桌面核查项“用例包含一项行动改变两个区的多数”。

---

## 5. 终局行动重排：XY / YX 两套可复演账单

`action_order_reorder` 是**逐区即时计分**（`mode=immediate`）残局：固定前缀两手
`红在 A 放子`、`蓝在 A 放子`（A 立即产生两次结算）；队列编辑资源 `reorder_queue` 含两个
终局行动 `X=红再落 A`、`Y=蓝再落 A`，玩家可用 ↑/↓ 重排后复演。即时模式下每次影响力行动
后按受影响区当场结算入账，事件账单逐回合列出。

| 顺序 | A 区四次入账（红得分 / 蓝得分） | 终局总分 | 浏览器步骤 |
|---|---|---|---|
| XY（X 红 → Y 蓝） | 红落：红5/蓝0；蓝落：4/4；红再落（红2:蓝1）：红5/蓝3；蓝再落（2:2）：4/4 | **红 18 : 蓝 11**，红 > 蓝 | 16（事件表 4 行 + 表头，“核对一致”） |
| YX（Y 蓝 → X 红） | 红落：红5/蓝0；蓝落：4/4；蓝再落（红1:蓝2）：红3/蓝5；红再落（2:2）：4/4 | **红 16 : 蓝 13**，红 > 蓝 | 17 |

步骤 18 用 ↓ 把 X 下移使队列变成 `[Y,X]`，点“按当前队列复演”，事件账单显示 `Y → X` 并
得到与预设 YX 相同的 16:13——证明队列编辑器产出的自定义顺序与预设路由同账。
`POST /api/battle/reorder` 返回 `event_bill`（已过滤空区补记事件）与 `order_meta.expect`，
前端把引擎总分与场景预期 `{红:18,蓝:11}` / `{红:16,蓝:13}` 直接比对显示“核对一致 ✓”；
单元测试 `TestReorder` 还逐事件断言了入账序列。

---

## 6. 两种残局构造方法论（边界条件区分）

完整论证与枚举数据见 [`methodology.md`](./methodology.md)，机器证据在
`../branches/branch_report.json`。一句话：

- **按终局得分反推残局是欠定的**：固定 `tie_keep_incumbent` 的倒数第二手前缀后，枚举全部
  35 个合法末步，其中除预定末手（红 A 放棋子 → 10:13）外，`B02 红在 A 放影响标记`、
  `B13 红把棋子 C→A 移动` 等不同末步也得到同一总分 10:13；`tie_wait_adjacent` 更有 10 个
  同分异路。只给目标分数无法唯一确定残局。
- **从可行末步分支生成对照版图是可复演的**：本包每个场景都固定前缀、枚举合法末步、逐分支
  跑完整引擎并与独立账单对账，预定分支的 `intended_matches_expect=true`，分支报告给出
  分支总数与“同分异路”清单，任何评审者都能按同一脚本重跑出相同版图。

---

## 7. 一键复跑全部验收

```bash
bash scripts/run_all_checks.sh
```

依次执行：37 项 unittest、地图源件 `--check`、独立手算 46 区块、战局包 74 项校验、
HTTP API 35 项验收；若本机存在 `/tmp/pw` Playwright 环境与 `node`，追加 20 步无头浏览器
验收。各报告：

| 验收 | 命令 | 报告 | 最新结果 |
|---|---|---|---|
| 单元/回归 | `python3 -m unittest discover -s tests -p 'test_*.py'` | 终端 | 37/37 |
| 源件构建 | `python3 tools/build_map.py --check` | 终端 | 通过（唯一边改动 AB→AC） |
| 独立手算 | `python3 -I tools/handcalc.py` | 终端 | 46 区块全部一致 |
| 战局包三方对账 | `python3 -I tools/verify_pack.py` | `battle_pack/acceptance/pack_check_report.json` | 74/74 `ok=true` |
| HTTP API | `python3 scripts/api_acceptance.py` | `battle_pack/acceptance/api_acceptance_report.json` | 35/35 `ok=true` |
| 真实浏览器交互 | 见 walkthrough.json 文首命令 | `battle_pack/acceptance/desktop_report.json` + `screenshots/` | 20/20 `ok=true`，0 pageerror / 0 console.error |

手动在浏览器里复核时，重点看三处：主入口右侧“终局计分格”（`#grid`，结算后直接可见，含
公开回合/时间与裁定列）、/battle 的“终局计分格”和“独立手算账单”卡、以及两个“并排核对”
面板的逆转链与算术行。
