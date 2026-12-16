# Слушай · 俄语与西班牙语精听工作台

## Windows 使用

1. 将完整目录解压到长期保存的位置。请保留原项目作为备份。发行包已包含前端构建文件，无需安装 Node 即可预览。
2. 双击 Start-Slushay.cmd。首次在新目录运行需要 uv 安装锁定的 Python 依赖，建议 Python 3.12。服务只监听本机 http://127.0.0.1:8765 。如果端口已被占用，可在 PowerShell 中运行 `./start.ps1 -Port 8766 -Open`。
3. 需要迁移旧学习记录时，先在旧版导出 JSON，在新版右上角「…」中恢复。恢复会替换当前学习数据，请先做备份。数据库为 data/slushay.db。压缩包不含个人记录、AI 密钥或虚拟环境。AI 接口和密钥需单独配置。
4. 本机预览副本已经复制接管时的原数据库。想保留预览期间的新增记录，请在预览页面导出 JSON 并在长期目录的新版中恢复。不要覆盖原始数据目录。关闭运行服务的终端或按 Ctrl+C 停止服务。

## 开始精听

- 选择 Русский 或 Español。输入可嵌入的 YouTube 链接和自定义标题。选择「导入字幕」加载同一视频的 SRT、VTT 或时间戳文本。分别导入中文和英文轨道，或设置模型后批量补全译文。添加时后台获取同语种 YouTube 原轨并逐条核对，未核对音频。遇到限流可重试，手动导入为备用。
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
