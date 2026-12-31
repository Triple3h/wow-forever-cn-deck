# 腾讯云纯 IP 服务端部署指南（无需域名、无需 80/443 备案）

本目录用于搭建你自己的私有服务底座，与开源客户端 `wow-forever-cn-deck` 完全解耦：
- **GitHub 公开仓库**：只放开源客户端代码（引流 + 建立信任）
- **腾讯云服务器**：承载高速缓存镜像网关、私有 VIP 配置清单、以及**方案三**加密反向 SSH 远程协助跳板

---

## 一、快速启动（仅用公网 IP）

### 1. 初始化镜像缓存网关
```bash
cd deploy/tencent-cloud
cp .env.example .env
cp tokens.map.example tokens.map
mkdir -p manifests cache
chmod +x manage_token.sh manage_assist_user.sh

# 编辑 .env，填入你的腾讯云公网 IP
# 推荐：若只在远程协助 SSH 隧道内加速，保持 MIRROR_BIND_ADDR=127.0.0.1（零公网暴露）
# 若要给会员自助拉取，改为 MIRROR_BIND_ADDR=0.0.0.0 并在安全组放行 TCP 18080
nano .env

docker compose up -d mirror-gateway
```

### 2. 初始化受限反向隧道账户（方案三核心）
```bash
sudo bash manage_assist_user.sh init
```
该账户仅允许 `127.0.0.1` 回环转发，**无 Shell 登录权限**、**禁止公网暴露转发端口**，用完即清理公钥。

---

## 二、方案三远程代装标准交付 SOP（零明文、零密码泄露）

1. **客户侧准备（Steam Deck 桌面模式打开 Konsole）**：
   - 设置一次性临时密码（若尚未设置）：`passwd`
   - 开启本机 `sshd`：`sudo systemctl start sshd`
   - 生成一次性临时密钥并把 `.pub` 公钥发给你（或你直接发命令让对方生成）
2. **你在腾讯云登记该客户临时公钥（限制仅允许端口 10022）**：
   ```bash
   sudo bash manage_assist_user.sh add-key "ssh-ed25519 AAAA..." 10022
   ```
3. **客户在 Steam Deck 启动加密反向协助隧道（同时把你的镜像网关安全隧道映射到本地 18080）**：
   ```bash
   python3 wowdeck-cn.py remote-assist start \
     --relay-host <你的腾讯云IP> \
     --remote-port 10022 \
     --mirror-port 18080 \
     --identity ~/.config/wow-forever-cn-deck/temp_assist_key
   ```
4. **你在自己电脑接管客户终端，2 分钟完成安装**：
   ```bash
   ssh -J root@<你的腾讯云IP>:22 -p 10022 deck@127.0.0.1
   # 隧道内直接吃腾讯云满速缓存（无需公网暴露 Token）：
   WOWDECK_MIRROR_URL=http://127.0.0.1:18080/gh/ python3 wowdeck-cn.py phase1
   # 让客户自己在掌机屏扫码登录国服战网并点下载游戏，完事再跑：
   WOWDECK_MIRROR_URL=http://127.0.0.1:18080/gh/ python3 wowdeck-cn.py phase2 --profile deckui_lite --preset balanced
   ```
5. **收工清理（务必执行，保障客户隐私与口碑）**：
   - 客户关闭隧道窗口（或执行 `python3 wowdeck-cn.py remote-assist stop --remove-temp-key`）并执行 `sudo systemctl stop sshd`
   - 你在腾讯云执行 `sudo bash manage_assist_user.sh clear-keys`

---

## 三、签发按单 / 限时会员镜像 Token（自助加速模式）

当你把 `MIRROR_BIND_ADDR=0.0.0.0` 并在腾讯云安全组放行 `18080` 后：
```bash
# 签发 30 天有效的限时 Token，自动重载 Nginx 并打印发给客户的命令
./manage_token.sh add 30 order_10086

# 吊销单个 Token
./manage_token.sh revoke wd_xxxxxx

# 加入 crontab 每天自动清理过期 Token
# 0 4 * * * /path/to/deploy/tencent-cloud/manage_token.sh prune
```

---

## 四、可选组件（默认不启动，按需开启）

- **frps 隧道网关**：先 `cp frps.toml.example frps.toml` 并修改 Token，再执行 `docker compose --profile frp up -d frps`（安全组放行 `7000` 和 `10000-10020`）。
- **自建 RustDesk 备用图形远控中继**：执行 `docker compose --profile rustdesk up -d hbbs hbbr`（安全组放行 `21115-21119/tcp` 与 `21116/udp`）。

---

## 五、安全与合规清单

- 仅代理 `github.com` / `raw.githubusercontent.com` / `objects.githubusercontent.com` / `codeload.github.com` 开源资源，**严禁托管暴雪游戏本体或战网客户端**。
- `.env`、`tokens.map`、`frps.toml` 均已在根目录 `.gitignore` 中忽略，**切勿提交到公开仓库**。
- 后续如果正式推出长期会员制并准备切 HTTPS，只需买一个便宜域名 + 腾讯云免费 ICP 备案，再套一层 Caddy / Nginx SSL 即可，客户侧重新执行一次 `set-mirror` 即可无缝切换。
