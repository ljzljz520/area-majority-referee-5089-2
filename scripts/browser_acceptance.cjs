#!/usr/bin/env node
/* 真实浏览器交互验收：驱动 web/index.html 走完整战局包流程并截图。
 * 用法（在仓库根目录）：
 *   node scripts/browser_acceptance.cjs
 * 可用环境变量覆盖：UI_BASE、PW_DIR、CHROME_BIN、SHOT_DIR。
 * 这是项目自带的验收脚本；浏览器二进制与系统库在 /tmp 的隔离引导目录中。
 */
const fs = require("fs");
const path = require("path");

const BASE = process.env.UI_BASE || "http://127.0.0.1:8000";
const PW_DIR = process.env.PW_DIR || "/tmp/browser/pw/node_modules/playwright";
const CHROME_BIN = process.env.CHROME_BIN ||
  "/tmp/browser/pw-browsers/chromium-1208/chrome-linux/chrome";
const SHOT_DIR = process.env.SHOT_DIR || "/workspace/screenshots";
const REPORT = "/workspace/battle_pack/browser_verification.json";

fs.mkdirSync(SHOT_DIR, { recursive: true });
const { chromium } = require(PW_DIR);

const checks = [];
const consoleErrors = [];
const pageErrors = [];
const failedRequests = [];

function check(name, cond, detail = "") {
  checks.push({ name, ok: !!cond, detail: String(detail) });
  console.log(`${cond ? "PASS" : "FAIL"}  ${name}${detail ? "  — " + detail : ""}`);
  if (!cond) throw new Error("断言失败: " + name + " " + detail);
}

async function shot(page, name) {
  const file = path.join(SHOT_DIR, name + ".png");
  await page.screenshot({ path: file, fullPage: true });
  console.log("  screenshot ->", path.relative("/workspace", file));
}

async function textOf(page, selector) {
  return (await page.textContent(selector).catch(() => "")) || "";
}

async function waitText(page, selector, needle, timeout = 15000) {
  await page.waitForFunction(
    ([sel, s]) => {
      const el = document.querySelector(sel);
      return el && el.textContent.includes(s);
    },
    [selector, needle],
    { timeout }
  );
}

async function main() {
  const libDirs = fs.readdirSync("/tmp/debs/root")
    .map((d) => `/tmp/debs/root/${d}/aarch64-linux-gnu`)
    .filter((p) => fs.existsSync(p));
  const usrLib = "/tmp/debs/root/usr/lib/aarch64-linux-gnu";
  if (fs.existsSync(usrLib)) libDirs.push(usrLib);
  const ldPath = libDirs.join(":") + ":" + (process.env.LD_LIBRARY_PATH || "");

  const browser = await chromium.launch({
    executablePath: CHROME_BIN,
    headless: true,
    args: ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu",
           "--no-first-run", "--disable-background-networking"],
    env: { ...process.env, LD_LIBRARY_PATH: ldPath, LANG: "zh_CN.UTF-8" },
  });
  const context = await browser.newContext({
    viewport: { width: 1440, height: 1000 },
    deviceScaleFactor: 1,
    locale: "zh-CN",
  });
  const page = await context.newPage();
  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push(msg.text());
  });
  page.on("pageerror", (err) => pageErrors.push(String(err && err.stack || err)));
  page.on("requestfailed", (req) => {
    failedRequests.push(`${req.method()} ${req.url()} :: ${req.failure()?.errorText}`);
  });

  // 1. 首屏：四区连通岛图由源件渲染
  await page.goto(BASE + "/", { waitUntil: "networkidle", timeout: 30000 });
  await page.waitForSelector("#map path.region", { timeout: 15000 });
  await page.waitForFunction(() => document.querySelectorAll("#map path.region").length === 4);
  await page.waitForFunction(() => document.querySelectorAll("#packSelect option").length === 3);
  check("首屏标题", (await textOf(page, "h1")).includes("区域多数"));
  const borderKeys = await page.$$eval("#map circle.border", (els) =>
    els.map((e) => e.getAttribute("data-border")));
  check("v1 四条规范键邻接边", JSON.stringify(borderKeys) ===
    JSON.stringify(["A-B", "B-C", "C-D", "A-D"]), borderKeys.join(","));
  check("地图版本下拉含 v2", await page.$eval("#mapSelect", (s) => s.innerHTML.includes("island-four-v2-acbridge")));
  check("逐区账单面板存在", (await textOf(page, "#regionBills")).includes("逐区"));
  await shot(page, "01_map_v1_initial");

  // 2. 从倒数第二手 C0 开局
  await page.selectOption("#packSelect", "tie-shared-penultimate");
  await page.click("#btnPackLoad");
  await waitText(page, "#packInfo", "第 10 手");
  await page.waitForSelector("#branchBtns button.branchBtn", { count: 3 });
  const bills0 = await textOf(page, "#regionBills");
  check("C0 逐区试算 红12", bills0.includes("红12"));
  check("C0 逐区试算 蓝12", bills0.includes("蓝12"));
  check("C0 影响行含 A 2:2", bills0.includes("红2") && bills0.includes("蓝2"));
  await shot(page, "02_pack_checkpoint_c0");

  // 3. 局一：控制者保留
  await page.click('button.branchBtn[data-b="controller_keep"]');
  await waitText(page, "#billCheck", "通过 ✓");
  let bill = await textOf(page, "#billCheck");
  check("controller 分支手账通过", bill.includes("通过 ✓") && bill.includes("红11") && bill.includes("蓝13"), bill.replace(/\s+/g, " ").slice(0, 160));
  const grid1 = await textOf(page, "#grid");
  check("计分格标注控制者保留", grid1.includes("控制者保留"));
  const totals1 = await textOf(page, "#totals");
  check("局一名次 蓝>红", totals1.includes("蓝 > 红"));
  await shot(page, "03_controller_keep");

  // 4. 局二：邻区重算
  await page.click('button.branchBtn[data-b="neighbor_recompute"]');
  await waitText(page, "#billCheck", "红14");
  bill = await textOf(page, "#billCheck");
  check("neighbor 分支 红14蓝10 通过", bill.includes("通过 ✓") && bill.includes("红14") && bill.includes("蓝10"), bill.replace(/\s+/g, " ").slice(0, 160));
  const grid2 = await textOf(page, "#grid");
  check("局二 A 红5 且 B 并列", grid2.includes("第1名(并列)"));
  await shot(page, "04_neighbor_recompute");

  // 5. 载入 v2 单输入地图
  await page.selectOption("#mapSelect", "island-four-v2-acbridge");
  await page.click("#btnMapLoad");
  await page.waitForFunction(() => document.querySelector("#map").innerHTML.includes('data-border="A-C"'));
  const borderKeysV2 = await page.$$eval("#map circle.border", (els) =>
    els.map((e) => e.getAttribute("data-border")));
  check("v2 主图出现 A-C 第五条边", borderKeysV2.length === 5 && borderKeysV2.includes("A-C"), borderKeysV2.join(","));
  await shot(page, "05_map_v2_acbridge");

  // 6. 并排核对一条边
  await page.click("#btnCompare");
  await page.waitForSelector("#compareWrap:not([hidden]) .cmpCard", { count: 2 });
  await waitText(page, "#compareDiff", "是 ✓");
  const diff = await textOf(page, "#compareDiff");
  check("diff 声明仅改一处", diff.includes("one_input") === false && diff.includes("严格“只改一处输入”：是 ✓"));
  check("diff 受牵连区域 A/C 名称", diff.includes("北岬、南礁") && diff.includes("A / C"));
  check("diff 名次逆转", diff.includes("名次逆转：是 ✓"));
  check("跨边界 v1 拒绝", diff.includes("裁判拒绝") && diff.includes("未知边界"));
  const cards = await textOf(page, "#compareCards");
  check("卡片含 S1 11:13 与 S2 13:11",
    cards.includes("红 11") && cards.includes("蓝 13") && cards.includes("红 13") && cards.includes("蓝 11"));
  check("并排卡各含计分格表", await page.$$eval(".cmpCard table", (t) => t.length === 2));
  await shot(page, "06_compare_grids");

  // 7. 验收用例：一项行动改两区
  await page.click("#btnAccept");
  await waitText(page, "#acceptReport", "两区多数同时改变");
  const acc = await textOf(page, "#acceptReport");
  check("验收前后持有者", acc.includes("行动前多数") && acc.includes("东湾=黄") &&
    acc.includes("红在 A-B 放共享后多数") && acc.includes("北岬=红") && acc.includes("东湾=平票/无主"),
    acc.replace(/\s+/g, " ").slice(0, 260));
  await shot(page, "07_acceptance_two_regions");

  // 8. 验收局面结束计分，计分格直接可见
  await page.click("#btnEnd");
  await page.waitForFunction(() => {
    const b = document.querySelector("#banner");
    return b && !b.hidden && b.textContent.includes("计分已结束");
  });
  const grid8 = await textOf(page, "#grid");
  check("验收结算格覆盖三玩家", grid8.includes("红") && grid8.includes("蓝") && grid8.includes("黄") && grid8.includes("空区"));
  await shot(page, "08_acceptance_settled_grid");

  // 9. 两区并列领先残局 α/β
  await page.selectOption("#packSelect", "two-region-lead-branch");
  await page.click("#btnPackLoad");
  await page.waitForSelector("#branchBtns button.branchBtn", { count: 4 });
  await waitText(page, "#packInfo", "第 7 手");
  await page.click('button.branchBtn[data-b="settle_alpha_red_ties_A"]');
  await waitText(page, "#billCheck", "红9");
  bill = await textOf(page, "#billCheck");
  check("α 手账 红9蓝7黄5 通过", bill.includes("通过 ✓") && bill.includes("红9") &&
    bill.includes("蓝7") && bill.includes("黄5"), bill.replace(/\s+/g, " ").slice(0, 160));
  const rankAlpha = await page.$eval("#totals div", (el) => el.textContent);
  check("α 排名文本", rankAlpha.includes("红 > 蓝 > 黄"), rankAlpha);
  await shot(page, "09_lead_alpha_red");

  await page.click('button.branchBtn[data-b="settle_beta_blue_ties_B"]');
  await waitText(page, "#billCheck", "红7");
  const rankBeta = await page.$eval("#totals div", (el) => el.textContent);
  check("β 名次逆转 蓝>红>黄", rankBeta.includes("蓝 > 红 > 黄"), rankBeta);
  bill = await textOf(page, "#billCheck");
  check("β 手账 红7蓝9黄5 通过", bill.includes("通过 ✓") && bill.includes("蓝9") && bill.includes("黄5"));
  await shot(page, "10_lead_beta_reversal");

  // 10. 自由操作：重开 C0 → 切控制者裁定 → 手动结束
  await page.selectOption("#packSelect", "tie-shared-penultimate");
  await page.click("#btnPackLoad");
  await waitText(page, "#packInfo", "第 10 手");
  await page.click("#btnTie");
  await waitText(page, "#btnTie", "控制者保留");
  await page.click("#btnEnd");
  await page.waitForFunction(() => {
    const b = document.querySelector("#banner");
    return b && !b.hidden && b.textContent.includes("计分已结束");
  });
  const billsAfter = await textOf(page, "#regionBills");
  check("手动 controller 终局逐区复算一致", billsAfter.includes("✓ 可逐区独立复算"));
  const totFree = await textOf(page, "#totals");
  check("手动控制者结算 蓝13", totFree.includes("13") && totFree.includes("蓝"));
  check("手动结算格有控制者标记", (await textOf(page, "#grid")).includes("控制者保留"));
  await shot(page, "11_free_controller_play");

  // 11. 真实地图点击：重试 → 点 A 区放红子 → 切共享工具点 A-B 桥点
  await page.click("#btnRetry");
  await page.waitForFunction(() => document.querySelector("#order").textContent.includes("暂无行动"));
  const labelCoord = await page.evaluate(() => {
    const svg = document.querySelector("#map");
    const t = svg.querySelector('text.rlabel');
    const pt = svg.createSVGPoint();
    pt.x = parseFloat(t.getAttribute("x"));
    pt.y = parseFloat(t.getAttribute("y")) - 8;
    const p = pt.matrixTransform(svg.getScreenCTM());
    return { x: p.x, y: p.y };
  });
  await page.mouse.click(labelCoord.x, labelCoord.y);
  await page.waitForFunction(() => document.querySelector("#order").textContent.startsWith("1.红"));
  await page.selectOption("#tool", "shared");
  await page.click('circle.border[data-border="A-B"]');
  await page.waitForFunction(() => document.querySelector("#order").textContent.includes("2.红"));
  const borderState = await page.evaluate(() => ({
    ab: (window.STATE || STATE).board.borders["A-B"],
    regionA: (window.STATE || STATE).board.regions["A"],
  }));
  const orderText = await textOf(page, "#order");
  check("地图点击落子+桥点共享进入次序", orderText.includes("1.红") && orderText.includes("2.红"), orderText);
  check("A 区已有红棋子、A-B 桥点已有红共享子",
    Array.isArray(borderState.ab) && borderState.ab.length === 1 &&
    borderState.ab[0].player === "红" && borderState.ab[0].kind === "shared" &&
    Array.isArray(borderState.regionA) && borderState.regionA.some((p) => p.player === "红" && p.kind === "piece"),
    JSON.stringify(borderState));
  await shot(page, "12_manual_map_clicks");

  // 12. 分包核对按钮（全包）
  await page.click("#btnPackVerify");
  await waitText(page, "#billCheck", "全包手账核对：全部通过 ✓");
  await shot(page, "13_pack_verify");

  const report = {
    base: BASE,
    chrome: CHROME_BIN,
    at: new Date().toISOString(),
    checks,
    checkCount: checks.length,
    allOk: checks.every((c) => c.ok),
    consoleErrors,
    pageErrors,
    failedRequests: failedRequests.filter((r) => !r.includes("favicon.ico")),
    screenshots: fs.readdirSync(SHOT_DIR).filter((f) => f.endsWith(".png")).sort(),
  };
  fs.writeFileSync(REPORT, JSON.stringify(report, null, 2), "utf-8");
  console.log(`\n${checks.length} 项 UI 断言全部通过；截图 ${report.screenshots.length} 张；报告 ${REPORT}`);
  if (pageErrors.length) {
    console.log("PAGE ERRORS:", pageErrors);
    await browser.close();
    process.exit(2);
  }
  await browser.close();
}

main().catch(async (err) => {
  console.error("浏览器验收脚本失败:", err);
  try {
    const { chromium } = require(PW_DIR);
  } catch {}
  process.exit(1);
});
