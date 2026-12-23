# Слушай (Slushay) Android App 落地架构与分阶段执行方案

> 基线提交：`Vania-YUE/slushay` `main` @ `655cca8`（2026-12-23）  
> 适用范围：Android 优先 + 保留网页端、自用与小圈子（邀请码模式）、**内置免翻墙主题精选视频库（每日听力模式）** + 多平台个人导入（YouTube / B站 / 播客 / 本地媒体）

---

## 1. 现状盘点（已有资产 vs 缺口）

### 已有可直接复用的底座
- **核心学习能力完整**：俄/西/英三语共用主链路、多级字幕获取、本地音视频与文字记录导入、自然语义断句、防抢跑逐词同步、权威重音、俄语手写体词卡、离线词典（`ru_stress_lexicon.db` 145.7 MB、`dabruks.db` 81.8 MB、`freedict_rus_eng.db` 8.3 MB、`ru_gloss_lexicon.db` 6.7 MB，合计 ~242 MB）、语料库复习、Video Insights 词块提炼。
- **原生 HTML5 播放器已实现**：[LocalMediaAdapter](../frontend/src/media/localMediaAdapter.ts) 已完整实现 `PlayerAdapter` 协议（毫秒级 `currentTime` / `seek` / `playbackRate`），可直接承接自托管 MP4/M4A 音视频流并保持 100% 逐词同步与点词精听。
- **多账号租户与配额已就绪**：[backend/app/routers/auth.py](../backend/app/routers/auth.py) 已实现账号隔离、JWT HS256 鉴权、邀请码注册（`SLUSHAY_REGISTRATION=invite`）与每日 AI/ASR 配额。
- **移动端基础布局已就绪**：5 档视口含 `390×844` 窄屏适配、[frontend/public/manifest.webmanifest](../frontend/public/manifest.webmanifest) 与多尺寸图标。

### App 化、多平台与内置资源库关键缺口
1. **缺少公共精选教材层**：当前所有课程均为 `user_id` 私有，缺少“管理员加工一份、小圈子共享只读教材 + 每人独立进度/生词/笔记”的主题频道与专辑目录模型。
2. **缺少对象存储媒体托管层**：尚未接入 S3 兼容对象存储（Cloudflare R2 / 腾讯云 COS / 阿里云 OSS）来托管内置精选课的 MP4 视频与 M4A 音频，国内用户无法免翻墙直连秒播。
3. **视频源强耦合 YouTube**：[backend/app/db.py](../backend/app/db.py) 的 `videos` 表和 [backend/app/routers/videos.py](../backend/app/routers/videos.py) 当前假设所有在线课程都是 `youtube_id`（`extract_youtube_id`、`i.ytimg.com`），需无损解耦以同时支持自托管精选视频、B站（`BV/b23.tv`/分 P）、播客与直链。
4. **国内站 iframe 不可控**：B站等国内视频站的官方外链 iframe 不提供跨域 JS 播放控制接口，无法驱动逐词同步，必须通过服务端音频主轨 + 按需视频流代理接入原生 HTML5 `PlayerAdapter`。
5. **登录持久化与跨源配置**：[frontend/src/api/session.ts](../frontend/src/api/session.ts) 将 JWT 存在 `sessionStorage` 且相对路径 `/api/...` + `same-origin`，手机杀后台即掉登录且无法直连独立云端域名。
6. **云端 ASR 与移动端交互**：2C2G VPS 跑本地 `faster-whisper` 易 OOM，需接入云端廉价 Whisper API；触屏精听手势、轻量离线缓存与 Capacitor Android 分享导入待补齐。

---

## 2. 最终技术决策矩阵

| 维度 | 决策 | 关键理由 |
| :--- | :--- | :--- |
| **目标平台与受众** | Android 优先 + 保留网页端；自用与小圈子（邀请码） | 零商店审核、零 Mac / \$99 苹果年费门槛，复用现有多租户与配额 |
| **核心内容形态（双 Tab）** | **Tab 1「精选发现」**：类每日英语/西语听力，按语言（俄/西/英）→ 主题模块（新闻时事、日常对话、影视访谈、文学文化、播客电台等）+ 难度（A1–C1）浏览，点开即播；<br>**Tab 2「我的书架」**：最近在学 + 保留自定义导入（B站 / YouTube / 播客 / 本地文件） | 新用户零门槛开箱即学、国内彻底免翻墙；重度学习者仍保留自由导入能力 |
| **精选视频托管（免翻墙核心）** | 管理员后台一键加工并将完整 **MP4 视频（480p/720p）+ 省流 M4A 音频**上传至 **S3 兼容对象存储**（Cloudflare R2 / 腾讯云 COS / 阿里云 OSS），前端直连签名 URL / CDN 播放 | 彻底规避国内访问 YouTube 翻墙问题；不占 VPS 硬盘与带宽；统一 S3 接口，随时可换云厂商 |
| **共享教材与私有进度隔离** | 精选课程的字幕、词轴、重音、三语翻译、Insights 全员只读共享（只花一次 ASR/翻译费）；每个用户的进度、倍速、生词、收藏、笔记、复习曲线按 `user_id` 独立隔离 | 极低数据库膨胀与 AI 费用，兼顾高质量人工微调教材与个性化精听 |
| **后端部署与域名** | **国内便宜域名**（如 `.top` / `.xyz`）+ **海外亚太 2C2G VPS**（优先香港 / 新加坡 / 日本）跑 FastAPI + SQLite WAL + 242 MB 离线词典 + Caddy 自动 HTTPS | 域名指向海外 VPS **免 ICP 备案**；亚太节点同时兼顾国内直连、B站与 YouTube/Groq 连通性 |
| **个人导入与 B站适配** | YouTube 沿用 IFrame API；**B站（含 `b23.tv`/分 P）/ 播客 / 通用站点**默认提取省流音频给 `LocalMediaAdapter` 播放（100% 逐词同步 + 锁屏后台听），支持按需切中码率视频画面；无 CC 字幕时自动走**云端廉价 ASR API**（Groq / OpenAI Whisper） | 解决 B站 iframe 无 JS 控制 API 及大量硬字幕问题，且 2C2G VPS 零 OOM 风险 |
| **Android 打包与能力** | **Capacitor** 打包 React 19 + Vite 6 前端为 `.apk`，**GitHub Actions** 自动编译签名；支持轻量离线（已学字幕/词卡/语料库复习离线看）、B站/YouTube 系统分享一键导入、精选/B站/本地音频锁屏后台精听 | Windows 本机免装重型 Android Studio，复用 100% 前端代码 |

---

## 3. 基础设施与月度成本预算（参考）

1. **域名（国内注册商，如阿里云 / 腾讯云 / 西部数码）**：`.top` / `.xyz` 首年约 ¥10–30（实名认证后 DNS 指向海外 VPS，免 ICP 备案）。
2. **海外 VPS（优先香港 / 新加坡 / 日本，2 vCPU / 2–4 GB RAM / 40+ GB SSD）**：月费约 \$5–10。
3. **S3 兼容对象存储（托管精选库音视频）**：
   - **性价比首选**：**Cloudflare R2**（每月 10 GB 免费存储 + **零出站流量费**，绑自定义域名免备案，足够存上百集精选视频+音频）；
   - **国内极速备选**：**腾讯云 COS / 阿里云 OSS**（国内直连秒开、按量流量约 ¥0.2–0.5/GB；通过统一 S3 SDK 封装，改 4 个环境变量即可无缝切换）。
4. **HTTPS 反向代理**：Caddy 单容器自动签发与续签 Let's Encrypt 证书。
5. **云端 ASR API**：Groq `whisper-large-v3-turbo` 或 OpenAI `whisper-1`（管理员加工精选课 + 个人导入硬字幕课共用）。

---

## 4. 分阶段执行路线

### Phase 1：后端云端化 + 多视频源解耦 + 精选资源库与 S3 托管底座（预计 4–5 天）
**代码改造点**：
- **数据模型无损增量迁移**（[backend/app/db.py](../backend/app/db.py)）：
  - `videos` 表增量新增：`source_platform`（`catalog | youtube | bilibili | podcast | generic | local`，存量回填 `youtube`）、`source_id`（存量回填 `youtube_id`，保留原列兼容）、`source_meta_json`、`visibility`（`private | catalog`）、`topic_slug`、`cefr_level`、`catalog_order`、`published_at`、`media_audio_key`、`media_video_key`、`cover_key`。
  - 新增 `catalog_topics` 表（按语言管理主题模块：名称、简介、图标/色标、排序，如新闻时事 / 日常对话 / 影视访谈 / 文学文化 / 播客电台 / 考级备考）。
  - 新增 `user_lesson_state` 表（`(user_id, video_id)` 存每个用户对精选课的播放进度、倍速、字幕偏移、是否加入书架，**不复制正文与词轴**），同时让 `corpus` / `vocab` / `notes` / `reviews` 支持直接关联只读的 `catalog` 课程。
  - 新增 `refresh_tokens` 表支持多端 30 天滚动持久登录与单端吊销。
- **S3 兼容对象存储服务**（新增 `backend/app/services/object_storage.py`）：
  - 统一 S3 协议封装（支持 Cloudflare R2 / 腾讯云 COS / 阿里云 OSS / 本地磁盘降级），提供上传、按需生成短效签名播放 URL（支持 HTTP Range 拖拽）与删除清理。
- **管理员一键入库与精选发布流水线**（新增 `backend/app/routers/catalog.py`）：
  - 管理员在网页端可对任意已导入的 YouTube / B站 / 播客 / 本地视频，一键触发**「转码/封装并发布到精选库」**：提取 `m4a` 省流音频 + 压缩 `480p/720p H.264 MP4`（faststart 优化首帧秒开）+ 封面图一并上传至 S3，标记为 `visibility='catalog'` 并归入指定语言、主题模块与难度等级。
  - 公开只读接口：`GET /api/catalog/topics?language_code=...`、`GET /api/catalog/lessons?language_code=...&topic=...&level=...`、`GET /api/videos/{id}/media?mode=audio|video`（精选课直接返回 S3 签名直链/重定向，不经过 VPS 中转流量！个人导入的 B站/播客课走 VPS Range 代理 + LRU 磁盘缓存）。
- **多平台源抽象 + 云端 ASR + 持久化认证 + Docker 包**：
  - 新增 `backend/app/services/media_sources/`（`YouTubeProvider`、`BilibiliProvider` 含 `BV/b23.tv`/分 P 与可选 `SESSDATA`、`GenericYtDlpProvider`、`DirectMediaProvider`），统一汇入现有断句/词轴/重音/翻译主链路。
  - [auth.py](../backend/app/routers/auth.py) 增加 `POST /api/auth/refresh`、`POST /api/auth/logout`；[main.py](../backend/app/main.py) 支持 `SLUSHAY_ALLOWED_ORIGINS`；[asr.py](../backend/app/services/asr.py) 接入 `SLUSHAY_ASR_PROVIDER=groq|openai|local`。
  - 新增 `Dockerfile`、`docker-compose.yml`（FastAPI + Caddy + `/data` 卷）与 `sqlite3.Connection.backup()` 定时热备脚本。

**验收标准**：
- `pytest` 全量通过：覆盖精选库权限隔离（多用户共享教材 + 独立进度/收藏/生词、普通用户不可改写精选正文）、S3 上传/签名 URL mock、多平台 URL 解析（YouTube/B站/播客）、Refresh Token 轮换、云端 ASR mock 及存量 YouTube 数据零回归。

---

### Phase 2：VPS + S3 对象存储上线与首批精选课入库（预计 1 天）
**执行步骤**：
1. 备好国内便宜域名 + 亚太海外 2C2G VPS + 对象存储桶（Cloudflare R2 或腾讯云 COS / 阿里云 OSS）。
2. 配置 `.env` 并部署 `docker compose up -d`，确认 Caddy 自动签出 HTTPS 证书。
3. 迁移本机离线词典库（`ru_stress_lexicon.db` 等 ~242 MB）及可选的本机 `slushay.db`。
4. 管理员在网页端先加工并发布 **5–10 节示范精选课**（覆盖俄/西/英与不同主题模块），测试国内手机**不开梯子**直接播放视频、拖动进度条、切换音频/视频模式、点词查词。

**验收标准**：
- 国内手机无 VPN 打开 `https://<你的域名>`：精选主题模块秒开，视频 2 秒内起播且拖动流畅，逐词高亮与点词重播准确。

---

### Phase 3：双 Tab 移动 UI、触屏精听、音画切换与轻量离线（预计 4–5 天）
**代码改造点**：
- **移动端双 Tab 首页**：
  - **「精选发现」Tab**（默认首页）：顶部语言切换（俄/西/英）→ 主题模块网格/横向频道（新闻时事、日常对话、影视访谈、文学文化、播客电台等）→ 难度筛选（A1–C1）与课程卡片（封面、时长、难度徽标、学习进度条），点击即进入精听工作台。
  - **「我的书架」Tab**：最近在学（含已打开的精选课与个人课）+ 「导入新课」入口（支持粘贴 B站 / YouTube / 播客分享文案或上传本地音视频）+ 语料库与复习入口。
  - **管理员发布弹窗**（仅 `admin` 可见）：在课程卡片/工作台一键选择主题、难度并发布/下架到精选库。
- **统一多源播放器与音画无缝切换**：
  - 精选托管课与 B站/播客课共用基于 [LocalMediaAdapter](../frontend/src/media/localMediaAdapter.ts) 的 `StreamMediaAdapter`，支持「视频画面模式 ↔ 省流音频模式」一键切换且保持毫秒进度与倍速，内置 S3 签名 URL 过期自动续签。
- **前端会话持久化与触屏精听**：
  - 改造 [session.ts](../frontend/src/api/session.ts) 支持 `VITE_API_BASE_URL`、持久化存储与 401 静默刷新。
  - 手机工作台：视频/封面吸顶 + 单手底部精听条（上一句 / 重听 / 单句循环 / 倍速 / 偏移微调）+ 点词底部抽屉词卡 + 长按选短语。
- **轻量离线层**：IndexedDB 缓存最近打开过的课程字幕、词卡、主题目录与语料库列表，断网时支持离线阅读字幕与语料库复习。

**验收标准**：
- `npm run typecheck && npm run test && npm run build` 全部通过。
- 390×844 模拟与手机真机实测：双 Tab 流畅无溢出、精选课免翻墙播放与音画切换不断进度、杀后台不掉登录、断网可复习语料库。

---

### Phase 4：Capacitor Android APK + 跨平台分享导入 + 自动构建（预计 2–3 天）
**代码改造点**：
- 初始化 Capacitor Android 工程（`frontend/capacitor.config.ts` + `frontend/android/`），接入 `@capacitor/preferences`、`@capacitor/app`。
- Android `ACTION_SEND` 系统分享导入：从 **B站 App** 或 **YouTube App** 点「分享 → Слушай」自动抽链接建课。
- **锁屏后台精听**：所有精选托管课音频模式、B站音频模式及本地音频接入 Media Session 元数据与音频焦点，实现息屏续播与通知栏控制（仅 YouTube IFrame 维持前台精听）。
- 新增 `.github/workflows/android-apk.yml`，打 Tag 自动构建并发布签名 Release `.apk`。

**验收标准**：
- GitHub Actions 一次产出可安装签名 APK。
- 安卓真机无 VPN 实测：安装 APK → 在「精选发现」选主题直接看视频/切音频锁屏精听 → 从 B站 App 分享视频一键入个人书架 → 飞行模式下复习生词与查看字幕。

---

### Phase 5：小圈子试运行与内容运营扩展（按需）
- **应用内更新提示**：启动时检查最新 GitHub Release，一键跳转下载新版 APK。
- **精选课持续更新流**：可进一步加「每日一句 / 本周新课」置顶卡片、批量导入整个播客 RSS 频道自动定时拉新集。
- **V2 候选项**：精选课离线音视频整集下载（彻底无网通勤精听）、多端复习提醒、iOS 适配。

---

## 5. 关键风险与防坑清单

1. **视频首帧速度与体积控制**：发布到精选库的 MP4 务必用 `ffmpeg -movflags +faststart` 把 `moov` 元数据前置并压到 480p/720p（码率 ~600–1000 kbps，10 分钟约 45–70 MB），否则手机拖动进度条会卡顿。
2. **版权与小圈子边界**：内置精选库仅面向**受邀请码保护的小圈子私有学习**，不对外公开传播或商业售卖第三方受版权保护的完整视频；若未来面向公开市场，需切换为 CC 协议内容、开源播客、公版文学朗读或授权合作内容。
3. **对象存储流量安全**：S3 桶设为**私有读写**，播放时由后端按登录态签发短效（如 2 小时）Presigned URL，防止直链被外部盗刷流量。
4. **B站硬字幕与个人导入兜底**：B站读不到 CC 字幕时自动回落云端 Whisper API；强反爬站点提示下载后本地导入，不绕过付费墙或人机校验。
5. **SQLite 热备与 APK 签名**：VPS 定时用 `sqlite3.Connection.backup()` 热备并同步到 S3 私有备份桶；Release Keystore 双份备份，避免升级无法覆盖安装。
