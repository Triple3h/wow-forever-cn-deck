"""命令行与双模向导统一入口。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List, Optional

from wowdeck_cn import __version__
from wowdeck_cn.addons import install_addon_zip, install_profile_addons, load_addons_manifest
from wowdeck_cn.artwork import apply_shortcut_artwork
from wowdeck_cn.curseforge import install_curseforge_linux
from wowdeck_cn.decky import install_decky_plugin
from wowdeck_cn.env import build_deck_paths, has_desktop_session, load_state, save_state
from wowdeck_cn.discovery import MODES, choose_environment, mode_paths, scan, target_game
from wowdeck_cn.mirrors import remove_custom_mirror, save_custom_mirror
from wowdeck_cn.remote_assist import (
    RemoteAssistConfig,
    get_assist_status,
    start_remote_assist,
    stop_remote_assist,
)
from wowdeck_cn.support import append_log, export_support_bundle
from wowdeck_cn.updater import check_remote_version, ensure_desktop_shortcuts, is_newer_version, perform_self_update
from wowdeck_cn.maintenance import backup_wow_data, restore_wow_backup, uninstall_toolbox
from wowdeck_cn.ui import create_ui
from wowdeck_cn.webui import WindowUnavailable, run_web_ui
from wowdeck_cn.workflows import (
    artwork_ids,
    load_effective_manifest,
    mount_heybox,
    resolve_ordered_mirrors,
    run_diagnostics_view,
    run_interactive_main,
    run_phase1_prepare_battlenet,
    run_phase2_setup_forever,
    save_environment,
    sync_steam_artwork,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="wowdeck-cn",
        description="Steam Deck《魔兽世界：无限》（国服）一条龙自动安装、插件与布局工具箱",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--ui",
        choices=("auto", "web", "zenity", "tui"),
        default="auto",
        help="交互模式：auto（桌面优先系统内嵌窗口，SSH/终端回退 TUI）、web、zenity 或 tui",
    )
    parser.add_argument("--web-port", type=int, default=0, help="指定本地 Web 启动器端口（默认 0 自动分配空闲端口）")
    parser.add_argument("--no-browser", action="store_true", help="启动 Web 服务但不自动弹出窗口（便于调试或手动访问）")
    parser.add_argument("--keep-alive", action="store_true", help="关闭窗口后保持本地 Web 服务运行不自动退出")
    parser.add_argument("--steam-root", type=Path, default=None, help="自定义 Steam 根目录（可选）")
    parser.add_argument("--game-base", type=Path, default=None, help="自定义固定容器根目录（默认 ~/Games/WoWForeverCN）")
    parser.add_argument("--mirror", default=None, help="指定镜像源 ID（auto / direct / ghfast / ghproxy_net / gh_llkk）")
    parser.add_argument("--dry-run", action="store_true", help="仅预演将执行的操作，不改动文件")
    parser.add_argument("--use-latest", action="store_true", help="跳过固化版本锁定，动态查询 GitHub 上游最新版")

    sub = parser.add_subparsers(dest="command")

    env = sub.add_parser("environment", help="只读检测，指定 --mode 时保存选择并补齐已有入口封面")
    env.add_argument("--mode", choices=tuple(MODES))
    env.add_argument("--bnet", type=Path)
    env.add_argument("--wow-dir", type=Path)
    env.add_argument("--heybox", type=Path)
    sub.add_parser("diagnose", help="运行环境健康诊断")
    sub.add_parser("versions", help="查看所有内置固化组件与外部插件的锁定版本")
    p1 = sub.add_parser("phase1", help="阶段一：安装 GE-Proton、下载国服战网并写入 Steam 快捷方式")
    p1.add_argument("--sgdb-key", default=None, help="可选：SteamGridDB API Key（用于拉取官方社区封面）")

    p2 = sub.add_parser("phase2", help="阶段二：安装插件、写入画质/手柄布局、生成直进快捷方式")
    p2.add_argument("--overwrite", action="store_true", help="备份后替换已有同名插件并应用画质、账号配置")
    p2.add_argument("--profile", choices=("deckui_lite", "consoleport_pro", "native_clean"), default=None)
    p2.add_argument("--preset", choices=("balanced", "battery", "performance"), default=None)
    p2.add_argument("--wow-dir", type=Path, default=None, help="显式指定 _forever_ 目录")
    p2.add_argument("--skip-decky-input", action="store_true", help="跳过 WoWDeck-Input 中文输入插件")
    p2.add_argument("--decky-manager", choices=("frostdeck", "wowdeck", "skip"), default="skip", help="可选安装游戏模式插件管理器")
    p2.add_argument("--sgdb-key", default=None, help="可选：SteamGridDB API Key")

    dp = sub.add_parser("install-decky", help="安装单个 Decky 插件（wowdeck_input / frostdeck / wowdeck）")
    dp.add_argument("plugin_id", choices=("wowdeck_input", "frostdeck", "wowdeck"))

    sub.add_parser("install-curseforge", help="一键下载并安装 CurseForge Linux AppImage")

    hb = sub.add_parser("mount-heybox", help="将黑盒工坊挂载到同一 Proton 容器并补齐中文字体")
    hb.add_argument("--exe", type=Path, default=None, help="黑盒工坊安装包或 heyboxwow.exe 路径（省略则自动探测已安装程序）")

    sup = sub.add_parser("export-support", help="一键导出自动脱敏的远程排障日志包 (.tar.gz)")
    sup.add_argument("--out-dir", type=Path, default=None, help="自定义导出目录（默认桌面或 backups 目录）")

    sm = sub.add_parser("set-mirror", help="配置或移除自定义加速镜像源（支持 Token 鉴权与远程清单）")
    sm.add_argument("--url", default=None, help="自定义镜像前缀（如 https://cdn.example.com/gh/）")
    sm.add_argument("--name", default="自建加速源", help="自定义显示名称")
    sm.add_argument("--id", dest="mirror_id", default="custom", help="镜像 ID（默认 custom）")
    sm.add_argument("--token", default="", help="可选鉴权 Token")
    sm.add_argument("--auth-header", default="Authorization", help="鉴权请求头名称（默认 Authorization）")
    sm.add_argument("--auth-scheme", default="Bearer", help="鉴权前缀（默认 Bearer，可设为空串）")
    sm.add_argument("--manifest-url", default="", help="可选远程 addons.json 热更新清单 URL")
    sm.add_argument("--remove", action="store_true", help="移除指定 --id 的专属镜像并切回 auto")

    ra = sub.add_parser("remote-assist", help="发起/查看/关闭临时加密反向 SSH 远程协助隧道")
    ra_sub = ra.add_subparsers(dest="assist_action", required=True)
    ra_start = ra_sub.add_parser("start", help="启动反向 SSH 隧道（仅绑定中转机 127.0.0.1，零公网裸露）")
    ra_start.add_argument("--relay-host", required=True, help="中转服务器公网 IP 或域名")
    ra_start.add_argument("--relay-ssh-port", type=int, default=22, help="中转服务器 SSH 端口（默认 22）")
    ra_start.add_argument("--relay-user", default="wowassist", help="中转服务器受限账户名（默认 wowassist）")
    ra_start.add_argument("--remote-port", type=int, default=10022, help="中转服务器回环转发端口（默认 10022）")
    ra_start.add_argument("--local-ssh-port", type=int, default=22, help="本机 Steam Deck SSH 端口（默认 22）")
    ra_start.add_argument("--mirror-port", type=int, default=None, help="可选：把中转机内网镜像网关加密转发到本地指定端口（如 18080）")
    ra_start.add_argument("--remote-mirror-port", type=int, default=18080, help="中转机内网镜像网关端口（默认 18080）")
    ra_start.add_argument("--identity", type=Path, default=None, help="可选：一次性临时私钥路径")
    ra_start.add_argument("--background", action="store_true", help="后台运行并记录 PID，便于后续执行 stop")
    ra_sub.add_parser("status", help="查看当前远程协助隧道与本机 sshd 状态")
    ra_stop = ra_sub.add_parser("stop", help="关闭后台远程协助隧道并清理状态")
    ra_stop.add_argument("--remove-temp-key", action="store_true", help="同时删除 config 目录中的 temp_assist_key 临时密钥")

    art = sub.add_parser("apply-artwork", help="为 Steam 库快捷方式写入封面/横幅（SteamGridDB / 本地目录 / 默认）")
    art.add_argument("--appid", type=int, default=None, help="指定快捷方式 AppID（默认读取已记录的无限直进 AppID）")
    art.add_argument("--theme", choices=("wow_forever", "battlenet"))
    art.add_argument("--sgdb-key", default=None, help="SteamGridDB API Key")
    art.add_argument("--artwork-dir", type=Path, default=None, help="本地自定义封面目录")

    up = sub.add_parser("update-addons", help="更新当前套餐插件")
    up.add_argument("--profile", choices=("deckui_lite", "consoleport_pro", "native_clean"), default=None)
    up.add_argument("--wow-dir", type=Path, default=None)

    imp = sub.add_parser("import-zip", help="从本地 ZIP 导入魔兽插件")
    imp.add_argument("zip_path", type=Path)
    imp.add_argument("--wow-dir", type=Path, default=None)

    bk = sub.add_parser("backup", help="备份 AddOns 与 WTF")
    bk.add_argument("--wow-dir", type=Path, default=None)

    rs = sub.add_parser("restore", help="从备份 tar.gz 还原 AddOns 与 WTF")
    rs.add_argument("archive", type=Path)
    rs.add_argument("--wow-dir", type=Path, default=None)

    un = sub.add_parser("uninstall", help="清理快捷方式、模板与缓存")
    un.add_argument("--remove-prefix", action="store_true", help="同时删除 Proton 容器及其中游戏文件（高危）")

    su = sub.add_parser("self-update", help="远程检查并一键更新工具箱本程序（自动保留所有配置与游戏数据）")
    su.add_argument("--check-only", action="store_true", help="仅检查是否有新版本，不执行替换")
    su.add_argument("--force", action="store_true", help="强制覆盖更新（即使版本号相同或位于开发目录）")
    su.add_argument("--repo", default=None, help="自定义更新源 GitHub 仓库（默认 Triple3h/wow-forever-cn-deck）")
    su.add_argument("--branch", default=None, help="自定义分支（默认 main）")
    su.add_argument(
        "--ensure-desktop", "--refresh-desktop", action="store_true",
        help="只补齐缺失的桌面与开始菜单入口，保留已有文件",
    )

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    paths = build_deck_paths(steam_root=args.steam_root, game_base_dir=args.game_base)
    state = load_state(paths)
    if args.mirror:
        state.mirror_id = args.mirror
        if not args.dry_run and args.command != "environment":
            save_state(paths, state)

    if args.command is None and not args.dry_run and sys.platform != "darwin":
        sync_steam_artwork(paths, state, print)

    if args.command is None and (args.ui == "web" or (args.ui == "auto" and has_desktop_session())):
        try:
            return run_web_ui(
                paths,
                port=args.web_port,
                open_window=not args.no_browser,
                keep_alive=args.keep_alive,
                dry_run=args.dry_run,
            )
        except WindowUnavailable as exc:
            append_log(paths, str(exc), level="WARN")
            print(f"[wowdeck-cn] {exc}", file=sys.stderr)
            if args.ui == "web":
                return 1
            # 自动模式继续使用现有 Zenity / 终端向导，绝不调用外部浏览器。

    # 非交互子命令默认使用 TUI 输出更清晰，除非用户显式指定 --ui zenity
    effective_ui_mode = args.ui if (args.command is None or args.ui not in ("auto", "web")) else "tui"
    ui = create_ui(effective_ui_mode)

    try:
        if args.dry_run and args.command in ("update-addons", "import-zip", "backup", "restore", "uninstall"):
            target = mode_paths(paths, state).prefix_dir if args.command == "uninstall" else target_game(paths, state, args.wow_dir)
            ui.info("预演", f"{args.command} · {target}，未执行写入。")
            return 0
        if args.command is None:
            run_interactive_main(paths, state, ui)
        elif args.command == "environment":
            if args.mode:
                state = choose_environment(paths, state, args.mode, bnet=args.bnet, wow=args.wow_dir, heybox=args.heybox)
                if not args.dry_run:
                    save_environment(paths, state, ui)
            elif args.bnet or args.wow_dir or args.heybox:
                raise ValueError("指定路径时请同时指定 --mode reuse 或 addons")
            inventory = scan(paths, state)
            lines = [f"{label}：{'、'.join(map(str, items)) or '未发现'}" for label, items in
                     (("战网", inventory.bnet), ("无限", inventory.wow), ("黑盒工坊", inventory.heybox),
                      ("其他版本（只读）", inventory.other), ("Steam 入口", inventory.shortcuts))]
            ui.info(MODES[state.extra.get("environment_mode", "reuse")], "\n".join(lines))
        elif args.command == "diagnose":
            run_diagnostics_view(paths, state, ui)
        elif args.command == "versions":
            m = load_addons_manifest()
            lines = [f"工具箱版本: v{__version__}（清单固化日期: {m.get('pinned_at', '未知')}）", ""]
            pg = m["proton_ge"]
            lines.append(f"[兼容层] GE-Proton: {pg.get('pinned_version', 'latest')} ({pg['repo']})")
            lines.append("\n[游戏内插件]")
            for aid, spec in m["addons"].items():
                if spec.get("pinned_version"):
                    lines.append(f"  • {aid}: {spec['pinned_version']} ({spec['repo']})")
            lines.append("\n[Decky 插件]")
            for pid, spec in m["decky_plugins"].items():
                lines.append(f"  • {pid}: {spec.get('pinned_version', 'latest')} ({spec['repo']})")
            ui.info("内置固化依赖版本清单", "\n".join(lines))
        elif args.command == "phase1":
            run_phase1_prepare_battlenet(
                paths,
                state,
                ui,
                sgdb_api_key=args.sgdb_key,
                use_latest=args.use_latest,
                dry_run=args.dry_run,
            )
        elif args.command == "phase2":
            run_phase2_setup_forever(
                paths,
                state,
                ui,
                profile_id=args.profile or state.profile_id,
                graphics_preset=args.preset or state.graphics_preset,
                wow_dir_override=args.wow_dir,
                overwrite=args.overwrite,
                install_decky_input=not args.skip_decky_input,
                decky_manager_id=args.decky_manager,
                sgdb_api_key=args.sgdb_key,
                use_latest=args.use_latest,
                dry_run=args.dry_run,
            )
        elif args.command == "install-decky":
            mirrors = resolve_ordered_mirrors(paths, state, ui)
            manifest = load_effective_manifest(paths, mirrors)
            _, _, msg = install_decky_plugin(
                args.plugin_id,
                paths,
                mirrors,
                manifest=manifest,
                use_latest=args.use_latest,
            )
            ui.info("Decky 插件安装完成", msg)
        elif args.command == "install-curseforge":
            appimage, desktop_file = install_curseforge_linux(paths)
            ui.info("CurseForge 安装完成", f"AppImage: {appimage}\n桌面图标: {desktop_file or '未创建'}")
        elif args.command == "mount-heybox":
            mount_heybox(paths, state, ui, args.exe, dry_run=args.dry_run)
        elif args.command == "export-support":
            bundle = export_support_bundle(paths, state, output_dir=args.out_dir)
            ui.info("远程排障日志包已导出", str(bundle))
        elif args.command == "set-mirror":
            if args.remove:
                ok = remove_custom_mirror(paths, args.mirror_id)
                if state.mirror_id == args.mirror_id:
                    state.mirror_id = "auto"
                    save_state(paths, state)
                ui.info("镜像已移除", f"{args.mirror_id} 已删除" if ok else f"未找到 {args.mirror_id}")
            else:
                if not args.url:
                    ui.error("缺少参数", "请提供 --url <专属镜像前缀>，或使用 --remove 移除镜像。")
                    return 1
                saved = save_custom_mirror(
                    paths,
                    mirror_id=args.mirror_id,
                    name=args.name,
                    github_prefix=args.url,
                    auth_token=args.token,
                    auth_header=args.auth_header,
                    auth_scheme=args.auth_scheme,
                    manifest_url=args.manifest_url,
                )
                state.mirror_id = saved.id
                save_state(paths, state)
                ui.info("专属镜像已启用", f"{saved.name} ({saved.id}) -> {saved.github_prefix}")
        elif args.command == "remote-assist":
            if args.assist_action == "start":
                cfg = RemoteAssistConfig(
                    relay_host=args.relay_host,
                    relay_ssh_port=args.relay_ssh_port,
                    relay_user=args.relay_user,
                    remote_port=args.remote_port,
                    local_ssh_port=args.local_ssh_port,
                    local_mirror_port=args.mirror_port,
                    remote_mirror_port=args.remote_mirror_port,
                    identity_file=args.identity,
                )
                res = start_remote_assist(paths, cfg, background=args.background)
                append_log(paths, f"启动远程协助隧道: {cfg.relay_host}:{cfg.remote_port} (bg={args.background})")
                if args.background:
                    ui.info(
                        "远程协助隧道已在后台启动",
                        f"PID: {res['pid']}\n"
                        f"技术支持连接命令:\n{res['operator_hint']}\n\n"
                        f"交付结束后请执行: python3 wowdeck-cn.py remote-assist stop --remove-temp-key",
                    )
            elif args.assist_action == "status":
                st = get_assist_status(paths)
                sshd_msg = "运行中" if st["local_sshd"]["sshd_active"] else "未启动"
                if st["active"]:
                    ui.info(
                        "远程协助隧道状态",
                        f"状态: 运行中 (PID={st['pid']})\n"
                        f"中转: {st['relay_host']} -> 127.0.0.1:{st['remote_port']}\n"
                        f"本机 sshd: {sshd_msg}",
                    )
                else:
                    ui.info(
                        "远程协助隧道状态",
                        f"状态: 未启动\n本机 sshd: {sshd_msg}\n"
                        f"如需开启本机 SSH: {st['local_sshd']['start_hint']}",
                    )
            elif args.assist_action == "stop":
                res = stop_remote_assist(paths, remove_temp_key=args.remove_temp_key)
                append_log(paths, f"关闭远程协助隧道: stopped={res['stopped']}")
                ui.info("远程协助已停止", res["message"])
        elif args.command == "apply-artwork":
            bnet_id, wowf_id = artwork_ids(paths, state) if not args.appid else (None, None)
            theme = args.theme or ("wow_forever" if args.appid or wowf_id else "battlenet")
            target_id = args.appid or (wowf_id if theme == "wow_forever" else bnet_id)
            if args.dry_run:
                ui.info("封面预演", f"目标 AppID：{target_id or '未找到'}，未执行写入。")
                return 0
            if not target_id:
                ui.error("缺少 AppID", "请传入 --appid 或先执行阶段一/阶段二生成快捷方式。")
                return 1
            res = apply_shortcut_artwork(
                paths,
                int(target_id),
                theme=theme,
                sgdb_api_key=args.sgdb_key or state.extra.get("sgdb_api_key"),
                custom_dir=args.artwork_dir,
            )
            ui.info("封面已写入", f"来源: {res.source if res else '无'}，文件数: {len(res.written_files) if res else 0}")
        elif args.command == "update-addons":
            wow_dir = target_game(paths, state, args.wow_dir)
            mirrors = resolve_ordered_mirrors(paths, state, ui)
            manifest = load_effective_manifest(paths, mirrors)
            backup_wow_data(paths, wow_dir)
            report = install_profile_addons(
                wow_dir,
                args.profile or state.profile_id,
                mirrors,
                paths.cache_dir,
                manifest=manifest,
                use_latest=args.use_latest,
                status_cb=ui.log,
            )
            ui.info("更新完成", f"已安装: {', '.join(report.installed_folders)}")
        elif args.command == "import-zip":
            wow_dir = target_game(paths, state, args.wow_dir)
            backup_wow_data(paths, wow_dir)
            folders = install_addon_zip(args.zip_path, wow_dir)
            ui.info("导入完成", f"已安装: {', '.join(folders)}")
        elif args.command == "backup":
            wow_dir = target_game(paths, state, args.wow_dir)
            arc = backup_wow_data(paths, wow_dir)
            ui.info("备份完成", str(arc))
        elif args.command == "restore":
            wow_dir = target_game(paths, state, args.wow_dir)
            restored = restore_wow_backup(args.archive, wow_dir)
            ui.info("还原完成", f"共恢复 {len(restored)} 项")
        elif args.command == "uninstall":
            removed = uninstall_toolbox(mode_paths(paths, state), remove_prefix_and_game=args.remove_prefix)
            ui.info("卸载完成", "\n".join(removed) if removed else "无需清理")
        elif args.command == "self-update":
            if args.ensure_desktop:
                if args.dry_run:
                    ui.info("快捷入口预演", "只补齐缺失的桌面和开始菜单入口，预演未写入文件。")
                    return 0
                written = ensure_desktop_shortcuts(paths)
                ui.info("快捷入口检查完成", "\n".join(str(p) for p in written) or "没有缺失的入口，已有文件保持不变。")
                return 0
            mirrors = resolve_ordered_mirrors(paths, state, ui)
            if args.check_only:
                info = check_remote_version(mirrors, repo=args.repo, branch=args.branch)
                newer = is_newer_version(info.version, __version__)
                status_text = f"发现新版本 v{info.version}！" if newer else "当前已是最新版本。"
                ui.info("版本检查", f"本地: v{__version__} | 远端: v{info.version}\n{status_text}\n{info.notes}")
            else:
                res = perform_self_update(
                    paths,
                    mirrors,
                    repo=args.repo,
                    branch=args.branch,
                    force=args.force,
                )
                ui.info("工具箱更新", res["message"])
        return 0
    except Exception as exc:
        if not args.dry_run and args.command != "environment":
            append_log(paths, f"CLI 命令 [{args.command}] 失败: {exc}", level="ERROR")
        ui.error("执行失败", str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
