/* 魔兽世界：无限（国服）Steam Deck 军械库 — 零依赖前端控制器 */

(function () {
  "use strict";

  const TOKEN = window.__WOWDECK_TOKEN__ || "";
  if (window.location.search.includes("token=")) {
    try {
      window.history.replaceState({}, document.title, window.location.pathname);
    } catch (_) {}
  }

  const state = {
    data: null,
    selectedProfile: "deckui_lite",
    selectedPreset: "balanced",
    dryRun: false,
    jobRunning: false,
    modalResolve: null,
  };

  const TAB_TITLES = {
    overview: "概览与启程",
    addons: "插件与画质工坊",
    maintenance: "外观与运维圣殿",
    network: "镜像与远程秘术",
  };

  const $ = (id) => document.getElementById(id);

  function showToast(text, kind = "info") {
    const stack = $("toastStack");
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = text;
    stack.appendChild(el);
    setTimeout(() => {
      el.remove();
    }, 4200);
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

  function openModal(title, message, { confirmText = "确认", cancelText = "取消", showCancel = true } = {}) {
    return new Promise((resolve) => {
      state.modalResolve = resolve;
      $("modalTitle").textContent = title;
      $("modalMessage").textContent = message;
      $("modalConfirmBtn").textContent = confirmText;
      $("modalCancelBtn").textContent = cancelText;
      $("modalCancelBtn").style.display = showCancel ? "inline-flex" : "none";
      $("modalBackdrop").classList.add("open");
      $("modalConfirmBtn").focus();
    });
  }

  function closeModal(result) {
    $("modalBackdrop").classList.remove("open");
    if (state.modalResolve) {
      const fn = state.modalResolve;
      state.modalResolve = null;
      fn(result);
    }
  }

  $("modalConfirmBtn").addEventListener("click", () => closeModal(true));
  $("modalCancelBtn").addEventListener("click", () => closeModal(false));
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && $("modalBackdrop").classList.contains("open")) {
      closeModal(false);
    }
  });

  async function apiGet(path) {
    const sep = path.includes("?") ? "&" : "?";
    const res = await fetch(`${path}${sep}token=${encodeURIComponent(TOKEN)}`, {
      headers: { "X-WowDeck-Token": TOKEN },
      cache: "no-store",
    });
    const payload = await res.json();
    if (!res.ok) {
      throw new Error(payload.error || `HTTP ${res.status}`);
    }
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
    if (!res.ok) {
      throw new Error(payload.error || `HTTP ${res.status}`);
    }
    return payload;
  }

  function setJobRunning(running, label = "") {
    state.jobRunning = running;
    const badge = $("jobBadge");
    badge.className = running ? "status-badge running" : "status-badge";
    badge.innerHTML = `<span class="status-dot"></span><span>${running ? (label || "任务执行中...") : "待命中"}</span>`;
    document.querySelectorAll("[data-action-btn], .btn-gold, .btn-primary, .btn-danger").forEach((btn) => {
      if (btn.id === "modalConfirmBtn" || btn.id === "modalCancelBtn") return;
      btn.disabled = running;
    });
  }

  function syncDryRunUI() {
    $("dryRunToggle").checked = state.dryRun;
    $("dryRunBox").classList.toggle("active", state.dryRun);
    $("dryRunBanner").classList.toggle("visible", state.dryRun);
  }

  function renderAll(data) {
    state.data = data;
    state.selectedProfile = data.state.profile_id || "deckui_lite";
    state.selectedPreset = data.state.graphics_preset || "balanced";

    $("appVersion").textContent = `v${data.version}`;
    $("railPrefix").textContent = data.paths.game_base_dir;
    $("railMirror").textContent = data.state.mirror_id || "auto";

    const osBadge = $("osBadge");
    osBadge.className = data.platform.is_steamos ? "status-badge ok" : "status-badge warn";
    osBadge.innerHTML = `<span class="status-dot"></span><span>${data.platform.label}</span>`;

    // Hero tiles
    const protonEl = $("statProton");
    if (data.detected.proton_name) {
      protonEl.textContent = data.detected.proton_name;
      protonEl.className = "stat-value ok";
    } else {
      protonEl.textContent = "尚未安装";
      protonEl.className = "stat-value warn";
    }

    const wowEl = $("statWowDir");
    if (data.detected.wow_forever_dir) {
      wowEl.textContent = "已就绪 (_forever_)";
      wowEl.title = data.detected.wow_forever_dir;
      wowEl.className = "stat-value ok";
      if (!$("p2WowDir").value) {
        $("p2WowDir").placeholder = data.detected.wow_forever_dir;
      }
    } else {
      wowEl.textContent = "未检测到";
      wowEl.className = "stat-value warn";
    }

    const profileMeta = data.profiles.find((p) => p.id === state.selectedProfile);
    const presetMeta = data.presets.find((p) => p.id === state.selectedPreset);
    $("statProfile").textContent = `${profileMeta ? profileMeta.short_name : state.selectedProfile} · ${presetMeta ? presetMeta.short_name : state.selectedPreset}`;

    const okCount = data.diagnostics.filter((d) => d.ok).length;
    const totalCount = data.diagnostics.length;
    const healthEl = $("statHealth");
    healthEl.textContent = `${okCount} / ${totalCount} 项通过`;
    healthEl.className = okCount === totalCount ? "stat-value ok" : "stat-value warn";
    $("diagSummaryText").textContent = `已通过 ${okCount} / ${totalCount} 项检查`;

    // Diagnostics grid
    const diagList = $("diagList");
    diagList.innerHTML = "";
    data.diagnostics.forEach((item) => {
      const card = document.createElement("div");
      card.className = "diag-item";
      card.innerHTML = `
        <span class="diag-pill ${item.ok ? "ok" : "todo"}">${item.ok ? "就绪" : "待办"}</span>
        <div style="min-width:0;">
          <div class="diag-name"></div>
          <div class="diag-detail"></div>
        </div>
      `;
      card.querySelector(".diag-name").textContent = item.name;
      card.querySelector(".diag-detail").textContent = item.detail;
      diagList.appendChild(card);
    });

    // Phase 2 selects
    const p2Prof = $("p2ProfileSelect");
    p2Prof.innerHTML = "";
    data.profiles.forEach((p) => {
      const opt = document.createElement("option");
      opt.value = p.id;
      opt.textContent = p.name;
      opt.selected = p.id === state.selectedProfile;
      p2Prof.appendChild(opt);
    });

    const p2Pres = $("p2PresetSelect");
    p2Pres.innerHTML = "";
    data.presets.forEach((p) => {
      const opt = document.createElement("option");
      opt.value = p.id;
      opt.textContent = p.label;
      opt.selected = p.id === state.selectedPreset;
      p2Pres.appendChild(opt);
    });

    // Addons view selectable cards
    renderProfilePresetCards();

    // Decky command
    $("deckyCmdInput").value = data.decky_install_cmd;

    // Backups table
    const bkBody = $("backupTableBody");
    bkBody.innerHTML = "";
    if (!data.backups.length) {
      bkBody.innerHTML = `<tr><td colspan="3" style="color:var(--text-muted);">暂无备份文件，点击右上角「立即全量备份」即可创建快照。</td></tr>`;
    } else {
      data.backups.forEach((b) => {
        const tr = document.createElement("tr");
        tr.innerHTML = `<td><code></code></td><td></td><td></td>`;
        tr.querySelector("code").textContent = b.name;
        tr.children[1].textContent = `${b.size_kb} KB`;
        const btn = document.createElement("button");
        btn.className = "btn btn-sm";
        btn.type = "button";
        btn.textContent = "还原";
        btn.addEventListener("click", async () => {
          const ok = await openModal("确认还原备份", `将使用 ${b.name} 覆盖还原当前 AddOns 与 WTF，是否继续？`);
          if (ok) {
            await runAction("restore", { archive: b.path }, "还原备份");
          }
        });
        tr.children[2].appendChild(btn);
        bkBody.appendChild(tr);
      });
    }

    // Pinned versions table
    $("pinnedDateBadge").textContent = `固化日期: ${data.versions.pinned_at || "未知"}`;
    const vBody = $("versionsTableBody");
    vBody.innerHTML = "";
    data.versions.items.forEach((item) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `<td></td><td></td><td><code></code></td><td><code></code></td>`;
      tr.children[0].textContent = item.category;
      tr.children[1].textContent = item.name;
      tr.children[2].querySelector("code").textContent = item.version;
      tr.children[3].querySelector("code").textContent = item.repo;
      vBody.appendChild(tr);
    });

    // Mirrors select
    const mSel = $("mirrorSelect");
    mSel.innerHTML = "";
    const autoOpt = document.createElement("option");
    autoOpt.value = "auto";
    autoOpt.textContent = "auto — 自动测速择优（推荐）";
    autoOpt.selected = (data.state.mirror_id || "auto") === "auto";
    mSel.appendChild(autoOpt);
    data.mirrors.forEach((m) => {
      const opt = document.createElement("option");
      opt.value = m.id;
      opt.textContent = `${m.name} (${m.id})${m.has_token ? " [已鉴权]" : ""}`;
      opt.selected = data.state.mirror_id === m.id;
      mSel.appendChild(opt);
    });

    // Remote assist status
    const assist = data.remote_assist;
    const pill = $("assistStatusPill");
    if (assist.active) {
      pill.textContent = `运行中 PID=${assist.pid} → :${assist.remote_port}`;
      pill.style.borderColor = "rgba(52,211,153,0.65)";
      pill.style.color = "var(--fel-400)";
    } else {
      pill.textContent = `未连接 (sshd: ${assist.sshd_active ? "已开启" : "未开启"})`;
      pill.style.borderColor = "";
      pill.style.color = "";
    }

    setJobRunning(Boolean(data.job && data.job.running), data.job ? data.job.title : "");
  }

  function renderProfilePresetCards() {
    if (!state.data) return;
    const pWrap = $("profileCards");
    pWrap.innerHTML = "";
    state.data.profiles.forEach((p) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `option-card ${p.id === state.selectedProfile ? "selected" : ""}`;
      btn.innerHTML = `<span class="option-card-title"></span><span class="option-card-desc"></span>`;
      btn.querySelector(".option-card-title").textContent = p.name;
      btn.querySelector(".option-card-desc").textContent = p.description;
      btn.addEventListener("click", () => {
        state.selectedProfile = p.id;
        $("p2ProfileSelect").value = p.id;
        renderProfilePresetCards();
      });
      pWrap.appendChild(btn);
    });

    const gWrap = $("presetCards");
    gWrap.innerHTML = "";
    state.data.presets.forEach((p) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `option-card ${p.id === state.selectedPreset ? "selected" : ""}`;
      btn.innerHTML = `<span class="option-card-title"></span><span class="option-card-desc"></span>`;
      btn.querySelector(".option-card-title").textContent = p.label;
      btn.querySelector(".option-card-desc").textContent = p.hint;
      btn.addEventListener("click", () => {
        state.selectedPreset = p.id;
        $("p2PresetSelect").value = p.id;
        renderProfilePresetCards();
      });
      gWrap.appendChild(btn);
    });
  }

  async function refreshState() {
    try {
      const data = await apiGet("/api/state");
      renderAll(data);
    } catch (err) {
      showToast(`刷新状态失败: ${err.message}`, "error");
    }
  }

  async function runAction(action, params = {}, label = "") {
    try {
      $("logDrawer").classList.remove("collapsed");
      $("btnCollapseLog").textContent = "收起";
      setJobRunning(true, label || action);
      await apiPost("/api/action", {
        action,
        params,
        dry_run: state.dryRun,
      });
    } catch (err) {
      setJobRunning(false);
      showToast(err.message, "error");
      appendLog(`启动任务失败: ${err.message}`, "error");
    }
  }

  async function pickHostPath(kind, targetInputId, pattern = "*") {
    try {
      const res = await apiPost("/api/pick-path", { kind, pattern });
      if (res.path) {
        $(targetInputId).value = res.path;
        showToast(`已选择路径: ${res.path}`, "ok");
      } else if (res.message) {
        showToast(res.message, "info");
      }
    } catch (err) {
      showToast(`无法调用系统选择器: ${err.message}`, "error");
    }
  }

  // Navigation Tabs
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tab = btn.dataset.tab;
      document.querySelectorAll(".nav-btn").forEach((b) => {
        b.classList.toggle("active", b === btn);
        b.setAttribute("aria-selected", b === btn ? "true" : "false");
      });
      document.querySelectorAll(".view-panel").forEach((panel) => {
        panel.classList.toggle("active", panel.id === `view-${tab}`);
      });
      $("topbarTitle").textContent = TAB_TITLES[tab] || tab;
      $("stageScroll").scrollTop = 0;
    });
  });

  // Dry-Run Toggle
  $("dryRunToggle").addEventListener("change", (ev) => {
    state.dryRun = ev.target.checked;
    syncDryRunUI();
    appendLog(state.dryRun ? "已开启预演模式（Dry-Run）：后续操作仅推演，不写入文件。" : "已关闭预演模式：后续操作将真实执行。", "warn");
  });
  $("btnDisableDryRun").addEventListener("click", () => {
    state.dryRun = false;
    syncDryRunUI();
  });

  // Log drawer controls
  function toggleDrawer() {
    const collapsed = $("logDrawer").classList.toggle("collapsed");
    $("btnCollapseLog").textContent = collapsed ? "展开" : "收起";
  }
  $("btnToggleLog").addEventListener("click", toggleDrawer);
  $("btnCollapseLog").addEventListener("click", (e) => {
    e.stopPropagation();
    toggleDrawer();
  });
  $("logDrawerBar").addEventListener("click", toggleDrawer);
  $("btnClearLog").addEventListener("click", (e) => {
    e.stopPropagation();
    $("logBody").innerHTML = "";
  });

  // Bind View 1 actions
  $("btnRefreshState").addEventListener("click", refreshState);
  function triggerPhase1() {
    return runAction(
      "phase1",
      {
        sgdb_key: $("p1SgdbKey").value.trim(),
        use_latest: $("p1UseLatest").checked,
      },
      "阶段一：环境与战网"
    );
  }
  function triggerPhase2() {
    return runAction(
      "phase2",
      {
        wow_dir: $("p2WowDir").value.trim(),
        profile: $("p2ProfileSelect").value,
        preset: $("p2PresetSelect").value,
        install_decky_input: $("p2DeckyInput").checked,
        decky_manager: $("p2DeckyMgr").value,
        sgdb_key: $("p1SgdbKey").value.trim(),
      },
      "阶段二：插件与直进"
    );
  }
  $("btnQuickPhase1").addEventListener("click", triggerPhase1);
  $("btnRunPhase1").addEventListener("click", triggerPhase1);
  $("btnQuickPhase2").addEventListener("click", triggerPhase2);
  $("btnRunPhase2").addEventListener("click", triggerPhase2);
  $("btnPickWowDir").addEventListener("click", () => pickHostPath("directory", "p2WowDir"));
  $("btnRestartSteam").addEventListener("click", async () => {
    const ok = await openModal("安全关闭 Steam", "将向 Steam 发送正常退出信号，重新打开后即可看到最新快捷方式与封面。");
    if (ok) await runAction("restart_steam", {}, "重启 Steam");
  });

  // Bind View 2 actions
  $("btnUpdateAddons").addEventListener("click", () =>
    runAction("update_addons", { profile: state.selectedProfile, wow_dir: $("p2WowDir").value.trim() }, "更新插件套餐")
  );
  $("btnSwitchPreset").addEventListener("click", () =>
    runAction("switch_preset", { preset: state.selectedPreset, wow_dir: $("p2WowDir").value.trim() }, "切换画质档位")
  );
  document.querySelectorAll("[data-decky]").forEach((btn) => {
    btn.addEventListener("click", () =>
      runAction("install_decky", { plugin_id: btn.dataset.decky }, `安装 ${btn.dataset.decky}`)
    );
  });
  $("btnCopyDeckyCmd").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText($("deckyCmdInput").value);
      showToast("已复制 Decky Loader 安装命令", "ok");
    } catch (_) {
      $("deckyCmdInput").select();
      document.execCommand("copy");
      showToast("已复制命令", "ok");
    }
  });
  $("btnPickZip").addEventListener("click", () => pickHostPath("file", "zipPathInput", "*.zip"));
  $("btnImportZip").addEventListener("click", () => {
    const zp = $("zipPathInput").value.trim();
    if (!zp) return showToast("请先选择或填写插件 .zip 路径", "error");
    return runAction("import_zip", { zip_path: zp, wow_dir: $("p2WowDir").value.trim() }, "导入本地 ZIP");
  });
  $("btnInstallCurseforge").addEventListener("click", () =>
    runAction("install_curseforge", {}, "安装 CurseForge")
  );
  $("btnPickHeybox").addEventListener("click", () => pickHostPath("file", "heyboxExeInput", "*.exe"));
  $("btnMountHeybox").addEventListener("click", () =>
    runAction("mount_heybox", { exe: $("heyboxExeInput").value.trim() }, "挂载黑盒工坊")
  );

  // Bind View 3 actions
  $("btnPickArtDir").addEventListener("click", () => pickHostPath("directory", "artCustomDir"));
  $("btnApplyArtwork").addEventListener("click", () =>
    runAction(
      "apply_artwork",
      { sgdb_key: $("artSgdbKey").value.trim(), artwork_dir: $("artCustomDir").value.trim() },
      "写入游戏库封面"
    )
  );
  $("btnCreateBackup").addEventListener("click", () =>
    runAction("backup", { wow_dir: $("p2WowDir").value.trim() }, "备份配置")
  );
  $("btnRepair").addEventListener("click", () => runAction("repair", {}, "一键修复"));
  $("btnRefreshDesktop").addEventListener("click", () => runAction("refresh_desktop", {}, "刷新桌面图标"));
  $("btnUninstall").addEventListener("click", async () => {
    const removePrefix = $("uninstallRemovePrefix").checked;
    const msg = removePrefix
      ? "高危操作：将同时移除快捷方式、缓存以及整个 Proton 容器（含游戏本体），确定继续？"
      : "将移除本工具创建的快捷方式、手柄模板和下载缓存（安全保留游戏本体与备份），确定继续？";
    const ok = await openModal("确认卸载", msg, { confirmText: "确认卸载" });
    if (ok) {
      await runAction("uninstall", { remove_prefix: removePrefix }, "卸载工具配置");
    }
  });

  // Bind View 4 actions
  $("btnSwitchMirror").addEventListener("click", () =>
    runAction("select_mirror", { mirror_id: $("mirrorSelect").value }, "切换下载源")
  );
  $("btnSaveCustomMirror").addEventListener("click", () => {
    const url = $("customMirrorUrl").value.trim();
    if (!url) return showToast("请填写自定义镜像前缀 URL", "error");
    return runAction(
      "set_mirror",
      {
        url,
        name: $("customMirrorName").value.trim() || "自建加速源",
        token: $("customMirrorToken").value.trim(),
        manifest_url: $("customManifestUrl").value.trim(),
      },
      "保存自定义镜像"
    );
  });
  $("btnRemoveCustomMirror").addEventListener("click", () =>
    runAction("remove_mirror", { mirror_id: "custom" }, "移除自定义镜像")
  );
  $("btnCheckUpdate").addEventListener("click", () => runAction("check_update", {}, "检查远端版本"));
  $("btnSelfUpdate").addEventListener("click", async () => {
    const ok = await openModal("确认更新工具箱", "将通过当前镜像源拉取最新版本并原子替换程序文件，自动保留所有配置与游戏数据。");
    if (ok) await runAction("self_update", {}, "工具箱自更新");
  });
  $("btnExportSupport").addEventListener("click", () => runAction("export_support", {}, "导出排障日志包"));
  $("btnAssistStart").addEventListener("click", async () => {
    const host = $("assistHost").value.trim();
    if (!host) return showToast("请输入中转服务器 IP 或域名", "error");
    const port = parseInt($("assistPort").value || "10022", 10);
    const mportRaw = $("assistMirrorPort").value.trim();
    const ok = await openModal(
      "开启临时加密远程协助",
      `将建立反向 SSH 隧道至 ${host}（仅绑定对方 127.0.0.1:${port}）。\n绝不要把战网或 Steam 密码发给任何人，登录步骤请亲自在掌机屏完成。`
    );
    if (ok) {
      await runAction(
        "remote_assist_start",
        {
          relay_host: host,
          remote_port: port,
          mirror_port: mportRaw ? parseInt(mportRaw, 10) : null,
        },
        "开启远程协助"
      );
    }
  });
  $("btnAssistStop").addEventListener("click", () =>
    runAction("remote_assist_stop", { remove_temp_key: true }, "断开远程协助")
  );
  $("btnAssistRefresh").addEventListener("click", refreshState);

  // SSE Connection
  function connectSSE() {
    const es = new EventSource(`/api/events?token=${encodeURIComponent(TOKEN)}`);
    es.onopen = () => {
      $("sseBadge").textContent = "实时通道已连接";
    };
    es.onerror = () => {
      $("sseBadge").textContent = "重连中...";
    };
    es.addEventListener("log", (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        appendLog(msg.text || "", msg.level || "info");
      } catch (_) {}
    });
    es.addEventListener("job_start", (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        setJobRunning(true, msg.title || msg.action);
        appendLog(`═══ 开始执行：${msg.title || msg.action} ═══`, "step");
      } catch (_) {}
    });
    es.addEventListener("job_done", (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        setJobRunning(false);
        appendLog(`✔ 完成：${msg.title || msg.action}`, "ok");
        showToast(msg.summary || `${msg.title || "任务"}已完成`, "ok");
        if (msg.modal_message) {
          openModal(msg.modal_title || "执行完成", msg.modal_message, { confirmText: "知道了", showCancel: false });
        }
        refreshState();
      } catch (_) {}
    });
    es.addEventListener("job_error", (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        setJobRunning(false);
        appendLog(`✖ 失败：${msg.error || "未知错误"}`, "error");
        showToast(msg.error || "执行失败", "error");
        refreshState();
      } catch (_) {}
    });
  }

  // Heartbeat & Unload Beacon for clean process lifecycle
  setInterval(() => {
    apiPost("/api/heartbeat", {}).catch(() => {});
  }, 5000);

  window.addEventListener("pagehide", () => {
    if (navigator.sendBeacon) {
      navigator.sendBeacon(`/api/shutdown?token=${encodeURIComponent(TOKEN)}`, "");
    }
  });

  // Boot
  (async function init() {
    connectSSE();
    await refreshState();
    // Auto-enable Dry-Run by default on macOS preview so user can safely click around immediately
    if (state.data && state.data.platform && state.data.platform.default_dry_run) {
      state.dryRun = true;
      syncDryRunUI();
      appendLog("检测到 macOS 预览环境，已默认开启「预演模式 (Dry-Run)」，你可以放心点击任意按钮体验完整交互与日志流。", "warn");
    } else {
      appendLog("魔兽世界：无限（国服）Steam Deck 军械库已就绪。", "ok");
    }
  })();
})();
