# 2026-12-16
- 沿用现有技术栈与语言适配器。隔离测试 DB，与原用户文件分开。
- 参考 Dark Mode Design 的 Appetite UI 和 Bencho 的 Search、Tab Bar、Selection Actions，采用自写 CSS 和已有 Lucide。深灰底、薄荷强调、降低动态偏好、移动优先保证字幕可操作性。
- HTML5 本地媒体通过 blob URL 在本机播放。无需上传文件或持久化大文件。
- 未配置翻译服务时保留真实词表和导入译文。

# 2026-12-17
- **唯一正式项目与协作协议**：固定 `d:\clushay（语言学习）` 与端口 `8765` 为唯一正式环境；建立 `AGENTS.md` 与 `.agent/*` 永久协作记忆，通过本机 Agent HUD MCP 真实派发任务至 Codex，并严格遵循单写者文件边界。
- **语义断句选型**：引入纯 Python MIT 依赖 `razdel==0.5.0` 叠加确定性标点/时间/缩写/问答规则与 `pymorphy3` 句法保护，拒绝 `wtpsplit` / `spaCy` / `Stanza` 等百 MB–GB 级重型推理框架，确保桌面端轻量常驻（~98 MB RSS）。
- **俄语重音数据源与许可证**：采用 OpenRussian（`Badestrand/russian-dictionary`，CC BY-SA 4.0）完整屈折变化表编译为本地只读 SQLite `data/ru_stress_lexicon.db`（822,879 行），严禁复用 AGPL 源码（如 `Vuizur/add-stress-to-epub`），严禁 AI 编造或神经网络预测标为已验证；正文默认仅显示 `VERIFIED`。
- **老课程保护策略**：所有旧课程升级先走非破坏性预览（`upgrade-preview`），应用走事务与 `SentenceIntegrityValidator` 强校验，失败回滚；`raw_cues.words_json` 永久保存原始真实词级时间戳，支持一键恢复原始字幕。
- **字幕获取四级顺序与渐进增强隔离**：确立 `Provider 0 (local_cache) → Provider 1 (youtube-transcript-api 原语言人工/自动，成功即止绝不调用 yt-dlp) → Provider 2 (yt-dlp 直接读取 json3/vtt，不强制转 SRT/FFmpeg) → Provider 3 (本地 faster-whisper / 粘贴 YouTube 文字记录 / SRT·VTT)`；遇 HTTP 429、`PoTokenRequired` 或 HTML 拦截页立即中止该来源重复请求；基础字幕保存后立即置 `ready`，翻译与词轴对齐作为隔离后台增强运行，失败绝不回滚或置失败基础字幕。
- **外部工具合规边界**：DownSub / SaveSubs 仅作为可选手动外部链接展示，严禁自动向第三方提交用户视频链接；严禁读取浏览器 Cookie、登录态或绕过 YouTube 人机验证。
