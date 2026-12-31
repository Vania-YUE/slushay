# CHANGELOG.md — Слушай 版本演进记录

## [v1.0.30] 2027-01-01 · 精听点词与续学位置修复、可选匿名使用数据分享

- **修复点词倒跳到前一句（词时间戳越界）**：后端补时流程在保留句内有效真实词轴的前提下，先清理越界或倒序的异常词锚点并在句内平滑重插；前端点词跳转始终钳制在当前句 `[句首, 句尾]` 范围内，杜绝普通点词跨句回跳（上下文复读模式保留原前看体验）。
- **修复媒体未就绪时点字幕覆盖原有续学位置**：播放器适配器统一提供媒体就绪状态检查；媒体未加载或加载失败时点击单词/句子仍可正常查词与高亮，但不再改写课程原有 `last_position_ms` 续学位置；媒体就绪正常播放后照常保存进度。
- **新增可选「匿名使用数据分享」（默认关闭）**：首次打开时提供可自由拒绝或接受的透明提示，并支持展开预览实际发送的纯 JSON；仅汇总纯粹使用统计（版本号、系统大类、语种/主题偏好、导入类型及功能/报错计数），**绝不采集任何视频链接、标题、本地文件路径、字幕、生词笔记、用户名、IP 或设备 ID**，在「设置 → 偏好」中可随时开关与预览。

## [v1.0.29] 2027-01-01 · 修复首次安装的示例字幕和离线词典

- 修复空书架点击「打开字幕示例」提示文件缺失的问题。俄语、西班牙语和英语示例及配套译文随应用安装和更新。
- Windows Full 完整版补齐大俄汉、FreeDict 俄英、ECDICT、Open English WordNet 和三套维基词典，保留俄语重音及释义库。缺少必备词库时停止打包。

首次安装请选择 Full 或 Lite。旧版用户若缺离线词库，请用 Full 安装包覆盖升级，增量补丁仅更新程序和示例字幕，不包含大型词库。

## [v1.0.28] 2026-12-31 · 源码模式应用内一键真重启与发版校验修复

- **源码模式应用内自动重启**：修复源码运行模式（`git_source`）拉取新版本后点击「重启以更新」仅刷新前端页面、不重启后端导致更新横幅反复卡住的问题；更新就绪后先执行 SQLite WAL 刷盘保护，再通过独立重启进程重启本地 `uvicorn` 并在服务恢复后原地自动刷新。
- **发版校验文件合并修复**：修复 Windows 发版流水线在 macOS 预编译包先上传 `SHA256SUMS.txt` 后跳过合并 Windows 校验码、导致应用内增量补丁校验提示「未找到文件」的问题。

## [v1.0.27] 2026-12-31 · 更新入口默认后台下载与构成主义主题精简

- **应用内更新体验优化**：修复新版本发版初期 Windows 安装包尚未上传完毕时提前弹出外部 GitHub 下载链接的问题，并移除顶部更新按钮与通知栏的外部跳转链接；Windows 安装版顶栏从一开始即明确提示「后台下载」，点击直接在应用内后台下载与更新，并在 GitHub API 限流回退路径下继续支持自动识别增量补丁。
- **构成主义主题精简**：移除构成主义主题下的昼夜切换按钮，避免点击后意外切回经典主题；仅在经典主题保留深浅色切换，各主题间继续通过调色盘按钮切换。

## [v1.0.26] 2026-12-31 · 统一本地数据存储、无损合并与本地音视频持久化

- **统一默认本地数据目录与自动迁入**：非 Docker 环境下，源码启动与桌面安装包统一读写系统用户数据目录（Windows `%LOCALAPPDATA%\Slushay\data\slushay.db`、macOS `~/Library/Application Support/Slushay/data/slushay.db`），词典目录同步跟随。首次切换到统一目录时，自动将已有项目目录旧库经校验后无损迁入，杜绝切换环境或升级后“保存的视频不见了”。
- **历史多库探测与一键无损合并**：若本机存在历史遗留的另一处本地数据库且包含未导入课程，首页书架与「设置 → 偏好」会自动提示并支持一键无损合并（按课程与语料去重，合并前自动备份快照）。
- **本地音视频持久化保存**：精听工作台通过「本地播放」选择的 MP4/MP3 等本地文件会自动保存到本地数据目录，刷新或重新打开课程后自动恢复播放；切回在线源或删除课程时自动清理磁盘文件。
- **每日自动快照与关机刷盘保护**：本地模式每日自动轮转保留最近 5 份经校验的 SQLite 快照，恢复备份前自动留存 `pre-restore` 快照，导出/恢复补全书架状态与精选课笔记；关机与桌面版 `--stop` 先尝试优雅退出并执行 `PRAGMA wal_checkpoint(TRUNCATE)`，同时在「设置 → 偏好」展示当前数据库路径、容量与一键快照入口。

## [v1.0.25] 2026-12-31 · 互动海报、电影胶片与离线更新

- 构成主义首页新增红楔飞行、冰场接力、航空编队三套海报，每 30 秒轮换。顶栏与两侧持续联动，鼠标移入可加速，点击可重播当前动效。长书架滚到底仍显示两侧拼贴，支持系统减少动态效果。
- 电影艺术主题采用圆角胶片齿孔，修复首页和精听台悬停放映时的画面拉伸，更新《一一》的预览片段。
- Windows 安装版新增「设置 → 偏好 → 导入离线补丁」。可导入官方 AppPatch ZIP，应用会核对版本、依赖和完整性，重启前自动备份。首次使用此入口需先升级至本版。

## [v1.0.24] 2026-12-31 · 「电影艺术」主题、复古放映机单格换片台与胶片悬停防抖

- **「电影艺术」主题与新增艺术电影切片库**。原「苏联黑白电影」主题升级为「电影艺术」，保留 12 支经典苏联蒙太奇切片，并新增 3 支世界艺术电影代表作切片：让-吕克·戈达尔《精疲力尽》（1960，车内高频跳切）、杨德昌《一一》（2000，婷婷枕在婆婆膝上）与费德里科·费里尼《八部半》（1963，开场云端凌空梦境）。
- **复古 35mm 放映机按钮与单格定制剪辑台**。切换到「电影艺术」主题后，首页顶栏显示写实双片盘 35mm 放映机图标与「放映机」标签；点击打开带装卷开机与胶卷送入投影动效的换片台，支持 12 个胶片槽位任意单格独立替换（可只换 1 格或任意几格）、片库悬停静音预览、单格撤销与本地持久化保存。
- **胶片条快速滑切悬停防抖修复**。补齐未展开邻格的竖向全高与接缝热区、扩大展开态光标缓冲边距，并在移出收拢期间保留静止光标防误触保护，消除鼠标从一个切片快速滑向相邻切片时反复弹跳抖动的问题；同时将视频填充改为 `object-fit: cover` 避免宽银幕画面拉伸变形。

## [v1.0.23] 2026-12-31 · 新用户首页三主题公告栏

- **新用户使用前须知公告栏**。新用户首次打开首页时居中展示使用须知（含 YouTube 推荐与节点说明、语种与 macOS 测试版状态、5–6 MB 增量热更新与 QQ 1736660235 反馈入口），完整适配经典、苏联构成主义与苏联黑白 35mm 电影三套主题；支持右上角关闭、「我知道了」主题胶囊关闭本次，以及「不再提示」永久隐藏。

## [v1.0.22] 2026-12-31 · 西语点词精准定位与播放自动回正字幕

- **西语与多语点词定位精度**。修正西语音节、双元音、静音 `qu/gu`、轻读虚词与 `[risas]` 等舞台标记的时长估算，改进跨句边界全局对齐；修复 `yt-dlp` `json3` 词轴解析，并在 YouTube 429 限流时自动回退本地已缓存 Whisper 离线逐词对齐。前端点词增加句首下界钳制、点击即时高亮与 YouTube 跳转防旧时间戳回弹。
- **点击播放自动定位字幕**。暂停视频或切走再返回后，点击播放（含直接点击视频播放器播放键）时，右侧字幕区自动滚动定位到当前所在句并恢复跟随，无需手动上下滑动寻找位置。

## [v1.0.21] 2026-12-31 · YouTube 链接定位与字幕导出、B 站精听修复

- **YouTube 起播时间**。首次导入带时间的链接时，从指定位置开始学习。重复导入同一课程时保留已有进度。
- **YouTube 链接检查**。粘贴播放列表、频道主页或残缺短链时，立即提示选择具体视频。
- **YouTube 双语字幕**。SRT、VTT 和 TXT 双语导出沿用精听页的过滤规则，去掉单独成行的说话人标记。原文导出保留原轨内容。
- **B 站课程导入**。同一视频的 AV 和 BV 链接共用课程，不同分集和学习语言分别保存。支持直接粘贴 AV 编号，分集越界时提示可选范围。
- **B 站重新转写**。可切换查看新旧字幕，取消时保留原稿。识别出的语音不足时提示更换模型或导入字幕。

## [v1.0.20] 2026-12-30 · 国内镜像模型下载修复、中途秒切抢占与强 BGM 字幕恢复

- **修复国内镜像下载失效与 20% 卡死**：同步更新 `huggingface_hub 2.7` 的 `HUGGINGFACE_CO_URL_TEMPLATE` 并关闭 `hf_xet` 桥接，收紧 HuggingFace 连通性探测，新增下载中「取消」按钮（`POST /api/system/asr-models/{size}/cancel`）与备选仓库兜底，解决国内环境下下载大模型长期停在 20% 或无法中断的问题。
- **真正打通转写中途切换模型与安全清理**：修复 `POST /api/videos/{id}/pipeline/run` 拦截进行中转写任务的问题，工作台点「切换模型」立刻中止旧任务并切换重转；未安装模型改为 `<50ms` 路由层秒拒且保留原课程；旧模型自动清理改为**新模型校验落盘后再清理**，并采用四文件校验与 Windows 安全改名移除，杜绝下载中断丢模型或 mmap 占锁删残。
- **修复强 BGM 歌曲漏字与片头 VAD 撕裂**：遇到强背景音乐/轻声人声导致低覆盖率时自动关闭静音过滤重试一次，并拦截 `<2%` 极低覆盖率空结果；修复片头音乐瞬态把首词错锚到 `00:00` 造成十几秒断句撕裂的问题；中文口译/交传标题在 `auto` 模式不再误锁外语。
- **体验细节优化**：消除长视频转写进度条 `39% → 36%` 倒退；`_speech_blocks()` 增加 4 分钟安全上限；流式预览期保留耗时与状态提示；B 站多 P 合集保留单集分 P 标题；非 Windows 平台补齐内存检查避免 8GB 机型复核卡顿。

## [v1.0.19] 2026-12-29 · 转写中途秒切模型、旧模型自动清理与首段加载提速

- **转写中途一键切换模型**：精听工作台转写状态条新增「切换模型」快捷菜单，点击其他已安装模型可立即中止旧任务并切换模型重新识别（不再提示「后台任务正在进行中」而无响应）；B 站「重新高精度转写」同步支持流式字幕预览。
- **切换/下载模型时默认自动清理旧下载模型**：「设置 → 字幕」新增默认开启的自动清理开关，在下载新模型前或切换已有模型时自动删除其他已下载的非内置大模型目录并提示释放空间（始终保留内置 `base` 兜底，也可手动关闭以保留多模型）。
- **细分转写进度与英语 CPU 提速**：拆分「加载模型 → 解码首段音轨 → 识别首段语音 → 进度百分比」阶段提示，消除长时间停留在「正在加载语音识别模型」的假卡死体验；禁止转写线程黑盒同步下载缺失大模型；英语 CPU `small` 默认启用 `beam_size=1` 显著提速。

## [v1.0.18] 2026-12-29 · B 站长视频实时字幕与三语语境翻译

- **B 站长视频可以边看边转写。** 新导入的课程使用本地语音识别时，工作台会先显示已识别的原文，再逐批补上译文。点击字幕可以跳转，播放时自动跟随。长音轨在语音停顿处分段处理，正式字幕就绪后接续当前播放位置。
- **缩短本地转写的等待时间。** 下载 B 站音轨时同步预加载本地模型，减少外语片头导致的整段重复识别。自动使用 Small 转写时，如果本机已有 Large-v3-Turbo 且内存充足，会择段复核低置信度结果，并保留原词轴。
- **英语、俄语和西班牙语字幕翻译结合前后文。** 批量翻译和单句重译都能参考相邻对话。按语境区分译文缓存，减少多义词在不同场景下沿用旧译文的情况。

## [v1.0.17] 2026-12-29 · 高精度本地/云端语音转写升级与 B 站高清音轨优选

- **B 站高清音轨优选**：免登录下载 B 站 DASH 音轨时改为语音清晰度优先（优先选取 `30232 / 30280` 113–192 kbps 音轨，避免误选 `30216` 低码率音轨导致俄语辅音糊化与词尾错听），渐进式回退同步优先高音质档位。
- **本地 Whisper 解码精度全面升级**：CPU 默认启用 `beam_size=3`（`large-v3-turbo` 为 `1`）、开启上下文联动（`condition_on_previous_text=True`）、注入俄/西/英语提示词、放宽 VAD 静音切分并冲刷重采样尾部，大幅降低长句与屈折语误听。
- **离线模型按需升级与云端 Whisper 接通**：「设置 → 字幕」新增语音识别模型管理面板，支持查看本机硬件、按需下载/切换/删除 `base`、`small`、`medium`、`large-v3-turbo`（自动支持镜像源兜底）及配置并测试 Groq / OpenAI Whisper 云端高速转写接口。
- **工作台转写溯源与一键高精度重转**：状态条显示当前语音转写模型；检测到旧 `base` 或低置信度结果时提供「提升转写精度」入口，「课程修复」新增「重新高精度转写（当前模型）」，升级模型后自动绕过旧 `base` 缓存。

## [v1.0.16] 2026-12-29 · B 站免登录字幕兜底、YouTube 重叠防丢与单课字幕导出

- 未登录 B 站时，若本地 Whisper 模型已就绪，遇到需登录的 B 站 CC 字幕不再直接报错中断，自动回退本地语音转写并结合实时字幕预览完成全链条精听；已配置但过期的 `SESSDATA` 仍及时提示重新扫码登录。
- 修复 YouTube 人工/面板字幕因相邻句重叠超过 250ms 触发 `422 abnormal overlap` 导致整篇字幕被丢弃的问题，保存前保守平滑句界并在面板异常时自动回退下一级字幕源；同步消除部分词级插值时间戳零时长倒退。
- 精听工作台新增单课「导出字幕」功能与 `/api/videos/{id}/captions/export` 接口，支持一键导出 `SRT`（双语 / 仅原文 / 仅中文）、`WebVTT` 双语字幕与双语精读纯文本（`.txt`）。
- 清洗 YouTube 本地直连流自动降级为省流音频时的提示文案，不再将原始 `yt-dlp` 命令行报错直接暴露到前端界面。

## [v1.0.15] 2026-12-29 · B 站首播与字幕预览

- 支持渐进播放的直连 MP4 在缓存首段后即可播放，拖到尚未缓存的位置仍可能需要等待。
- 找不到可用字幕时，Windows Full 版在下载音轨的同时加载本地识别模型。首批原文识别完成后即可点击定位，识别结束后自动切换为正式精听字幕。
- Windows v1.0.14 用户可点击「后台下载」，再选择「立即重启」或「稍后重启」。依赖兼容且更新清单可用时，增量补丁约 5.6 MiB。

## [v1.0.14] 2026-12-29 · Windows 后台下载与按需重启

- 在 Windows 安装版点击「后台下载」后可继续学习。校验通过后选择「立即重启」或「稍后重启」，稍后可从顶栏的「更新已就绪」继续。
- 安装期间显示当前阶段和已等待时间。启动器跳过空闲端口上的无效等待，确认新版服务可用后原页刷新。
- 增量更新会在重启前复核文件、备份学习库。程序替换或新版启动失败时自动尝试恢复旧程序并重新启动。
- 从 v1.0.13 升级时仍使用旧版更新界面，依赖兼容且清单可用时可下载约 5.6 MiB 的增量包。新的重启选项从安装 v1.0.14 后的下一次更新开始生效。

## [v1.0.13] 2026-12-29 · 打包提速与 5.6 MB 增量热更新 + YouTube/B 站/西语稳定度全面加固 + 苏联主题媒体栏精简
### 架构升级：Windows 打包提速 + 应用层 5.6 MB 增量秒更引擎
- `packaging/windows/build_windows.ps1` & `slushay.iss`：引入按 `deps_hash` 分桶缓存的 Python 3.12 运行时（移除 `--no-cache`）与 `robocopy /MIR /MT:16` 增量同步；Inno Setup 切为 `lzma2/fast` + 4 线程并行压缩 + `SolidCompression=no`，并对 138 MB 高熵 Whisper `model.bin` 启用 `nocompression` 免重压；新增 `-PatchOnly` 模式与常规构建同步产出 `Slushay-AppPatch-{ver}.zip`（约 5.6 MB）+ `patch-manifest.json`。
- `packaging/windows/apply_patch.py` & `backend/app/services/updater.py`：实现支持严格路径白名单/防软链/防穿越校验、双 SHA-256 核验、SQLite 更新前自动热备、保端口停服务、事务目录替换与失败自动回滚的增量热更新引擎；从 `v1.0.13` 起，当依赖指纹 `deps_hash` 一致时，后续小版本自动走 ~5.6 MB 增量补丁秒更（相比 314+ MB 完整 `.exe` 缩小 98%+），依赖变化或旧版客户端无缝回退完整安装包。
- `frontend/src/components/UpdateBanner.tsx`、`SettingsModal.tsx` & `types/index.ts`：克制展示增量更新体积提示与增量秒更阶段文案，兼容 `-PatchOnly` 发布的不兼容旧版引导。

### 修复：YouTube 嵌入防锁死 + Batch 1 10-Agent 真实用户模拟第一批核心修复
- `backend/app/routers/catalog.py`、`videos.py`、`services/asr.py`、`youtube_provider.py`、`frontend/src/media/{playerAdapter.ts,streamMediaAdapter.ts}` & `WorkbenchView.tsx`：修复 YouTube 视频曾被标 `embed_status='blocked'` 后永久跳过嵌入播放器并陷入「媒体加载失败」死循环的问题，优先重试嵌入并自动修复状态，透传人机验证/限流真实原因（HTTP 502）与 `SLUSHAY_YOUTUBE_COOKIES` 支持，错误层提供「重试 YouTube 嵌入」与「选择本地音视频」一键恢复入口；媒体缓存改为按平台+源 ID 隔离并支持删课自动清理，修复精选课发布查询缓存键传参缺陷。
- `backend/app/services/media_sources/bilibili_provider.py`：修复 B 站 `av` 号解析与 WBI `playurl` 切换 `fnval=1` 直链 MP4 完整性校验，无 `ffmpeg` 时快速降级并由媒体接口明确回传降级原因，过期 `SESSDATA` 与缓存 Whisper 场景准确提示重新登录。
- `backend/app/services/segmenter.py`、`captions.py`、`youtube.py` & `youtube_panel.py`：修复西班牙语连词后问句完整保留全部字幕不截断；将 YouTube 面板代理故障准确归类为代理错误而非封锁；补齐 `yt-dlp` 不可用与直播流防护提示。

### 视觉与交互优化：苏联主题桌面工作台媒体栏紧凑布局
- `frontend/src/theme/editions.css`：优化苏联黑白 35mm 电影与苏联构成主义主题桌面工作台媒体栏留白与紧凑单行播放控制，查词面板展开时自适应收窄视频最大高度并精简词卡吸顶头部与手写体行高，确保释义与掌握度栏完整可见不遮挡。

## [v1.0.12] 2026-12-29 · YouTube/B 站跨机播放彻底修复 + 苏联黑白 35mm 电影与构成主义海报交互升级
### 修复：YouTube 嵌入受限自动本地直连播放 + B 站免登录免 ffmpeg 视频画面播放
- `backend/app/services/media_sources/bilibili_provider.py`、`youtube_provider.py` & `catalog.py`：实现 B 站免登录、免 `ffmpeg` 的 WBI `playurl` 音画合一 MP4 直链视频播放（清晰度自动回退 `64 → 32 → 16`），个人导入的 B 站视频默认直接展示视频画面而非停留在「省流音频精听」；开放 YouTube 本地直连流缓存，优先拉取单文件音画合一 MP4 并在视频流受限时自动降级为音频流不断播。
- `frontend/src/media/playerAdapter.ts`、`streamMediaAdapter.ts`、`WorkbenchView.tsx` & `frontend/index.html`：在页面首部设置 `strict-origin-when-cross-origin` 并补齐 iframe `referrerPolicy` 与错误码 `153` 识别，大幅减少跨浏览器误拦截；遇到 YouTube `101/150/153` 嵌入受限或连接失败时自动无缝切换为本地直连流播放，并在错误层提供手动切换按钮与缓冲提示。
- `backend/app/services/youtube.py`、`videos.py` & `catalog.py`：新增自动识别与规范化 Windows 系统代理及环境变量（含修复 Windows 注册表 `socks=` 格式兼容）供 YouTube 字幕与直连流使用，同时保持 B 站直连不受代理干扰；粘贴 B 站链接即刻解析真实标题、UP 主、封面与时长，并在媒体缓存时自动回填旧占位标题。

### 视觉与互动升级：苏联黑白 35mm 电影纯悬停放映 + 苏联构成主义海报拼贴
- `frontend/src/theme/Appearance.tsx`、`editions.css`、`reels/` & `qa/word_seek.py`：苏联黑白 35mm 电影主题顶部 12 格胶片（《持摄影机的人》1929、《土地》1930、《战舰波将金号》1925，涵盖主页与精听台）升级为**纯鼠标悬停放映**——移入即暂停滚卷，经 150ms 防误触延迟后以 350ms 丝滑缓动原地放大、邻格向两侧让位并静音循环播放 14–15 秒真实原片，移出即恢复剧照与续卷；删除多余播放三角图标，防静止光标位移抖动与左右边缘裁切，保留触屏点击与键盘操作并尊重 `prefers-reduced-motion`。
- `frontend/src/theme/Appearance.tsx`、`Brand.tsx`、`editions.css`、`paper/` & `grain.svg`：电影主题采用无框控件、跳动胶片颗粒与精选发现背景，并自动隐藏深浅色切换键；构成主义横幅与标志采用六张历史老海报撕纸拼字与双人喇叭飞字，支持悬停联动、点击切换构图与键盘操作。

## [v1.0.11] 2026-12-29 · B 站免登录零配置自动转写 + Windows 静默更新与自动检测根治
### 修复：B 站公开视频免登录自动出字幕（根治扫码后仍提示「暂时没有字幕」）
- `backend/app/services/media_sources/bilibili_provider.py`：B 站音轨下载改为优先走免登录 WBI `playurl` 轻量语音流（`30216`，携带 `Range: bytes=0-` 与 `Referer` 穿透海外/国内 CDN 567/403 并自动切换备用节点），免除必须配置 `SESSDATA`；同时支持 `?bvid=` 播放列表与移动端链接。
- `backend/app/services/youtube.py`、`youtube_panel.py`、`cloud_asr.py`：修复 `auto` 模式下因中文片头导致 Whisper 误判 `zh` 丢弃整篇转写的问题（优先按标题/UP 主预判俄/英/西语，必要时自动按当前语种标签重跑），并将外站与云端 ASR 分句统一为 `strict_words=False` 消除 98% 分词偏差崩溃。
- `frontend/src/utils/captionEmptyActions.ts` & `LibraryView.tsx`：Lite 轻量版无离线识别时前置快速提示改用 Full 完整版或导入字幕，不再把明确无 CC 字幕的视频死循环引导去配 `SESSDATA`。

### 修复：Windows 静默更新卡在 96% 转圈与「暂未确认新版启动」
- `backend/app/main.py`、`updater.py`、`packaging/windows/slushay_desktop.py`、`slushay.iss`：`/api/health` 新增非敏感 `instance_id` 隔离同机不同实例（避免 `8765` 被占用时新版启动器误判退出）；升级前在 `PrepareToInstall` 通过 `--stop --preserve-port` 保留原端口至 `relaunch_port.json` 并在新版启动后自动回绑；消除旧进程已退出时 `taskkill` 误报中止；后端监控安装器提前退出并写入 `.install.log`。
- `frontend/src/components/UpdateBanner.tsx` & `App.tsx`：顶栏按钮改为显示「正在安装 XX%」（不再显示「正在重启…」），超时或安装器提前退出时自动停止转圈并恢复「重试更新」入口，防止后台定时复查将进度回退。

### 优化：应用内自动更新检测提速
- `backend/app/services/updater.py` & `frontend/src/App.tsx`：后端 Release 缓存缩短至 60 秒；前端首载/刷新穿透缓存、后台轮询缩短至 2 分钟，并在切回标签页/窗口满 60 秒时自动静默复查更新。

## [v1.0.10] 2026-12-29 · 暖羊皮纸护眼主题 + 零弹窗单页原地更新 + 像素剧场大动效
### 体验升级：应用内零弹窗静默更新与单标签页原地刷新
- `backend/app/services/updater.py`：Windows 自更新切换至 `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP-`，彻底隐藏 Inno Setup 白底绿条弹窗，全程在应用顶栏与通知条内分阶段展示进度。
- `packaging/windows/slushay.iss` & `packaging/windows/slushay_desktop.py`：静默升级重启自动携带 `--no-browser` 并继承原端口，不再多开第二个重复浏览器标签页；前端 `UpdateBanner.tsx` 在检测到新版上线后原地刷新当前页，并通过 `BroadcastChannel` 同步清理/刷新其他旧页。
- `frontend/src/components/update-banner.css` & `UpdateBanner.tsx`：去除突兀的宝蓝色顶栏与按钮，全面融入 Slushay 原生低饱和极简主题令牌。

### 视觉升级：Awwwards 暖羊皮纸护眼日间主题与全局按钮对比度统一
- `frontend/src/index.css` & `readiness-banner.css`：日间模式升级为温润羊皮纸/沙草纸配色（`#f2ece1` 纸底、`#faf5eb` 棉纸卡片、`#2a241d` 浓咖墨字、`#3d332a` 炭胡桃强调），夜间模式采用柔和暖雾象牙强调色；彻底修复 `.shelf button` 样式覆盖导致的黑底深灰字（如「扫码登录」按钮）问题。
- `frontend/src/components/ReadinessBanner.tsx`：消除“翻译与词库状态”与“B 站登录”的模糊嵌套，仅缺 B 站登录时直接以极简单行条展示；多项并存时统一标题为「本地环境」并精简文案。
- `frontend/src/components/SettingsModal.tsx` & `AccountPanel.tsx`：开源本地免登录模式下将设置首栏由「账号」改为「本地」，隐藏云端站长额度信息，展示简洁的本机运行与 SQLite 本地数据状态。

### 互动升级：俄罗斯文化像素剧场放大、向上延伸与动效夸张化
- `frontend/src/components/horizonFrieze/` & `library.css`：像素画布向上延伸至 `280×50` 并统一 7 幕切换宽度与维克托·崔两侧街景，同时锁定「精选发现」「我的书架」永不挤压折行；大幅增强叶卡捷琳娜二世（三段巨旗翻飞、鼓手击鼓音符、近卫兵正步与点击礼花跃起）及全 7 幕平时与点击动效。

## [v1.0.9] 2026-12-29 · 离线 ASR 分裂词对齐根治 + B 站手机扫码一键登录
### 修复：离线 ASR / 带真实词轴字幕入库 422 `word timing mismatch on import`
- `backend/app/services/asr.py`：在单段内合并 `faster-whisper` 无前导空格的子词/缩写/连字符/符号续片（如 `It+'s`、`don+'t`、`well+-known`、`30+-year+-old`、`по+-русски`、`50+%.`），严禁跨段或跨空格合并。
- `backend/app/services/segmenter.py`：增强 `match_words_grouped` / `_match_gap` 对子词元分裂（如 `30+s`）及紧邻起止标点词（如 `50+%?`、`$+100`）的无损单调匹配。
- `backend/app/routers/captions.py`：升级 `_align_token_spans` 支持“多分裂 `TimedWord` 归并至单个复合词元”与“多词元合并至单个复合时间词”双向无损对齐，保留完整 422 校验红线与点击查词复合词形，并同步写入规范化 `raw_cues.words_json`。
- 新增 `backend/tests/test_asr_word_timing_alignment.py` 通用回归测试，隔离库端到端实测通过真实无原生英文字幕的 B 站视频（`BV1jYhzekEeW`，206 句 / 1385 词轴 / `non_mono=0`）与 YouTube 俄语视频（`3T2ZO75vQ7U`）。

### 新增：B 站手机扫码一键登录与手动 F12 指引优化
- 后端新增本地直连 B 站官方 Web 扫码登录接口（`POST /api/system/bilibili-qr/generate`、`POST /api/system/bilibili-qr/poll`），不经任何第三方中转，扫码确认后自动提取 `SESSDATA` 持久化并脱敏返回最新设置与 `readiness`。
- 前端新增复用组件 `BilibiliLoginPanel.tsx`（基于纯本地 `uqr` SVG 渲染二维码），接入「设置 → 字幕」与冷启动引导条，支持实时状态轮询、过期一键刷新与扫码成功自动刷新 `readiness`；保留折叠的手动粘贴 `SESSDATA` 备选并细化 F12（`>>` / 双击或小三角展开 Cookies / Filter 筛选）操作指引。

## [2026-12-17] 永久多 Agent 协作 + 自然语义断句 + 专业俄语重音系统
### 多 Agent 协作基础设施（Antigravity + OpenAI Codex + Agent HUD）
- 实测接入本机 Agent HUD MCP，通过 `start_session` 真实唤醒 Codex Desktop（`gpt-6.3-astra`）并完成 T-02/T-03 派发、回复回收与交叉独立审查。
- 建立永久项目记忆与协作规范：`AGENTS.md`、`.agent/{PROJECT_CONTEXT,COORDINATION,OWNERSHIP,HANDOFF,QUALITY_GATES,INTEGRATION_STATUS}.md`。

### 新增：自然语义断句（`SemanticSentenceSegmenter` & `SentenceIntegrityValidator`）
- 新增纯 Python 依赖 `razdel==0.5.0` (MIT)，实现分层语义断句（Level 1 标点/时间/缩写/问答边界 + Level 2 `razdel` 与 `pymorphy3` 俄西句法完整度 + 可选 Level 3 边界 ID 钩子）。
- 支持含标点/连字符子词（如 `3,5,`、`онлайн-журнала`）的 100% 无损逐词时间戳继承与真实 YouTube 重叠时间轴平滑，100% 保留原始词序列与真实词轴。
- 新增 `POST /api/videos/{id}/upgrade-preview`、`POST /api/videos/{id}/resegment-semantic` 与前端 `UpgradePreviewModal.tsx`，支持老课程非破坏性对比预览、事务应用与一键恢复。

### 新增：词典核实俄语重音系统（`RussianStressResolver`）
- 新增 `backend/scripts/build_ru_stress_lexicon.py`，基于 OpenRussian (CC BY-SA 4.0) 编译 `data/ru_stress_lexicon.db`（822,879 条记录 / 567,594 归一化词形）。
- 实现严格词典验证 `RussianStressResolver`（`VERIFIED / MULTIPLE_ACCEPTED / AMBIGUOUS / PREDICTED / UNKNOWN`）、移动重音格位匹配、同形异音词上下文消歧、`stress_cache` 与 `stress_overrides`（`POST /api/nlp/stress/override`、`POST /api/videos/{id}/reverify-stress`）。
- 前端新增俄语 3 档重音显示（默认 `全部已核实`）、`歧义提示`、默认纯原文复制 / 可选带重音复制、词卡重音核验来源/权威外链/人工纠错；西语课程自动隐藏全部俄语专属重音控件。

### 验证
- 后端 `pytest` 41/41 通过（含 484 例金标重音基准与 16 项语义断句/回滚/升级测试）；10/10 指定同形异音句 + 5/5 指定断句样例通过；前端 `tsc`/`vitest` (14/14)/`vite build` 通过；5 视口真实 Chrome E2E 全部 0 溢出、0 `pageerror`。

## [2026-12-16] 统一运行环境 + 多级 YouTube 字幕提取 + 单词级精听 + Gemini Provider 修复
- 统一本地默认端口 `8765` 与一键启动脚本 `Open.ps1`。
- 完成 L1–L4 YouTube 字幕提取与 `faster-whisper` CPU INT8 + PyAV 解码、三语字幕自动修复、单词级精听系统与 Gemini OpenAI-compatible 接入预设。
