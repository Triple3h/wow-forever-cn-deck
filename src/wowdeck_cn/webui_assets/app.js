/* 魔兽世界：无限（国服）掌机助手 — 小白优先向导控制器 */

(function () {
  "use strict";

  const TOKEN = window.__WOWDECK_TOKEN__ || "";
  if (window.location.search.includes("token=")) {
    try {
      window.history.replaceState({}, document.title, window.location.pathname);
    } catch (_) {}
  }

  const app = {
    data: null,
    profile: "deckui_lite",
    preset: "balanced",
    dryRun: false,
    jobRunning: false,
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

  // 通用弹窗
  function openModal({ title, html, buttons = [] }) {
    $("modalTitle").textContent = title;
    $("modalContent").innerHTML = html;
    const foot = $("modalFoot");
    foot.innerHTML = "";
    buttons.forEach((b) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = b.className || "wow-btn";
      btn.style.minHeight = "40px";
      btn.style.fontSize = "14px";
      btn.textContent = b.label;
      btn.addEventListener("click", () => b.onClick && b.onClick());
      foot.appendChild(btn);
    });
    $("modalBackdrop").classList.add("open");
  }

  function closeModal() {
    $("modalBackdrop").classList.remove("open");
  }

  $("modalCloseX").addEventListener("click", closeModal);
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") {
      closeModal();
      $("logSheet").classList.remove("open");
    }
  });

  function syncDryRunPill() {
    const btn = $("btnDryRunPill");
    btn.classList.toggle("dryrun-on", app.dryRun);
    $("dryRunPillText").textContent = app.dryRun ? "模拟预览（不改文件）" : "正式模式";
  }

  function setJobState(running, title = "", stepText = "") {
    app.jobRunning = running;
    $("jobBar").classList.toggle("active", running);
    if (title) $("jobBarTitle").textContent = title;
    if (stepText) $("jobBarStep").textContent = stepText;
    document.querySelectorAll(".wow-btn, .dock-btn, .tool-tile").forEach((el) => {
      if (el.closest("#modalBackdrop")) return;
      el.disabled = running;
    });
  }

  async function runAction(action, params = {}, title = "") {
    try {
      setJobState(true, title || action, "正在启动任务...");
      await apiPost("/api/action", {
        action,
        params,
        dry_run: app.dryRun,
      });
    } catch (err) {
      setJobState(false);
      showToast(err.message, "error");
      appendLog(`任务失败: ${err.message}`, "error");
    }
  }

  function renderState(data) {
    app.data = data;
    app.profile = data.state.profile_id || "deckui_lite";
    app.preset = data.state.graphics_preset || "balanced";

    $("headerSubtitle").textContent = `${data.platform.label} · v${data.version}`;

    // 同步第 3 步胶囊选中态
    document.querySelectorAll("#guideProfilePills .pick-pill").forEach((b) => {
      b.classList.toggle("active", b.dataset.profile === app.profile);
    });
    document.querySelectorAll("#guidePresetPills .pick-pill").forEach((b) => {
      b.classList.toggle("active", b.dataset.preset === app.preset);
    });

    // 智能推导当前进度，自动高亮玩家下一步该点的卡片
    const hasProtonAndBnet = Boolean(data.detected.proton_name) && Boolean(data.detected.battlenet_exe || data.state.extra?.bnet_appid);
    const hasWow = Boolean(data.detected.wow_forever_dir);
    const hasDirect = Boolean(data.state.extra?.wowf_appid);

    const c1 = $("stepCard1");
    const c2 = $("stepCard2");
    const c3 = $("stepCard3");
    [c1, c2, c3].forEach((c) => c.classList.remove("is-current", "is-done"));

    if (hasProtonAndBnet) {
      c1.classList.add("is-done");
      $("step1Badge").textContent = "已就绪";
      $("step1Badge").className = "step-badge done";
      $("step1Meta").textContent = `兼容层：${data.detected.proton_name || "已配置"}`;
      $("btnStep1").textContent = "重新运行阶段一";
    } else {
      c1.classList.add("is-current");
      $("step1Badge").textContent = "现在点这里";
      $("step1Badge").className = "step-badge current";
      $("step1Meta").textContent = "首次安装点此开始，全程自动";
      $("btnStep1").textContent = "一键安装战网";
    }

    if (hasWow) {
      c2.classList.add("is-done");
      $("step2Badge").textContent = "已找到游戏";
      $("step2Badge").className = "step-badge done";
      $("step2Meta").textContent = "已自动识别《魔兽世界：无限》客户端";
    } else if (hasProtonAndBnet) {
      c2.classList.add("is-current");
      $("step2Badge").textContent = "下一步";
      $("step2Badge").className = "step-badge current";
      $("step2Meta").textContent = "请打开 Steam 里的国服战网下载游戏";
    } else {
      $("step2Badge").textContent = "等待第 1 步";
      $("step2Badge").className = "step-badge";
    }

    if (hasWow && hasDirect) {
      c3.classList.add("is-done");
      $("step3Badge").textContent = "已配好";
      $("step3Badge").className = "step-badge done";
      $("heroTitle").textContent = "一切就绪！切回游戏模式直接开玩";
      $("heroSub").textContent = "在 Steam 库直接点「魔兽世界：无限 (国服直进)」即可进游戏，平时点下方「更新插件」即可。";
    } else if (hasWow) {
      c3.classList.add("is-current");
      $("step3Badge").textContent = "现在点这里";
      $("step3Badge").className = "step-badge current";
      $("heroTitle").textContent = "已检测到游戏，点击第 3 步一键配好手柄！";
      $("heroSub").textContent = "选好你喜欢的界面和帧率（直接用默认推荐就行），点一下马上完成。";
    } else {
      $("step3Badge").textContent = "等游戏下完";
      $("step3Badge").className = "step-badge";
      $("heroTitle").textContent = "只需 3 步，开机直接畅玩《魔兽世界：无限》";
      $("heroSub").textContent = "不用懂任何代码，跟着亮起金边的那一步点就行。";
    }

    // 同步更多工具页摘要
    const okCount = data.diagnostics.filter((d) => d.ok).length;
    $("tileDiagDesc").textContent = `当前通过 ${okCount} / ${data.diagnostics.length} 项环境检查`;
    $("tileBackupDesc").textContent = data.backups.length
      ? `已有 ${data.backups.length} 份配置快照，支持一键还原`
      : "一键备份或恢复 AddOns 与 WTF 角色布局";
    $("tileMirrorDesc").textContent = `当前下载源：${data.state.mirror_id || "auto"}`;

    if (data.remote_assist.active) {
      $("dockAssistText").textContent = "断开远程协助";
      $("tileAssistDesc").textContent = `运行中（端口 ${data.remote_assist.remote_port}），点击可断开`;
    } else {
      $("dockAssistText").textContent = "请求远程协助";
      $("tileAssistDesc").textContent = "一键连回技术支持中转，结束后即断零残留";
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

  // 顶栏模式切换
  document.querySelectorAll(".mode-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      const mode = tab.dataset.mode;
      document.querySelectorAll(".mode-tab").forEach((t) => {
        t.classList.toggle("active", t === tab);
        t.setAttribute("aria-selected", t === tab ? "true" : "false");
      });
      document.querySelectorAll(".mode-view").forEach((v) => {
        v.classList.toggle("active", v.id === `view-${mode}`);
      });
    });
  });

  // 模拟预览切换
  $("btnDryRunPill").addEventListener("click", () => {
    app.dryRun = !app.dryRun;
    syncDryRunPill();
    showToast(app.dryRun ? "已开启模拟预览：点击任意按钮都不会修改本机文件" : "已切回正式模式", "info");
  });

  // 日志抽屉
  $("btnOpenLogs").addEventListener("click", () => $("logSheet").classList.toggle("open"));
  $("btnJobShowLog").addEventListener("click", () => $("logSheet").classList.add("open"));
  $("btnCloseLog").addEventListener("click", () => $("logSheet").classList.remove("open"));
  $("btnClearLog").addEventListener("click", () => { $("logBody").innerHTML = ""; });

  // 第 3 步胶囊选择
  document.querySelectorAll("#guideProfilePills .pick-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      app.profile = btn.dataset.profile;
      document.querySelectorAll("#guideProfilePills .pick-pill").forEach((b) =>
        b.classList.toggle("active", b === btn)
      );
    });
  });
  document.querySelectorAll("#guidePresetPills .pick-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      app.preset = btn.dataset.preset;
      document.querySelectorAll("#guidePresetPills .pick-pill").forEach((b) =>
        b.classList.toggle("active", b === btn)
      );
    });
  });

  // 核心 3 步按钮
  $("btnStep1").addEventListener("click", () => runAction("phase1", {}, "第 1 步：一键安装国服战网"));
  $("btnStep2Restart").addEventListener("click", () => {
    openModal({
      title: "重启 Steam 去下载游戏",
      html: `<div class="m-msg">即将安全关闭 Steam。\n重新打开 Steam 后，在游戏库运行「国服战网 (Battle.net CN)」登录并安装《魔兽世界：无限》。</div>`,
      buttons: [
        { label: "取消", onClick: closeModal },
        {
          label: "现在重启 Steam",
          className: "wow-btn wow-btn-gold",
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
    showToast(app.data?.detected?.wow_forever_dir ? "太好了，已检测到游戏客户端！" : "暂未检测到游戏，下载完成后再点一次即可", "info");
  });
  $("btnStep3").addEventListener("click", () =>
    runAction(
      "phase2",
      {
        profile: app.profile,
        preset: app.preset,
        install_decky_input: true,
        decky_manager: "skip",
      },
      "第 3 步：一键配好插件与手柄"
    )
  );

  // 底部快捷条
  $("btnQuickUpdateAddons").addEventListener("click", () =>
    runAction("update_addons", { profile: app.profile }, "一键更新插件")
  );
  $("btnQuickRepair").addEventListener("click", () =>
    runAction("repair", {}, "SteamOS 更新后一键修复")
  );
  $("btnQuickSupport").addEventListener("click", () =>
    runAction("export_support", {}, "导出脱敏排障包")
  );
  $("btnQuickSelfUpdate").addEventListener("click", () => {
    openModal({
      title: "检查并更新掌机助手",
      html: `<div class="m-msg">当前版本：v${escapeHtml(app.data?.version || "")}\n更新过程会自动保留你的所有配置与游戏数据。</div>`,
      buttons: [
        { label: "仅检查", onClick: () => { closeModal(); runAction("check_update", {}, "检查新版本"); } },
        { label: "立即更新", className: "wow-btn wow-btn-gold", onClick: () => { closeModal(); runAction("self_update", {}, "更新掌机助手"); } },
      ],
    });
  });

  // 远程协助弹窗
  function showAssistModal() {
    if (app.data?.remote_assist?.active) {
      openModal({
        title: "断开远程协助隧道",
        html: `<div class="m-msg">当前远程协助正在运行（端口 ${app.data.remote_assist.remote_port}）。\n安装完成后点击下方按钮立即断开并销毁临时密钥。</div>`,
        buttons: [
          { label: "取消", onClick: closeModal },
          {
            label: "立即断开",
            className: "wow-btn wow-btn-danger",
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
      title: "请求临时远程协助",
      html: `
        <div class="m-field"><label>技术支持提供的中转地址（IP 或域名）</label><input class="m-input" id="mAssistHost" placeholder="例如 1.2.3.4" /></div>
        <div class="m-field"><label>临时端口</label><input class="m-input" id="mAssistPort" type="number" value="10022" /></div>
        <div class="m-field"><label>可选：加速镜像端口（如对方提供了就填 18080，没有留空）</label><input class="m-input" id="mAssistMirror" type="number" placeholder="留空跳过" /></div>
        <div class="m-msg" style="font-size:12.5px;">安全提示：绝不要把战网或 Steam 密码发给任何人，扫码登录请自己在掌机屏幕上完成。</div>
      `,
      buttons: [
        { label: "取消", onClick: closeModal },
        {
          label: "开启临时协助",
          className: "wow-btn wow-btn-arcane",
          onClick: () => {
            const host = $("mAssistHost").value.trim();
            if (!host) return showToast("请先填写中转地址", "error");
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

  // 更多工具页的各个弹窗
  $("tileHeybox").addEventListener("click", () => {
    openModal({
      title: "挂载黑盒工坊（含中文字体修复）",
      html: `
        <div class="m-field">
          <label>黑盒工坊 Windows 安装包或主程序 (.exe)（已装过可留空自动查找）</label>
          <div class="m-row">
            <input class="m-input" id="mHeyboxPath" placeholder="点击右侧选文件，或留空自动探测" />
            <button class="pill-btn" id="mPickHeybox" type="button">选文件</button>
          </div>
        </div>
      `,
      buttons: [
        { label: "取消", onClick: closeModal },
        {
          label: "一键挂载并补齐字体",
          className: "wow-btn wow-btn-gold",
          onClick: () => {
            const exe = $("mHeyboxPath").value.trim();
            closeModal();
            runAction("mount_heybox", { exe }, "挂载黑盒工坊");
          },
        },
      ],
    });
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
            <input class="m-input" id="mZipPath" placeholder="请选择下载好的 .zip 插件包" />
            <button class="pill-btn" id="mPickZip" type="button">选文件</button>
          </div>
        </div>
      `,
      buttons: [
        { label: "取消", onClick: closeModal },
        {
          label: "立即导入",
          className: "wow-btn wow-btn-gold",
          onClick: () => {
            const zp = $("mZipPath").value.trim();
            if (!zp) return showToast("请先选择 .zip 文件", "error");
            closeModal();
            runAction("import_zip", { zip_path: zp }, "导入本地插件 ZIP");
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
      title: "安装 Decky 掌机插件",
      html: `
        <div class="m-list">
          <div class="m-list-item">
            <div><strong>WoWDeck-Input</strong><div style="font-size:12px;color:var(--muted);">游戏模式中文拼音打字 + 背键语音转文字</div></div>
            <button class="pill-btn" data-d="wowdeck_input" type="button">安装</button>
          </div>
          <div class="m-list-item">
            <div><strong>FrostDeck</strong><div style="font-size:12px;color:var(--muted);">侧边栏管理战网与 CurseForge / GitHub 插件</div></div>
            <button class="pill-btn" data-d="frostdeck" type="button">安装</button>
          </div>
          <div class="m-list-item">
            <div><strong>WoWDeck</strong><div style="font-size:12px;color:var(--muted);">专精魔兽插件一键更新</div></div>
            <button class="pill-btn" data-d="wowdeck" type="button">安装</button>
          </div>
        </div>
        <div class="m-field" style="margin-top:12px;margin-bottom:0;">
          <label>还没装 Decky Loader？在桌面 Konsole 运行官方命令：</label>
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
            <div><code>${escapeHtml(b.name)}</code> <span style="color:var(--muted);font-size:12px;">(${b.size_kb} KB)</span></div>
            <button class="pill-btn" data-restore="${idx}" type="button">还原</button>
          </div>`
          )
          .join("")
      : `<div class="m-msg">暂无备份记录，点击下方「立即备份」即可保存当前插件和角色界面布局。</div>`;
    openModal({
      title: "备份与还原游戏配置",
      html: `<div class="m-list">${listHtml}</div>`,
      buttons: [
        { label: "关闭", onClick: closeModal },
        {
          label: "立即备份",
          className: "wow-btn wow-btn-gold",
          onClick: () => {
            closeModal();
            runAction("backup", {}, "全量备份 AddOns 与 WTF");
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
      title: "自定义 Steam 游戏库封面",
      html: `
        <div class="m-field">
          <label>可选：本地封面文件夹（内含 capsule / wide / hero / logo.png）</label>
          <div class="m-row">
            <input class="m-input" id="mArtDir" placeholder="留空则使用内置锻金封面" />
            <button class="pill-btn" id="mPickArt" type="button">选目录</button>
          </div>
        </div>
        <div class="m-field">
          <label>可选：SteamGridDB API Key（自动拉社区高清图）</label>
          <input class="m-input" id="mArtKey" type="password" placeholder="没有直接留空即可" />
        </div>
      `,
      buttons: [
        { label: "取消", onClick: closeModal },
        {
          label: "写入封面",
          className: "wow-btn wow-btn-arcane",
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
          <div style="font-weight:700;">${escapeHtml(d.name)}</div>
          <div style="font-size:12px;color:var(--muted);word-break:break-all;">${escapeHtml(d.detail)}</div>
        </div>
        <span class="${d.ok ? "m-badge-ok" : "m-badge-todo"}">${d.ok ? "就绪" : "待处理"}</span>
      </div>`
      )
      .join("");
    openModal({
      title: "环境健康体检报告",
      html: `<div class="m-list">${items}</div>`,
      buttons: [
        { label: "重新检测", onClick: async () => { await refreshState(); closeModal(); $("tileDiag").click(); } },
        { label: "关闭", className: "wow-btn wow-btn-gold", onClick: closeModal },
      ],
    });
  });

  $("tileVersions").addEventListener("click", () => {
    const rows = (app.data?.versions?.items || [])
      .map(
        (v) => `
      <div class="m-list-item">
        <div><strong>${escapeHtml(v.name)}</strong> <span style="font-size:12px;color:var(--muted);">(${escapeHtml(v.category)})</span></div>
        <code style="color:var(--arcane-hi);">${escapeHtml(v.version)}</code>
      </div>`
      )
      .join("");
    openModal({
      title: `内置固化版本（${app.data?.versions?.pinned_at || ""}）`,
      html: `<div class="m-list">${rows}</div>`,
      buttons: [{ label: "关闭", className: "wow-btn wow-btn-gold", onClick: closeModal }],
    });
  });

  $("tileMirror").addEventListener("click", () => {
    const mirrors = app.data?.mirrors || [];
    const cur = app.data?.state?.mirror_id || "auto";
    const opts = [`<option value="auto" ${cur === "auto" ? "selected" : ""}>auto — 自动测速择优（推荐）</option>`]
      .concat(
        mirrors.map(
          (m) => `<option value="${escapeHtml(m.id)}" ${cur === m.id ? "selected" : ""}>${escapeHtml(m.name)} (${escapeHtml(m.id)})</option>`
        )
      )
      .join("");
    openModal({
      title: "切换或配置国内加速源",
      html: `
        <div class="m-field">
          <label>选择已内置或已保存的下载源</label>
          <div class="m-row">
            <select class="m-select" id="mMirrorSel">${opts}</select>
            <button class="pill-btn" id="mApplyMirror" type="button">切换</button>
          </div>
        </div>
        <hr style="border:none;border-top:1px solid var(--gold-line);margin:14px 0;" />
        <div class="m-field"><label>新增自定义加速源地址（可选）</label><input class="m-input" id="mCustomUrl" placeholder="http://你的加速地址:18080/gh/" /></div>
        <div class="m-field"><label>鉴权 Token（无则留空）</label><input class="m-input" id="mCustomToken" type="password" placeholder="可选" /></div>
        <div class="m-field"><label>远程扩展清单 URL（无则留空）</label><input class="m-input" id="mCustomManifest" placeholder="可选" /></div>
      `,
      buttons: [
        { label: "移除自建源", onClick: () => { closeModal(); runAction("remove_mirror", { mirror_id: "custom" }, "移除自建源"); } },
        {
          label: "保存自建源",
          className: "wow-btn wow-btn-gold",
          onClick: () => {
            const url = $("mCustomUrl").value.trim();
            if (!url) return showToast("请填写自定义加速源地址", "error");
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
    runAction("refresh_desktop", {}, "刷新桌面快捷图标")
  );

  $("tileUninstall").addEventListener("click", () => {
    openModal({
      title: "确认卸载工具箱配置",
      html: `
        <div class="m-msg">默认仅移除本工具创建的快捷方式、手柄模板和下载缓存，绝不删除你的游戏本体与备份。</div>
        <label style="display:flex;align-items:center;gap:8px;margin-top:12px;color:var(--crimson);cursor:pointer;">
          <input type="checkbox" id="mRemovePrefix" />
          <span>高危：同时删除整个 Proton 容器及其中游戏文件</span>
        </label>
      `,
      buttons: [
        { label: "取消", onClick: closeModal },
        {
          label: "确认卸载",
          className: "wow-btn wow-btn-danger",
          onClick: () => {
            const remove_prefix = $("mRemovePrefix").checked;
            closeModal();
            runAction("uninstall", { remove_prefix }, "清理并卸载工具配置");
          },
        },
      ],
    });
  });

  // SSE 实时日志流
  function connectSSE() {
    const es = new EventSource(`/api/events?token=${encodeURIComponent(TOKEN)}`);
    es.onopen = () => { $("sseTag").textContent = "实时已连接"; };
    es.onerror = () => { $("sseTag").textContent = "重连中"; };
    es.addEventListener("log", (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        appendLog(msg.text || "", msg.level || "info");
        if (app.jobRunning && msg.text) {
          $("jobBarStep").textContent = msg.text;
        }
      } catch (_) {}
    });
    es.addEventListener("job_start", (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        setJobState(true, msg.title || msg.action, "正在准备...");
        appendLog(`═══ 开始：${msg.title || msg.action} ═══`, "step");
      } catch (_) {}
    });
    es.addEventListener("job_done", (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        setJobState(false);
        appendLog(`✔ 完成：${msg.title || msg.action}`, "ok");
        showToast(msg.summary || "已完成", "ok");
        if (msg.modal_message) {
          openModal({
            title: msg.modal_title || "完成",
            html: `<div class="m-msg">${escapeHtml(msg.modal_message)}</div>`,
            buttons: [{ label: "好的", className: "wow-btn wow-btn-gold", onClick: closeModal }],
          });
        }
        refreshState();
      } catch (_) {}
    });
    es.addEventListener("job_error", (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        setJobState(false);
        appendLog(`✖ 失败：${msg.error || "未知错误"}`, "error");
        showToast(msg.error || "执行失败", "error");
        refreshState();
      } catch (_) {}
    });
  }

  // 保活心跳与关窗自动退出信标
  setInterval(() => { apiPost("/api/heartbeat", {}).catch(() => {}); }, 5000);
  window.addEventListener("pagehide", () => {
    if (navigator.sendBeacon) {
      navigator.sendBeacon(`/api/shutdown?token=${encodeURIComponent(TOKEN)}`, "");
    }
  });

  // 启动初始化
  (async function init() {
    connectSSE();
    await refreshState();
    if (app.data?.platform?.default_dry_run) {
      app.dryRun = true;
      syncDryRunPill();
      appendLog("Mac 模拟预览模式已就绪，点击任意按钮可安全体验全部流程。", "warn");
    } else {
      syncDryRunPill();
      appendLog("魔兽世界：无限（国服）掌机助手已就绪。", "ok");
    }
  })();
})();
