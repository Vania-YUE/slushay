# Слушай · 俄语与西班牙语精听工作台

## Windows 使用

1. 将完整目录解压到长期保存的位置。请保留原项目作为备份。发行包已包含前端构建文件，无需安装 Node 即可预览。
2. 双击 Start-Slushay.cmd。首次在新目录运行需要 uv 安装锁定的 Python 依赖，建议 Python 3.12。服务只监听本机 http://127.0.0.1:8765 。如果端口已被占用，可在 PowerShell 中运行 `./start.ps1 -Port 8766 -Open`。
3. 需要迁移旧学习记录时，先在旧版导出 JSON，在新版右上角「…」中恢复。恢复会替换当前学习数据，请先做备份。数据库为 data/slushay.db。压缩包不含个人记录、AI 密钥或虚拟环境。AI 接口和密钥需单独配置。
4. 本机预览副本已经复制接管时的原数据库。想保留预览期间的新增记录，请在预览页面导出 JSON 并在长期目录的新版中恢复。不要覆盖原始数据目录。关闭运行服务的终端或按 Ctrl+C 停止服务。

## 开始精听

- 选择 Русский 或 Español，粘贴任意常见 YouTube 视频链接（支持 `watch?v=`、`youtu.be/`、`shorts/`、`live/`、`embed/` 与分享参数）即可自动完成标题/频道解析、四级字幕获取（人工原轨优先 → 自动原轨 JSON3 词轴 → `yt-dlp` 备用提取 → 无字幕时本地 `faster-whisper` CPU INT8 语音识别）、三级质量复验、词级时间戳对齐与中英文三语翻译缓存。也支持手动导入 SRT/VTT 字幕或使用「课程修复」菜单补全历史课程。
- **单词级精听**：单击任意单词即提前约 140ms（可在「练习设置」调整）精准跳转原声播放，支持连续重复点击、实时逐词高亮、句内精听条与右键菜单（只听该词、单词循环、词+语境、循环本句、0.5x/0.75x/1x 倍速、一键收藏）；拖动鼠标划选词组查看语境翻译且不触发跳转；顶部支持 5 种显示模式（俄/西+中+英、原文+中文、原文+英文、仅原文、盲听隐藏）及单句展开/收起。
- 内置两套原创字幕共用 YouTube API 演示片，音画与练习文本无语义对应。用于体验界面、查词和时间轴。实际学习应使用自己选定的视频与匹配字幕。
- 可在单元内选择本地播放。音视频不会上传，退出或刷新后须重新选文件。选择同一时间轴的媒体，进度按学习单元记录。
- 点击句前按钮精听，按 L 循环、P 句末暂停、R 重听。手动浏览后可以恢复跟随。点词或划选短语，点击星标或笔记入口保存。进入个人语料库查看笔记及复习。复习间隔为 10 分钟、1 天或 7 天。
- 无密钥时仅显示本地已收录释义。语音使用浏览器可用的语音服务。配置模型后查词和翻译可发送选中内容及上下文给对应服务。配置保存在本机 SQLite，请保护数据库。

## 开发

前端 frontend 中运行 npm ci、npm run typecheck、npm run test、npm run build。后端 backend 中运行 uv sync --frozen 和 uv run python -m pytest -q。改动前端后可在根目录运行 ./start.ps1 -Rebuild。
前端 smoke.cjs 需要单独可用的 Playwright 和 Chrome，使用空白的专用测试数据库及 18768 端口。详见 PROJECT_STATUS.md。当前状态以根目录文档为准，docs 中早期文档供追溯。

## 文档索引
- [产品说明](docs/PRODUCT.md)
- [开源项目源码调研](docs/OPEN_SOURCE_RESEARCH.md)
- [二次开发与架构决策](docs/ARCHITECTURE_DECISION.md)
- [系统架构](docs/ARCHITECTURE.md)
- [数据模型](docs/DATA_MODEL.md)
- [API 契约](docs/API_CONTRACTS.md)
- [任务清单](docs/TASKS.md)
- [测试与验收报告](docs/TEST_REPORT.md)
- [路线图](docs/ROADMAP.md)
- [更新日志](docs/CHANGELOG.md)

## 致谢与数据许可
- 俄语形态分析基于 `pymorphy3`（MIT）与 OpenCorpora 词典（CC BY-SA 3.0）。
