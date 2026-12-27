# Слушай (Slushay) Phase 2 云端上线与数据迁移操作指南

> 本文档对应 [ANDROID_APP_ROADMAP.md](ANDROID_APP_ROADMAP.md) 的 **Phase 2（VPS + S3 对象存储上线与首批精选课入库）**，并在 Phase 1 后端云端化底座落地后同步了全部已实现的环境变量、API 路由与运维脚本。

---

## 1. Phase 1 已落地能力核对表

上线前确认以下 Phase 1 后端能力已在主仓库就绪：

| 模块 | 落地文件 | 已实现能力 |
| :--- | :--- | :--- |
| 数据库 Schema v3 | `backend/app/db.py` | 无损增量迁移 `v0→v3` / `v2→v3`（迁移前自动 `sqlite3.Connection.backup()`）；新增 `videos` 多源与精选托管字段、`catalog_topics`（预置 `ru/es/en × 6` 主题）、`user_lesson_state`、`user_sentence_marks`、`refresh_tokens`；更新精选只读引用触发器。 |
| 租户与只读保护 | `backend/app/tenancy.py`、`videos.py`、`captions.py`、`corpus.py` | `visibility='catalog'` 课程对所有已登录用户只读开放，自动叠加个人进度、句标、生词掌握度；非所有者改写正文/删除返回 `403`，跨用户私课返回 `404`。 |
| 持久化认证与 CORS | `backend/app/routers/auth.py`、`main.py` | `POST /api/auth/login` 签发 Access JWT + 30 天滚动 Refresh Token；`POST /api/auth/refresh` 支持轮换与重放吊销整族；`POST /api/auth/logout` 支持单端/全端登出；`SLUSHAY_ALLOWED_ORIGINS` 动态 CORS。 |
| S3 对象存储封装 | `backend/app/services/object_storage.py` | 统一 `boto3` S3 客户端（支持 R2 / 腾讯云 COS / 阿里云 OSS `auto/path/virtual` 寻址）+ 未配置时自动降级 `LocalDiskObjectStorage`（`<db_dir>/local_s3`）。 |
| 精选库与媒体接口 | `backend/app/routers/catalog.py` | `GET /api/catalog/topics`、`GET /api/catalog/lessons`、`POST /api/catalog/lessons/{id}/shelf`、`GET /api/videos/{id}/media`（S3 签名 JSON/302 + 本地/个人课 HTTP Range 206 + LRU 缓存）、管理员主题管理与一键 `publish/unpublish`（ffmpeg 转码 m4a + faststart mp4 + cover 上传 S3）。 |
| 多平台视频源与云端 ASR | `backend/app/services/media_sources/`、`asr.py`、`cloud_asr.py`、`youtube.py` | 支持 YouTube、Bilibili（`BV`/分 P/`b23.tv`/分享文案/可选 `SESSDATA`）、播客与直链（多用户模式内置 SSRF 拦截）；支持 `SLUSHAY_ASR_PROVIDER=auto|groq|openai|local`、`SLUSHAY_DISABLE_ASR=1` 与长音频分段拼接。 |
| 容器与热备 | `Dockerfile`、`docker-compose.yml`、`deploy/Caddyfile.example`、`deploy/scripts/hot_backup.py` | Node 22 前端构建 + Python 3.12-slim + `ffmpeg` + 非 root `uid=10001`；Caddy 2 唯一暴露 `80/443`；在线 SQLite 热备 + `integrity_check` + gzip + 可选 S3 上传。 |

---

## 2. 基础设施准备清单

1. **域名**：任意国内或海外注册商购买域名（如 `.top` / `.xyz`），将 A 记录解析到海外 VPS 公网 IP。指向海外 VPS **免 ICP 备案**。
2. **海外 VPS**：推荐香港 / 新加坡 / 日本节点，**2 vCPU / 2–4 GB RAM / 40+ GB SSD**，Ubuntu 24.04 LTS，安装 Docker Engine 与 Docker Compose v2。
3. **S3 兼容对象存储（私有读写桶）**：

| 厂商 | 适用场景 | `SLUSHAY_S3_ENDPOINT` 示例 | `SLUSHAY_S3_REGION` | `SLUSHAY_S3_ADDRESSING_STYLE` |
| :--- | :--- | :--- | :--- | :--- |
| **Cloudflare R2（推荐）** | 10 GB 免费 + 零出站流量费 | `https://<account_id>.r2.cloudflarestorage.com` | `auto` | `auto`（或 `path`） |
| **腾讯云 COS** | 国内直连极速秒开 | `https://cos.ap-shanghai.myqcloud.com` | `ap-shanghai` | `virtual` |
| **阿里云 OSS** | 国内直连极速秒开 | `https://oss-cn-hangzhou.aliyuncs.com` | `cn-hangzhou` | `virtual` |

> **安全提醒**：对象存储桶必须保持 **私有读写（Private）**，不要开启公共读，由后端按登录态签发 `SLUSHAY_S3_PRESIGN_TTL_SEC`（默认 7200 秒）短效签名 URL，防止外部盗刷流量。

---

## 3. 生产 `.env` 变量配置（与 `.env.example` 100% 对齐）

在服务器项目根目录执行 `cp .env.example .env && chmod 600 .env`，按需填写：

```dotenv
# 核心路径与域名
SLUSHAY_DB_PATH=/app/data/slushay.db
SLUSHAY_DOMAIN=slushay.example.com

# 多用户鉴权与跨域（务必替换强随机密钥）
SLUSHAY_AUTH_MODE=multi
SLUSHAY_JWT_SECRET=<执行 openssl rand -hex 32 生成>
SLUSHAY_ADMIN_PASSWORD=<10-256位管理员初始密码>
SLUSHAY_REGISTRATION=invite
SLUSHAY_INVITE_CODE=<小圈子邀请码>
SLUSHAY_ACCESS_TTL_SECONDS=86400
SLUSHAY_REFRESH_TTL_DAYS=30
SLUSHAY_ALLOWED_ORIGINS=https://slushay.example.com,capacitor://localhost,http://localhost

# 对象存储（以 R2 为例；留空则降级为 /app/data/local_s3）
SLUSHAY_S3_ENDPOINT=https://<account_id>.r2.cloudflarestorage.com
SLUSHAY_S3_REGION=auto
SLUSHAY_S3_BUCKET=slushay-media
SLUSHAY_S3_ACCESS_KEY_ID=<AccessKey>
SLUSHAY_S3_SECRET_ACCESS_KEY=<SecretKey>
SLUSHAY_S3_PRESIGN_TTL_SEC=7200
SLUSHAY_S3_ADDRESSING_STYLE=auto

# AI 翻译与配额
SLUSHAY_AI_BASE_URL=https://api.openai.com/v1
SLUSHAY_AI_API_KEY=<API Key>
SLUSHAY_AI_MODEL=gpt-4o-mini
SLUSHAY_AI_DAILY_TOKENS=50000
SLUSHAY_BYOK_BASE_URLS=https://api.openai.com/v1

# 云端 ASR（2C2G VPS 务必将 SLUSHAY_DISABLE_ASR 设为 1 防止 OOM）
SLUSHAY_ASR_PROVIDER=groq
SLUSHAY_ASR_BASE_URL=https://api.groq.com/openai/v1
SLUSHAY_ASR_API_KEY=<Groq API Key>
SLUSHAY_ASR_MODEL=whisper-large-v3-turbo
SLUSHAY_ASR_DAILY_SECONDS=1800
SLUSHAY_DISABLE_ASR=1

# 多平台源与磁盘缓存上限
SLUSHAY_BILIBILI_SESSDATA=
SLUSHAY_MEDIA_CACHE_MAX_MB=512
```

---

## 4. 迁移离线词典与本地数据库（Windows → Linux VPS）

Slushay 的离线俄语重音与释义词典（约 242 MB）不提交到 Git，需从本机同步到 VPS 的 `./data/` 目录（对应容器内 `/app/data/`）：

1. **在 Windows 本机先生成一致性热备（若需迁移历史课程）**：
   ```powershell
   cd "<your-slushay-dir>"
   backend\.venv\Scripts\python.exe deploy\scripts\hot_backup.py --no-compress
   ```
2. **上传离线词典与备份库至 VPS**：
   ```powershell
   scp data\ru_stress_lexicon.db data\ru_gloss_lexicon.db root@<VPS_IP>:/opt/slushay/data/
   scp -r data\dicts root@<VPS_IP>:/opt/slushay/data/
   # 可选：若迁移本机历史库，上传刚生成的热备文件并重命名为 slushay.db
   scp data\backups\slushay-hot-<timestamp>.db root@<VPS_IP>:/opt/slushay/data/slushay.db
   ```
3. **在 VPS 上修正宿主机卷权限（匹配容器非 root `uid=10001`）**：
   ```bash
   mkdir -p /opt/slushay/data/{backups,media_cache,local_s3,tmp_audio,dicts}
   chown -R 10001:10001 /opt/slushay/data
   ```

---

## 5. 启动服务与 HTTPS 验收

1. **准备 Caddyfile**：
   ```bash
   cd /opt/slushay
   cp deploy/Caddyfile.example deploy/Caddyfile
   ```
2. **构建并后台启动**（2C2G 机器可加 `--build-arg SLUSHAY_SKIP_LOCAL_ASR=1` 缩小镜像体积）：
   ```bash
   docker compose build --build-arg SLUSHAY_SKIP_LOCAL_ASR=1
   docker compose up -d
   ```
3. **验证容器与 HTTPS**：
   ```bash
   docker compose ps
   curl -fsS https://<你的域名>/api/health
   # 预期输出：{"status":"ok","service":"slushay"}
   ```
4. **验证端口安全边界**：
   - `ss -tulpn` 确认宿主机仅 `80` / `443` 对公网监听，`8765` 仅存在于 Docker 内部网络（`expose`）。

---

## 6. 首批精选课入库与发布操作

1. **管理员登录获取 Token**：
   ```bash
   curl -sS -X POST https://<你的域名>/api/auth/login \
     -H 'Content-Type: application/json' \
     -d '{"username":"admin","password":"<SLUSHAY_ADMIN_PASSWORD>"}'
   ```
2. **查看或新增主题模块**：
   - `GET /api/catalog/topics?language_code=ru`（已内置 `news / daily / film / culture / podcast / exam`）
   - 如需自定义主题：`POST /api/catalog/topics`
3. **导入原课并校对字幕/翻译**，完成后触发**一键转码上传 S3 并发布到精选库**：
   ```bash
   curl -sS -X POST https://<你的域名>/api/catalog/lessons/<VIDEO_ID>/publish \
     -H "Authorization: Bearer <ADMIN_ACCESS_TOKEN>" \
     -H 'Content-Type: application/json' \
     -d '{"topic_slug":"daily","cefr_level":"B1","catalog_order":1,"include_video":true,"sync":false}'
   ```
4. **免翻墙播放与只读隔离验收**：
   - 使用邀请码注册普通测试账号登录；
   - `GET /api/catalog/lessons?language_code=ru` 确认可见该精选课且 `media_audio_available=true`；
   - `GET /api/videos/<VIDEO_ID>/media?mode=audio&resolve=json` 确认返回 S3 签名 URL（`source="s3"`），或在未配置 S3 时带 `Range: bytes=0-1023` 返回 `206 Partial Content`；
   - 普通账号 `PATCH /api/videos/<VIDEO_ID>` 改 `last_position_ms` 返回 `200`，改 `title` 或 `DELETE` 返回 `403`。

---

## 7. SQLite 定时热备与灾备恢复

### 每日自动热备（crontab）
在 VPS 宿主机添加定时任务（每日凌晨 03:30 在容器内执行热备并自动上传 S3 `backups/db/`）：

```cron
30 3 * * * cd /opt/slushay && docker compose exec -T app python /app/deploy/scripts/hot_backup.py --db /app/data/slushay.db --out-dir /app/data/backups --keep 14 --upload-s3 >> /var/log/slushay-backup.log 2>&1
```

### 恢复演练
```bash
cd /opt/slushay
docker compose stop app
cp data/slushay.db data/slushay.db.before-restore
gunzip -c data/backups/slushay-hot-<timestamp>.db.gz > data/slushay.db
rm -f data/slushay.db-wal data/slushay.db-shm
chown 10001:10001 data/slushay.db
docker compose start app
curl -fsS https://<你的域名>/api/health
```

---

## 8. 常见问题排障

- **容器反复 OOM**：检查 `.env` 是否设置 `SLUSHAY_DISABLE_ASR=1`，且 `docker-compose.yml` 保留 `--workers 1` 与 `mem_limit: 1400m`。
- **S3 签名链接 403 / 域名错误**：腾讯云 COS 与阿里云 OSS 必须将 `SLUSHAY_S3_ADDRESSING_STYLE` 设为 `virtual`，并核对服务器系统时钟（NTP）未漂移。
- **移动端 App 请求报 CORS 错误**：在 `SLUSHAY_ALLOWED_ORIGINS` 中加入 `capacitor://localhost,http://localhost` 与实际 HTTPS 域名（不要填 `*`）。
- **Caddy 无法签发证书**：确认 DNS A 记录已生效、防火墙放行 TCP `80/443`（以及 UDP `443`），查看 `docker compose logs caddy`。
