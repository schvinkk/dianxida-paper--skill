# 部署与运维

## 1. 运行要求

- Python 3.10–3.13（CI 覆盖 3.10/3.11/3.12）；Node.js 20+ 仅用于 SDK 测试与前端二次开发（运行时不需要 Node）。
- 默认 SQLite（单文件，WAL 模式），数据目录由 `PAPERFORGE_DATA_DIR` 指定（默认 `./var` 或 Docker 的 `/data`）。
- 任务队列与 TTL 缓存位于进程内：**每个实例以 1 个 worker 运行**。`paperforge serve` 与 Docker 默认即单 worker，请勿给 uvicorn 传 `--workers > 1` 或让多进程共享同一数据库轮询。
- 生产建议：Linux + Docker、HTTPS 反向代理、持久化卷、每日备份 SQLite 数据库。

## 2. 本地 / 裸机部署

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"            # 或 pip install . （仅运行）
cp .env.example .env               # 按实际修改
set -a; source .env; set +a        # Windows PowerShell 可用 paperforge serve 直接传环境变量
paperforge doctor
paperforge serve --host 0.0.0.0 --port 8000
```

使用 `uvicorn` 直接启动亦可（等价）：

```bash
PAPERFORGE_DATA_DIR=/var/lib/paperforge uvicorn paperforge.platform.app:app --host 0.0.0.0 --port 8000
```

使用 PostgreSQL/MySQL 时安装可选依赖并设置 `PAPERFORGE_DATABASE_URL`：

```bash
pip install -e ".[postgres]"   # 或 .[mysql]
export PAPERFORGE_DATABASE_URL='postgresql+psycopg://paperforge:password@127.0.0.1:5432/paperforge'
```

> 当前版本首次启动自动建表（`create_all`），未内置 Alembic 迁移；切换数据库或升级表结构前请先备份，跨版本升级建议在维护窗口进行。

## 3. Docker / Compose

```bash
cp .env.example .env
# 必改：PAPERFORGE_SECRET_KEY（>=32 字节随机串）、PAPERFORGE_ADMIN_PASSWORD
docker compose up -d --build
docker compose logs -f paperforge
curl -fsS http://127.0.0.1:8000/api/health
```

- 数据持久化在命名卷 `paperforge_data` 的 `/data/paperforge.db`。
- 容器内以非 root 用户 `paperforge` 运行，自带 `HEALTHCHECK`。
- 镜像内已包含 Web SPA、内置排版规则与 CLI；`docker compose exec paperforge paperforge profile list` 可直接使用 CLI。

单独使用 Docker：

```bash
docker build -t paperforge-thesis:1.0.0 .
docker run -d --name paperforge -p 8000:8000 \
  -v paperforge_data:/data \
  -e PAPERFORGE_SECRET_KEY='替换为随机长串' \
  -e PAPERFORGE_ADMIN_PASSWORD='替换为强密码' \
  -e PAPERFORGE_PUBLIC_BASE_URL='https://paper.example.com' \
  paperforge-thesis:1.0.0
```

## 4. 环境变量清单

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `PAPERFORGE_DATA_DIR` | `./var` | 数据目录（SQLite 与运行文件）；Docker 为 `/data` |
| `PAPERFORGE_DATABASE_URL` | `sqlite:///<data_dir>/paperforge.db` | SQLAlchemy URL；PostgreSQL/MySQL 需安装对应可选依赖 |
| `PAPERFORGE_PUBLIC_BASE_URL` | `http://127.0.0.1:8000` | 对外站点根地址（支付回调/跳转使用） |
| `PAPERFORGE_SECRET_KEY` | 开发默认值 | **生产必改**；用于令牌 HMAC 与上游密钥 Fernet 加密 |
| `PAPERFORGE_TOKEN_EXPIRE_MINUTES` | `1440` | 登录令牌有效期（分钟） |
| `PAPERFORGE_ADMIN_EMAIL` / `PAPERFORGE_ADMIN_PASSWORD` / `PAPERFORGE_ADMIN_NAME` | `admin@paperforge.local` / `Admin@123456` / `平台管理员` | 首次启动创建管理员；生产必改密码 |
| `PAPERFORGE_CORS_ORIGINS` | `*` | 逗号分隔允许来源；生产建议限定为站点域名 |
| `PAPERFORGE_MAX_UPLOAD_MB` | `30` | 上传文件大小上限 |
| `PAPERFORGE_TEXT_TTL_SECONDS` | `300` | 内存原文缓存初始 TTL（后台隐私设置可调 30–3600） |
| `PAPERFORGE_LOGIN_RATE_LIMIT` | `20` | 登录/注册每 IP 每分钟最大尝试次数 |
| `PAPERFORGE_PAYMENT_GATEWAY` | `mock` | `mock` / `epay` / `wechat` / `alipay` |
| `PAPERFORGE_MOCK_PAY_SECRET` | 开发默认值 | Mock 支付确认签名用；仅演示 |
| `PAPERFORGE_EPAY_PID` / `_KEY` / `_URL` | 空 | 易支付商户 ID、密钥、网关地址 |
| `PAPERFORGE_WECHAT_MCHID` / `_APPID` / `_SERIAL_NO` / `_API_V3_KEY` | 空 | 微信支付 v3 商户号、AppID、证书序列号、APIv3 密钥 |
| `PAPERFORGE_WECHAT_PRIVATE_KEY_PATH`（或 `_PEM`） | 空 | 商户私钥文件路径或 PEM 内容 |
| `PAPERFORGE_WECHAT_PLATFORM_CERT_PATH`（或 `_PEM`） | 空 | 微信支付平台证书路径或 PEM |
| `PAPERFORGE_ALIPAY_APP_ID` | 空 | 支付宝应用 AppID |
| `PAPERFORGE_ALIPAY_PRIVATE_KEY_PATH`（或 `_PEM`） | 空 | 应用私钥 |
| `PAPERFORGE_ALIPAY_PUBLIC_KEY_PATH`（或 `_PEM`） | 空 | 支付宝公钥 |
| `PAPERFORGE_PAPERPASS_MODE` | `mock` | `mock` 演示 / `http` 真实上游 |
| `PAPERFORGE_PAPERPASS_API_URL` / `_TOKEN` / `_CALLBACK_SECRET` | 空 | 真实 PaperPass 公共库代理凭据（须自行签约并遵守上游协议） |
| `PAPERFORGE_PAPERPASS_ENDPOINTS_JSON` | 空 | 可选：上游端点 JSON 映射（字段以 `providers/paperpass.py` 为准） |
| `PAPERFORGE_ACADEMIC_MAILTO` / `_TIMEOUT` | 空 / `6.0` | OpenAlex/Crossref 推荐联系邮箱、请求超时秒数 |
| `PAPERFORGE_AIGC_API_URL` / `_KEY` / `_PROVIDER_NAME` | 空 | 可选外部 AIGC 服务 |
| `PAPERFORGE_LLM_API_BASE` / `_KEY` / `_MODEL` | 空 | 可选 OpenAI 兼容接口，用于改写润色（失败自动回退本地规则） |

> 后台“上游配置”页保存的 PaperPass 配置会覆盖环境变量默认值，并以 Fernet 加密存库（仅返回掩码）。修改 `PAPERFORGE_SECRET_KEY` 会导致已存库的加密上游密钥无法解密，需要重新保存。

## 5. 反向代理与 HTTPS（Nginx 示例）

```nginx
server {
    listen 443 ssl http2;
    server_name paper.example.com;

    ssl_certificate     /etc/letsencrypt/live/paper.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/paper.example.com/privkey.pem;

    client_max_body_size 35m;          # 略大于 PAPERFORGE_MAX_UPLOAD_MB

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 180s;       # 检测/排版请求可能较慢
    }
}
```

上线前确认 `PAPERFORGE_PUBLIC_BASE_URL=https://paper.example.com` 与 `PAPERFORGE_CORS_ORIGINS=https://paper.example.com`。

## 6. 支付网关接入要点

1. 在 `.env` 设置 `PAPERFORGE_PAYMENT_GATEWAY` 为 `epay` / `wechat` / `alipay` 并填好对应凭据；重启服务。
2. 在商户后台把回调地址配置为 `https://<域名>/api/payments/<provider>/notify`（`provider` 为 `epay`/`wechat`/`alipay`）。
3. 微信 Native 的 `payUrl` 返回站内跳转 `/pay/wechat/{orderNo}`，工作台订单页展示支付二维码文案/复制降级；配置真实支付前请确认商户平台已开通 Native 支付并正确配置平台证书。
4. 支付宝当面付返回二维码链接/跳转链接，工作台订单页统一轮询 `/api/orders/{orderNo}` 状态。
5. 易支付为聚合网关，`payMethod` 选择 `wechat`/`alipay` 对应 `type=wxpay/alipay`。
6. 所有回调都会验签、比对金额、按事件 ID 幂等处理；若回调失败可在后台“订单与退款”查看状态，或在“上游配置/审计日志”排查。
7. Mock 演示模式（默认）不产生真实扣款，可通过 `/api/orders/{orderNo}/mock-pay` 或收银台页完成支付，适合验收与演示。

## 7. PaperPass 公共库代理接入要点

- 在后台“上游配置”或环境变量中设置 `PAPERFORGE_PAPERPASS_MODE=http`、API 地址与令牌；令牌/回调密钥加密保存、接口仅显示掩码。
- 必须遵守上游协议与限价：后台价格配置中 PaperPass 售价不得低于限价（默认 140 分/千字 = ¥1.40/千字），低于限价会保存失败/下单失败（422 `below_price_floor`）。
- 任何包含“知网/cnki”的上游配置或名称都会被拒绝保存/调用。
- 隐私政策必须披露上游对提交内容的留存与处理规则；生产环境建议先与上游确认数据合规条款。
- 当前仓库不含任何真实 PaperPass 凭据；`mock` 模式由本地合成语料生成演示报告并明确标注“演示模式（非真实 PaperPass）”。

## 8. 备份、恢复与日常维护

```bash
# SQLite 热备份（先停写或使用 sqlite3 .backup）
sqlite3 /data/paperforge.db ".backup '/backup/paperforge-$(date +%F).db'"
# Docker 卷备份
docker run --rm -v paperforge_data:/data -v /backup:/backup alpine \
  tar czf /backup/paperforge-$(date +%F).tgz -C /data .
```

- 后台“隐私开关”页可调整 `textTtlSeconds`、`reportRetentionDays`、`allowUserAddToLibrary`，并可一键“清理过期缓存与待支付任务”。
- “检测任务”页可对失败/过期任务进行重试（要求缓存原文未过期，否则需用户重新上传）。
- “订单与退款”页支持全额/部分退款；所有价格、退款、上游、隐私变更都会记入审计日志。
- 建议监控：`/api/health`、磁盘（数据目录）、订单/任务失败率、退款失败审计记录。

## 9. 上线安全清单

- [ ] 修改 `PAPERFORGE_SECRET_KEY` 与 `PAPERFORGE_ADMIN_PASSWORD`（删掉默认值）
- [ ] 启用 HTTPS，设置真实 `PAPERFORGE_PUBLIC_BASE_URL` 与 `PAPERFORGE_CORS_ORIGINS`
- [ ] 保持单 worker；使用持久化卷并配置每日备份
- [ ] 真实支付/PaperPass 凭据只放环境变量或后台加密配置，不写入仓库
- [ ] 在站点显著位置提供隐私说明与投诉入口（工作台已内置 `/#/privacy`）
- [ ] 核验价格配置：PaperPass 售价 ≥ 限价（¥1.40/千字）；检查组合折扣与班级套餐价格
- [ ] 使用 `paperforge doctor` 与 `GET /api/health` 复核运行模式与依赖
- [ ] 接入真实服务后，用真实小额订单/测试报告完成一次全链路验证（上传 → 支付 → 回调 → 报告 → 退款）

## 10. 故障排查

| 现象 | 排查 |
| --- | --- |
| 页面 404 或静态资源缺失 | 是否通过 `paperforge serve`/`uvicorn paperforge.platform.app:app` 启动；`paperforge/web` 是否随包安装；pip 安装检查 `PAPERFORGE_SERVE_WEB` 默认 true |
| 上传后支付成功但任务过期 | 原文只在内存 TTL 缓存保存（默认 300 秒），支付超时需重新上传；后台可调大 TTL 并查看清理日志 |
| 支付回调未生效 | 检查 `/api/payments/{provider}/notify` 是否公网可达、商户密钥/证书配置、审计日志与 `payment_events` 表 |
| 上游配置保存失败 | 含“知网/cnki”会被拒绝；检查令牌/地址格式；确认 `PAPERFORGE_SECRET_KEY` 未更换 |
| 报告 PDF 中文乱码 | 使用内置 ReportLab CID 字体 STSong-Light，无需系统字体；请确认 reportlab 已安装（`paperforge doctor`） |
| 端口被占用/回调地址不对 | 修改 `--port` 与 `PAPERFORGE_PUBLIC_BASE_URL`；反向代理需转发 `Host/X-Forwarded-*` |