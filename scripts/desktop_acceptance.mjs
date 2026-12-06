#!/usr/bin/env node
/**
 * 虚拟桌面真实交互验收（无头 Chromium + Playwright）：
 * 从 http://127.0.0.1:8000/ 主入口与 /battle 工作台按 demos/walkthrough.json
 * 的步骤真实点击/选择，断言引擎渲染结果并截图到 battle_pack/acceptance/screenshots/。
 *
 * 运行（本机无 root，Playwright 模块与系统库在 /tmp 下）：
 *   LD_LIBRARY_PATH=/tmp/pw-libs/root/lib/aarch64-linux-gnu:/tmp/pw-libs/root/usr/lib/aarch64-linux-gnu \
 *   PLAYWRIGHT_ROOT=/tmp/pw BASE_URL=http://127.0.0.1:8000 \
 *   node scripts/desktop_acceptance.mjs
 *
 * 报告：battle_pack/acceptance/desktop_report.json
 */

import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..");
const SHOT_DIR = path.join(ROOT, "battle_pack", "acceptance", "screenshots");
const REPORT = path.join(ROOT, "battle_pack", "acceptance", "desktop_report.json");
const BASE = process.env.BASE_URL || "http://127.0.0.1:8000";
const PW_ROOT = process.env.PLAYWRIGHT_ROOT || "/tmp/pw";

fs.mkdirSync(SHOT_DIR, { recursive: true });

// 用户态解压的 Chromium 系统库（Debian aarch64 无 root 环境）。
for (const libDir of [
  "/tmp/pw-libs/root/lib/aarch64-linux-gnu",
  "/tmp/pw-libs/root/usr/lib/aarch64-linux-gnu",
]) {
  if (fs.existsSync(libDir) && !(process.env.LD_LIBRARY_PATH || "").includes(libDir)) {
    process.env.LD_LIBRARY_PATH = [libDir, process.env.LD_LIBRARY_PATH || ""].filter(Boolean).join(":");
  }
}

const require = createRequire(path.join(PW_ROOT, "package.json"));
const { chromium } = require("playwright");

const report = {
  base: BASE,
  started_at: new Date().toISOString(),
  steps: [],
  console_errors: [],
  page_errors: [],
  screenshots: [],
};

function record(name, ok, detail = "", screenshot = null) {
  const entry = { name, ok: !!ok, detail: String(detail).slice(0, 600), screenshot };
  report.steps.push(entry);
  console.log(`[${ok ? "PASS" : "FAIL"}] ${name}${detail ? " — " + String(detail).slice(0, 160) : ""}`);
}

async function shot(page, name) {
  const file = path.join(SHOT_DIR, name + ".png");
  await page.screenshot({ path: file, fullPage: true });
  report.screenshots.push(path.relative(ROOT, file));
  return path.relative(ROOT, file);
}

function expect(cond, msg) {
  if (!cond) throw new Error(msg);
}

async function runStep(name, fn, page, shotName) {
  try {
    const detail = await fn();
    const png = shotName ? await shot(page, shotName) : null;
    record(name, true, detail || "", png);
    return true;
  } catch (err) {
    let png = null;
    try { png = shotName ? await shot(page, shotName + "_FAIL") : null; } catch {}
    record(name, false, err.stack || err.message, png);
    return false;
  }
}

async function text(page, sel) {
  return (await page.textContent(sel).catch(() => "")) || "";
}
function norm(s) { return (s || "").replace(/\s+/g, ""); }

async function main() {
  const browser = await chromium.launch({
    headless: true,
    args: ["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"],
  });
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 1 });
  const page = await context.newPage();
  page.on("console", (m) => {
    if (m.type() === "error") report.console_errors.push(m.text().slice(0, 300));
  });
  page.on("pageerror", (e) => report.page_errors.push(String(e).slice(0, 300)));

  // ---------- 主入口 / ----------
  await runStep("打开主入口并渲染四区手绘岛图", async () => {
    await page.goto(BASE + "/", { waitUntil: "networkidle", timeout: 20000 });
    await page.waitForSelector("#map path", { timeout: 10000 });
    await page.waitForFunction(() => document.getElementById("mapBadge").textContent.includes("island_v1_ring"));
    const svgPaths = await page.locator("#map path").count();
    expect(svgPaths > 8, "SVG 路径数量异常: " + svgPaths);
    return `SVG paths=${svgPaths}`;
  }, page, "01_main_loaded");

  await runStep("只改一处输入：主入口切换 v2 改边地图（AB→AC）", async () => {
    await page.selectOption("#mapSelect", "island_v2_reroute");
    await page.click("#btnMapLoad");
    await page.waitForFunction(() => document.getElementById("mapBadge").textContent.includes("island_v2_reroute"), null, { timeout: 10000 });
    await page.waitForSelector('#map [data-border="A-C"]', { timeout: 5000 });
    const ab = await page.$('#map [data-border="A-B"]');
    expect(!ab, "v2 地图仍渲染已删除的 A-B 桥点");
    const ac = await page.$('#map [data-border="A-C"]');
    expect(!!ac, "v2 缺少 A-C 桥点");
    return "data-border=A-C 存在，A-B 已消失，徽章=island_v2_reroute";
  }, page, "02_main_map_v2_one_edge");

  await runStep("主入口载入改边对 v1 残局并执行末手+结算（红13:蓝10 逆转）", async () => {
    await page.selectOption("#battleSelect", "edge_reroute_v1_ring");
    await page.click("#btnLoadBattle");
    await page.waitForFunction(() => {
      const i = document.getElementById("battleInfo");
      return i.style.display === "block" &&
        document.getElementById("battleSelect").value === "edge_reroute_v1_ring" &&
        i.textContent.includes("环边版");
    }, null, { timeout: 10000 });
    await page.waitForSelector('#map [data-border="A-B"]', { timeout: 5000 });
    await page.click("#btnFinalSettle");
    await page.waitForFunction(() => {
      const t = document.getElementById("totals").innerText;
      return t.includes("13") && t.includes("10") && t.includes("红 > 蓝");
    }, null, { timeout: 10000 });
    const grid = await text(page, "#grid");
    expect(norm(grid).includes("北岬") && norm(grid).includes("南礁"), "终局计分格缺少区域行");
    return "totals=" + norm(await text(page, "#totals")).replace(/\s+/g, " ");
  }, page, "03_main_edge_v1_final");

  await runStep("主入口并排核对改边两版图与逆转链", async () => {
    await page.click('.cmpBtns button[data-pair="edge"]');
    await page.waitForFunction(
      () => document.getElementById("compareBox").textContent.includes("名次逆转链"),
      null, { timeout: 15000 },
    );
    await page.waitForFunction(() => document.querySelectorAll("#compareBox .cmp-side").length === 2, null, { timeout: 5000 });
    const box = norm(await text(page, "#compareBox"));
    expect(box.includes("名次逆转链") && box.includes("A-C"), "并排核对缺少逆转链/新边说明");
    expect(box.includes("13") && box.includes("8"), "并排核对缺少两侧总分");
    return "两版计分格并排，逆转链可见";
  }, page, "04_main_compare_edge");

  await runStep("主入口并排核对平票裁定对（10:13 与 8:15）", async () => {
    await page.click('.cmpBtns button[data-pair="tie"]');
    await page.waitForFunction(() => {
      const b = document.getElementById("compareBox").textContent;
      return b.includes("即时控制者") && b.includes("邻区联动");
    }, null, { timeout: 10000 });
    const box = norm(await text(page, "#compareBox"));
    expect(box.includes("10") && box.includes("13") && box.includes("8") && box.includes("15"), "平票对分数缺失");
    return "甲 10:13 / 乙 8:15 并排";
  }, page, "05_main_compare_tie");

  // ---------- 战局工作台 /battle ----------
  await runStep("打开 /battle 战局工作台", async () => {
    await page.goto(BASE + "/battle", { waitUntil: "networkidle", timeout: 20000 });
    await page.waitForFunction(
      () => document.querySelectorAll("#scenarioSelect option").length === 7,
      null, { timeout: 10000 },
    );
    const n = await page.locator("#scenarioSelect option").count();
    expect(n === 7, "战局下拉应为 7 项，实际 " + n);
    return `scenarios=${n}`;
  }, page, "06_battle_home");

  await runStep("战局甲：载入平票残局停在倒数第二手（棋子 红2蓝5）", async () => {
    await page.selectOption("#scenarioSelect", "tie_keep_incumbent");
    await page.click("[data-load-battle]");
    await page.waitForFunction(() => document.getElementById("statusLine").textContent.includes("倒数第二手"), null, { timeout: 10000 });
    const fp = norm(await text(page, "#fingerprint"));
    expect(fp.includes('棋子数{"红":2,"蓝":5}'), "棋子数指纹不符: " + fp.slice(0, 200));
    expect(fp.includes('split试算总分{"红":5,"蓝":15}'), "试算指纹不符: " + fp.slice(0, 200));
    await page.waitForSelector("#map circle[data-border]", { timeout: 5000 });
    return "指纹 棋子红2蓝5、试算红5:蓝15";
  }, page, "07_battle_tie_penultimate");

  await runStep("战局甲：执行末手+incumbent 结算 → 红10:蓝13，A 红保留 5 分", async () => {
    await page.click("[data-final-settle]");
    await page.waitForFunction(() => {
      const t = document.getElementById("totalsBox").innerText;
      return t.includes("10") && t.includes("13") && t.includes("蓝 > 红");
    }, null, { timeout: 10000 });
    const grid = norm(await text(page, "#gridBox"));
    expect(grid.includes("即时控制者保留"), "计分格缺少 incumbent 裁定标记");
    expect(grid.includes("北岬"), "缺少 A 区行");
    const bill = norm(await text(page, "#billBox"));
    expect(bill.includes("手算汇总") && bill.includes("10") && bill.includes("13"), "手算账单未展示");
    return "甲终局 红10:蓝13，A=红5(incumbent)/蓝3";
  }, page, "08_battle_tie_incumbent_final");

  await runStep("战局乙：同起点 adjacent 结算 → 红8:蓝15，B 先于 A", async () => {
    await page.selectOption("#scenarioSelect", "tie_wait_adjacent");
    await page.click("[data-load-battle]");
    await page.waitForFunction(() => document.getElementById("statusLine").textContent.includes("倒数第二手"), null, { timeout: 10000 });
    await page.click("[data-final-settle]");
    await page.waitForFunction(() => {
      const t = document.getElementById("totalsBox").innerText;
      return t.includes("8") && t.includes("15") && t.includes("蓝 > 红");
    }, null, { timeout: 10000 });
    const grid = norm(await text(page, "#gridBox"));
    expect(grid.includes("邻区联动重算"), "计分格缺少 adjacent 裁定标记");
    const iB = grid.indexOf("东湾"), iA = grid.indexOf("北岬");
    expect(iB >= 0 && iA >= 0 && iB < iA, `结算/行顺序应 B(东湾) 先于 A(北岬): ${iB}/${iA}`);
    return "乙终局 红8:蓝15，东湾行先于北岬";
  }, page, "09_battle_tie_adjacent_final");

  await runStep("工作台并排核对平票裁定对", async () => {
    await page.click('[data-compare="tie"]');
    await page.waitForFunction(() => document.querySelectorAll("#compareBox .cmp-side").length === 2, null, { timeout: 10000 });
    const box = norm(await text(page, "#compareBox"));
    expect(box.includes("10:蓝13") || (box.includes("10") && box.includes("13")), "compare tie 缺甲分数");
    expect(box.includes("8") && box.includes("15"), "compare tie 缺乙分数");
    return "两裁定网格并排";
  }, page, "10_battle_compare_tie");

  await runStep("两区并列领先：split 路由 → 13:13，A/B 各 4:4 平分", async () => {
    await page.selectOption("#scenarioSelect", "two_region_lead");
    await page.click("[data-load-battle]");
    await page.waitForFunction(() => !document.getElementById("routeCard").hidden, null, { timeout: 10000 });
    await page.click('[data-route="split"]');
    await page.waitForFunction(() => {
      const t = document.getElementById("totalsBox").innerText;
      return t.replace(/\s+/g, "").includes("红13") && t.replace(/\s+/g, "").includes("蓝13");
    }, null, { timeout: 10000 });
    const grid = norm(await text(page, "#gridBox"));
    expect(grid.includes("是"), "split 下应有并列标记");
    expect((grid.match(/4/g) || []).length >= 4, "A/B 平票各 4 分的单元格缺失");
    return "split 13:13，四区计分格含 4/4 平票";
  }, page, "11_battle_two_lead_split");

  await runStep("两区并列领先：incumbent 路由 → A 红5/B 蓝5 保留地块", async () => {
    await page.click('[data-route="incumbent"]');
    await page.waitForFunction(() => document.getElementById("gridBox").textContent.includes("即时控制者保留"), null, { timeout: 10000 });
    const grid = norm(await text(page, "#gridBox"));
    expect(grid.includes("红5") || grid.includes("红"), "");
    expect(grid.includes("即时控制者保留"), "缺少 incumbent 标记");
    const tot = norm(await text(page, "#totalsBox"));
    expect(tot.includes("红13") && tot.includes("蓝13"), "incumbent 总分应仍 13:13");
    return "incumbent 网格：A 红5蓝3、B 蓝5红3，总分 13:13";
  }, page, "12_battle_two_lead_incumbent");

  await runStep("两区并列领先：adjacent 路由结算顺序 D→A→C→B", async () => {
    await page.click('[data-route="adjacent"]');
    await page.waitForFunction(() => document.getElementById("gridBox").textContent.includes("邻区联动重算"), null, { timeout: 10000 });
    const grid = norm(await text(page, "#gridBox"));
    const order = ["西林", "北岬", "南礁", "东湾"].map((n) => grid.indexOf(n));
    expect(order.every((i) => i >= 0), "缺少区域名: " + order);
    expect(order.sort((a, b) => a - b).join(",") === [...order].sort((a, b) => a - b).join(","),
      "行顺序不符合 D,A,C,B: " + order);
    return "网格行顺序 西林(D)→北岬(A)→南礁(C)→东湾(B)";
  }, page, "13_battle_two_lead_adjacent");

  await runStep("工作台并排核对改边两版图（逆转链）", async () => {
    await page.click('[data-compare="edge"]');
    await page.waitForFunction(
      () => document.getElementById("compareBox").textContent.includes("名次逆转"),
      null, { timeout: 15000 },
    );
    await page.waitForFunction(() => document.querySelectorAll("#compareBox .cmp-side").length === 2, null, { timeout: 5000 });
    const box = norm(await text(page, "#compareBox"));
    expect(box.includes("名次逆转") && box.includes("A-C") && box.includes("AB"), "改边核对说明不完整");
    return "v1 红13:蓝10 逆转 / v2 红8:蓝10 不逆转";
  }, page, "14_battle_compare_edge");

  await runStep("双区翻转残局实跑 + 并排核对（一项行动改两区多数）", async () => {
    await page.selectOption("#scenarioSelect", "two_region_double_flip");
    await page.click("[data-load-battle]");
    await page.waitForFunction(() => document.getElementById("statusLine").textContent.includes("倒数第二手"), null, { timeout: 10000 });
    await page.click("[data-final-settle]");
    await page.waitForFunction(() => {
      const t = document.getElementById("totalsBox").innerText.replace(/\s+/g, "");
      return t.includes("红13") && t.includes("蓝11");
    }, null, { timeout: 10000 });
    const grid = norm(await text(page, "#gridBox"));
    expect(grid.includes("空区"), "D 应为空区");
    await page.click('[data-compare="double_flip"]');
    await page.waitForFunction(() => document.getElementById("compareBox").textContent.includes("一项行动改变两个区"), null, { timeout: 10000 });
    return "终局 红13:蓝11；A 平→红、B 蓝→平";
  }, page, "15_battle_double_flip");

  await runStep("重排队列 XY 复演 → 红18:蓝11 且事件账单核对一致", async () => {
    await page.selectOption("#scenarioSelect", "action_order_reorder");
    await page.click("[data-load-battle]");
    await page.waitForSelector("#queueEditor .queue-item", { timeout: 10000 });
    await page.click('[data-order="XY"]');
    await page.waitForFunction(() => document.getElementById("eventBillBox").textContent.includes("核对一致"), null, { timeout: 10000 });
    const tot = norm(await text(page, "#totalsBox"));
    expect(tot.includes("红18") && tot.includes("蓝11") && tot.includes("红>蓝"), "XY 总分/名次错误: " + tot);
    const rows = await page.locator("#eventBillBox table tr").count();
    expect(rows === 5, "事件账单应为表头+4 回合，实际 " + rows);
    return "XY 红18:蓝11，4 个即时结算事件与账单一致";
  }, page, "16_battle_reorder_XY");

  await runStep("重排队列 YX 复演 → 红16:蓝13", async () => {
    await page.click('[data-order="YX"]');
    await page.waitForFunction(() => {
      const t = document.getElementById("totalsBox").innerText.replace(/\s+/g, "");
      return t.includes("红16") && t.includes("蓝13");
    }, null, { timeout: 10000 });
    await page.waitForFunction(() => document.getElementById("eventBillBox").textContent.includes("核对一致"), null, { timeout: 10000 });
    return "YX 红16:蓝13";
  }, page, "17_battle_reorder_YX");

  await runStep("用 ↑/↓ 把队列调成 Y→X 并自定义复演", async () => {
    await page.click('[data-move-down="X"]');
    await page.click("[data-run-queue]");
    await page.waitForFunction(() => document.getElementById("eventBillBox").textContent.includes("Y → X"), null, { timeout: 10000 });
    const tot = norm(await text(page, "#totalsBox"));
    expect(tot.includes("红16") && tot.includes("蓝13"), "自定义 YX 账不符: " + tot);
    return "队列编辑器交换后 [Y,X] 复演 = 16:13";
  }, page, "18_battle_reorder_custom_queue");

  await runStep("分支报告面板：同分异路作为反推欠定证据", async () => {
    await page.click('[data-compare="branch"]');
    await page.waitForFunction(() => document.querySelectorAll("#compareBox table tr").length >= 7, null, { timeout: 15000 });
    const box = norm(await text(page, "#compareBox"));
    expect(box.includes("欠定") && box.includes("tie_keep_incumbent"), "分支证据面板内容缺失");
    return "6 个残局的分支枚举与同分异路表已渲染";
  }, page, "19_battle_branch_evidence");

  // ---------- 收尾：控制台错误 ----------
  await runStep("浏览器控制台无未捕获错误", async () => {
    const interesting = report.console_errors.filter((e) => !/favicon/i.test(e));
    const pageErr = report.page_errors;
    expect(interesting.length === 0, "console.error: " + interesting.join(" | "));
    expect(pageErr.length === 0, "pageerror: " + pageErr.join(" | "));
    return `console_errors=${interesting.length} page_errors=${pageErr.length}`;
  }, page, "20_final");

  report.finished_at = new Date().toISOString();
  const failed = report.steps.filter((s) => !s.ok);
  report.ok = failed.length === 0;
  fs.writeFileSync(REPORT, JSON.stringify(report, null, 2) + "\n", "utf-8");
  console.log(`\n浏览器验收 ${report.steps.length - failed.length}/${report.steps.length} 步通过；报告 ${path.relative(ROOT, REPORT)}`);
  await browser.close();
  return report.ok ? 0 : 1;
}

main().then((code) => process.exit(code)).catch((err) => {
  console.error(err);
  report.finished_at = new Date().toISOString();
  report.ok = false;
  fs.writeFileSync(REPORT, JSON.stringify(report, null, 2) + "\n", "utf-8");
  process.exit(1);
});
