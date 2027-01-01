/* 魔兽世界：无限 · 国服掌机助手前端控制器 */

(function () {
  "use strict";

  const TOKEN = window.__WOWDECK_TOKEN__ || "";
  if (window.location.search.includes("token=")) {
    try {
      window.history.replaceState({}, document.title, window.location.pathname);
    } catch (_) {}
  }

  const PROFILE_SPECS = {
    deckui_lite: ["DeckUIForever", "紧凑手柄动作条、头像与背包，输入 /df 调整布局"],
    consoleport_pro: ["ConsolePort", "自定义按键和环形动作条，支持按职业调整"],
    native_clean: ["暴雪原生手柄", "保留原版技能栏，启用手柄和软目标交互"],
  };

  const app = {
    data: null,
    profile: null,
    preset: null,
    wowDirOverride: "",
    dryRun: false,
    jobRunning: false,
    pendingUpdate: null,
    manualUpdateOpened: false,
  };

  const $ = (id) => document.getElementById(id);

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function showToast(text, kind = "info") {
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = text;
    $("toastStack").appendChild(el);
    setTimeout(() => el.remove(), 3800);
  }

  function appendLog(text, level = "info") {
    const body = $("logBody");
    const line = document.createElement("div");
    const ts = new Date().toLocaleTimeString("zh-CN", { hour12: false });
    line.className = `log-line ${level}`;
    line.textContent = `[${ts}] ${text}`;
    body.appendChild(line);
    body.scrollTop = body.scrollHeight;
  }

  async function apiGet(path) {
    const sep = path.includes("?") ? "&" : "?";
    const res = await fetch(`${path}${sep}token=${encodeURIComponent(TOKEN)}`, {
      headers: { "X-WowDeck-Token": TOKEN },
      cache: "no-store",
    });
    const payload = await res.json();
    if (!res.ok) throw new Error(payload.error || `HTTP ${res.status}`);
    return payload;
  }

  async function apiPost(path, body = {}) {
    const res = await fetch(path, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-WowDeck-Token": TOKEN,
      },
      body: JSON.stringify(body),
    });
    const payload = await res.json();
    if (!res.ok) throw new Error(payload.error || `HTTP ${res.status}`);
    return payload;
  }

  async function pickHostPath(kind, pattern = "*") {
    const res = await apiPost("/api/pick-path", { kind, pattern });
    if (res.path) return res.path;
    if (res.message) showToast(res.message);
    return null;
  }

  function openModal({ title, html, buttons = [] }) {
    $("modalTitle").textContent = title;
    $("modalContent").innerHTML = html;
    const foot = $("modalFoot");
    foot.innerHTML = "";
    buttons.forEach((b) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = b.className || "btn-secondary";
      btn.textContent = b.label;
      btn.addEventListener("click", () => b.onClick && b.onClick());
      foot.appendChild(btn);
    });
    $("modalBackdrop").classList.add("open");
    document.querySelector(".app").inert = true;
    $("modalCloseX").focus();
  }

  function closeModal() {
    $("modalBackdrop").classList.remove("open");
    document.querySelector(".app").inert = false;
    // 保存表单等按钮会先关窗再发起任务，等本次点击处理结束后再判断。
    queueMicrotask(showPendingUpdate);
  }

  $("modalCloseX").addEventListener("click", closeModal);
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") {
      closeModal();
      $("logSheet").classList.remove("open");
    }
  });

  const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
  function selectTab(selected) {
    for (const tab of tabs) {
      const active = tab === selected;
      tab.setAttribute("aria-selected", String(active));
      tab.tabIndex = active ? 0 : -1;
      $(tab.getAttribute("aria-controls")).hidden = !active;
    }
    $("logSheet").classList.remove("open");
    selected.focus();
  }

  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => selectTab(tab));
    tab.addEventListener("keydown", (event) => {
      let next;
      switch (event.key) {
        case "ArrowLeft": next = (index + tabs.length - 1) % tabs.length; break;
        case "ArrowRight": next = (index + 1) % tabs.length; break;
        case "Home": next = 0; break;
        case "End": next = tabs.length - 1; break;
        default: return;
      }
      event.preventDefault();
      selectTab(tabs[next]);
    });
  });

  function syncDryRunUI() {
    $("dryRunDot").classList.toggle("warn", app.dryRun);
    $("dryRunLabel").textContent = app.dryRun ? "模拟预览" : "正式模式";
  }

  function renderProfileSpec() {
    const items = [
      PROFILE_SPECS[app.profile],
      ["DeckForeverAddon", "Steam Deck 1280×800 画质与界面缩放"],
    ];
    if (app.data.environment.mode !== "addons") {
      items.push(["WoWDeck-Input", "中文拼音输入与背键语音转文字"]);
    }
    $("profileDetailList").innerHTML = items.map(([name, desc]) =>
      `<li><strong>${name}</strong><span>${desc}</span></li>`).join("");
    document.querySelectorAll("[data-profile]").forEach((b) => {
      b.setAttribute("aria-pressed", b.dataset.profile === app.profile);
    });
    document.querySelectorAll("[data-preset]").forEach((b) => {
      b.setAttribute("aria-pressed", b.dataset.preset === app.preset);
    });
  }

  function setJobState(running, title = "", stepText = "") {
    app.jobRunning = running;
    if (!running) queueMicrotask(showPendingUpdate);
    $("jobBar").classList.toggle("active", running);
    if (title) $("jobBarTitle").textContent = title;
    if (stepText) $("jobBarStep").textContent = stepText;
    document.querySelectorAll("main button, #btnEnvironment").forEach((el) => {
      el.disabled = running || !app.data;
    });
  }

  async function runAction(action, params = {}, title = "") {
    try {
      setJobState(true, title || action, "正在准备");
      await apiPost("/api/action", {
        action,
        params,
        dry_run: app.dryRun,
      });
    } catch (err) {
      setJobState(false);
      showToast(err.message, "error");
      appendLog(`执行失败: ${err.message}`, "error");
    }
  }

  function radioChoices(id, label, items, current) {
    const options = items.map(([value, text]) => `
      <label>
        <input type="radio" name="${id}" value="${escapeHtml(value)}" ${value === current ? "checked" : ""} />
        ${escapeHtml(text)}
      </label>`).join("");
    return `<div id="${id}" class="m-choices" role="radiogroup" aria-label="${label}">${options}</div>`;
  }

  function showEnvironment() {
    if (!app.data || app.jobRunning) return;
    const { environment: env, detected, paths } = app.data;
    const found = env.candidates;
    const fields = [
      ["wow", "魔兽世界 · 无限", detected.wow_forever_dir],
      ["bnet", "战网", detected.battlenet_exe],
      ["heybox", "黑盒工坊", detected.heybox_exe],
    ];
    const field = ([key, label, current]) => {
      const items = found[key];
      const value = items.includes(current) ? current : "";
      const choices = items.length === 1 && value ? "" : items.map((path) =>
        `<button type="button" data-path>${escapeHtml(path)}</button>`).join("");
      return `<div class="env-field" id="row-${key}">
        <div class="m-row">
          <label for="path-${key}">${label} · ${items.length} 处</label>
          <input id="path-${key}" class="m-input" value="${escapeHtml(value)}" spellcheck="false"
            placeholder="${choices ? "点选下方路径或手动输入" : key === "wow" ? "_forever_ 或上级目录" : "主程序 .exe，可稍后安装"}" />
          <button class="ghost-btn" type="button" id="pick-${key}">浏览</button>
        </div>
        ${choices}
      </div>`;
    };
    const selectedMode = () => $("envMode").querySelector(":checked").value;
    openModal({
      title: "已有环境",
      html: `${radioChoices("envMode", "配置方式", Object.entries(env.modes), env.mode)}
      <p id="envHint" class="env-hint"></p>
      ${fields.map(field).join("")}
      <div class="env-hint">兼容层 · ${escapeHtml(detected.proton_name || "未检测到 GE-Proton")}　当前插件 · ${env.addon_count} 个
      <br>Steam 入口 · ${escapeHtml(found.shortcuts.join("、") || "未检测到")}
      ${found.other.length ? "<br>其他版本（只读） · " + found.other.map(escapeHtml).join("、") : ""}</div>`,
      buttons: [
        { label: "取消", onClick: closeModal },
        { label: app.dryRun ? "预演选择" : "保存选择", className: "btn-primary", onClick: () => {
          const mode = selectedMode();
          const params = { mode };
          for (const [key, label] of fields) {
            if ($("row-" + key).hidden) continue;
            const input = $("path-" + key);
            params[key] = input.value.trim();
            if (!params[key] && (found[key].length || input.value || (key === "wow" && mode === "addons"))) {
              input.focus();
              return showToast("请指定" + label + "路径", "error");
            }
          }
          closeModal();
          runAction("environment", params, "验证已有环境");
        }},
      ],
    });
    function toggleMode() {
      const mode = selectedMode();
      $("envHint").textContent = {
        reuse: "沿用已有战网和启动参数，配置手柄时只补《无限》直进入口。",
        addons: "保留原启动方式，仅给已有的《无限》入口补图，跳过战网和 Decky。",
        isolated: "单独使用 " + paths.game_base_dir + "/isolated/pfx，忽略其他安装。",
      }[mode];
      for (const [key] of fields) $("row-" + key).hidden = mode === "isolated" || (mode === "addons" && key !== "wow");
    }
    $("envMode").onchange = toggleMode;
    toggleMode();
    for (const [key] of fields) {
      const input = $("path-" + key);
      const choices = $("row-" + key).querySelectorAll("[data-path]");
      function syncPath() {
        input.title = input.value;
        choices.forEach((btn) => btn.setAttribute("aria-pressed", btn.textContent === input.value));
      }
      input.oninput = syncPath;
      syncPath();
      choices.forEach((btn) => {
        btn.onclick = () => {
          input.value = btn.textContent;
          syncPath();
        };
      });
      $("pick-" + key).onclick = async () => {
        const path = await pickHostPath(key === "wow" ? "directory" : "file", "*.exe");
        if (path) {
          input.value = path;
          syncPath();
        }
      };
    }
  }

  $("btnEnvironment").onclick = async () => { if (await refreshState()) showEnvironment(); };

  const downloadLabels = {
    waiting: "待下载", choose: "请选择目录", unknown: "待确认",
    incomplete: "未完成", paused: "已暂停", complete: "下载完成",
  };

  function formatBytes(bytes) {
    const units = ["B", "KB", "MB", "GB", "TB"];
    let i = 0;
    while (bytes >= 1000 && i < units.length - 1) {
      bytes /= 1000;
      i++;
    }
    return Number(bytes.toFixed(1)) + " " + units[i];
  }

  function renderDownload(detected) {
    const paused = detected.game_status === "paused";
    const pending = paused || detected.game_status === "incomplete";
    const stats = pending && detected.download_progress;
    $("downloadProgress").hidden = !stats;
    $("heroDesc").hidden = Boolean(stats) && !paused;
    if (!pending) return;
    $("heroTitle").textContent = paused ? "《无限》下载已暂停"
      : stats ? "正在下载《无限》" : "《无限》安装尚未完成";
    $("heroDesc").textContent = paused ? "请在战网继续下载，完成后这里会自动刷新。"
      : "战网完成下载和更新后，这里会自动刷新。";
    if (!stats) return;

    const { fraction, remaining_bytes, backfill } = stats;
    const bar = $("downloadBar");
    bar.hidden = !Number.isFinite(fraction);
    const stage = backfill ? "补下载" : "下载进度";
    if (!bar.hidden) {
      bar.value = fraction;
      const percent = Math.min(99.9, Math.round(fraction * 1000) / 10);
      $("downloadPercent").textContent = stage + " " + (fraction > 0 && !percent ? "<0.1" : percent) + "%";
    } else {
      $("downloadPercent").textContent = stage;
    }
    $("downloadRemaining").textContent = remaining_bytes > 0 ? "剩余约 " + formatBytes(remaining_bytes) : "";
  }

  function renderSetup() {
    const { detected, environment, paths, state } = app.data;
    const addonsOnly = environment.mode === "addons";
    const hasBnet = Boolean(detected.battlenet_exe);
    const ready = Boolean(state.extra?.bnet_appid);
    const wow = app.wowDirOverride || detected.wow_forever_dir;
    const progress = detected.game_status;
    const complete = progress === "complete";
    const configured = complete && !app.wowDirOverride && state.extra?.wowf_appid;

    $("pane1Prefix").textContent = paths.prefix_dir;
    $("pane1Prefix").title = paths.prefix_dir;
    $("pane2Detected").textContent = wow || (progress === "choose"
      ? "请在「已有环境」中选择游戏目录。" : "正在自动检测《无限》客户端…");
    $("pane2Detected").title = wow || "";
    $("btnRunStep1").textContent = addonsOnly ? "更改配置方式" : hasBnet ? "复用已有战网" : "准备国服战网";

    function status(id, text, done) {
      $(id).textContent = text;
      $(id).classList.toggle("ok", Boolean(done));
    }
    status("pane1State", addonsOnly ? "已跳过" : ready ? "已就绪" : hasBnet ? "已找到战网" : "待安装", !addonsOnly && (ready || hasBnet));
    status("pane2State", downloadLabels[progress], complete);
    status("pane3State", configured ? "已配置" : "待配置", configured);

    let primary = "btnRunStep1";
    renderDownload(detected);
    if (progress === "paused" || progress === "incomplete") {
      primary = null;
    } else if (wow && !complete) {
      primary = null;
      $("heroTitle").textContent = app.wowDirOverride ? "已指定游戏目录" : "已找到《无限》游戏文件";
      $("heroDesc").textContent = "暂时无法读取战网下载状态。请在战网确认下载完成后再配置。";
    } else if (addonsOnly) {
      $("heroTitle").textContent = "仅配置手柄和插件";
      $("heroDesc").textContent = "保留原启动方式，跳过战网和 Decky，不新建 Steam 入口。";
      primary = "btnRunStep3";
    } else if (configured) {
      $("heroTitle").textContent = "游戏已就绪";
      $("heroDesc").textContent = "切回游戏模式，在 Steam 游戏库启动《无限》。";
      primary = "btnRunStep3";
    } else if (wow) {
      $("heroTitle").textContent = app.wowDirOverride ? "已指定游戏目录" : hasBnet ? "已找到战网和《无限》" : "已找到《无限》";
      $("heroDesc").textContent = "下载完成，可以配置手柄和插件。默认保留已有设置和快捷方式。";
      primary = "btnRunStep3";
    } else if (ready) {
      $("heroTitle").textContent = "战网已就绪";
      $("heroDesc").textContent = "重启 Steam 后登录战网，已有游戏请选择「定位游戏」。";
      primary = "btnStep2Restart";
    } else {
      $("heroTitle").textContent = hasBnet ? "已找到战网" : "在掌机上安装《魔兽世界：无限》";
      $("heroDesc").textContent = hasBnet ? "请用原来的战网入口定位或下载《无限》，无需新建战网入口。" : "先准备国服战网。已安装游戏也可以直接指定目录。";
    }
    document.querySelector("main .btn-primary")?.classList.remove("btn-primary");
    if (primary) $(primary).classList.add("btn-primary");
  }

  function renderState(data) {
    app.data = data;
    app.profile ??= Object.hasOwn(PROFILE_SPECS, data.state.profile_id) ? data.state.profile_id : "deckui_lite";
    app.preset ??= data.state.graphics_preset || "balanced";

    $("headerMeta").textContent = `${data.platform.label} · v${data.version}`;
    const mode = data.environment.mode;
    $("btnEnvironment").textContent = mode === "reuse" ? "已有环境" : "已有环境 · " + (mode === "addons" ? "仅配置" : "独立");
    renderSetup();
    renderProfileSpec();

    const okCount = data.diagnostics.filter((d) => d.ok).length;
    $("tileDiagDesc").textContent = `${okCount} / ${data.diagnostics.length}`;
    $("tileBackupDesc").textContent = data.backups.length ? `${data.backups.length} 份` : "";
    $("tileMirrorDesc").textContent = data.state.mirror_id === "auto" ? "自动" : data.state.mirror_id;
    const assist = data.remote_assist;
    $("dockAssistText").textContent = assist.active ? "断开远程协助" : "临时远程协助";
    $("tileAssistDesc").textContent = assist.active ? `端口 ${assist.remote_port}` : "";

    setJobState(Boolean(data.job && data.job.running), data.job ? data.job.title : "");
  }

  function detectionPath(path) {
    return app.wowDirOverride ? path + "?wow_dir=" + encodeURIComponent(app.wowDirOverride) : path;
  }

  async function refreshState() {
    try {
      const override = app.wowDirOverride;
      const data = await apiGet(detectionPath("/api/state"));
      if (override !== app.wowDirOverride) return false;
      renderState(data);
      return true;
    } catch (err) {
      showToast(`刷新状态失败: ${err.message}`, "error");
      return false;
    }
  }

  let checkingGame = false;
  async function checkForGame() {
    const snapshot = app.data;
    const override = app.wowDirOverride;
    const waiting = () => snapshot && app.data === snapshot && override === app.wowDirOverride &&
      !app.jobRunning && !$("modalBackdrop").classList.contains("open");
    if (checkingGame || !waiting()) return;

    checkingGame = true;
    try {
      const probe = await apiGet(detectionPath("/api/game-detection"));
      if (!waiting()) return;
      const { detected } = snapshot;
      if (probe.status === detected.game_status && probe.wow_forever_dir === detected.wow_forever_dir &&
          probe.battlenet_exe === detected.battlenet_exe) {
        detected.download_progress = probe.download_progress;
        renderDownload(detected);
        return;
      }
      const data = await apiGet(detectionPath("/api/state"));
      if (waiting()) renderState(data);
    } catch (_) {
      // 临时读盘或连接失败时静默重试，手动检测仍会显示错误。
    } finally {
      checkingGame = false;
    }
  }

  $("btnDryRunToggle").addEventListener("click", () => {
    app.dryRun = !app.dryRun;
    syncDryRunUI();
    if (!app.dryRun) showPendingUpdate();
    showToast(app.dryRun ? "已开启模拟预览，所有操作均不改动本机文件" : "已切回正式模式");
  });
  $("btnOpenLogs").addEventListener("click", () => $("logSheet").classList.toggle("open"));
  $("btnJobShowLog").addEventListener("click", () => $("logSheet").classList.add("open"));
  $("btnCloseLog").addEventListener("click", () => $("logSheet").classList.remove("open"));
  $("btnClearLog").addEventListener("click", () => { $("logBody").innerHTML = ""; });

  // 手柄风格与流畅度切换
  document.querySelectorAll("[data-profile]").forEach((btn) => {
    btn.addEventListener("click", () => {
      app.profile = btn.dataset.profile;
      renderProfileSpec();
    });
  });
  document.querySelectorAll("[data-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      app.preset = btn.dataset.preset;
      renderProfileSpec();
    });
  });

  // 三步按钮事件
  $("btnRunStep1").addEventListener("click", () => {
    const env = app.data.environment;
    if (env.mode === "addons" || (env.mode === "reuse" && env.candidates.bnet.length > 1 && !app.data.detected.battlenet_exe)) {
      return showEnvironment();
    }
    runAction("phase1", {}, "第一步：准备战网");
  });
  $("btnStep2Restart").addEventListener("click", () => {
    openModal({
      title: "重启 Steam 去下载游戏",
      html: `<div class="m-msg">将安全关闭 Steam。重新打开 Steam 后，${app.data.detected.battlenet_exe ? "沿用原来的战网启动方式" : "在游戏库运行“国服战网 (Battle.net CN)”"}，登录并定位或下载《无限》。</div>`,
      buttons: [
        { label: "取消", onClick: closeModal },
        {
          label: "关闭 Steam",
          className: "btn-primary",
          onClick: () => {
            closeModal();
            runAction("restart_steam", {}, "安全关闭 Steam");
          },
        },
      ],
    });
  });
  $("btnStep2Recheck").addEventListener("click", async () => {
    if (!app.data) return init();
    if (!await refreshState()) return;
    showToast("《无限》" + downloadLabels[app.data.detected.game_status]);
  });
  $("btnPickWowDir").addEventListener("click", async () => {
    const p = await pickHostPath("directory");
    if (p) {
      app.wowDirOverride = p;
      app.data.detected.game_status = "unknown";
      renderSetup();
      if (!await refreshState()) return;
      showToast(`已指定目录：${p}`, "ok");
    }
  });
  $("btnRunStep3").addEventListener("click", () => {
    const path = app.wowDirOverride || app.data.detected.wow_forever_dir;
    if (!path && !app.dryRun) return showEnvironment();
    const progress = app.data.detected.game_status;
    if (!app.dryRun && ["incomplete", "paused"].includes(progress)) {
      return showToast("战网安装尚未完成，请等待下载和更新结束。");
    }
    const manualCheck = !app.dryRun && progress !== "complete";
    const addonsOnly = app.data.environment.mode === "addons";
    openModal({
      title: "确认配置范围",
      html: `<div class="env-hint">${escapeHtml(path || "预演目录")}</div>
        ${manualCheck ? "<p>无法自动确认下载状态。请先在战网确认《无限》已下载完成。</p>" : ""}
        <p>先备份 AddOns 和 WTF，默认仅补齐缺失插件、手柄模板和缺失的 Config.wtf。</p>
        <p>${addonsOnly ? "保留原启动方式，跳过 Decky。" : "确认原容器后只补《无限》直进入口，不新增战网入口。还会补齐封面和中文输入插件，请先退出 Steam 和游戏。"}</p>
        <label><input type="checkbox" id="overwriteExisting"> 替换同名插件，应用画质和账号预设</label>`,
      buttons: [
        { label: "取消", onClick: closeModal },
        { label: app.dryRun ? "预演" : manualCheck ? "确认已下载并配置" : "开始配置", className: "btn-primary", onClick: () => {
          const overwrite = $("overwriteExisting").checked;
          closeModal();
          runAction("phase2", { wow_dir: path, profile: app.profile, preset: app.preset, overwrite,
            download_confirmed: manualCheck,
            install_decky_input: !addonsOnly, decky_manager: "skip" }, "配置手柄与插件");
        }},
      ],
    });
  });

  $("btnQuickUpdateAddons").addEventListener("click", () => {
    const path = app.wowDirOverride || app.data.detected.wow_forever_dir;
    if (!path && !app.dryRun) return showEnvironment();
    openModal({
      title: "确认更新插件",
      html: '<p class="env-hint">' + escapeHtml(path) + '</p>将先备份，再替换套餐中的同名插件。',
      buttons: [{label: "取消", onClick: closeModal}, {label: "备份并更新", className: "btn-primary", onClick: () => {
        closeModal();
        runAction("update_addons", { profile: app.profile, wow_dir: path }, "更新插件");
      }}],
    });
  });
  $("btnQuickRepair").addEventListener("click", () => runAction("repair", {}, "系统更新修复"));
  $("btnQuickSupport").addEventListener("click", () => runAction("export_support", {}, "导出脱敏排障包"));

  async function checkStartupUpdate() {
    try {
      const { update } = await apiGet("/api/startup-update");
      if (!update || app.manualUpdateOpened) return;
      app.pendingUpdate = update;
      showPendingUpdate();
    } catch (_) {
      // 启动时网络不可用不打断玩家，仍可手动检查。
    }
  }

  function showPendingUpdate() {
    if (!app.pendingUpdate || app.jobRunning || app.dryRun || $("modalBackdrop").classList.contains("open")) return;
    const { version, notes } = app.pendingUpdate;
    app.pendingUpdate = null;
    const label = version.replace(/^v/, "");
    openModal({
      title: `发现工具箱新版本 v${label}`,
      html: `<p class="update-version">当前版本 v${escapeHtml(app.data.version)} → 新版本 v${escapeHtml(label)}</p>
        ${notes ? `<div class="m-msg">${escapeHtml(notes)}</div>` : ""}
        <p class="update-hint">更新后请重新打开工具箱。游戏、插件和设置都会保留。</p>`,
      buttons: [
        { label: "稍后再说", onClick: closeModal },
        { label: "立即更新", className: "btn-primary", onClick: () => {
          closeModal();
          runAction("self_update", { expected_version: version }, "更新掌机助手");
        }},
      ],
    });
  }

  $("btnQuickSelfUpdate").addEventListener("click", () => {
    app.manualUpdateOpened = true;
    app.pendingUpdate = null;
    openModal({
      title: "检查并更新掌机助手",
      html: `<div class="m-msg">当前版本：v${escapeHtml(app.data?.version || "")}。更新过程自动保留所有配置与游戏数据。</div>`,
      buttons: [
        { label: "仅检查", onClick: () => { closeModal(); runAction("check_update", {}, "检查新版本"); } },
        { label: "立即更新", className: "btn-primary", onClick: () => { closeModal(); runAction("self_update", {}, "更新掌机助手"); } },
      ],
    });
  });

  function showAssistModal() {
    if (app.data?.remote_assist?.active) {
      openModal({
        title: "断开远程协助隧道",
        html: `<div class="m-msg">当前协助通道正在运行（端口 ${app.data.remote_assist.remote_port}）。结束后请立即断开并清理临时密钥。</div>`,
        buttons: [
          { label: "取消", onClick: closeModal },
          {
            label: "断开并清理",
            className: "btn-danger",
            onClick: () => {
              closeModal();
              runAction("remote_assist_stop", { remove_temp_key: true }, "断开远程协助");
            },
          },
        ],
      });
      return;
    }
    openModal({
      title: "临时远程协助",
      html: `
        <div class="m-field"><label>中转服务器地址</label><input class="m-input" id="mAssistHost" placeholder="技术支持提供的 IP 或域名" /></div>
        <div class="m-field"><label>临时转发端口</label><input class="m-input" id="mAssistPort" type="number" value="10022" /></div>
        <div class="m-field"><label>可选：加速镜像端口</label><input class="m-input" id="mAssistMirror" type="number" placeholder="如 18080，留空跳过" /></div>
        <div class="m-msg" style="font-size:12.5px;">切勿向任何人提供战网或 Steam 密码，扫码登录请在掌机屏幕亲自完成。</div>
      `,
      buttons: [
        { label: "取消", onClick: closeModal },
        {
          label: "开启协助隧道",
          className: "btn-primary",
          onClick: () => {
            const host = $("mAssistHost").value.trim();
            if (!host) return showToast("请先填写中转服务器地址", "error");
            const port = parseInt($("mAssistPort").value || "10022", 10);
            const mp = $("mAssistMirror").value.trim();
            closeModal();
            runAction("remote_assist_start", { relay_host: host, remote_port: port, mirror_port: mp ? parseInt(mp, 10) : null }, "开启远程协助");
          },
        },
      ],
    });
  }
  $("btnQuickAssist").addEventListener("click", showAssistModal);

  $("tileHeybox").addEventListener("click", () => {
    openModal({
      title: "挂载黑盒工坊",
      html: `
        <div class="m-field">
          <label>黑盒工坊安装包或主程序 (.exe)（已安装可留空自动探测）</label>
          <div class="m-row">
            <input class="m-input" id="mHeyboxPath" placeholder="选择 .exe 或留空" />
            <button class="ghost-btn" id="mPickHeybox" type="button">选文件</button>
          </div>
        </div>
      `,
      buttons: [
        { label: "取消", onClick: closeModal },
        {
          label: "挂载并补齐字体",
          className: "btn-primary",
          onClick: () => {
            const exe = $("mHeyboxPath").value.trim();
            closeModal();
            runAction("mount_heybox", { exe }, "挂载黑盒工坊");
          },
        },
      ],
    });
    $("mHeyboxPath").value = app.data.detected.heybox_exe;
    $("mPickHeybox").addEventListener("click", async () => {
      const p = await pickHostPath("file", "*.exe");
      if (p) $("mHeyboxPath").value = p;
    });
  });

  $("tileCurseforge").addEventListener("click", () =>
    runAction("install_curseforge", {}, "安装 CurseForge 客户端")
  );

  $("tileImportZip").addEventListener("click", () => {
    openModal({
      title: "导入本地插件 ZIP",
      html: `
        <div class="m-field">
          <label>插件压缩包 (.zip)</label>
          <div class="m-row">
            <input class="m-input" id="mZipPath" placeholder="选择 .zip 插件包" />
            <button class="ghost-btn" id="mPickZip" type="button">选文件</button>
          </div>
        </div>
      `,
      buttons: [
        { label: "取消", onClick: closeModal },
        {
          label: "开始导入",
          className: "btn-primary",
          onClick: () => {
            const zp = $("mZipPath").value.trim();
            if (!zp) return showToast("请先选择 .zip 文件", "error");
            closeModal();
            runAction("import_zip", { zip_path: zp, wow_dir: app.wowDirOverride }, "导入本地插件 ZIP");
          },
        },
      ],
    });
    $("mPickZip").addEventListener("click", async () => {
      const p = await pickHostPath("file", "*.zip");
      if (p) $("mZipPath").value = p;
    });
  });

  $("tileDecky").addEventListener("click", () => {
    openModal({
      title: "Decky 掌机插件",
      html: `
        <div class="m-list">
          <div class="m-list-item">
            <div><strong>WoWDeck-Input</strong><div style="font-size:12.5px;color:var(--text-muted);">中文拼音打字与背键语音转文字</div></div>
            <button class="ghost-btn" data-d="wowdeck_input" type="button">安装</button>
          </div>
          <div class="m-list-item">
            <div><strong>FrostDeck</strong><div style="font-size:12.5px;color:var(--text-muted);">侧边栏管理战网与 CurseForge / GitHub 插件</div></div>
            <button class="ghost-btn" data-d="frostdeck" type="button">安装</button>
          </div>
          <div class="m-list-item">
            <div><strong>WoWDeck</strong><div style="font-size:12.5px;color:var(--text-muted);">专精魔兽插件更新管理</div></div>
            <button class="ghost-btn" data-d="wowdeck" type="button">安装</button>
          </div>
        </div>
        <div class="m-field" style="margin-top:14px;margin-bottom:0;">
          <label>尚未安装 Decky Loader 时，请在 Konsole 执行</label>
          <input class="m-input" readonly value="${escapeHtml(app.data?.decky_install_cmd || "")}" />
        </div>
      `,
      buttons: [{ label: "关闭", onClick: closeModal }],
    });
    document.querySelectorAll("[data-d]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const pid = btn.dataset.d;
        closeModal();
        runAction("install_decky", { plugin_id: pid }, `安装 ${pid}`);
      });
    });
  });

  $("tileBackup").addEventListener("click", () => {
    const backups = app.data?.backups || [];
    const listHtml = backups.length
      ? backups
          .map(
            (b, idx) => `
          <div class="m-list-item">
            <div><code>${escapeHtml(b.name)}</code> <span style="color:var(--text-muted);font-size:12px;">${b.size_kb} KB</span></div>
            <button class="ghost-btn" data-restore="${idx}" type="button">还原</button>
          </div>`
          )
          .join("")
      : `<div class="m-msg">暂无备份文件。点击下方“立即备份”可保存当前插件与角色界面配置。</div>`;
    openModal({
      title: "备份与还原配置",
      html: `<div class="m-list">${listHtml}</div>`,
      buttons: [
        { label: "关闭", onClick: closeModal },
        {
          label: "立即备份",
          className: "btn-primary",
          onClick: () => {
            closeModal();
            runAction("backup", { wow_dir: app.wowDirOverride }, "备份 AddOns 与 WTF");
          },
        },
      ],
    });
    document.querySelectorAll("[data-restore]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const item = backups[parseInt(btn.dataset.restore, 10)];
        closeModal();
        runAction("restore", { archive: item.path }, `还原 ${item.name}`);
      });
    });
  });

  $("tileArtwork").addEventListener("click", () => {
    openModal({
      title: "自定义游戏库封面",
      html: `
        <div class="m-field">
          <label>可选：魔兽世界本地封面文件夹</label>
          <div class="m-row">
            <input class="m-input" id="mArtDir" placeholder="留空则使用内置社区原图" />
            <button class="ghost-btn" id="mPickArt" type="button">选目录</button>
          </div>
        </div>
        <div class="m-field">
          <label>可选：SteamGridDB API Key</label>
          <input class="m-input" id="mArtKey" type="password" placeholder="留空跳过" />
        </div>
      `,
      buttons: [
        { label: "取消", onClick: closeModal },
        {
          label: "替换封面",
          className: "btn-primary",
          onClick: () => {
            const artwork_dir = $("mArtDir").value.trim();
            const sgdb_key = $("mArtKey").value.trim();
            closeModal();
            runAction("apply_artwork", { artwork_dir, sgdb_key }, "写入游戏库封面");
          },
        },
      ],
    });
    $("mPickArt").addEventListener("click", async () => {
      const p = await pickHostPath("directory");
      if (p) $("mArtDir").value = p;
    });
  });

  $("tileDiag").addEventListener("click", () => {
    const items = (app.data?.diagnostics || [])
      .map(
        (d) => `
      <div class="m-list-item">
        <div>
          <div style="font-weight:500;color:var(--text-primary);">${escapeHtml(d.name)}</div>
          <div style="font-size:12.5px;color:var(--text-muted);word-break:break-all;">${escapeHtml(d.detail)}</div>
        </div>
        <span class="${d.ok ? "m-badge-ok" : "m-badge-todo"}">${d.ok ? "就绪" : "待处理"}</span>
      </div>`
      )
      .join("");
    openModal({
      title: "环境健康体检",
      html: `<div class="m-list">${items}</div>`,
      buttons: [
        { label: "重新检测", onClick: async () => { await refreshState(); closeModal(); $("tileDiag").click(); } },
        { label: "关闭", className: "btn-primary", onClick: closeModal },
      ],
    });
  });

  $("tileVersions").addEventListener("click", () => {
    const rows = (app.data?.versions?.items || [])
      .map(
        (v) => `
      <div class="m-list-item">
        <div><strong style="color:var(--text-primary);">${escapeHtml(v.name)}</strong> <span style="font-size:12px;color:var(--text-muted);">${escapeHtml(v.category)}</span></div>
        <code style="color:var(--accent);font-family:var(--font-mono);">${escapeHtml(v.version)}</code>
      </div>`
      )
      .join("");
    openModal({
      title: `固化版本清单（${app.data?.versions?.pinned_at || ""}）`,
      html: `<div class="m-list">${rows}</div>`,
      buttons: [{ label: "关闭", className: "btn-primary", onClick: closeModal }],
    });
  });

  $("tileMirror").addEventListener("click", () => {
    const mirrors = app.data?.mirrors || [];
    const cur = app.data?.state?.mirror_id || "auto";
    const choices = [["auto", "自动测速择优"], ...mirrors.map((m) => [m.id, m.name])];
    const selected = choices.some(([id]) => id === cur) ? cur : "auto";
    openModal({
      title: "下载加速源设置",
      html: `<div class="mirror-settings">
        <div>
          ${radioChoices("mMirrorSel", "选择下载源", choices, selected)}
          <button class="btn-secondary" id="mApplyMirror" type="button">切换到所选源</button>
        </div>
        <div>
          <div class="m-field"><label for="mCustomUrl">自建加速源前缀</label><input class="m-input" id="mCustomUrl" placeholder="http://你的加速地址:18080/gh/" /></div>
          <div class="m-field"><label for="mCustomToken">鉴权 Token（可选）</label><input class="m-input" id="mCustomToken" type="password" placeholder="无则留空" /></div>
          <div class="m-field"><label for="mCustomManifest">远程扩展清单 URL（可选）</label><input class="m-input" id="mCustomManifest" placeholder="无则留空" /></div>
        </div>
      </div>`,
      buttons: [
        { label: "移除自建源", onClick: () => { closeModal(); runAction("remove_mirror", { mirror_id: "custom" }, "移除自建源"); } },
        {
          label: "保存自建源",
          className: "btn-primary",
          onClick: () => {
            const url = $("mCustomUrl").value.trim();
            if (!url) return showToast("请填写自定义加速源前缀", "error");
            closeModal();
            runAction(
              "set_mirror",
              {
                url,
                name: "自建加速源",
                token: $("mCustomToken").value.trim(),
                manifest_url: $("mCustomManifest").value.trim(),
              },
              "保存自定义加速源"
            );
          },
        },
      ],
    });
    $("mApplyMirror").addEventListener("click", () => {
      const mirror_id = $("mMirrorSel").querySelector(":checked").value;
      closeModal();
      runAction("select_mirror", { mirror_id }, "切换下载源");
    });
  });

  $("tileRefreshIcon").addEventListener("click", () =>
    runAction("refresh_desktop", {}, "补齐工具箱快捷入口")
  );

  $("tileUninstall").addEventListener("click", () => {
    openModal({
      title: "清理与卸载工具配置",
      html: `
        <div class="m-msg">默认仅移除本工具创建的快捷方式、手柄模板和下载缓存，保留游戏本体与备份。</div>
        <label style="display:flex;align-items:center;gap:8px;margin-top:12px;color:#e69d99;cursor:pointer;">
          <input type="checkbox" id="mRemovePrefix" />
          <span>同时删除整个 Proton 容器及其中游戏本体</span>
        </label>
      `,
      buttons: [
        { label: "取消", onClick: closeModal },
        {
          label: "确认清理",
          className: "btn-danger",
          onClick: () => {
            const remove_prefix = $("mRemovePrefix").checked;
            closeModal();
            runAction("uninstall", { remove_prefix }, "清理并卸载工具配置");
          },
        },
      ],
    });
  });

  // SSE 实时日志通道
  function connectSSE() {
    const es = new EventSource(`/api/events?token=${encodeURIComponent(TOKEN)}`);
    es.onopen = () => { $("sseTag").textContent = "已连接"; };
    es.onerror = () => { $("sseTag").textContent = "重连中"; };
    es.addEventListener("log", (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        appendLog(msg.text || "", msg.level || "info");
        if (app.jobRunning && msg.text) $("jobBarStep").textContent = msg.text;
      } catch (_) {}
    });
    es.addEventListener("job_start", (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        setJobState(true, msg.title || msg.action, "正在准备");
        appendLog(`开始：${msg.title || msg.action}`, "step");
      } catch (_) {}
    });
    es.addEventListener("job_done", (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        setJobState(false);
        if (msg.action === "environment" && !app.dryRun) {
          app.wowDirOverride = "";
        }
        appendLog(`完成：${msg.title || msg.action}`, "ok");
        showToast(msg.summary || "已完成", "ok");
        if (msg.modal_message) {
          openModal({
            title: msg.modal_title || "完成",
            html: `<div class="m-msg">${escapeHtml(msg.modal_message)}</div>`,
            buttons: [{ label: "知道了", className: "btn-primary", onClick: closeModal }],
          });
        }
        refreshState();
      } catch (_) {}
    });
    es.addEventListener("job_error", (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        setJobState(false);
        appendLog(`失败：${msg.error || "未知错误"}`, "error");
        showToast(msg.error || "执行失败", "error");
        refreshState();
      } catch (_) {}
    });
  }

  const gameTimer = setInterval(() => {
    if (app.data?.detected.game_status !== "complete") checkForGame();
  }, 10000);
  window.addEventListener("focus", checkForGame);
  setInterval(() => { apiPost("/api/heartbeat", {}).catch(() => {}); }, 5000);
  window.addEventListener("pagehide", () => {
    clearInterval(gameTimer);
    window.removeEventListener("focus", checkForGame);
    if (navigator.sendBeacon) {
      navigator.sendBeacon(`/api/shutdown?token=${encodeURIComponent(TOKEN)}`, "");
    }
  });

  async function init() {
    setJobState(false);
    $("btnDryRunToggle").disabled = true;
    if (!await refreshState()) {
      selectTab($("setupTab"));
      $("heroTitle").textContent = "暂时无法检测游戏环境";
      $("heroDesc").textContent = "点击「重新检测」再试一次。";
      $("btnStep2Recheck").disabled = false;
      return;
    }
    $("btnDryRunToggle").disabled = false;
    if (app.data?.platform?.default_dry_run) {
      app.dryRun = true;
      syncDryRunUI();
      $("btnDryRunToggle").disabled = Boolean(app.data.platform.dry_run_locked);
      appendLog("当前为模拟预览模式，不会安装更新。", "warn");
    } else {
      syncDryRunUI();
      appendLog("国服掌机助手已就绪。", "ok");
    }
    const env = app.data?.environment;
    if (env && !env.configured && Object.values(env.candidates).some(items => items.length)) showEnvironment();
    if (app.data && !app.dryRun) void checkStartupUpdate();
  }

  connectSSE();
  init();
})();
