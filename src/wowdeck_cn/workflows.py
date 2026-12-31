"""端到端业务编排：阶段一（战网与环境）、阶段二（插件+布局+直进+中文输入）、维护菜单。"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple

from wowdeck_cn import __version__, get_repo_root
from wowdeck_cn.addons import (
    install_addon_zip,
    install_profile_addons,
    load_addons_manifest,
)
from wowdeck_cn.artwork import apply_shortcut_artwork
from wowdeck_cn.curseforge import install_curseforge_linux
from wowdeck_cn.decky import DECKY_INSTALL_CMD, install_decky_plugin, install_wowdeck_input
from wowdeck_cn.heybox import (
    HEYBOX_DOWNLOAD_PAGE,
    find_heybox_exe,
    register_heybox_shortcut,
)
from wowdeck_cn.env import (
    DeckPaths,
    ToolState,
    find_battlenet_exe,
    find_wow_forever_dir,
    save_state,
)
from wowdeck_cn.maintenance import (
    backup_wow_data,
    list_backups,
    restore_wow_backup,
    run_diagnostics,
    uninstall_toolbox,
)
from wowdeck_cn.mirrors import (
    fetch_remote_manifest_override,
    load_effective_mirrors,
    remove_custom_mirror,
    resolve_mirrors_for_session,
    save_custom_mirror,
)
from wowdeck_cn.net import MirrorConfig
from wowdeck_cn.remote_assist import (
    RemoteAssistConfig,
    get_assist_status,
    start_remote_assist,
    stop_remote_assist,
)
from wowdeck_cn.support import append_log, export_support_bundle
from wowdeck_cn.updater import (
    check_remote_version,
    ensure_desktop_shortcuts,
    is_newer_version,
    perform_self_update,
)
from wowdeck_cn.presets import (
    GRAPHICS_PRESETS,
    apply_account_cvars,
    apply_graphics_preset,
    get_first_launch_tips,
)
from wowdeck_cn.steam import (
    download_battlenet_cn_installer,
    ensure_ge_proton,
    install_controller_template,
    list_installed_ge_protons,
    register_battlenet_shortcut,
    register_direct_launch_shortcut,
    restart_steam_safely,
)
from wowdeck_cn.ui import MenuChoice, UIAdapter


def resolve_ordered_mirrors(
    paths: DeckPaths,
    state: ToolState,
    ui: Optional[UIAdapter] = None,
) -> List[MirrorConfig]:
    best, ordered, _ = resolve_mirrors_for_session(paths, preferred_id=state.mirror_id)
    msg = f"当前优先下载源: {best.name} ({best.id})"
    append_log(paths, msg)
    if ui:
        ui.log(msg)
    return ordered


def load_effective_manifest(paths: DeckPaths, mirrors: Optional[List[MirrorConfig]] = None) -> dict:
    """加载内置清单，若专属镜像配置了远程 manifest_url 则自动安全合并。"""
    remote = None
    if mirrors:
        for m in mirrors:
            remote = fetch_remote_manifest_override(m)
            if remote:
                append_log(paths, f"已加载远程扩展清单（来源: {m.id}）")
                break
    return load_addons_manifest(remote_override=remote)


def run_phase1_prepare_battlenet(
    paths: DeckPaths,
    state: ToolState,
    ui: UIAdapter,
    *,
    sgdb_api_key: Optional[str] = None,
    use_latest: bool = False,
    dry_run: bool = False,
) -> dict:
    """阶段一：准备 GE-Proton、下载国服战网、写入固定前缀快捷方式与手柄模板。"""
    ui.log("正在检测最佳 GitHub 镜像源...")
    mirrors = resolve_ordered_mirrors(paths, state, ui) if not dry_run else load_effective_mirrors(paths)[0]
    manifest = load_effective_manifest(paths, mirrors if not dry_run else None)
    bnet_cfg = manifest["battlenet_cn"]
    proton_cfg = manifest["proton_ge"]

    installed_protons = list_installed_ge_protons(paths)
    if dry_run:
        proton_name = installed_protons[0] if installed_protons else "GE-Proton (dry-run)"
        ui.info(
            "阶段一预演（Dry-Run）",
            f"将安装/使用兼容层: {proton_name}\n"
            f"固定容器路径: {paths.prefix_dir}\n"
            f"将写入国服战网快捷方式（含 {bnet_cfg['region_flag']}）并安装 Steam Deck 手柄模板。",
        )
        return {"dry_run": True, "proton_name": proton_name}

    ui.log("正在检测/安装 GE-Proton 兼容层...")
    proton_name, newly_installed = ensure_ge_proton(
        paths,
        mirrors,
        repo=proton_cfg["repo"],
        proton_cfg=proton_cfg,
        use_latest=use_latest,
    )
    ui.log(f"GE-Proton 就绪: {proton_name}" + ("（新安装）" if newly_installed else "（已存在）"))

    existing_bnet = find_battlenet_exe(paths, state)
    if existing_bnet:
        ui.log(f"检测到已安装国服战网: {existing_bnet}")
        target_exe = existing_bnet
    else:
        ui.log("正在下载国服战网安装器 (Battle.net-Setup-CN.exe)...")
        target_exe = download_battlenet_cn_installer(paths, bnet_cfg["installer_urls"])
        ui.log(f"国服战网安装器已就绪: {target_exe}")

    ui.log("正在写入 Steam 非 Steam 快捷方式并绑定国服启动参数...")
    appid = register_battlenet_shortcut(
        paths,
        target_exe,
        proton_name,
        region_flag=bnet_cfg["region_flag"],
    )

    templates = install_controller_template(paths)
    ui.log(f"已安装 Steam Input 手柄模板（{len(templates)} 处）")

    art = apply_shortcut_artwork(
        paths,
        appid,
        theme="battlenet",
        sgdb_api_key=sgdb_api_key or state.extra.get("sgdb_api_key"),
    )
    if art:
        ui.log(f"已写入国服战网封面（来源: {art.source}，共 {len(art.written_files)} 张）")

    state.proton_name = proton_name
    state.game_base_dir = str(paths.game_base_dir)
    if sgdb_api_key:
        state.extra["sgdb_api_key"] = sgdb_api_key
    state.extra["bnet_appid"] = appid
    if existing_bnet:
        state.battlenet_exe = str(existing_bnet)
    save_state(paths, state)

    next_steps = (
        f"阶段一已完成！\n\n"
        f"• 兼容层：{proton_name}\n"
        f"• 固定容器目录：{paths.prefix_dir}\n"
        f"• 国服战网快捷方式 AppID：{appid}\n\n"
        f"【接下来请你手动完成 2 步】\n"
        f"1. 重启 Steam，在游戏库运行「国服战网 (Battle.net CN)」，登录你的国服账号。\n"
        f"2. 在战网中选择《魔兽世界：无限》并点击安装（建议保持默认路径或安装到 {paths.game_base_dir}）。\n\n"
        f"游戏下载完成后，重新打开本工具箱运行【阶段二：一键装插件、调布局与直进配置】即可开机即玩！"
    )
    ui.info("阶段一完成", next_steps)
    return {"appid": appid, "proton_name": proton_name, "exe": str(target_exe)}


def run_phase2_setup_forever(
    paths: DeckPaths,
    state: ToolState,
    ui: UIAdapter,
    *,
    profile_id: Optional[str] = None,
    graphics_preset: Optional[str] = None,
    wow_dir_override: Optional[Path] = None,
    install_decky_input: Optional[bool] = None,
    decky_manager_id: Optional[str] = None,
    sgdb_api_key: Optional[str] = None,
    use_latest: bool = False,
    dry_run: bool = False,
) -> dict:
    """阶段二：自动定位 _forever_，一键装插件、注入画质/手柄布局、生成直进快捷方式与中文输入。"""
    manifest = load_addons_manifest()
    bnet_cfg = manifest["battlenet_cn"]
    flavor_dir = bnet_cfg.get("client_flavor_dir", "_forever_")

    wow_dir = wow_dir_override or find_wow_forever_dir(paths, state, flavor_dir=flavor_dir)
    if wow_dir and wow_dir.name != flavor_dir and (wow_dir / flavor_dir).is_dir():
        wow_dir = wow_dir / flavor_dir

    if not wow_dir or not wow_dir.is_dir():
        if dry_run:
            raise FileNotFoundError("未自动检测到 _forever_ 目录，请使用 --wow-dir 指定路径。")
        picked = ui.pick_directory(
            "请选择《魔兽世界：无限》的 _forever_ 目录（或 World of Warcraft 主目录）",
            initial=paths.game_base_dir,
        )
        if not picked:
            ui.warn("已取消", "未选择游戏目录，已取消阶段二配置。")
            return {"cancelled": True}
        if picked.name != flavor_dir and (picked / flavor_dir).is_dir():
            picked = picked / flavor_dir
        if not picked.is_dir():
            raise FileNotFoundError(f"无效的游戏目录: {picked}")
        wow_dir = picked

    # 选择 UI 套餐
    chosen_profile = profile_id
    if not chosen_profile:
        choices: List[MenuChoice] = [
            (pid, p["name"], p["description"]) for pid, p in manifest["profiles"].items()
        ]
        chosen_profile = ui.choose("选择手柄 UI 插件套餐", "请选择你偏好的 Steam Deck 操作方案：", choices)
        if not chosen_profile:
            return {"cancelled": True}

    # 选择画质档位
    chosen_preset = graphics_preset
    if not chosen_preset:
        preset_choices: List[MenuChoice] = [
            (key, label, "") for key, (label, _) in GRAPHICS_PRESETS.items()
        ]
        chosen_preset = ui.choose("选择 Steam Deck 画质与帧率档位", "后续可随时在维护菜单切换：", preset_choices)
        if not chosen_preset:
            return {"cancelled": True}

    if dry_run:
        ui.info(
            "阶段二预演（Dry-Run）",
            f"游戏目录: {wow_dir}\n"
            f"插件套餐: {chosen_profile}\n"
            f"画质档位: {chosen_preset}\n"
            f"将自动备份现有配置、安装插件、写入 Config.wtf 与账号 CVar、并生成直进快捷方式。",
        )
        return {
            "dry_run": True,
            "wow_forever_dir": str(wow_dir),
            "profile_id": chosen_profile,
            "graphics_preset": chosen_preset,
        }

    # 1. 自动先备份原有配置，防止覆盖玩家老数据
    if (wow_dir / "Interface" / "AddOns").exists() or (wow_dir / "WTF").exists():
        ui.log("正在为现有 AddOns 与 WTF 创建安全备份...")
        bak = backup_wow_data(paths, wow_dir)
        ui.log(f"备份已保存: {bak}")

    # 2. 解析最优镜像并批量安装插件
    mirrors = resolve_ordered_mirrors(paths, state, ui)
    manifest = load_effective_manifest(paths, mirrors)
    report = install_profile_addons(
        wow_dir,
        chosen_profile,
        mirrors,
        paths.cache_dir,
        manifest=manifest,
        use_latest=use_latest,
        status_cb=ui.log,
    )

    # 3. 写入画质/手柄 CVar 预设与账号级 CVar
    ui.log(f"正在注入 Config.wtf（{GRAPHICS_PRESETS[chosen_preset][0]}）...")
    cfg_path, cvar_count = apply_graphics_preset(wow_dir, chosen_preset)
    acc_files = apply_account_cvars(wow_dir)
    ui.log(f"已更新 {cfg_path.name}（{cvar_count} 项 CVar），同步账号配置 {len(acc_files)} 份")

    # 4. 更新战网快捷方式 & 生成“魔兽世界：无限 (国服直进)”快捷方式
    bnet_exe = find_battlenet_exe(paths, state)
    protons = list_installed_ge_protons(paths)
    proton_name = state.proton_name or (protons[0] if protons else "proton_experimental")
    direct_appid: Optional[int] = None
    if bnet_exe and paths.shortcuts_vdf:
        ui.log(f"检测到战网主程序 {bnet_exe}，正在刷新国服战网并生成直进无限快捷方式...")
        bnet_appid = register_battlenet_shortcut(paths, bnet_exe, proton_name, region_flag=bnet_cfg["region_flag"])
        direct_appid, launch_bat = register_direct_launch_shortcut(
            paths,
            bnet_exe,
            proton_name,
            product_code=bnet_cfg["launch_product_code"],
        )
        ui.log(f"直进脚本已生成: {launch_bat}（AppID={direct_appid}）")
        effective_key = sgdb_api_key or state.extra.get("sgdb_api_key")
        apply_shortcut_artwork(paths, bnet_appid, theme="battlenet", sgdb_api_key=effective_key)
        wow_art = apply_shortcut_artwork(paths, direct_appid, theme="wow_forever", sgdb_api_key=effective_key)
        if wow_art:
            ui.log(f"已为直进快捷方式写入游戏库封面（来源: {wow_art.source}，共 {len(wow_art.written_files)} 张）")
        state.battlenet_exe = str(bnet_exe)
        state.extra["bnet_appid"] = bnet_appid
        state.extra["wowf_appid"] = direct_appid
    else:
        ui.log("未检测到 Battle.net.exe 或 Steam userdata，已跳过直进快捷方式生成（稍后可在维护箱修复）。")

    # 5. 安装 Steam Input 手柄模板
    install_controller_template(paths)

    # 6. 可选安装 WoWDeck-Input 中文输入与游戏模式插件管理器（FrostDeck / WoWDeck）
    decky_msgs: List[str] = []
    should_install_input = install_decky_input
    if should_install_input is None:
        should_install_input = ui.confirm(
            "安装中文打字与语音输入插件",
            "是否自动下载/安装 WoWDeck-Input（支持 Steam Deck 游戏模式中文拼音与背键语音转文字）？",
            default=True,
        )
    if should_install_input:
        ui.log("正在下载/安装 WoWDeck-Input...")
        try:
            _, _, msg = install_wowdeck_input(paths, mirrors, manifest=manifest, use_latest=use_latest)
            ui.log(msg)
            decky_msgs.append(msg)
        except Exception as exc:
            msg = f"WoWDeck-Input 下载失败（可稍后重试）: {exc}"
            ui.log(msg)
            decky_msgs.append(msg)

    chosen_mgr = decky_manager_id
    if chosen_mgr is None and install_decky_input is None:
        chosen_mgr = ui.choose(
            "可选：安装游戏模式插件管理器（Decky）",
            "装好后在游戏模式侧边栏即可直接搜索安装 CurseForge / GitHub 插件（如 DeckKit、OPie）：",
            [
                ("frostdeck", "FrostDeck（推荐，支持战网与 CurseForge/GitHub 插件）", "cconroy11/FrostDeck"),
                ("wowdeck", "WoWDeck（专精魔兽插件更新管理）", "sigboe/wowdeck"),
                ("skip", "暂不安装（跳过）", "之后随时可在主菜单单独安装"),
            ],
        )
    if chosen_mgr in ("frostdeck", "wowdeck"):
        ui.log(f"正在下载/安装 Decky 插件 {chosen_mgr} ...")
        try:
            _, _, mgr_msg = install_decky_plugin(chosen_mgr, paths, mirrors, manifest=manifest, use_latest=use_latest)
            ui.log(mgr_msg)
            decky_msgs.append(mgr_msg)
        except Exception as exc:
            mgr_msg = f"{chosen_mgr} 下载失败（可稍后在主菜单重试）: {exc}"
            ui.log(mgr_msg)
            decky_msgs.append(mgr_msg)

    decky_msg = "\n".join(decky_msgs)

    # 保存状态
    state.wow_forever_dir = str(wow_dir)
    state.profile_id = chosen_profile
    state.graphics_preset = chosen_preset
    state.proton_name = proton_name
    save_state(paths, state)

    # 汇总结果与进游戏引导
    lines = [
        f"配置完成！游戏目录：{wow_dir}",
        f"• 已安装插件目录：{', '.join(report.installed_folders) or '无'}",
        f"• 画质与手柄预设：{GRAPHICS_PRESETS[chosen_preset][0]}",
    ]
    if direct_appid:
        lines.append(f"• Steam 库直进入口：「魔兽世界：无限 (国服直进)」（AppID: {direct_appid}）")
    if report.failed_addons:
        lines.append("\n[部分插件下载失败，可在维护菜单切换镜像后重试]")
        for name, err in report.failed_addons.items():
            lines.append(f"  - {name}: {err}")
    if report.manual_hints:
        lines.append("\n[推荐可选扩展插件（可通过黑盒工坊或本工具本地导入 ZIP）]")
        for hint in report.manual_hints:
            lines.append(f"  - {hint['name']} -> {hint['homepage']}")
    if decky_msg:
        lines.append(f"\n[中文输入插件]\n{decky_msg}")

    tips = get_first_launch_tips(chosen_profile)
    if tips:
        lines.append("\n[首次进游戏上手提示]")
        for tip in tips:
            lines.append(f"  • {tip}")

    ui.info("阶段二完成 — 重启 Steam 即可开玩！", "\n".join(lines))
    return {
        "wow_forever_dir": str(wow_dir),
        "installed_folders": report.installed_folders,
        "failed_addons": report.failed_addons,
        "direct_appid": direct_appid,
    }


def run_diagnostics_view(paths: DeckPaths, state: ToolState, ui: UIAdapter) -> List[Tuple[str, bool, str]]:
    items = run_diagnostics(paths, state)
    lines = []
    for item in items:
        mark = "[OK]" if item.ok else "[待处理]"
        lines.append(f"{mark} {item.name}: {item.detail}")
    ui.info("Steam Deck 环境健康诊断", "\n".join(lines))
    return [(i.name, i.ok, i.detail) for i in items]


def run_interactive_main(paths: DeckPaths, state: ToolState, ui: UIAdapter) -> None:
    """主交互循环。"""
    while True:
        choice = ui.choose(
            f"魔兽世界：无限（国服）Steam Deck 一条龙工具箱 v{__version__}",
            f"当前容器目录: {paths.game_base_dir} | 镜像模式: {state.mirror_id}",
            [
                ("phase1", "【阶段一】一键装环境 & 国服战网", "安装 GE-Proton、下载国服战网、写入 --setregion=CN 与手柄模板"),
                ("phase2", "【阶段二】一键装插件、调布局与直进配置", "下载完游戏后运行：装手柄 UI、画质预设、直进封面与中文语音输入"),
                ("update_addons", "一键更新当前套餐插件", "从 GitHub 拉取最新版本覆盖更新 AddOns"),
                ("decky_plugins", "安装 Decky 掌机插件（中文输入 / FrostDeck / WoWDeck）", "游戏模式打字语音、侧边栏直装 CurseForge/GitHub 插件"),
                ("curseforge", "一键安装 CurseForge 客户端（Linux AppImage）", "桌面端搜索安装 DeckUIForever / DeckKit / ConsolePort 等成品组合"),
                ("heybox", "挂载黑盒工坊到同一容器（国服汉化整合包 + 中文字体修复）", "复用魔兽 Proton 容器直接识别游戏目录，自动补齐中文字体防方块"),
                ("artwork", "配置 Steam 游戏库封面（SteamGridDB / 本地图片 / 默认）", "美化游戏模式封面、背景横幅与 Logo"),
                ("import_zip", "导入本地插件压缩包 (.zip)", "自动识别 .toc 并安装黑盒工坊/CurseForge/NGA 下载的 ZIP 插件"),
                ("switch_preset", "切换 Steam Deck 画质与帧率档位", "在 30fps 续航 / 45fps 均衡 / 60fps 流畅之间一键切换"),
                ("backup", "备份 AddOns 与 WTF 配置", "打包备份到 Games/WoWForeverCN/backups"),
                ("restore", "从备份还原配置", "恢复之前备份的插件与角色界面布局"),
                ("diagnose", "环境健康自检", "检查 Steam、GE-Proton、国服战网、_forever_、Decky 与手柄参数"),
                ("export_support", "一键导出远程排障日志包 (.tar.gz)", "自动脱敏汇总系统、诊断、插件与日志，便于远程定位问题"),
                ("remote_assist", "远程协助隧道（临时反向 SSH）", "一键连回中转服务器，结束即断零残留"),
                ("mirror", "切换 / 配置自定义镜像源", "自动测速，或接入自建 CDN / 反代加速地址与鉴权 Token"),
                ("self_update", "检查并一键更新工具箱本程序", "通过当前镜像源远程拉取最新版并自动刷新桌面快捷入口"),
                ("repair", "SteamOS 更新后一键修复", "重写快捷方式、重新绑定 Proton、恢复手柄模板与桌面图标"),
                ("decky_hint", "查看 Decky Loader 安装命令", "尚未装 Decky 插件商店时可查看官方一键命令"),
                ("uninstall", "干净卸载工具配置", "移除快捷方式与脚本（默认安全保留游戏本体与备份）"),
            ],
        )
        if not choice:
            break

        try:
            if choice == "phase1":
                run_phase1_prepare_battlenet(paths, state, ui)
                if ui.confirm("重启 Steam", "是否现在关闭 Steam（重新打开后即可看到国服战网快捷方式）？", default=False):
                    restart_steam_safely()
            elif choice == "phase2":
                run_phase2_setup_forever(paths, state, ui)
            elif choice == "update_addons":
                wow_dir = find_wow_forever_dir(paths, state)
                if not wow_dir:
                    ui.warn("未检测到游戏", "未找到 _forever_ 目录，请先运行阶段二指定游戏目录。")
                else:
                    mirrors = resolve_ordered_mirrors(paths, state, ui)
                    manifest = load_effective_manifest(paths, mirrors)
                    report = install_profile_addons(
                        wow_dir, state.profile_id, mirrors, paths.cache_dir, manifest=manifest, status_cb=ui.log
                    )
                    ui.info(
                        "插件更新完成",
                        f"已更新目录: {', '.join(report.installed_folders) or '无'}\n"
                        f"失败项: {len(report.failed_addons)}",
                    )
            elif choice == "decky_plugins":
                manifest = load_addons_manifest()
                d_choices: List[MenuChoice] = [
                    (pid, spec["name"], spec["repo"]) for pid, spec in manifest["decky_plugins"].items()
                ]
                picked_dp = ui.choose("选择要安装的 Decky 插件", "需已安装 Decky Loader（未装也会先帮你把 ZIP 下好）：", d_choices)
                if picked_dp:
                    mirrors = resolve_ordered_mirrors(paths, state, ui)
                    _, _, msg = install_decky_plugin(picked_dp, paths, mirrors)
                    ui.info("Decky 插件安装结果", msg)
            elif choice == "curseforge":
                ui.log("正在从 Overwolf 官方下载 CurseForge Linux AppImage...")
                appimage, desktop_file = install_curseforge_linux(paths)
                ui.info(
                    "CurseForge 安装完成",
                    f"AppImage 路径: {appimage}\n"
                    f"桌面快捷方式: {desktop_file or '未创建（无 ~/Desktop 目录）'}\n\n"
                    f"打开 CurseForge 后若未自动识别游戏，手动指向你的 World of Warcraft 主目录即可一键安装 DeckKit / OPie / DynamicCam 等插件。",
                )
            elif choice == "heybox":
                detected = find_heybox_exe(paths, state)
                target_exe = detected
                if target_exe and not ui.confirm(
                    "检测到已安装黑盒工坊",
                    f"已找到 {target_exe}，是否直接刷新快捷方式并补齐中文字体？（选“否”可重新选择安装包 .exe）",
                    default=True,
                ):
                    target_exe = None
                if not target_exe:
                    ui.info(
                        "准备黑盒工坊 Windows 安装包",
                        f"黑盒工坊无原生 Linux 版，请先在桌面浏览器访问官网下载 Windows 安装包（.exe）：\n"
                        f"{HEYBOX_DOWNLOAD_PAGE}\n\n"
                        f"接下来请选择你下载好的黑盒工坊 .exe 文件，本工具会自动将它挂载到与魔兽世界相同的 Proton 容器并补齐中文字体。",
                    )
                    target_exe = ui.pick_file("请选择黑盒工坊安装包或主程序 (.exe)", initial=paths.home / "Downloads", pattern="*.exe")
                if target_exe and target_exe.is_file():
                    protons = list_installed_ge_protons(paths)
                    proton_name = state.proton_name or (protons[0] if protons else "proton_experimental")
                    hb_appid, fonts = register_heybox_shortcut(
                        paths,
                        target_exe,
                        proton_name,
                        sgdb_api_key=state.extra.get("sgdb_api_key"),
                    )
                    state.extra["heybox_exe"] = str(target_exe)
                    state.extra["heybox_appid"] = hb_appid
                    save_state(paths, state)
                    ui.info(
                        "黑盒工坊挂载完成",
                        f"• Steam 快捷方式：「黑盒工坊 (国服魔兽插件)」（AppID: {hb_appid}）\n"
                        f"• 复用容器：{paths.prefix_dir}（与国服战网共享虚拟 C 盘）\n"
                        f"• 已补齐中文字体：{len(fonts)} 个\n\n"
                        f"重启 Steam 后运行该快捷方式即可安装/打开黑盒工坊，游戏路径直接选择 C:\\Program Files (x86)\\World of Warcraft。\n"
                        f"（若首次是挂载的安装包，安装完成后再点一次本菜单即可自动切换为主程序 heyboxwow.exe）",
                    )
            elif choice == "artwork":
                bnet_id = state.extra.get("bnet_appid")
                wowf_id = state.extra.get("wowf_appid")
                if not bnet_id and not wowf_id:
                    ui.warn("暂无快捷方式记录", "请先执行阶段一或阶段二（或运行一次“SteamOS 更新后一键修复”）后再设置封面。")
                else:
                    art_mode = ui.choose(
                        "选择封面来源",
                        "若已在环境变量设置 STEAMGRIDDB_API_KEY，选默认/在线即可自动拉取官方社区封面：",
                        [
                            ("auto", "自动（有 SteamGridDB Key 拉社区图，否则生成默认金蓝封面）", ""),
                            ("custom", "从本地文件夹导入自定义封面", "目录内放 capsule.png / wide.png / hero.png / logo.png"),
                        ],
                    )
                    custom_dir = ui.pick_directory("请选择包含自定义封面的文件夹") if art_mode == "custom" else None
                    if art_mode:
                        results = []
                        if bnet_id:
                            r = apply_shortcut_artwork(paths, int(bnet_id), theme="battlenet", sgdb_api_key=state.extra.get("sgdb_api_key"))
                            if r:
                                results.append(f"国服战网: {r.source} ({len(r.written_files)} 张)")
                        if wowf_id:
                            r = apply_shortcut_artwork(paths, int(wowf_id), theme="wow_forever", sgdb_api_key=state.extra.get("sgdb_api_key"), custom_dir=custom_dir)
                            if r:
                                results.append(f"魔兽世界：无限: {r.source} ({len(r.written_files)} 张)")
                        ui.info("封面已更新", "\n".join(results) + "\n\n重启 Steam 后在游戏模式即可看到新封面。")
            elif choice == "import_zip":
                wow_dir = find_wow_forever_dir(paths, state)
                if not wow_dir:
                    wow_dir = ui.pick_directory("请选择 _forever_ 目录", initial=paths.game_base_dir)
                if wow_dir:
                    zip_file = ui.pick_file("请选择要安装的魔兽插件 ZIP 压缩包", initial=paths.home / "Downloads")
                    if zip_file and zip_file.is_file():
                        folders = install_addon_zip(zip_file, wow_dir)
                        ui.info("导入成功", f"已安装至 {wow_dir / 'Interface' / 'AddOns'}：\n" + ", ".join(folders))
            elif choice == "switch_preset":
                wow_dir = find_wow_forever_dir(paths, state)
                if not wow_dir:
                    ui.warn("未检测到游戏", "未找到 _forever_ 目录。")
                else:
                    p = ui.choose(
                        "切换画质档位",
                        "请选择目标画质与帧率档位：",
                        [(k, label, "") for k, (label, _) in GRAPHICS_PRESETS.items()],
                    )
                    if p:
                        apply_graphics_preset(wow_dir, p)
                        state.graphics_preset = p
                        save_state(paths, state)
                        ui.info("切换成功", f"已应用 {GRAPHICS_PRESETS[p][0]} 至 Config.wtf。")
            elif choice == "backup":
                wow_dir = find_wow_forever_dir(paths, state)
                if not wow_dir:
                    ui.warn("未检测到游戏", "未找到 _forever_ 目录。")
                else:
                    arc = backup_wow_data(paths, wow_dir)
                    ui.info("备份完成", f"已打包保存至:\n{arc}")
            elif choice == "restore":
                wow_dir = find_wow_forever_dir(paths, state)
                backups = list_backups(paths)
                if not wow_dir or not backups:
                    ui.warn("无法还原", "未找到游戏目录或尚无可用备份文件。")
                else:
                    picked_name = ui.choose(
                        "选择备份文件",
                        "请选择要还原的备份包：",
                        [(str(b), b.name, f"{b.stat().st_size // 1024} KB") for b in backups],
                    )
                    if picked_name and ui.confirm("确认还原", f"将使用 {Path(picked_name).name} 覆盖还原 AddOns 与 WTF，是否继续？"):
                        restored = restore_wow_backup(Path(picked_name), wow_dir)
                        ui.info("还原成功", f"已恢复 {len(restored)} 个文件/目录。")
            elif choice == "diagnose":
                run_diagnostics_view(paths, state, ui)
            elif choice == "export_support":
                bundle = export_support_bundle(paths, state)
                append_log(paths, f"导出远程排障包: {bundle}")
                ui.info(
                    "远程排障日志包已生成",
                    f"文件路径:\n{bundle}\n\n"
                    f"已自动脱敏：不含战网/Steam 登录态、已隐藏 Token 与账号名。\n"
                    f"将该压缩包直接发给售后/技术支持即可快速定位问题。",
                )
            elif choice == "remote_assist":
                st = get_assist_status(paths)
                if st["active"]:
                    if ui.confirm(
                        "关闭远程协助隧道",
                        f"当前存在运行中的远程协助隧道 (PID={st['pid']}，端口 {st['remote_port']})。\n是否立即断开并清理临时密钥？",
                        default=True,
                    ):
                        res = stop_remote_assist(paths, remove_temp_key=True)
                        append_log(paths, f"菜单关闭远程协助隧道: stopped={res['stopped']}")
                        ui.info("已断开", res["message"])
                else:
                    relay_host = ui.prompt_text("发起临时远程协助", "请输入技术支持提供的中转服务器 IP 或域名")
                    if relay_host:
                        rport_str = ui.prompt_text("转发端口", "请输入本次分配的临时端口", default="10022") or "10022"
                        mport_str = ui.prompt_text("可选：加密镜像端口", "如需经由 SSH 隧道使用高速镜像请填 18080（留空跳过）", default="") or ""
                        temp_key = paths.config_dir / "temp_assist_key"
                        cfg = RemoteAssistConfig(
                            relay_host=relay_host,
                            remote_port=int(rport_str),
                            local_mirror_port=int(mport_str) if mport_str.isdigit() else None,
                            identity_file=temp_key if temp_key.is_file() else None,
                        )
                        sshd_tip = (
                            ""
                            if st["local_sshd"]["sshd_active"]
                            else f"\n\n提示：本机 sshd 尚未启动，请在 Konsole 先执行：\n{st['local_sshd']['start_hint']}"
                        )
                        if ui.confirm(
                            "确认开启临时远程协助",
                            f"将建立加密反向 SSH 隧道至 {cfg.relay_host}（仅绑定对方 127.0.0.1:{cfg.remote_port}）。\n"
                            f"绝不要把战网或 Steam 密码发给任何人，登录步骤请自己在掌机屏上完成。"
                            f"{sshd_tip}",
                            default=True,
                        ):
                            res = start_remote_assist(paths, cfg, background=True)
                            append_log(paths, f"菜单启动远程协助隧道: {cfg.relay_host}:{cfg.remote_port}")
                            ui.info(
                                "远程协助已开启",
                                f"PID: {res['pid']}\n"
                                f"请通知技术支持连接：\n{res['operator_hint']}\n\n"
                                f"安装完成后再次点击本菜单即可一键断开并清理。",
                            )
            elif choice == "mirror":
                mirrors, _, _ = load_effective_mirrors(paths)
                m_choices: List[MenuChoice] = [
                    ("auto", "自动测速择优（推荐）", "每次启动自动并发探测最快可用源"),
                    ("__add_custom__", "+ 新增/更新自定义加速镜像源（自建 CDN / 反代）", "填写镜像前缀、可选鉴权 Token 与远程清单 URL"),
                    ("__remove_custom__", "- 移除已保存的自定义镜像源 (custom)", "恢复仅使用内置公共加速源"),
                ] + [
                    (m.id, m.name, (m.github_prefix or "直连") + (" [已鉴权]" if m.auth_token else ""))
                    for m in mirrors
                ]
                picked_m = ui.choose("切换 / 配置国内镜像源", "当前设置: " + state.mirror_id, m_choices)
                if picked_m == "__add_custom__":
                    url = ui.prompt_text(
                        "配置专属国内高速镜像源",
                        "请输入镜像源前缀（例如 https://cdn.example.com/gh/）",
                        default="https://",
                    )
                    if url and url != "https://":
                        name = ui.prompt_text("镜像源名称", "给这个自定义源起个名字", default="自建加速源") or "自建加速源"
                        token = ui.prompt_text("可选：鉴权 Token", "若该加速源启用了 Token 校验请输入（无则留空）", hide_text=True) or ""
                        m_url = ui.prompt_text("可选：远程插件清单 URL", "若需热更新扩展插件清单请输入 addons.json 地址（无则留空）") or ""
                        saved = save_custom_mirror(
                            paths,
                            mirror_id="custom",
                            name=name,
                            github_prefix=url,
                            auth_token=token,
                            manifest_url=m_url,
                        )
                        state.mirror_id = saved.id
                        save_state(paths, state)
                        append_log(paths, f"配置专属镜像源: {saved.name} -> {saved.github_prefix}")
                        ui.info("专属镜像已启用", f"已保存并切换至：{saved.name}\n前缀：{saved.github_prefix}")
                elif picked_m == "__remove_custom__":
                    removed_ok = remove_custom_mirror(paths, "custom")
                    if state.mirror_id == "custom":
                        state.mirror_id = "auto"
                        save_state(paths, state)
                    ui.info("操作完成", "已移除专属镜像源并切回自动测速。" if removed_ok else "当前未保存专属镜像源。")
                elif picked_m:
                    state.mirror_id = picked_m
                    save_state(paths, state)
                    ui.info("已保存", f"下载镜像已切换为: {picked_m}")
            elif choice == "self_update":
                mirrors = resolve_ordered_mirrors(paths, state, ui)
                ui.log("正在检查远端最新版本...")
                info = check_remote_version(mirrors)
                if not is_newer_version(info.version, __version__):
                    ui.info("已是最新版本", f"当前版本 v{__version__} 已是最新（远端 v{info.version}）。")
                else:
                    notes_line = f"\n更新说明：{info.notes}" if info.notes else ""
                    if ui.confirm(
                        "发现工具箱新版本",
                        f"当前版本：v{__version__}\n最新版本：v{info.version}{notes_line}\n\n"
                        f"更新过程自动保留所有配置、镜像源与游戏数据，是否立即更新？",
                        default=True,
                    ):
                        res = perform_self_update(paths, mirrors, remote_info=info)
                        append_log(paths, f"工具箱自更新完成: v{__version__} -> v{info.version}")
                        ui.info("工具箱更新完成", res["message"])
                        break
            elif choice == "repair":
                ensure_desktop_shortcuts(paths)
                bnet_exe = find_battlenet_exe(paths, state)
                protons = list_installed_ge_protons(paths)
                proton_name = state.proton_name or (protons[0] if protons else "proton_experimental")
                if not bnet_exe:
                    ui.warn("未找到战网", "未检测到 Battle.net.exe，建议先执行阶段一。")
                else:
                    b_id = register_battlenet_shortcut(paths, bnet_exe, proton_name)
                    w_id, _ = register_direct_launch_shortcut(paths, bnet_exe, proton_name)
                    apply_shortcut_artwork(paths, b_id, theme="battlenet", sgdb_api_key=state.extra.get("sgdb_api_key"))
                    apply_shortcut_artwork(paths, w_id, theme="wow_forever", sgdb_api_key=state.extra.get("sgdb_api_key"))
                    install_controller_template(paths)
                    state.extra["bnet_appid"] = b_id
                    state.extra["wowf_appid"] = w_id
                    save_state(paths, state)
                    ui.info("修复完成", f"已重新写入国服战网、无限直进快捷方式（绑定 {proton_name}）、游戏库封面及手柄模板，重启 Steam 即可生效。")
            elif choice == "decky_hint":
                ui.info(
                    "Decky Loader 安装说明",
                    f"Decky Loader 需要系统 sudo 密码（SteamOS 默认需先用 passwd 设置密码）。\n"
                    f"请在桌面模式 Konsole 终端中运行官方安装命令：\n\n{DECKY_INSTALL_CMD}\n\n"
                    f"装好后再回到本工具箱运行阶段二，即可自动安装 WoWDeck-Input 中文语音输入插件。",
                )
            elif choice == "uninstall":
                if ui.confirm("确认卸载", "仅移除本工具创建的快捷方式、手柄模板和缓存（不会删除游戏本体和备份），是否继续？", default=False):
                    removed = uninstall_toolbox(paths, remove_prefix_and_game=False)
                    ui.info("卸载完成", "\n".join(removed) if removed else "未发现需要清理的项目。")
        except Exception as exc:
            append_log(paths, f"菜单操作 [{choice}] 出错: {exc}", level="ERROR")
            ui.error("执行出错", str(exc))
