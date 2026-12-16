# Goal · 持续交付
- [x] 核对原始资料，运行 Chrome 基线
- [x] 双语学习路径与离线媒体
- [x] 视觉与五种窗口实测
- [x] 收藏、笔记、复习与恢复
- [x] 类型、构建、测试与外部依赖记录
- [x] 统一运行目录与桌面快捷方式至 `http://127.0.0.1:8765/`
- [x] 多级 YouTube 字幕提取（L1 人工 / L2 自动 JSON3 / L3 yt-dlp / L4 faster-whisper CPU INT8）与三级复验
- [x] 修复三语字幕（原文 + 中文 + 英文）、5 种显示模式与历史课程（`4IdB6b7ERc4`）无损补全
- [x] 单词级精听系统（点击单词精准跳转、逐词高亮、单词循环/只听/语境、划选防误触）
- [x] 接入本地 Agent HUD 并落地永久多 Agent 协作记忆体系（`AGENTS.md` + `.agent/*`）
- [x] 自然语义断句引擎（`SemanticSentenceSegmenter` + `SentenceIntegrityValidator`）与非破坏性老课程升级预览
- [x] OpenRussian (CC BY-SA 4.0) 权威离线俄语重音词典 + `RussianStressResolver` + 484 例金标测试 + 前端重音核验/纯文本复制/人工纠错
- [x] P0 根治 YouTube 字幕 15% 卡死（阶段进度、心跳超时自动释放、75s 预算、取消任务、18 类错误码与脱敏诊断面板、`socksio`/`PySocks`、JSON3 对齐容错）
- [x] 左下角多义项+带重音变格/变位小词典与全视频连续三语自动降级（`#study/4` 303/303 已补全）

- [ ] 在开放语料（播客口语、新闻专有名词）上持续扩充独立于 OpenRussian 的人工校对金标集
- [ ] 在用户需要时一键对历史课程执行事务级语义断句升级（目前保留原 396 句并在弹窗中随时可预览/应用/回滚）
- [ ] 在可用 Edge、Firefox、Safari 及真机上复测；验证干净 Windows 环境首次安装
- [ ] 探索可选登录态/自备本地音视频的无缝 Whisper 强制对齐工作流
