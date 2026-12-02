# Google AI Ultra 5x 全家桶实战套件（美日双节点 VPS + 20TB 个人云盘 + 私人 VPN + 手机监控看板 + 1000 点 Colab GPU）

一套**实测跑通、零额外花钱、自带 4 层防反撸护栏**的实操指南与自动化脚本，把 **Google AI Ultra 5x**（同样适用于 20x）里容易闲置的隐藏开发者权益全部用满：

- **美西俄勒冈主力 VPS**（`us-west1` · `e2-medium` 2C4G + 30GB SSD + Standard 标准网络层，月固定开销约 **$31.1**）
- **日本东京迷你出口机**（`asia-northeast1` · `e2-micro` 1C1G + 10GB 盘，月固定约 **$12.0**；关机仅 **$0.52/月**）
- **20 TB 个人云盘 + 私密 WebDAV**：通过 `rclone` 将 Ultra 5x 自带的 20 TB Google Drive 挂载到 `/mnt/gdrive`，配合 **FileBrowser（`:8080`）** 与 **WebDAV（`:8082`）**，iPhone / Mac 秒变超大私人网盘与影院
- **Tailscale + 标准 WireGuard 双通道**：手机/电脑零公网暴露直连云盘、开发机与监控看板，同时支持美日双节点切换与按域名智能分流
- **手机端实时流量 & 节点监控看板（`:8081`）**：纯 Python 零外部依赖，一屏查看两台机器实时出站流量、公网 IP/ASN、WireGuard 握手状态、到 Google/OpenAI/Claude/GitHub 实时延时与预估月费
- **1,000 点/月 Google Colab 云端 GPU CLI**：本地终端直接按需调度 T4 / L4 (24GB) / A100 / G4 (96GB Blackwell)，跑完自动释放不空烧

---

## 目录结构

```text
google-ai-ultra-vps-kit/
├── README.md                             # 全流程保姆级实操文档与避坑清单
├── scripts/
│   ├── 01-gcp-provision.sh               # 建折前预算告警 + 防火墙 + 美西/东京 VPS
│   ├── 02-vps-harden-and-guard.sh        # BBR + Swap + Docker + Tailscale + 185 GiB 硬熔断守卫
│   ├── 03-mount-gdrive-and-cloud.sh      # rclone 20TB 挂载 + FileBrowser (:8080) + WebDAV (:8082)
│   └── 04-wireguard-setup.sh             # 标准 WireGuard (wg0) + 二维码 + 跨机 Tailscale 转发
├── dashboard/
│   ├── vps-dashboard.py                  # 美西主力机手机监控看板 (:8081)
│   └── vps-metrics-agent.py              # 东京节点轻量指标探针 (:9199)
└── configs/
    └── shadowrocket-rules.conf           # 按域名智能分流规则模板（AI 走海外 + 国内直连）
```

---

## 一、 权益盘点与真实成本账单（Ultra 5x）

| 权益项 | Ultra 5x 配额 | 有效期 / 规则 | 本方案用途 |
| :--- | :--- | :--- | :--- |
| **GCP 新手试用金** | **$300**（新账号） | 90 天；**2026-11-16 起仅限基础设施（VPS/存储等）** | 前 3 个月专供养 VPS，零消耗 Ultra 月度赠金 |
| **Ultra 月度 Cloud 赠金** | **$40 / 月**（20x 为 $100） | 每笔 **12 个月有效、可逐月叠加**；支持 VPS + Gemini API | 长期覆盖 VPS 月费 + 剩余额度调旗舰 API |
| **Google One 存储** | **20 TB**（可 6 人共享） | 随订阅持续有效 | `rclone` 挂成 VPS 个人云盘 / WebDAV / 备份盘 |
| **Google Colab GPU** | **1,000 CCU / 月** | 月底重置不滚存 | `google-colab-cli` 按需调用 L4 / A100 / 96GB G4 |
| **YouTube Premium** | **家庭组（最多 6 人）** | 随订阅持续有效 | 去 [Google One 权益页](https://one.google.com/benefits) 手动激活 |
| **Google Flow** | **10,000 积分 / 月** | 月底重置不滚存 | Veo 视频/图生视频/音乐生成 |

### 真实月固定开销（把 IPv4 和磁盘全算进去！）

| 节点 | 区域与规格 | 实例 | 磁盘 | 公网 IPv4 | 出站流量（Standard 层） | 预计月总价 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **美西主力** | `us-west1` · `e2-medium` (2C4G) | ~$24.46 | 30GB `pd-balanced` ~$3.00 | ~$3.65 | 全账号前 200 GiB 免费 | **~$31.1 / 月** |
| **东京出口** | `asia-northeast1` · `e2-micro` (1C1G) | ~$7.85 | 10GB `pd-standard` ~$0.52 | ~$3.65 | 共用上述 200 GiB | **~$12.0 / 月**（关机仅 **$0.52**） |

> **关键规则提醒**：
> - GCP `Standard`（标准网络层）提供 **全账号每月前 200 GiB 免费出站**（所有区域合计），且按源地计费，**避开了默认 Premium 层发往中国大陆 $0.23/GiB 的天价附加费**；
> - 90 天新手期结束后，如果只想靠每月 $40 赠金长期免费跑：可将东京机按需开关（合计 ~$31.6/月），或将美西降配为 `e2-small`（2C2G，~$18.9/月）实现美日双机 24h 常开合计仅 ~$30.9/月。

---

## 二、 4 层「绝不乱扣信用卡」防反撸护栏

1. **官方免费试用锁（最硬）**：在 `https://console.cloud.google.com/freetrial/signup` 绑实体外币 Visa/Mastercard 完成 $1 预授权验证（会退回）后，**千万不要点「升级（Upgrade）」**。试用保护模式下哪怕赠金用光或到期，GCP 只会停机，绝不扣卡。
2. **折前预算告警（必须取消抵扣项！）**：建 `$35/月` 预算告警时必须加 `--credit-types-treatment=exclude-all-credits`（网页端取消勾选「折扣」和「促销及其他优惠」），否则赠金抵扣后净账单永远显示 `$0`、不会报警。
3. **VPS 内部 185 GiB 流量硬熔断**：`gcp-egress-guard.timer` 每 5 分钟读取 `vnstat` 当月出站 `tx`（美西上限 **115 GiB** + 东京上限 **70 GiB** = **185 GiB < 200 GiB**）。触顶自动用 `tc` HTB 将非管理出站硬限速到 `128 kbit/s`（保留 SSH 22 和 Tailscale 41641 的 10 Mbps 管理通道），下月 1 号自动解除。
4. **零隐性收费项**：不开 Ops Agent、不留闲置静态 IP（闲置静态 IP 收费翻倍）、不自动建快照。

---

## 三、 完整实操流程（6 步复现）

### 第 1 步：确认 Ultra 账号 & 领取 $300 + 每月 $40 赠金
1. **核对账号（防开错号！）**：先用开通 Ultra 5x 的账号打开 `https://me.developers.google.com/benefits`，确认能看到 **「每月 $40 的生成式 AI 和 Cloud 赠金」** 卡片（留意浏览器网址中的 `authuser=X`）。
2. **先领 $300 新手金**：用同一个 `authuser=X` 打开 `https://console.cloud.google.com/freetrial/signup`：
   - 资料类型选 **`个人`**（不要选组织）；
   - 法定名称与持卡人姓名均填 **与信用卡卡面一致的真实姓名拼音**；
   - **结算国家不影响 VPS 机房位置**，任何受支持结算地区都能开美国/日本 VPS；
   - 绑实体外币信用卡完成验证后，**不要点「升级」**。
3. **绑定每月 $40 自动续领**：回到 `https://me.developers.google.com/benefits` 刷新 → 选择刚建好的结算账号 → **勾选「始终使用此结算账号」** → 点 **应用**。

---

### 第 2 步：建预算告警、防火墙与美西/东京 VPS

本机安装 `gcloud` 并登录 Ultra 账号后执行 [`scripts/01-gcp-provision.sh`](./scripts/01-gcp-provision.sh)：

```bash
# 1. 生成独立个人 SSH 密钥（与工作密钥隔离）
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519_gcp -N "" -C "personal-gcp-vps"

# 2. 登录 gcloud（选择 Ultra 账号）
gcloud auth login

# 3. 修改变量后一键建预算告警 + 防火墙 + 美西 2C4G + 东京 1C1G
export PROJECT_ID="YOUR_PROJECT_ID"
export BILLING_ACCOUNT="YOUR_BILLING_ACCOUNT_ID"
export SSH_PUBKEY_PATH="$HOME/.ssh/id_ed25519_gcp.pub"
bash scripts/01-gcp-provision.sh
```

随后在 `~/.ssh/config` 添加快捷别名（`gcp-us` / `gcp-jp`），即可 `ssh gcp-us` 秒连（VS Code / Zed Remote SSH 同样直接可用）。

---

### 第 3 步：VPS 安全加固 + BBR + 185 GiB 流量硬熔断

分别在美西机（装 Docker，限额 115 GiB）和东京机（精简免 Docker，限额 70 GiB）运行 [`scripts/02-vps-harden-and-guard.sh`](./scripts/02-vps-harden-and-guard.sh)：

```bash
# 美西主力机（2G Swap + Docker + Tailscale + 115 GiB 守卫）
ssh gcp-us 'sudo INSTALL_DOCKER=1 SWAP_SIZE=2G LIMIT_GIB=115 bash -s' < scripts/02-vps-harden-and-guard.sh

# 东京出口机（1G Swap + Tailscale + 70 GiB 守卫）
ssh gcp-jp 'sudo INSTALL_DOCKER=0 SWAP_SIZE=1G LIMIT_GIB=70 bash -s' < scripts/02-vps-harden-and-guard.sh
```

完成后开启 Tailscale 出口节点：
```bash
ssh gcp-us "sudo tailscale up --advertise-exit-node"
ssh gcp-jp "sudo tailscale up --advertise-exit-node"
```
在 [Tailscale Admin Console](https://login.tailscale.com/admin/machines) 中给两台机器分别点 **`...` → Edit route settings → 勾选 `Use as exit node`**，并顺手点 **`Disable key expiry`**（防 180 天过期）。

---

### 第 4 步：挂载 20 TB Google Drive + 部署个人网页云盘 & WebDAV

1. **通过 SSH 隧道完成无浏览器 Google Drive 授权**（无需在本地安装 `rclone`）：
   ```bash
   ssh -L 53682:127.0.0.1:53682 -o ExitOnForwardFailure=yes gcp-us \
     "rclone authorize 'drive' --auth-no-open-browser"
   ```
   浏览器打开终端输出的 `http://127.0.0.1:53682/auth?state=...` 授权，将拿到的 JSON Token 写入 VPS 的 `~/.config/rclone/rclone.conf`（权限 `600`）。
   > **长期稳定建议**：在 GCP 项目中启用 `drive.googleapis.com` 并创建一个桌面应用 OAuth Client ID 填进 `rclone.conf`，可彻底告别 rclone 公共 Client ID 限速与退役问题。

2. **一键启动 20 TB 挂载 + FileBrowser (`:8080`) + 私密 WebDAV (`:8082`)**：
   ```bash
   ssh gcp-us 'US_TS_IP="<US_TAILSCALE_IP>" bash -s' < scripts/03-mount-gdrive-and-cloud.sh
   ```
   - **网页云盘**：`http://<US_TAILSCALE_IP>:8080`（默认中文，容器用 `rslave` 挂载传播防 FUSE 重启掉盘）
   - **私密 WebDAV**：`http://<US_TAILSCALE_IP>:8082`（iPhone 用 **Owlfiles / VidHub / Infuse**，Mac 访达按 `Cmd + K` 直接挂成 20 TB 硬盘）

---

### 第 5 步：部署标准 WireGuard + Shadowrocket 按域名智能分流

如果你在 iPhone 上用 **Shadowrocket** 实现「ChatGPT / Claude / Gemini 走海外 + 微信 / B站 / 国内直连」：

```bash
# 美西机 (wg0: 10.8.0.1/24)
ssh gcp-us 'sudo WG_SUBNET="10.8.0" ENDPOINT_IP="<US_PUBLIC_IP>" ENABLE_TS_FWD=0 bash -s' < scripts/04-wireguard-setup.sh

# 东京机 (wg0: 10.9.0.1/24，开启 wg0 -> tailscale0 转发，切日本节点照样访问美西云盘和看板)
ssh gcp-jp 'sudo WG_SUBNET="10.9.0" ENDPOINT_IP="<JP_PUBLIC_IP>" ENABLE_TS_FWD=1 bash -s' < scripts/04-wireguard-setup.sh
```

**实测必看 3 个 Shadowrocket 避坑点**：
1. **不要同时开 Tailscale App**：iOS 同一时间只能运行 1 个 VPN，用 Shadowrocket 前先关掉 Tailscale 开关。
2. **统一用 `100.x.y.z`（美西 Tailscale IP）访问云盘/看板**：Shadowrocket 默认 `[General]` 的 `skip-proxy` 包含 `10.0.0.0/8`，会截胡 `10.8.0.1`；改用美西 Tailscale IP 并在 `[Rule]` 顶部加 `IP-CIDR,100.x.y.0/24,PROXY,no-resolve`（详见 [`configs/shadowrocket-rules.conf`](./configs/shadowrocket-rules.conf)），美西、日本、Tailscale 三种模式永远统一地址！
3. **测速无延迟显示怎么办？**：首页「连通性测试」默认是 **`Ⓣ`（TCP）**，而 WireGuard 是纯 **UDP** 协议；点一下圆圈 **`Ⓣ`** 改为 **`CONNECT`** 即可跑出真实端到端毫秒数！

---

### 第 6 步：部署手机端实时监控看板 (`:8081`) + 1,000 点 Colab GPU CLI

1. **部署手机监控看板**（见 [`dashboard/`](./dashboard/)）：
   - 东京机部署 `dashboard/vps-metrics-agent.py`（仅监听东京 Tailscale IP `:9199`）；
   - 美西机部署 `dashboard/vps-dashboard.py`（监听 `:8081`，UFW + GCP VPC 仅放行 `tailscale0` 和 `wg0`）；
   - 手机 Safari 打开 `http://<US_TAILSCALE_IP>:8081` → 分享 → **添加到主屏幕**，一屏查看全账号出站流量、预估月费、公网 IP/ASN、WireGuard 握手、以及美日节点到 Google / OpenAI / Claude / GitHub 实时延时。
   - **官方实时美元账单 & 手机一键停开东京机**：iPhone 安装官方 **Google Cloud App**。

2. **激活 1,000 点 Colab 免费云端 GPU CLI**：
   ```bash
   uv tool install google-colab-cli
   colab usage                              # 首次浏览器 OAuth 登录并查看 1000.00 compute units
   colab run --gpu L4 your_script.py        # 跑完脚本自动销毁 GPU，绝不空烧点
   colab new -s gpu-dev --gpu L4            # 交互式开发（支持 T4 / L4 / A100 / G4 / H100）
   colab ssh -s gpu-dev                     # 直接 SSH 连上云端 GPU 机器
   colab stop -s gpu-dev                    # 用完务必关闭
   ```

---

## 免责声明

本仓库仅记录 Google AI Ultra / Google Cloud / Tailscale / WireGuard / rclone / Colab 官方工具的合法自建与个人开发运维实践。请遵守 Google Cloud 与各平台服务条款，切勿在云服务器上运行违规服务或泄露个人私钥与凭据。
