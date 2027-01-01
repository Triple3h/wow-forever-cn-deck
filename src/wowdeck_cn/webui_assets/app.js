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
    deckui_lite: {
      title: "省心轻量将自动安装以下 3 项（推荐新手，开箱即玩）",
      items: [
        ["DeckUIForever", "类 FF14 紧凑手柄动作条、头像与背包，进游戏输 /df 可微调布局。"],
        ["DeckForeverAddon", "Steam Deck 1280×800 专属画质与小屏 UI 缩放预设。"],
        ["WoWDeck-Input", "游戏模式中文拼音打字与背键按住说话语音转文字。"],
      ],
    },
    consoleport_pro: {
      title: "经典深度将自动安装以下 3 项（适合习惯自定义的老玩家）",
      items: [
        ["ConsolePort", "经典全功能手柄按键映射与环形动作条重构，支持按职业精细定制。"],
        ["DeckForeverAddon", "Steam Deck 1280×800 专属画质与帧率档位预设。"],
        ["WoWDeck-Input", "游戏模式中文拼音打字与背键按住说话语音转文字。"],
      ],
    },
    native_clean: {
      title: "官方原生将自动配置以下 3 项（保留暴雪原版界面）",
      items: [
        ["暴雪原生手柄模式", "不改动技能栏与原版界面，自动开启 GamePadEnable 与软目标交互。"],
        ["DeckForeverAddon", "仅写入 Steam Deck 1280×800 最佳画质与视野参数。"],
        ["WoWDeck-Input", "游戏模式中文拼音打字与背键按住说话语音转文字。"],
      ],
    },
  };

  const app = {
    data: null,
    profile: "deckui_lite",
    preset: "balanced",
    wowDirOverride: "",
    activeStep: 1,
    userPickedStep: false,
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
      btn.style.height = "38px";
      btn.textContent = b.label;
      btn.addEventListener("click", () => b.onClick && b.onClick());
      foot.appendChild(btn);
    });
    $("modalBackdrop").classList.add("open");
  }

  function closeModal() {
    $("modalBackdrop").classList.remove("open");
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

  function syncDryRunUI() {
    $("dryRunDot").classList.toggle("warn", app.dryRun);
    $("dryRunLabel").textContent = app.dryRun ? "模拟预览" : "正式模式";
  }

  function setActiveStep(stepNum) {
    app.activeStep = stepNum;
    [1, 2, 3].forEach((n) => {
      $(`chapBtn${n}`).classList.toggle("active", n === stepNum);
      $(`pane-step-${n}`).classList.toggle("active", n === stepNum);
    });
  }

  function renderProfileSpec() {
    const spec = PROFILE_SPECS[app.profile] || PROFILE_SPECS.deckui_lite;
    const addonsOnly = app.data?.environment.mode === "addons";
    $("profileDetailTitle").textContent = "方案内容 · 默认保留已有插件和配置";
    const list = $("profileDetailList");
    list.innerHTML = "";
    spec.items.filter(([name]) => !addonsOnly || name !== "WoWDeck-Input").forEach(([name, desc]) => {
      const li = document.createElement("li");
      li.innerHTML = `<span class="pd-name">${escapeHtml(name)}</span><span class="pd-desc">${escapeHtml(desc)}</span>`;
      list.appendChild(li);
    });
    document.querySelectorAll("#profileSeg .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.profile === app.profile);
    });
    document.querySelectorAll("#presetSeg .seg-chip").forEach((b) => {
      b.classList.toggle("active", b.dataset.preset === app.preset);
    });
  }

  function setJobState(running, title = "", stepText = "") {
    app.jobRunning = running;
    if (!running) queueMicrotask(showPendingUpdate);
    $("jobBar").classList.toggle("active", running);
    if (title) $("jobBarTitle").textContent = title;
    if (stepText) $("jobBarStep").textContent = stepText;
    document.querySelectorAll(".btn-primary, .btn-secondary, .util-link, .tool-row").forEach((el) => {
      if (el.closest("#modalBackdrop")) return;
      el.disabled = running;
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

  function showEnvironment() {
    if (!app.data || app.jobRunning) return;
    const { environment: env, detected, paths } = app.data;
    const found = env.candidates;
    const fields = [
      ["wow", "魔兽世界 · 无限", detected.wow_forever_dir],
      ["bnet", "战网", detected.battlenet_exe],
      ["heybox", "黑盒工坊", detected.heybox_exe],
    ];
    const options = (items, current) => items.map(([id, label]) =>
      `<option value="${escapeHtml(id)}" ${id === current ? "selected" : ""}>${escapeHtml(label)}</option>`).join("");
    const field = ([key, label, current]) => {
      const items = found[key];
      return `<div class="m-field" id="row-${key}">
        <label for="env-${key}">${label} · ${items.length} 处</label>
        <div class="m-row">
          <select class="m-select" id="env-${key}">
            <option value="">${items.length ? "请选择路径" : "未找到，可稍后安装"}</option>
            ${options(items.map(p => [p, p]), current)}
            <option value="manual">手动输入路径…</option>
          </select>
          <button class="ghost-btn" type="button" id="pick-${key}">浏览</button>
        </div>
        <div class="env-hint" id="hint-${key}"></div>
        <input hidden id="path-${key}" class="m-input" aria-label="${label}路径" placeholder="${key === "wow" ? "_forever_ 或上级目录" : "已安装的主程序 .exe"}" />
      </div>`;
    };
    openModal({
      title: "已有环境",
      html: `<div class="m-field">
        <label for="envMode">配置方式</label>
        <select class="m-select" id="envMode">${options(Object.entries(env.modes), env.mode)}</select>
        <p id="envHint" class="env-hint"></p>
      </div>
      ${fields.map(field).join("")}
      <div class="env-hint">兼容层 · ${escapeHtml(detected.proton_name || "未检测到 GE-Proton")}　当前插件 · ${env.addon_count} 个
      <br>Steam 入口 · ${escapeHtml(found.shortcuts.join("、") || "未检测到")}
      ${found.other.length ? "<br>其他版本（只读） · " + found.other.map(escapeHtml).join("、") : ""}</div>`,
      buttons: [
        { label: "取消", onClick: closeModal },
        { label: app.dryRun ? "预演选择" : "保存选择", className: "btn-primary", onClick: () => {
          const mode = $("envMode").value;
          const params = { mode };
          for (const [key, label] of fields) {
            if ($("row-" + key).hidden) continue;
            const value = $("env-" + key).value;
            params[key] = value === "manual" ? $("path-" + key).value.trim() : value;
            if (!params[key] && (found[key].length || value === "manual" || (key === "wow" && mode === "addons"))) {
              return showToast("请指定" + label + "路径", "error");
            }
          }
          closeModal();
          runAction("environment", params, "验证已有环境");
        }},
      ],
    });
    function toggleMode() {
      const mode = $("envMode").value;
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
      const select = $("env-" + key);
      const input = $("path-" + key);
      select.onchange = () => {
        input.hidden = select.value !== "manual";
        select.title = select.value;
        $("hint-" + key).textContent = input.hidden && select.value.length > 48 ? select.value : "";
        if (!input.hidden) input.focus();
      };
      select.onchange();
      $("pick-" + key).onclick = async () => {
        const path = await pickHostPath(key === "wow" ? "directory" : "file", "*.exe");
        if (path) {
          select.value = "manual";
          input.value = path;
          select.onchange();
        }
      };
    }
  }

  $("btnEnvironment").onclick = async () => { await refreshState(); showEnvironment(); };

  function renderState(data) {
    app.data = data;
    app.profile = data.state.profile_id || "deckui_lite";
    app.preset = data.state.graphics_preset || "balanced";

    $("headerMeta").textContent = `${data.platform.label} · v${data.version}`;
    $("pane1Prefix").textContent = data.paths.prefix_dir;
    const mode = data.environment.mode;
    $("btnEnvironment").textContent = mode === "reuse" ? "已有环境" : "已有环境 · " + (mode === "addons" ? "仅配置" : "独立");
    $("btnRunStep1").textContent = data.detected.battlenet_exe ? "复用已有战网" : "准备国服战网";
    $("btnRunStep3").textContent = "配置手柄和插件";
    $("pane2Detected").textContent = "安装完成后请重新检测。";

    const hasStep1 = Boolean(data.state.extra?.bnet_appid);
    const hasWow = Boolean(data.detected.wow_forever_dir);
    const hasDirect = Boolean(data.state.extra?.wowf_appid);

    [1, 2, 3].forEach((n) => $(`chapBtn${n}`).classList.remove("is-current", "is-done"));

    let recommendedStep = 1;
    if (hasStep1) {
      $("chapBtn1").classList.add("is-done");
      $("chapStatus1").textContent = `已就绪 · ${data.detected.proton_name || "GE-Proton"}`;
      $("pane1State").textContent = "已就绪";
      $("pane1State").className = "pane-state ok";
      recommendedStep = 2;
    } else {
      $("chapBtn1").classList.add("is-current");
      $("chapStatus1").textContent = "当前步骤";
      $("pane1State").textContent = "当前步骤";
      $("pane1State").className = "pane-state current";
    }

    if (hasWow) {
      $("chapBtn2").classList.add("is-done");
      $("chapStatus2").textContent = "已检测到客户端";
      $("pane2State").textContent = "已检测到";
      $("pane2State").className = "pane-state ok";
      $("pane2Detected").textContent = `已定位目录：${data.detected.wow_forever_dir}`;
      recommendedStep = 3;
    } else if (hasStep1) {
      $("chapBtn2").classList.add("is-current");
      $("chapStatus2").textContent = "当前步骤";
      $("pane2State").textContent = "当前步骤";
      $("pane2State").className = "pane-state current";
    } else {
      $("chapStatus2").textContent = "等待第一步";
      $("pane2State").textContent = "等待下载";
      $("pane2State").className = "pane-state";
    }

    if (hasWow && hasDirect) {
      $("chapBtn3").classList.add("is-done");
      $("chapStatus3").textContent = "已配好，开机直进";
      $("pane3State").textContent = "已配置";
      $("pane3State").className = "pane-state ok";
      $("heroContext").textContent = "全部配置已就绪";
      $("heroTitle").textContent = "切回游戏模式即可进入艾泽拉斯";
      $("heroDesc").textContent = "从 Steam 游戏库的原有入口或新建的直进快捷方式启动。";
      $("btnHeroPrimary").textContent = "一键更新插件";
      $("btnHeroPrimary").dataset.heroAction = "update";
      $("btnHeroSecondary").textContent = "调整手柄方案";
      $("btnHeroSecondary").dataset.heroAction = "goto3";
    } else if (hasWow) {
      $("chapBtn3").classList.add("is-current");
      $("chapStatus3").textContent = "当前步骤";
      $("pane3State").textContent = "当前步骤";
      $("pane3State").className = "pane-state current";
      $("heroContext").textContent = "已检测到游戏客户端";
      $("heroTitle").textContent = "已找到《无限》，可直接配置手柄";
      $("heroDesc").textContent = hasStep1 ? "若战网未识别游戏，请在战网中定位已有游戏目录。" : "如需战网，请先执行第一步，再在战网中定位已有游戏。";
      $("btnHeroPrimary").textContent = "查看配置范围";
      $("btnHeroPrimary").dataset.heroAction = "step3";
      $("btnHeroSecondary").textContent = "对比三种手柄方案";
      $("btnHeroSecondary").dataset.heroAction = "goto3";
    } else if (hasStep1) {
      $("heroContext").textContent = "第一步已完成";
      $("heroTitle").textContent = "打开国服战网下载《魔兽世界：无限》";
      $("heroDesc").textContent = "重启 Steam 后在游戏库登录战网安装游戏，下载完成回到这里执行第三步。";
      $("btnHeroPrimary").textContent = "重启 Steam 去下载";
      $("btnHeroPrimary").dataset.heroAction = "step2";
      $("btnHeroSecondary").textContent = "预览第三步手柄方案";
      $("btnHeroSecondary").dataset.heroAction = "goto3";
    } else {
      $("chapStatus3").textContent = "可选三种手柄方案";
      $("pane3State").textContent = "待配置";
      $("pane3State").className = "pane-state";
      $("heroContext").textContent = "Steam Deck 国服三步直装";
      $("heroTitle").textContent = "三步在掌机畅玩《魔兽世界：无限》";
      $("heroDesc").textContent = "自动配置国服战网、手柄界面与中文语音，无需打开终端或输入命令。";
      $("btnHeroPrimary").textContent = "开始第 1 步：安装国服战网";
      $("btnHeroPrimary").dataset.heroAction = "step1";
      $("btnHeroSecondary").textContent = "查看第 3 步手柄方案";
      $("btnHeroSecondary").dataset.heroAction = "goto3";
    }

    if (data.detected.battlenet_exe && !hasStep1) {
      $("chapStatus1").textContent = "已找到战网";
      $("pane1State").textContent = "已找到战网";
      if (!hasWow) {
        $("heroTitle").textContent = "已找到战网，沿用现有容器";
        $("heroDesc").textContent = "请用原来的战网入口定位或下载《无限》，无需新建战网入口。";
        $("btnHeroPrimary").textContent = "复用战网";
      }
    }
    if (hasWow && !hasDirect && data.detected.battlenet_exe) {
      $("heroTitle").textContent = "已找到战网和《无限》";
      $("heroDesc").textContent = "直接配置手柄和插件，保留已有快捷方式。";
    }
    if (mode === "addons") {
      $("heroTitle").textContent = "保留原启动方式，配置手柄和插件";
      $("heroDesc").textContent = "沿用现有游戏目录，不新建 Steam 入口，跳过战网和 Decky。";
      $("btnHeroPrimary").textContent = "配置手柄和插件";
      $("btnHeroPrimary").dataset.heroAction = "step3";
    }
    if (!app.userPickedStep) {
      setActiveStep(recommendedStep);
    }

    renderProfileSpec();

    const okCount = data.diagnostics.filter((d) => d.ok).length;
    $("tileDiagDesc").textContent = `当前通过 ${okCount} / ${data.diagnostics.length} 项环境检查。`;
    $("tileBackupDesc").textContent = data.backups.length
      ? `已有 ${data.backups.length} 份配置快照，可随时一键还原。`
      : "一键备份或恢复 AddOns 与 WTF 角色布局。";
    $("tileMirrorDesc").textContent = `当前下载源：${data.state.mirror_id || "auto"}。`;

    if (data.remote_assist.active) {
      $("dockAssistText").textContent = "断开远程协助";
      $("tileAssistDesc").textContent = `运行中（端口 ${data.remote_assist.remote_port}），点击可断开。`;
    } else {
      $("dockAssistText").textContent = "临时远程协助";
      $("tileAssistDesc").textContent = "建立加密反向 SSH 协助通道，结束后即断零残留。";
    }

    setJobState(Boolean(data.job && data.job.running), data.job ? data.job.title : "");
  }

  async function refreshState() {
    try {
      const data = await apiGet("/api/state");
      renderState(data);
    } catch (err) {
      showToast(`刷新状态失败: ${err.message}`, "error");
    }
  }

  // 顶部导航切换
  document.querySelectorAll(".nav-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      const mode = tab.dataset.mode;
      document.querySelectorAll(".nav-tab").forEach((t) => {
        t.classList.toggle("active", t === tab);
        t.setAttribute("aria-selected", t === tab ? "true" : "false");
      });
      document.querySelectorAll(".view").forEach((v) => {
        v.classList.toggle("active", v.id === `view-${mode}`);
      });
    });
  });

  // 左侧三步切换
  document.querySelectorAll(".chapter-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      app.userPickedStep = true;
      setActiveStep(parseInt(btn.dataset.step, 10));
    });
  });

  // Hero 主次按钮
  $("btnHeroPrimary").addEventListener("click", () => {
    const act = $("btnHeroPrimary").dataset.heroAction || "step1";
    if (act === "step1") $("btnRunStep1").click();
    else if (act === "step2") $("btnStep2Restart").click();
    else if (act === "step3") $("btnRunStep3").click();
    else if (act === "update") $("btnQuickUpdateAddons").click();
  });

  $("btnHeroSecondary").addEventListener("click", () => {
    app.userPickedStep = true;
    setActiveStep(3);
  });

  // 模拟预览切换与日志抽屉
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
  document.querySelectorAll("#profileSeg .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      app.profile = btn.dataset.profile;
      renderProfileSpec();
    });
  });
  document.querySelectorAll("#presetSeg .seg-chip").forEach((btn) => {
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
    await refreshState();
    showToast(app.data?.detected?.wow_forever_dir ? "已检测到游戏客户端，可进入第三步" : "暂未检测到游戏目录，下载完成后再试");
  });
  $("btnPickWowDir").addEventListener("click", async () => {
    const p = await pickHostPath("directory");
    if (p) {
      app.wowDirOverride = p;
      showToast(`已指定目录：${p}`, "ok");
    }
  });
  $("btnRunStep3").addEventListener("click", () => {
    const path = app.wowDirOverride || app.data.detected.wow_forever_dir;
    if (!path && !app.dryRun) return showEnvironment();
    const addonsOnly = app.data.environment.mode === "addons";
    openModal({
      title: "确认配置范围",
      html: `<div class="env-hint">${escapeHtml(path || "预演目录")}</div>
        <p>先备份 AddOns 和 WTF，默认仅补齐缺失插件、手柄模板和缺失的 Config.wtf。</p>
        <p>${addonsOnly ? "保留原启动方式，跳过 Decky。" : "确认原容器后只补《无限》直进入口，不新增战网入口。还会补齐封面和中文输入插件，请先退出 Steam 和游戏。"}</p>
        <label><input type="checkbox" id="overwriteExisting"> 替换同名插件，应用画质和账号预设</label>`,
      buttons: [
        { label: "取消", onClick: closeModal },
        { label: app.dryRun ? "预演" : "开始配置", className: "btn-primary", onClick: () => {
          const overwrite = $("overwriteExisting").checked;
          closeModal();
          runAction("phase2", { wow_dir: path, profile: app.profile, preset: app.preset, overwrite,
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
  $("tileAssist").addEventListener("click", showAssistModal);

  // 更多工具页弹窗绑定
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
    const opts = [`<option value="auto" ${cur === "auto" ? "selected" : ""}>auto · 自动测速择优</option>`]
      .concat(
        mirrors.map(
          (m) => `<option value="${escapeHtml(m.id)}" ${cur === m.id ? "selected" : ""}>${escapeHtml(m.name)} (${escapeHtml(m.id)})</option>`
        )
      )
      .join("");
    openModal({
      title: "下载加速源设置",
      html: `
        <div class="m-field">
          <label>选择已保存的下载源</label>
          <div class="m-row">
            <select class="m-select" id="mMirrorSel">${opts}</select>
            <button class="ghost-btn" id="mApplyMirror" type="button">切换</button>
          </div>
        </div>
        <hr style="border:none;border-top:1px solid var(--border-subtle);margin:16px 0;" />
        <div class="m-field"><label>新增自定义加速源前缀</label><input class="m-input" id="mCustomUrl" placeholder="http://你的加速地址:18080/gh/" /></div>
        <div class="m-field"><label>鉴权 Token（可选）</label><input class="m-input" id="mCustomToken" type="password" placeholder="无则留空" /></div>
        <div class="m-field"><label>远程扩展清单 URL（可选）</label><input class="m-input" id="mCustomManifest" placeholder="无则留空" /></div>
      `,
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
      const mirror_id = $("mMirrorSel").value;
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
          app.userPickedStep = false;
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

  setInterval(() => { apiPost("/api/heartbeat", {}).catch(() => {}); }, 5000);
  window.addEventListener("pagehide", () => {
    if (navigator.sendBeacon) {
      navigator.sendBeacon(`/api/shutdown?token=${encodeURIComponent(TOKEN)}`, "");
    }
  });

  (async function init() {
    connectSSE();
    await refreshState();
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
  })();
})();
