# wow-forever-cn-deck

> 专为 **Steam Deck（SteamOS / Bazzite）×《魔兽世界：无限》（World of Warcraft: Forever）国服** 打造的一条龙自动安装、手柄 UI 布局与维护工具箱。

本项目采用 **零第三方依赖（SteamOS 原生 Python 3 + Bash）** 架构，不改动 SteamOS 只读根分区，提供国内 GitHub 镜像自动测速、防覆盖安全备份与三模中文界面（桌面模式默认弹出**魔兽世界风独立桌面启动器**，支持 macOS 本地预览，SSH / 终端自动切换中文交互菜单，亦保留 `--ui zenity` 向导）。

---

## 核心特性

* **一条龙两段式向导（开机即玩）**
  * **阶段一**：自动装好 GE-Proton、下载国服战网、创建固定容器路径（`~/Games/WoWForeverCN/pfx`，告别随机 `compatdata` 找不到目录）、写入 Steam 快捷方式并自动注入 `--setregion=CN` 国服区域参数与游戏库封面。
  * **阶段二**：自动定位 `_forever_` 客户端目录，一键安装所选手柄插件套餐、幂等写入 Steam Deck 1280×800 画质与手柄 CVar 预设、生成「**魔兽世界：无限 (国服直进)**」冷启动延迟拉起 `WoWF` 快捷方式、自动写入 Steam 游戏库封面（支持 SteamGridDB API / 本地自定义图 / 零依赖开箱封面）、写入预调手柄模板，并可一键装齐 `WoWDeck-Input`（中文输入与背键语音转文字）以及 `FrostDeck` / `WoWDeck`（游戏模式侧边栏插件管理）。
* **CurseForge & 黑盒工坊双支持**
  * 一键下载并配置 Overwolf 官方 **CurseForge Linux AppImage**（`~/Applications/CurseForge.AppImage` + 桌面图标），方便安装 `DeckUIForever`、`DeckKit`、`DeckSuite Classic` 等成品组合。
  * 支持将 **黑盒工坊（Windows 版 `.exe`）** 一键挂载到与魔兽世界**完全相同的固定 Proton 容器**（免去 Protontricks 折腾），并自动向容器 `windows/Fonts/` 复制系统中文字体，彻底解决中文界面显示豆腐块问题。
* **三套手柄 UI 套餐任选**
  1. **DeckUIForever 轻量开箱套装**（默认推荐）：`DeckUIForever` + `DeckForeverAddon`，类 FF14 紧凑手柄 UI，进游戏输 `/df` 即可微调。
  2. **ConsolePort 经典深度手柄套装**：`ConsolePort` + `DeckForeverAddon`，并支持本地 ZIP 一键导入 `OPie` / `DynamicCam` / `Dialogue UI` 或国内整合包。
  3. **原生手柄纯净优化套装**：保留官方原生手柄界面，仅写入最佳画质预设与 `GamePadEnable` / 软目标交互参数。
* **运维自救箱 & 远程排障**
  * 环境健康自检、一键更新插件、一键切换 30/45/60 FPS 画质档位、AddOns & WTF 全量打包备份/还原、SteamOS 更新后快捷方式一键修复、干净卸载（默认绝不删游戏本体与备份）。
  * **一键导出远程排障日志包（`.tar.gz`）**：自动打包系统信息、磁盘空间、自检结果、已装插件与运行日志，并**自动脱敏隐藏 Token / API Key / 战网账号名**（绝不打包登录态），便于远程协助快速定位问题。
  * **可插拔自定义镜像源**：除内置公共加速源外，支持在菜单、CLI 或环境变量接入自建 CDN / 反代加速前缀、可选鉴权 Token 与远程插件清单覆盖。

---

## 快速开始（Steam Deck 桌面模式）

### 方式一：一行命令安装并启动（推荐）

在 Steam Deck 桌面模式打开 **Konsole** 执行：

```bash
curl -fsSL https://ghfast.top/https://raw.githubusercontent.com/Triple3h/wow-forever-cn-deck/main/install.sh | WOWDECK_REPO=Triple3h/wow-forever-cn-deck bash
```

运行后会自动在 **桌面** 与 **SteamOS 开始菜单** 生成 **「魔兽世界：无限（国服）工具箱」** 快捷图标；之后直接双击打开即可使用，并在主菜单里一键远程更新工具箱本身，无需再次敲安装命令。

### 方式二：本地克隆直接运行

```bash
git clone https://github.com/Triple3h/wow-forever-cn-deck.git
cd wow-forever-cn-deck
bash install.sh
```

> 仅需终端模式（例如通过 SSH 连上 Steam Deck 远程折腾），或显式指定桌面启动器 / Zenity 向导：
> ```bash
> python3 wowdeck-cn.py --ui web     # 魔兽世界风独立桌面启动器（SteamOS / macOS 通用）
> python3 wowdeck-cn.py --ui tui     # 纯终端中文交互菜单
> python3 wowdeck-cn.py --ui zenity  # 经典 GTK 弹窗向导
> ```

---

## 两段式使用流程

1. **运行【阶段一】**：脚本自动装好 GE-Proton、下载国服战网并在 Steam 库添加 **「国服战网 (Battle.net CN)」**。
2. **重启 Steam，手动登录与下载游戏**：打开 **「国服战网 (Battle.net CN)」** 登录国服账号，选中 **《魔兽世界》：“无限”** 点击安装。
3. **运行【阶段二】**：下载完成后重新打开工具箱执行阶段二，选择心仪的手柄 UI 套餐与画质档位。
4. **切回游戏模式开玩**：
   * 直接点击 Steam 库里的 **「魔兽世界：无限 (国服直进)」** 自动拉起 `WoWF`。
   * 在 Steam 控制器设置中选择已自动安装的本地模板 **「魔兽世界：无限 国服 Steam Deck 开箱布局」**（右触控板鼠标，L4=Tab，L5=地图，R4=F7 语音输入，R5=背包）。

---

## 常用命令行子命令（进阶玩家）

```bash
# 环境健康自检
python3 wowdeck-cn.py diagnose

# 仅预演阶段二（不修改任何文件）
python3 wowdeck-cn.py --dry-run phase2 --profile deckui_lite --preset balanced --wow-dir /path/to/_forever_

# 安装游戏模式 Decky 插件（中文语音输入 / FrostDeck / WoWDeck）
python3 wowdeck-cn.py install-decky wowdeck_input
python3 wowdeck-cn.py install-decky frostdeck

# 一键安装 CurseForge Linux 客户端 (AppImage)
python3 wowdeck-cn.py install-curseforge

# 将黑盒工坊挂载到与魔兽相同的 Proton 容器，并自动补齐中文字体防方块
python3 wowdeck-cn.py mount-heybox --exe ~/Downloads/HeyboxWowSetup.exe

# 配置 Steam 游戏库封面（传入 --sgdb-key 自动拉 SteamGridDB，不传则生成零依赖开箱封面）
python3 wowdeck-cn.py apply-artwork --sgdb-key <你的SteamGridDB_Key>

# 导入任意本地插件 ZIP（自动识别多层嵌套 .toc）
python3 wowdeck-cn.py import-zip ~/Downloads/OPie.zip

# 查看内置固化的所有外部依赖/插件锁定版本（如需追新可全局加 --use-latest）
python3 wowdeck-cn.py versions

# 检查并一键远程更新工具箱本程序（自动走当前加速镜像并保留配置）
python3 wowdeck-cn.py self-update
python3 wowdeck-cn.py self-update --check-only

# 一键导出自动脱敏的远程排障日志包（发给远程技术支持排障）
python3 wowdeck-cn.py export-support

# 发起/查看/关闭临时加密反向 SSH 远程协助隧道
python3 wowdeck-cn.py remote-assist start --relay-host <中转服务器IP> --remote-port 10022 --mirror-port 18080 --background
python3 wowdeck-cn.py remote-assist status
python3 wowdeck-cn.py remote-assist stop --remove-temp-key

# 接入自定义加速镜像源（支持可选 Token 与远程插件清单覆盖）
python3 wowdeck-cn.py set-mirror \
  --url https://cdn.yourdomain.com/gh/ \
  --name "自建加速源" \
  --token "<你的Token>" \
  --manifest-url https://cdn.yourdomain.com/manifests/addons.json

# 或通过环境变量临时启用专属加速源（适合一行 curl 交付）
WOWDECK_MIRROR_URL="https://cdn.yourdomain.com/gh/" WOWDECK_MIRROR_TOKEN="<Token>" python3 wowdeck-cn.py phase2

# 一键备份 / 还原 AddOns 与 WTF
python3 wowdeck-cn.py backup
python3 wowdeck-cn.py restore ~/Games/WoWForeverCN/backups/wow-forever-backup-xxxx.tar.gz
```

---

## 项目结构

```text
├── install.sh                    # 一行安装与桌面图标生成脚本
├── wowdeck-cn.py                 # 零依赖主启动脚本
├── manifests/
│   ├── addons.json               # 插件源、三大套餐与战网国服参数清单
│   └── mirrors.json              # 国内 GitHub 加速源与并发测速配置
├── presets/
│   ├── config_wtf/               # 30fps / 45fps / 60fps Steam Deck CVar 预设
│   ├── launcher/                 # 冷启动延迟拉起 WoWF 的批处理包装模板
│   ├── saved_vars/               # 账号级默认 CVar 与首次进游戏提示
│   └── steam_input/              # 预调好的 Steam Deck 手柄 .vdf 模板
├── src/wowdeck_cn/               # 核心模块（vdf/net/steam/addons/presets/decky/ui/workflows）
└── tests/                        # 覆盖 VDF 编解码、WTF 合并、ZIP 解压与端到端流程的单元测试
```

---

## 致谢与上游开源项目

本项目整合与致敬了以下优秀开源项目（均按其各自开源协议使用）：

* [eliog/DeckForever](https://github.com/eliog/DeckForever) & [eliog/DeckForeverAddon](https://github.com/eliog/DeckForeverAddon)
* [mariojankovic/wow-forever-deck](https://github.com/mariojankovic/wow-forever-deck)
* [JonasAudren/DeckUIForever](https://github.com/JonasAudren/DeckUIForever)
* [seblindfors/ConsolePort](https://github.com/seblindfors/ConsolePort)
* [iCodyYang/WoWDeck-Input](https://github.com/iCodyYang/WoWDeck-Input)
* [cconroy11/FrostDeck](https://github.com/cconroy11/FrostDeck) & [sigboe/wowdeck](https://github.com/sigboe/wowdeck)
* [GloriousEggroll/proton-ge-custom](https://github.com/GloriousEggroll/proton-ge-custom)

## License

[MIT](./LICENSE)
