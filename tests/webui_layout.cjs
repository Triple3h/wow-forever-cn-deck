// 可选界面回归测试。开发机安装 Playwright 和 Chromium 后运行 node --test tests/webui_layout.cjs。
const { test } = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { chromium } = require("playwright");

const root = path.resolve(__dirname, "..");
const web = path.join(root, "src/wowdeck_cn/webui_assets");
const files = {
  "/": path.join(web, "index.html"),
  "/static/style.css": path.join(web, "style.css"),
  "/static/app.js": path.join(web, "app.js"),
  "/assets/hero": path.join(root, "assets/hero-azeroth.webp"),
  "/assets/icon.svg": path.join(root, "assets/icon.svg"),
};

async function createUI(t) {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
  t.after(() => browser.close());
  const page = await browser.newPage();
  const wow = "/home/deck/.local/share/Steam/steamapps/compatdata/123456/pfx/drive_c/Program Files (x86)/World of Warcraft/_forever_";
  const second = "/media/SD & 游戏/World of Warcraft/_forever_";
  const state = {
    version: "test", platform: { label: "SteamOS / Bazzite" },
    paths: { prefix_dir: "/home/deck/Games/WoWForeverCN/pfx" },
    state: { mirror_id: "auto" },
    environment: {
      configured: true, mode: "reuse", addon_count: 0,
      modes: { reuse: "复用已有环境", addons: "仅配置手柄和插件", isolated: "独立安装" },
      candidates: { wow: [wow, second], bnet: [], heybox: [], shortcuts: [], other: [] },
    },
    detected: { wow_forever_dir: wow, game_status: "complete" },
    mirrors: [{ id: "direct", name: "直连" }],
    diagnostics: [], backups: [], remote_assist: {},
  };
  await page.route("**/*", (route) => {
    const name = new URL(route.request().url()).pathname;
    if (files[name]) return route.fulfill({ path: files[name] });
    if (name === "/api/events") return route.fulfill({ status: 204 });
    return route.fulfill({ json: name === "/api/state" ? state : {} });
  });
  return { page, state, wow, second };
}

test("已有战网且没有匹配的 Steam 入口时，提示沿用原入口并只补《无限》直进", async (t) => {
  const { page, state } = await createUI(t);
  state.detected.battlenet_exe = "/home/deck/BitOfJoy/BattleNet_drive_c/Battle.net/Battle.net.exe";
  await page.goto("http://deck.test/");
  await page.getByRole("button", { name: "复用已有战网" }).waitFor();
  await page.getByRole("button", { name: "重启 Steam" }).click();
  assert.match(await page.getByRole("dialog").innerText(), /沿用原来的战网启动方式/);
  await page.getByRole("button", { name: "取消" }).click();
  await page.getByRole("button", { name: "配置手柄和插件" }).click();
  assert.match(await page.getByRole("dialog").innerText(), /只补《无限》直进入口，不新增战网入口/);
});

test("Steam Deck 三个标签页均无需滚动，切换保留配置，环境和加速源可直接点选", async (t) => {
  const { page, second } = await createUI(t);
  await page.route("**/api/state*", (route) => route.fulfill({ status: 503, json: {} }), { times: 1 });
  await page.goto("http://deck.test/");
  await page.getByRole("button", { name: "重新检测" }).click();
  await page.getByText("已找到《无限》").waitFor();
  const tab = (name) => page.getByRole("tab", { name });
  const panels = [
    ["安装配置", 11],
    ["插件与游戏", 8],
    ["维护与支持", 8],
  ];
  for (const [width, height] of [[1280, 800], [1220, 700], [1024, 600], [960, 540]]) {
    await page.setViewportSize({ width, height });
    for (const [name, count] of panels) {
      await tab(name).click();
      assert.equal(await tab(name).getAttribute("aria-selected"), "true");
      assert.equal(await page.getByRole("tabpanel").count(), 1);
      const panel = page.getByRole("tabpanel", { name });
      assert.equal(await panel.getByRole("button").count(), count);
      const result = await panel.evaluate((panel) => {
        const buttons = [...document.querySelectorAll("header button"), ...panel.querySelectorAll("button")];
        const missed = buttons.filter((button) => {
          const r = button.getBoundingClientRect();
          return button.disabled || !r.width || r.top < 0 || r.left < 0 ||
            r.bottom > innerHeight || r.right > innerWidth ||
            !button.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2));
        });
        return {
          height: document.documentElement.scrollHeight, width: document.documentElement.scrollWidth,
          missed: missed.map((b) => b.textContent.trim()),
        };
      });
      assert.deepEqual(result, { height, width, missed: [] }, name);
    }
  }

  await tab("维护与支持").press("ArrowRight");
  assert.equal(await tab("安装配置").getAttribute("aria-selected"), "true");
  const click = (name) => page.getByRole("button", { name }).click();
  await click("经典深度");
  await click("60 帧");
  await tab("安装配置").press("ArrowLeft");
  await click("清理与卸载");
  assert.equal(await page.getByRole("checkbox").isChecked(), false);
  await click("取消");
  await tab("安装配置").click();
  assert.equal(await page.getByRole("button", { name: /经典深度/, pressed: true }).count(), 1);
  assert.equal(await page.getByRole("button", { name: /60 帧/, pressed: true }).count(), 1);
  await click("配置手柄和插件");
  assert.equal(await page.getByRole("checkbox").isChecked(), false);
  await click("取消");
  await tab("插件与游戏").click();
  await click("下载加速源");
  await page.getByLabel("直连").check();
  assert.equal(await page.locator("select").count(), 0);
  await click("关闭");
  await click("已有环境");
  await page.getByLabel("仅配置手柄和插件").check();
  await click(second);
  assert.equal(await page.locator("select").count(), 0);
  const action = page.waitForRequest("**/api/action");
  await click("保存选择");
  assert.deepEqual((await action).postDataJSON().params, { mode: "addons", wow: second });
});

test("自动检测在下载后刷新安装提示，保留当前页面和手柄选择，找到后停止扫描", async (t) => {
  const { page, state, wow } = await createUI(t);
  state.detected = { battlenet_exe: "/games/Battle.net.exe", wow_forever_dir: "", game_status: "waiting" };
  state.state.extra = { bnet_appid: "123" };
  state.environment.candidates.wow = [];
  await page.clock.install();
  let scans = 0;
  let actions = 0;
  await page.route("**/api/game-detection*", (route) => {
    scans++;
    return route.fulfill({ json: { ...state.detected, status: state.detected.game_status } });
  });
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/api/action") actions++;
  });

  await page.goto("http://deck.test/");
  await page.getByRole("heading", { name: "战网已就绪", exact: true }).waitFor();
  await page.getByRole("button", { name: /经典深度/ }).click();
  await page.getByRole("button", { name: /60 帧/ }).click();
  state.detected.wow_forever_dir = wow;
  state.environment.candidates.wow = [wow];
  state.state.extra.wowf_appid = "456";
  for (const [status, label] of [["unknown", "待确认"], ["incomplete", "未完成"], ["paused", "已暂停"]]) {
    state.detected.game_status = status;
    await page.clock.fastForward(10000);
    await page.getByText(label, { exact: true }).waitFor({ timeout: 3000 });
    assert.equal(await page.locator("#pane2State.ok, #btnRunStep3.btn-primary").count(), 0);
    assert.equal(await page.getByText("游戏已就绪").count(), 0);
    if (status !== "unknown") {
      await page.getByRole("button", { name: "配置手柄和插件" }).click();
      assert.equal(await page.getByRole("dialog").count(), 0);
    }
  }
  await page.getByRole("tab", { name: "插件与游戏" }).click();
  delete state.state.extra.wowf_appid;
  state.detected.game_status = "complete";
  await page.clock.fastForward(10000);
  await page.getByText("已找到战网和《无限》").waitFor({ state: "attached", timeout: 3000 });
  assert.equal(await page.getByRole("tabpanel", { name: "插件与游戏" }).count(), 1);
  await page.getByRole("tab", { name: "安装配置" }).click();
  assert.equal(await page.getByText(wow).isVisible(), true);
  assert.equal(await page.getByRole("button", { name: /经典深度/, pressed: true }).count(), 1);
  assert.equal(await page.getByRole("button", { name: /60 帧/, pressed: true }).count(), 1);
  await page.clock.fastForward(30000);
  assert.equal(scans, 4);
  assert.equal(await page.locator("#pane2State.ok").innerText(), "下载完成");
  state.detected.game_status = "incomplete";
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await page.getByText("未完成", { exact: true }).waitFor({ timeout: 3000 });
  assert.equal(scans, 5);
  assert.equal(actions, 0);
});

test("切回窗口检查多份安装，不自动选目录，也不覆盖手动选择", async (t) => {
  const { page, state, second } = await createUI(t);
  state.detected = { wow_forever_dir: "", game_status: "waiting" };
  let scans = 0;
  await page.route("**/api/game-detection*", (route) => {
    scans++;
    return route.fulfill({ json: { ...state.detected, status: state.detected.game_status } });
  });
  await page.route("**/api/pick-path", (route) => route.fulfill({ json: { path: second } }));
  await page.goto("http://deck.test/");
  await page.getByText(/正在自动检测/).waitFor();
  const focus = () => page.evaluate(() => window.dispatchEvent(new Event("focus")));
  state.detected.game_status = "choose";
  await focus();
  await page.getByText("请在「已有环境」中选择游戏目录。").waitFor({ timeout: 3000 });
  assert.equal(await page.getByRole("dialog").count(), 0);
  state.detected = { wow_forever_dir: second, game_status: "unknown" };
  const refresh = page.waitForRequest("**/api/state*");
  await page.getByRole("button", { name: "指定游戏目录" }).click();
  assert.equal(new URL((await refresh).url()).searchParams.get("wow_dir"), second);
  await page.getByText(/已指定目录/).waitFor();
  await page.getByRole("heading", { name: "已指定游戏目录" }).waitFor();
  const probe = page.waitForRequest("**/api/game-detection*");
  await focus();
  assert.equal(new URL((await probe).url()).searchParams.get("wow_dir"), second);
  await page.getByRole("button", { name: "配置手柄和插件" }).click();
  assert.equal(await page.getByRole("dialog").getByText(second).isVisible(), true);
  assert.equal(await page.getByRole("button", { name: "确认已下载并配置" }).count(), 1);
  const action = page.waitForRequest("**/api/action");
  await page.getByRole("button", { name: "确认已下载并配置" }).click();
  assert.equal((await action).postDataJSON().params.download_confirmed, true);
  assert.equal(scans, 2);
});

test("进度变化只更新标题区，缺失的数字不会继续显示，下载完成后移除进度条", async (t) => {
  const { page, state } = await createUI(t);
  await page.clock.install();
  await page.setViewportSize({ width: 960, height: 540 });
  state.detected.game_status = "incomplete";
  state.detected.download_progress = { fraction: 0.625, remaining_bytes: 15000000000 };
  let snapshots = 0;
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/api/state") snapshots++;
  });
  await page.route("**/api/game-detection*", (route) =>
    route.fulfill({ json: { ...state.detected, status: state.detected.game_status } }));
  await page.goto("http://deck.test/");
  const bar = page.getByRole("progressbar", { name: /下载进度/ });
  const visible = (text) => page.getByText(text, { exact: true }).waitFor({ timeout: 3000 });
  await visible("下载进度 62.5%");
  await visible("剩余约 15 GB");
  assert.equal(await bar.getAttribute("value"), "0.625");

  async function tick(stats, status = "incomplete") {
    state.detected.game_status = status;
    state.detected.download_progress = stats;
    await page.clock.fastForward(10000);
  }
  await tick({ fraction: 0.7, remaining_bytes: 12000000000 });
  await visible("下载进度 70%");
  await visible("剩余约 12 GB");
  await tick({ fraction: null, remaining_bytes: 250000000 });
  await visible("剩余约 250 MB");
  assert.equal(await bar.count(), 0);
  await tick({ fraction: 0.99999, remaining_bytes: null });
  await visible("下载进度 99.9%");
  assert.equal(await page.locator("#downloadRemaining").textContent(), "");
  await tick(null);
  await visible("《无限》安装尚未完成");
  assert.equal(await bar.count(), 0);
  assert.equal(snapshots, 1);

  await tick({ fraction: 0.25, remaining_bytes: 125000000, backfill: true }, "paused");
  await visible("补下载 25%");
  await visible("《无限》下载已暂停");
  for (const [width, height] of [[960, 540], [1220, 700], [1280, 800]]) {
    await page.setViewportSize({ width, height });
    assert.equal(await page.evaluate(() => document.documentElement.scrollHeight), height);
    assert.ok((await bar.boundingBox()).height > 0);
  }
  await tick(null, "complete");
  await visible("下载完成");
  assert.equal(await bar.count(), 0);
  assert.equal(await page.locator("#heroDesc").isVisible(), true);
});
