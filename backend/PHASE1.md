# Slushay 多用户后端

在 backend 目录用 `uv sync --locked --inexact` 安装依赖。沿用 Python 3.12、单进程 Uvicorn 和 SQLite WAL。首次打开旧库时，服务在同级 backups 目录创建 SQLite 全量备份，将 18 张旧表归入 admin，再事务提交版本 2。迁移前停止其他写入进程。全库备份包含个人数据和已保存的服务密钥，请限制文件访问。

## 启动方式

- 默认 `SLUSHAY_AUTH_MODE=local`，仅供本机直接访问。页面无需登录。请勿把此模式接入反向代理、Tunnel 或其他网络入口。
- 对外公测先设 `SLUSHAY_AUTH_MODE=multi`，用 HTTPS 入口。设置 `SLUSHAY_JWT_SECRET` 为至少 32 字节的随机密钥。首次启用时通过 `SLUSHAY_ADMIN_PASSWORD` 为 admin 设置 10–256 字符的强密码。密码哈希入库后可撤下这项环境变量，重启不会覆盖密码。
- `SLUSHAY_REGISTRATION` 支持 closed、invite（默认）和 open。invite 需要非空的 `SLUSHAY_INVITE_CODE`，属于可重复使用的共享邀请码。请在启动进程的环境中提供配置，避免提交密钥。
- 多用户模式直接显示登录页。新用户选择「注册」，按站点要求输入邀请码，注册成功后自动登录。用户名支持 3–64 位拉丁字母、数字、点、下划线和短横线。登录凭据保存在当前标签页的 sessionStorage 中，有效期 24 小时。「设置 → 账号与额度」可查看剩余额度和退出登录。
- 接口包括 POST `/api/auth/register`（username、password、可选 invite_code）和 POST `/api/auth/login`（username、password）。后续业务请求携带 `Authorization: Bearer <access_token>`。GET `/api/auth/me` 读取账号，GET `/api/quota/me` 读取配额。
- 多用户模式下，YouTube 代理及全局自动补全配置仅限管理员。个人 JSON 导出排除账号、额度、服务密钥和系统配置。恢复会替换当前账号的学习数据，并重新分配关联 ID，其他账号保持原样。

## 安装与离线启动

在 frontend 目录运行 `npm.cmd run build`，由 FastAPI 提供构建后的网页。在浏览器支持安装时，从设置的账号页选择「安装 Слушай」。iPhone 和 iPad 可从浏览器分享菜单添加到主屏幕。手机需要可访问的 HTTPS 多用户站点。

首次联网加载后，PWA 缓存页面、脚本、样式和图标。课程、字幕和账号接口不进入离线缓存。服务不可达时显示重连入口。运行 `backend\.venv\Scripts\python.exe qa\account_pwa.py` 可在临时库和独立 Chrome 配置中复测。

## 翻译与转写

| 服务 | 站长配置前缀 | 默认模型 | 每人每日额度 |
|---|---|---|---|
| AI 翻译 | SLUSHAY_AI | gpt-4o-mini | SLUSHAY_AI_DAILY_TOKENS 默认 50000 |
| 云端转写 | SLUSHAY_ASR | whisper-1 | SLUSHAY_ASR_DAILY_SECONDS 默认 1800 |

前缀分别追加 `_API_KEY`、`_BASE_URL`、`_MODEL`。提供 Key 后默认使用 https://api.openai.com/v1。站长 Key 只配合站长指定的地址和模型使用。按 UTC+8 自然日结算。站长翻译按输入 UTF-8 字节数加消息开销预留输入量，限制最大输出，成功后按上游 usage 结算。缺少有效用量时按预留量计。云端转写按实际解码时长向上取整到秒。余额不足返回 429。异常退出残留的预占量会在次日失效。

- POST `/api/providers` 传 name、base_url、model、api_key、service，service 可选 translation（默认）或 asr。多用户只允许 `SLUSHAY_BYOK_BASE_URLS` 中列出的 HTTPS 服务根地址，以逗号分隔，默认仅允许 https://api.openai.com/v1。用户 Key 在 SQLite 中按账号保存，列表只返回掩码。个人 Key 优先，不扣站长额度，失败不自动切换站长 Key。
- POST `/api/videos/{video_id}/captions/transcribe-cloud` 用 multipart 表单字段 file 上传音视频，可通过查询参数 provider_id 指定个人 ASR 服务。同步返回，成功后替换该课主字幕。上传和转换后的 FLAC 均限 24 MB，时长上限两小时。需支持 OpenAI 兼容的 /audio/transcriptions、verbose_json 及分段时间戳。保留原本地 Whisper 入口。YouTube 首载不调用付费转写。
- 免费翻译、离线查询、本地 Whisper 和缓存命中不扣额度。

## 后端维护

业务路由依赖 current_user。get_conn() 在请求和后台任务中建立当前用户的临时只读视图。查询使用无前缀表名。写入显式指定 main 表，UPDATE 和 DELETE 加 `user_id=current_user_id()`，INSERT 使用连接绑定的默认值。跨表引用由外键和归属触发器验证。系统连接仅用于初始化、认证、计费和全局任务调度。新后台任务用 run_owned 显式传入归属。测试使用临时库，运行 `.venv\Scripts\python.exe -m pytest -v`。
