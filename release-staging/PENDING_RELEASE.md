# Pending Release Notes（待发布更新包前兆）

> **当前已发布最新安装包基线**：`v1.0.11`（2026-12-29）
> **状态**：正在累积下一版本（`v1.0.12` 候选）变更；用户未明确要求发版前，所有日常小更新只推送 `main` 并在此登记，不打安装包、不发 GitHub Release。

---

## Features / 新增功能
<!-- 格式：- [YYYY-MM-DD] (<short-sha>) 简明面向用户说明（涉及模块） -->
- [2026-12-29] (7a87760) 首页和精听台新增苏联构成主义与黑白 35mm 电影主题，可独立选择并记住视频封面滤镜，支持减少动态效果（frontend/src/theme、LibraryView、WorkbenchView、Brand）。
- [2026-12-29] (55f0dd2) 电影主题的 12 格胶片可点击播放三部电影的无声原片片段，隐藏深浅色切换键；构成主义横幅新增双人喇叭和俄语飞字（ThemeToggleButton、Appearance、theme/reels）。

## Improvements / 体验与界面优化
- [2026-12-29] (1c0d14d) 重绘构成主义海报与 35mm 电影主题，新增人像拼贴、12 格原创电影画面、逐字笔画与默片字幕卡动效，支持减少动态效果（Brand、Appearance、editions.css）。
- [2026-12-29] (a0ee030) 电影主题移除工具和字幕方框，加入跳动胶片颗粒并更换精选发现背景；构成主义横幅支持悬停联动、点击换构图和键盘操作（Appearance、editions.css、grain.svg）。
- [2026-12-29] (8271581) 三部电影的 12 个画格支持点击放大、邻格让位和移出复位，原片延长到 14–15 秒；构成主义横幅与标志改用六张老海报的撕纸拼字（Appearance、Brand、editions.css、reels、paper）。
- [2026-12-29] (e567917) 35mm 电影主题顶部胶片 12 个画格升级为纯悬停放映：移入即停卷并经 150ms 防误触延迟后 350ms 丝滑放大、邻格让位并静音循环播放原片，移出自动收回并续卷；移除多余播放三角图标，防抖防裁切，保留触屏点击与键盘操作（Appearance、editions.css、word_seek.py）。
- [2026-12-29] (be606e0) 优化苏联黑白 35mm 电影与苏联构成主义主题的桌面工作台媒体栏布局：收紧顶部胶片/海报带与进度条留白，将播放控制与音量倍速合并为紧凑单行（并支持窄栏自适应及移除构成主义静音键重复边框），查词面板展开时自适应收窄视频最大高度并精简词卡吸顶头部与手写体行高，确保下方单词释义与掌握程度栏完整可见不被遮挡（editions.css）。

## Fixes / 缺陷修复
- [2026-12-29] (f32437d) 修复 YouTube 嵌入报错 `101/150/153` 与 B 站视频无法播放：为 YouTube iframe 补齐 `referrerPolicy` 并在嵌入受限时自动切换为本地直连流播放（支持代理与视频→音频自动降级），同时为 B 站实现免登录、免 ffmpeg 的 WBI 直链 MP4 视频播放（bilibili_provider、youtube_provider、catalog、playerAdapter、streamMediaAdapter、WorkbenchView）。
- [2026-12-29] (87936ad) 增强多机环境兼容性：自动识别 Windows 系统代理（含 SOCKS 规范化）供 YouTube 字幕与直连流使用、在页面首部设置 `strict-origin-when-cross-origin` 减少 YouTube `150/153` 误拦截，并实现 B 站链接粘贴即解析真实标题/UP主/封面与缓存自动回填（youtube、videos、catalog、index.html）。

## Packaging & Notes / 打包与注意事项
- 发版整理时请合并同类项并删除 `_（暂无）_` 占位行，整理入 `CHANGELOG.md` 后重置本文件。
