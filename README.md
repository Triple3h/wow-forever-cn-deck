# wow-forever-cn-deck

[更新日志](CHANGELOG.md) · [版本维护](#版本维护)

> 专为 **Steam Deck（SteamOS / Bazzite）×《魔兽世界：无限》（World of Warcraft: Forever）国服** 打造的一条龙自动安装、手柄 UI 布局与维护工具箱。

工具箱使用系统自带的 Python 3、Bash 和桌面组件，无需安装第三方 Python 包，也不改动 SteamOS 只读根分区。双击桌面图标即可打开**魔兽世界风格的独立窗口**，无需安装或启动浏览器。

---

## 核心特性

* **一条龙两段式向导（开机即玩）**
  * **阶段一** 优先复用已有战网、原 Proton 容器和 Steam 入口。缺少战网时才准备安装器，新建战网入口会附带国服参数。
  * **阶段二** 定位 `_forever_` 后备份插件与配置，按需补齐手柄模板、插件、游戏入口和中文输入。已有插件和设置默认保留。
* **CurseForge & 黑盒工坊双支持**
  * 一键下载并配置 Overwolf 官方 **CurseForge Linux AppImage**（`~/Applications/CurseForge.AppImage` + 桌面图标），方便安装 `DeckUIForever`、`DeckKit`、`DeckSuite Classic` 等成品组合。
  * **黑盒工坊** 可挂载已安装的主程序或 Windows 安装包，补齐缺失的中文字体。已安装程序优先沿用自己的 Proton 容器，新安装包优先使用战网容器。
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

安装后可从 **桌面** 或 **SteamOS 开始菜单** 打开「魔兽世界：无限（国服）工具箱」。升级、重装和修复时只补齐缺失的入口，保留已有入口的名称、图标、启动参数和文件权限。要恢复某个入口的默认设置，先移走对应的 `wow-forever-cn-deck.desktop`，再到「维护与支持」点击「补齐工具箱快捷入口」。

> **从 v0.3.0 或 v0.4.0 升级**时，如果改过快捷方式，请先按下方方式二运行含此修复的新版 `install.sh`，并沿用原安装目录（自定义安装时设置相同的 `WOWDECK_INSTALL_DIR`）。旧版内置更新会在替换程序后重写这两个入口。完成这次迁移后即可继续使用内置更新。

### 方式二：本地克隆直接运行

```bash
git clone https://github.com/Triple3h/wow-forever-cn-deck.git
cd wow-forever-cn-deck
bash install.sh
```

### 窗口与兼容模式

SteamOS 桌面模式下，工具箱使用系统的 Qt 6 QML 和 Qt WebEngine 显示界面。macOS 预览使用系统 WKWebView。关窗后工具箱会退出，如有安装、备份等任务正在运行，会等任务结束再退出。

每次打开已安装的独立窗口，工具箱都会在后台检查一次更新。发现新版本时，弹窗会显示版本号和更新说明。点「立即更新」才会下载安装，完成后重新打开工具箱即可。点「稍后再说」或关闭弹窗，本次就不再提醒。离线时仍可正常使用本地功能，也可以在「维护与支持」中点「检查助手更新」。模拟预览和 Git 开发目录跳过启动检查。

系统组件缺失或启动失败时，默认入口改用 Zenity 向导。没有 Zenity 时可从 Konsole 使用终端菜单。通过 SSH 启动时默认使用终端菜单。所有模式都不会自动打开浏览器。

> 可在终端指定界面模式。
> ```bash
> python3 wowdeck-cn.py --ui web     # 只启动内嵌窗口，失败时在终端显示错误
> python3 wowdeck-cn.py --ui tui     # 纯终端中文交互菜单
> python3 wowdeck-cn.py --ui zenity  # 经典 GTK 弹窗向导
> ```

---

## 已经装过战网或魔兽世界

打开工具箱时会扫描 Steam 库、常见存储卡目录、非 Steam 快捷方式及上次保存的路径。首次发现已有环境时，工具箱会显示选择窗口。也可以从顶部的「已有环境」或终端菜单重新选择。

| 配置方式 | 适用场景 |
| --- | --- |
| 复用已有环境 | 已有战网和《无限》可直接配置手柄与插件。确认原容器后只补《无限》直进入口，即使未匹配到战网快捷方式也不会新建战网入口。 |
| 仅配置手柄和插件 | 保留原启动方式，只给已有的《无限》入口补图，不创建快捷方式。跳过战网和 Decky。 |
| 独立安装 | 单独使用 `~/Games/WoWForeverCN/isolated/pfx`，请在这个容器的虚拟 C 盘里安装游戏。重复运行会沿用该独立环境。 |

- 每项都可选择候选路径、浏览文件或手动输入。多份安装时请确认对应的战网和游戏。工具箱会检查战网程序路径和本地安装记录，请自行确认账号和区域。若仅有游戏文件，在战网内定位已有的 `World of Warcraft` 目录即可。
- 保存选择会记录所选路径，并给能匹配的 Steam 入口补图。执行安装前请退出游戏和 Steam。阶段二会先备份已有 `Interface/AddOns` 与 `WTF`，默认跳过同名插件、保留已有 `Config.wtf` 和账号设置。若要启用新的画质或手柄参数，勾选覆盖选项。单独的插件更新与 ZIP 导入会在备份后替换同名插件。
- 只配置 `_forever_`。其他版本仅展示。找不到上次选择的安装时请检查存储卡或重新选择。未使用标准 Proton 布局且无法从快捷方式推断原容器时，建议选择「仅配置手柄和插件」。
- 卸载只移除有创建记录且身份匹配的快捷方式。老版本未记录归属的入口和容器会保留。黑盒工坊在「插件与游戏」页单独挂载，安装完成后重新挂载可切换到主程序。

### BitOfJoy-LGC 原入口能玩，直进入口却显示「安装」

先用原来的 `BattleNet` 入口启动《无限》，不用重新下载。要修复直进入口，请退出战网和 Steam，在「已有环境」选择「复用已有环境」，确认战网和游戏目录，再到「维护与支持」点击「系统更新修复」，最后重启 Steam。

工具箱会扫描 `~/BitOfJoy/BattleNet_drive_c`，优先按原战网快捷方式的启动选项和 AppID 查找 Proton 容器。修复时只纠正工具箱创建且启动设置未改动的直进入口。若多个入口对应不同容器或无法确认原容器，请继续用原入口，选择「仅配置手柄和插件」。

## Steam 游戏库封面

在 Steam Deck 打开工具箱、保存环境选择、执行安装或一键修复时，工具箱会按实际快捷方式 AppID 给战网和《魔兽世界：无限》补齐竖版封面、最近游玩的横图、详情页背景和标志。图片来自 [SteamGridDB，随包附带原图及来源](assets/steam/README.md)，离线可用，无需 API Key。重启 Steam 后即可查看。

- 《无限》的横竖封面使用同系列的 World of Warcraft Forever 原图。自动补图会升级旧版渐变占位图和与旧版默认图完全一致的暗夜精灵竖图，保留其他自定义图片。只识别到游戏文件时，需先有对应的 Steam 入口才能显示封面。
- 多份安装无法确定目标时，请在「已有环境」中选择路径。只读检测、诊断和预演不会写入图片。
- 如需主动换图，可使用「插件与游戏」页的「自定义游戏库封面」或下方的命令。

## 首次安装流程

1. **准备国服战网**。在「安装配置」页点击「国服战网」下的按钮。已有战网时沿用原入口。全新安装时，工具箱会准备国服战网安装器和 Steam 入口。
2. **重启 Steam 并登录战网**。选中《魔兽世界：无限》，已有游戏请先定位，缺少游戏再安装。
3. **配置手柄和插件**。保持工具箱打开。等待下载时，工具箱每 10 秒检查一次，切回窗口时也会检查。看到「下载完成」后，选择手柄风格和帧率，点「配置手柄和插件」并确认配置范围。
4. **切回游戏模式开玩**：
   * 直接点击 Steam 库里的 **「魔兽世界：无限 (国服直进)」** 自动拉起 `WoWF`。
   * 在 Steam 控制器设置中选择已自动安装的本地模板 **「魔兽世界：无限 国服 Steam Deck 开箱布局」**（右触控板鼠标，L4=Tab，L5=地图，R4=F7 语音输入，R5=背包）。

---

### 战网安装记录

「安装配置」页顶部会显示当前阶段的下载进度和预计剩余容量。战网同时提供下载总量和剩余量时，工具箱按两者计算百分比，否则使用战网记录的进度。补下载单独显示。缺少可靠数据时只显示已知信息。容量按十进制换算，1 GB 为 1,000 MB。

工具箱只读当前 Proton 容器中的 `pfx/drive_c/ProgramData/Battle.net/Agent/product.db`，按[《无限》的产品配置](https://blizztrack.com/config/wowf/pc/2ced73c17301c297ca062bc7c3583420)匹配 `wowf` 和对应的 `_forever_` 路径。可执行文件出现后仍会继续检查。只有战网同时标记已安装、可启动、更新完成，且没有剩余下载、暂停或进行中的安装和修复任务，才会显示「下载完成」。

战网记录是本地缓存，可能延迟。显示「未完成」或「已暂停」时，请在战网完成下载或更新。显示「待确认」时，工具箱会继续重试。若一直无法确认，例如从其他设备复制了游戏，可以先在战网核实下载完成，再手动确认配置。

字段参考 [ProductDb 结构](https://github.com/bartok765/galaxy_blizzard_plugin/blob/master/src/product_db.proto)和 [Cascette 的战网数据库定义](https://docs.rs/cascette-proto/latest/cascette_proto/proto_database/index.html)。工具箱运行时不依赖这两个项目。

## 常用命令行子命令（进阶玩家）

```bash
# 只读列出已有安装
python3 wowdeck-cn.py environment

# 选择并保存环境，可在命令前加 --dry-run 预演
python3 wowdeck-cn.py environment --mode reuse --bnet "/path/to/Battle.net.exe" --wow-dir "/path/to/_forever_" --heybox "/path/to/heyboxwow.exe"
# 或仅配置游戏，保留现有启动方式
python3 wowdeck-cn.py environment --mode addons --wow-dir "/path/to/_forever_"
# 或选择独立容器，之后再运行 phase1
python3 wowdeck-cn.py environment --mode isolated

# 环境健康自检
python3 wowdeck-cn.py diagnose

# 仅预演阶段二（不修改任何文件）
python3 wowdeck-cn.py --dry-run phase2 --profile deckui_lite --preset balanced --wow-dir /path/to/_forever_

# 安装游戏模式 Decky 插件（中文语音输入 / FrostDeck / WoWDeck）
python3 wowdeck-cn.py install-decky wowdeck_input
python3 wowdeck-cn.py install-decky frostdeck

# 一键安装 CurseForge Linux 客户端 (AppImage)
python3 wowdeck-cn.py install-curseforge

# 自动寻找已安装的黑盒工坊并补齐中文字体，首次安装时可指定安装包
python3 wowdeck-cn.py mount-heybox
python3 wowdeck-cn.py mount-heybox --exe ~/Downloads/HeyboxWowSetup.exe

# 手动替换指定游戏的封面。可加 --sgdb-key 在线取图，或用 --artwork-dir 导入本地图片
python3 wowdeck-cn.py apply-artwork --theme battlenet
python3 wowdeck-cn.py apply-artwork --theme wow_forever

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

## 版本维护

开发时把玩家能感知的改动写到 [CHANGELOG.md](CHANGELOG.md) 的「未发布」下。修复问题递增补丁号，新增功能递增次版本号，重大不兼容变更递增主版本号。

1. 准备发版时，在「未发布」下方插入 `## X.Y.Z - YYYY-MM-DD`，把这批改动归到新版本。标题后的第一段用一句话概括变化，工具箱检查更新时会显示这段话。
2. 运行 `python3 scripts/sync_version.py`，同步 `version.json`、Python 运行版本和 `pyproject.toml`。用 `python3 scripts/sync_version.py --check` 可只读检查，CI 也会执行。
3. 运行 `PYTHONPATH=src python3 -m unittest discover -s tests -v`。发版时将代码、资源、日志和同步后的版本文件一起合入 `main`。旧客户端通过远端 `version.json` 判断是否有新版本。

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
