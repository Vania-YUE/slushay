# Slushay (Слушай) v1.0.12 — 10-Agent 模拟真人用户全链路实测报告

> **测试版本**：`v1.0.12`（基线提交 `2d4a4c6`）  
> **测试日期**：`2026-12-29`  
> **测试规模**：10 个独立模拟用户 Subagent 并行执行，覆盖 **78 个结构化测试场景 / 探针**（含真实 B 站与 YouTube 公开视频、桌面 `1440×900` 与移动端 `390×844` Headless Chrome Playwright 实测）  
> **环境隔离**：独立临时 SQLite 测试库与媒体缓存（端口 `18765` 与 `18766`），正式库 `data/slushay.db` 零污染（修改时间未变动）  
> **模拟真实开箱环境**：Windows 11、`ffmpeg` 未安装、`Bilibili SESSDATA` 默认未配置、`faster-whisper` 本地模型已缓存（对齐 Full 安装包零配置体验）  
> **完整原始实测数据**：[`2026-12-29-ten-agent-user-simulation-data.json`](./2026-12-29-ten-agent-user-simulation-data.json)

---

## 1. 执行摘要（Executive Summary）

本次由 10 位不同画像的模拟用户针对当前版本最核心的四大痛点进行了端到端实测，共捕获 **76 条原始发现**（`3 P0 / 33 P1 / 28 P2 / 12 P3`），经交叉核验与去重后收敛为 **26 项独立根因缺陷**（`3 P0 / 12 P1 / 8 P2 / 3 P3`）。

### 核心痛点定位一览

| 用户痛点 | 实测结论 | 核心根因（已定位到代码行） |
|---|---|---|
| **① B 站视频添加后「只能听音频没有视频」** | **已复现 4 条独立触发链路**（正常直连 WBI `durl` 命中时 6/6 可播放 720p H.264+AAC，但一旦触发以下任一条件即退化为纯音频或黑屏） | 1. **传统 `av` 号 100% 退化音频**：`bilibili_provider.py:623,654` 传 `aid` 而非 `avid`，WBI `playurl` 报 `code=-400`，每次打开卡 21–34s 后回落纯音频；<br>2. **无 `ffmpeg` 时 `yt-dlp` 兜底 100% 崩溃并静默降级音频**：B 站 `yt-dlp` 暴露 0 个混流格式，无 `ffmpeg` 报错未被 `_NON_RETRYABLE_MEDIA_ERROR_MARKERS` 拦截，`catalog.py:604-610` 静默回落 `download_audio()` 且零提示；<br>3. **同步整包下载超时（17.7s–62.5s）+ 缓存损坏无校验**：`catalog.py:602` 阻塞 `resolve=json` 直到整包 MP4 下完，且 `_download_wbi_durl_mp4` 未校验 `Content-Length`/`ftyp` 即写入缓存；<br>4. **前端音画切换状态错乱**：`WorkbenchView.tsx:905-906` 与 `streamMediaAdapter.ts:221-230` 在后端降级或加载失败时反转按钮状态/遗留黑屏或锁死 `aria-busy`。 |
| **② 字幕导不出来 / 抓取卡死或被误杀** | **B 站零登录几乎必卡 `TRANSCRIBING`；YouTube 西语真字幕被验证器误杀；坏代理报错误导** | 1. **B 站 `LOGIN_REQUIRED` 被静默吞掉转入盲跑 CPU Whisper**：只要本地缓存了 Whisper 模型，`youtube.py:3153-3169` 会跳过登录提示，卡死在 `25% 正在下载音轨…` 达 40s–361s；<br>2. **失效/过期 `SESSDATA` 掩盖登录提示**：`bilibili_provider.py:509,528` 仅检查字符串非空，不校验 `login_mid=0`，将 `LOGIN_REQUIRED` 伪装成 `NO_CC_CAPTIONS`；<br>3. **YouTube 西语有效字幕被「孤立连词」规则整篇丢弃**：`captions.py:791-794` + `segmenter.py:490-493` 对 BBC Mundo（77 句）和西语故事（`MmKK8EctSUY`）整篇 `422 VALIDATION_FAILED` 丢弃为 0 句；<br>4. **YouTube 坏代理被误报为 `REQUEST_BLOCKED`**：`youtube_panel.py:675-689` 丢弃 CDP `ERR_PROXY_CONNECTION_FAILED`，误判成「YouTube 要求验证」。 |
| **③ 字幕「导出失败」与手动导入断层** | **全应用完全缺失字幕/语料导出功能；手动导入存在预览通过但提交 400、丢词轴、拒收 B 站 JSON** | 1. **零字幕导出能力（P0）**：全站无 SRT/VTT/TXT/双语字幕导出与语料库导出接口/按钮，仅有全库 JSON 备份（含可再生 token 数据，实测膨胀至 **35.9 MB**）；<br>2. **预览绿勾、确认 400**：`SubtitleImportModal.tsx:120-123` 在「字幕文件」页签未像转录页签一样回退 `plain`；<br>3. **WebVTT 丢 100% 逐词时间戳**：`captions.py:475-476` 走 `parse_srt_or_vtt` 而非 `parse_vtt_with_words`；<br>4. **不支持 B 站 CC JSON**：导入器不识别 `{"body": [...]}`，文件选择器屏蔽 `.json`；<br>5. **大 SRT 锁库 38.4s**：1,500 条字幕导入同步占用 SQLite `BEGIN IMMEDIATE` 达 38.4s。 |
| **④ YouTube 视频播放失败（双重锁死）** | **受限/代理 IP 下触发「iframe 报错 → 托管流 502」双重锁死；跨视频缓存串片** | 1. **YouTube 双重锁死（P0）**：Chrome 实测点击播放触发 `ec.auth` / `150` → 自动切换 `StreamMediaAdapter` → `/media?mode=video` 6/6 返回 `502`（代理 IP 人机验证）→ `<video>` 死黑（`0×0, readyState=0`），移动端缩成 `390×118` 黑框；<br>2. **禁嵌入状态持久化死代码**：`WorkbenchView.tsx:973` 提前 `return` 导致 `embed_status='blocked'` 从未落库，502 后丢弃 `embedBlocked` 提示；<br>3. **`media_cache` 整型 ID 碰撞串片（P1）**：缓存文件仅按 `v{id}_{mode}.ext` 命名且删课不删缓存，实测 YouTube 俄语课（`id=2`）播出了先前已删 B 站竖屏 MP4 并篡改了该课 `duration_ms`。 |

---

## 2. 10 个模拟用户分工与测试总览

| Agent | 模拟用户画像 | 覆盖重点 | 测试用例/探针 | 发现数（P0/P1/P2/P3） |
|---|---|---|---:|---|
| **Agent 01** | B 站俄语学习者（零登录） | 5 条不同 UP 主俄语视频 + 手机分享文案 + Chrome 真实播放 | 5 | 5 (`0/4/1/0`) |
| **Agent 02** | B 站英/西语与复杂链接用户 | `?p=2` 多 P、`b23.tv`、`m.bilibili.com`、`av` 号、番剧/直播/稍后再看 | 7 | 9 (`0/2/5/2`) |
| **Agent 03** | B 站「只有音频无视频」专项排查 | 6 条跨年代/4K/竖屏/31min 视频 + 12 条 WBI 探针 + MP4 容器解码 + 故障注入复现 | 8 | 6 (`1/3/1/1`) |
| **Agent 04** | YouTube 俄语标准/自动字幕用户 | 5 个俄语频道（人工/自动/多语/长课/带重音）+ 重音/词轴/播放实测 | 5 | 7 (`1/2/2/2`) |
| **Agent 05** | YouTube 英/西语多格式与 Shorts | `youtu.be`、`/shorts/`、`m.youtube`、`music.youtube`、裸 ID、无空格中文粘贴 | 7 | 6 (`0/2/3/1`) |
| **Agent 06** | YouTube 异常与边界视频用户 | 禁嵌入（VEVO）、无字幕、24/7 直播流、失效 ID、错误域名、4h 超长课 | 9 | 9 (`0/4/4/1`) |
| **Agent 07** | 字幕导出、导入与恢复链路专项 | 字幕/语料/备份导出排查 + 8 种字幕格式导入 + 取消/重试/ASR 恢复 | 22 | 11 (`1/5/4/1`) |
| **Agent 08** | 真实浏览器 E2E 用户（桌面+移动） | 纯前端点击粘贴全流程、`1440×900` 与 `390×844` 布局/报错/交互实测 | 5 | 11 (`0/5/4/2`) |
| **Agent 09** | B 站鉴权、风控与代理设置边界 | 独立 `18766` 实例：无登录/失效 SESSDATA、扫码登录、坏代理、注入校验 | 6 | 6 (`0/3/2/1`) |
| **Agent 10** | 并发粘贴、音画切换与缓存压力 | 4 路并发粘贴、URL 去重、4 路冷缓存竞争、Range 206、倍速 seek 持久化 | 4 | 6 (`0/3/2/1`) |
| **合计** | **10 个独立模拟用户** | **全链路 API + 底层媒体/字幕 + Headless Chrome 实测** | **78** | **76（`3 / 33 / 28 / 12`）** |

---

## 3. 已验证表现良好的核心能力（Verified Strengths）

在列出缺陷前，以下核心链路在本次 10-Agent 压力与真实网络实测中表现稳定：

1. **YouTube 俄语公开文字记录面板（`youtube_panel`）高可用**：在当前代理 IP 触发 `youtube-transcript-api` 100% `RequestBlocked` 的情况下，零依赖 CDP 面板在 Agent 04 的 5 个不同俄语频道达到 **5/5（100%）成功率**，且 `auto -> ru` 语言识别准确（英文标题的俄语视频正确判为俄语），`non_mono == 0`、无空句、无重叠词界。
2. **B 站直连 WBI `durl` 命中路径画质稳定**：Agent 03 探测的 18 条跨 2009–2026 年 B 站普通视频均返回单段渐进式 MP4（`avc1` H.264 + `mp4a` AAC，零 FLV），热缓存后在 Chrome 中 6/6 正常渲染非黑屏真画面（`videoWidth > 0`, `readyState = 4`）。
3. **B 站多 P（`?p=2`）与常见分享文案解析有效**：`BV1QHeg6qE2E?p=2` 准确拉取了 P2 真实分片时长（`423s` vs P1 `464s`）与独立画面；带空格的 App 分享文案、`b23.tv`、`m.bilibili.com`、`watchlater?bvid=`、`music.youtube.com` 均能正常解析。
4. **并发入库与 Range 缓存锁稳健**：Agent 10 4 路并发 `POST /api/videos` 耗时 `3.04s`（0 次 500、0 次 `database is locked`）；4 路并发冷缓存竞争受 `_get_cache_lock` 保护无文件损坏；Range `206` / `416` 字节边界严格符合 RFC；B 站缓存的 `video`/`audio` 互不串位；正常播放下 B 站进度与 `1.25x` 倍速跨刷新持久化正常。
5. **移动端布局无横向溢出**：`390×844` 视口下首页、书架、设置、B 站与 YouTube 精听工作台横向溢出均为 `0px`，全站 0 次未捕获 `pageerror`。
6. **B 站扫码登录与安全校验正常**：`/api/system/bilibili-qr/generate` 与 `poll` 正常返回二维码及等待状态，非法 `qrcode_key`（路径穿越、参数拼接、超长）全部被 400/422 拦截；西语变音符号（`á é í ó ú ñ ¿`）完整保留且西语/英语界面正确隐藏俄语重音控件。

---

## 4. 去重后的核心缺陷清单（按严重级别排序）

### P0 Blocker（阻断级 — 3 项）

#### P0-1：B 站视频冷启动整包同步下载 + 无 `ffmpeg` 时 `yt-dlp` 兜底必崩 → 静默降级为纯音频
- **实测证据（Agent 01, 02, 03, 08）**：
  - `GET /api/videos/{id}/media?mode=video&resolve=json` 同步阻塞下载整包 18–293 MB MP4，实测冷启动耗时 `17.7s–62.5s`，Agent 01 中 `4/5` 超时 >45s，Agent 02 的 7 分钟视频超时 >60s，Agent 08 浏览器首屏 `<video>` 空白 >35s 无进度条。
  - 当 WBI `durl` 失败或超时回退到 `GenericProvider.download_video()`（`yt-dlp`）时，实测 B 站暴露 **0 个混流格式**（12 个纯视频流 + 3 个纯音频流），在未安装 `ffmpeg` 的 Windows 环境下 `yt-dlp` **100% 崩溃**（`DownloadError: ffmpeg is not installed`）。
  - `generic_provider.py:71` 将该错误包装为通用 `MediaUnavailableError`，未被 `_NON_RETRYABLE_MEDIA_ERROR_MARKERS` 命中，导致 `catalog.py:604-610` **静默改拉 DASH 纯音频（`.m4a`）并返回 `200 {"mode": "audio"}`**；前端 `streamMediaAdapter.ts:253-257` 直接切入「省流音频精听」且不告知原因。
- **代码位置**：`backend/app/routers/catalog.py:405-421,496,602-610`、`backend/app/services/media_sources/bilibili_provider.py:584,624-645,696-714`、`backend/app/services/media_sources/generic_provider.py:50-51,71`、`frontend/src/media/streamMediaAdapter.ts:242-257`。

#### P0-2：YouTube 播放「双重锁死」—— 代理/风控下 `iframe` 失败 + 托管流 502 导致无法播放
- **实测证据（Agent 04, 05, 06, 08）**：
  - 在 Chrome 实测多条正常 YouTube 课（`#study/2, 4, 5, 7, 12, 21, 22, 40, 41, 48`），`iframe` 挂载后点击播放或移动视口加载即触发 YouTube `qoe` `ec.auth` 或 `onError: 150`。
  - `WorkbenchView.tsx:963-974` 立即卸载 `iframe` 并自动回退到 `/api/videos/{id}/media?mode=video&resolve=json`，而该托管流因代理 IP 触发 YouTube 人机验证在 **Agent 04 (5/5)、Agent 05 (6/6)、Agent 06 (4/4)、Agent 08 (移动端)** 全部返回 **HTTP 502**。
  - 结果：`<video>` 保持 `src=""`、`0×0`、`readyState=0`，移动端缩成 `390×118` 黑框；在 `#study/22` 上点击播放按钮翻转为「暂停」但时间永远停在 `00:00`。
- **代码位置**：`frontend/src/components/WorkbenchView.tsx:962-978`、`backend/app/services/media_sources/youtube_provider.py:37-68`、`frontend/src/media/streamMediaAdapter.ts:296-335`。

#### P0-3：全应用完全缺失「字幕导出」（SRT/VTT/TXT/双语）与「语料导出」功能
- **实测证据（Agent 07）**：
  - 全部候选字幕/语料导出接口（`/api/videos/{id}/captions/export`、`/subtitles.srt`、`/api/corpus/export` 等）均返回 `404`；Playwright 检查 `WorkbenchView` 与 `CorpusDrawer` DOM 确认 **0 个导出按钮**。
  - 全应用仅存在「数据管理 → 导出学习备份」（`/api/backup/export`），导出的是整库原始 JSON（见 P2-7，实测膨胀至 **35.9 MB**），无法满足用户导出字幕文件学习或复用的需求。
- **代码位置**：`backend/app/routers/{captions,videos,corpus,backup}.py`、`frontend/src/components/{WorkbenchView,CorpusDrawer}.tsx`。

---

### P1 Major（严重级 — 12 项）

| 编号 | 缺陷摘要 | 交叉验证 Agent | 代码位置 | 关键实测现象 |
|---|---|---|---|---|
| **P1-1** | **B 站传统 `av` 号传错参数 `aid`（应为 `avid`）→ 100% 退化音频且每次打开卡死 21–34s** | Agent 02 | `bilibili_provider.py:623,654` | `av511142458` 调 WBI `playurl` 返回 `code=-400`；因为永远无法写入 `v36_video.*`，每次进入工作台重走失败下载（34.4s / 21.2s）后回落纯音频。 |
| **P1-2** | **B 站无登录触发 `LOGIN_REQUIRED` 时，本地有 Whisper 缓存即吞掉提示并盲跑 CPU 转写卡死** | Agent 01, 02, 08, 09, 10 | `youtube.py:3153-3169,3206-3239` | 5 个 Agent 一致复现：即使视频有原生 CC 字幕且 B 站明确返回 `need_login_subtitle=true`，仍跳过登录引导卡在 `25% 正在下载音轨…` 达 40s–361.5s，且隐藏 SESSDATA 按钮直到手动取消。 |
| **P1-3** | **无效/过期 B 站 `SESSDATA` 保存无校验，且静默把 `LOGIN_REQUIRED` 伪装成 `NO_CC_CAPTIONS`** | Agent 09 | `bilibili_provider.py:102-114,509,528` | 保存 `"invalid_token_123"` 返回 200；B 站返回 `need_login_subtitle=true, login_mid=0`，代码因 `not get_effective_bilibili_sessdata()` 为假，误报「平台未提供原生 CC 字幕」。 |
| **P1-4** | **B 站音画切换 UI 状态错乱、失败留黑屏、`切音频` 锁死 `aria-busy`** | Agent 03, 08 | `WorkbenchView.tsx:899-912`, `streamMediaAdapter.ts:221-294` | 后端 `video→audio` 降级后 React 状态被行 906 强覆盖成 `video`（显示音频封面却显示「切音频」按钮）；失败时先改模式隐藏封面留死黑 `<video>`；点击「切音频」按钮锁死 `disabled aria-busy="true"` >8s。 |
| **P1-5** | **B 站 MP4 下载无完整性/容器头校验，残缺文件永久污染缓存** | Agent 03 | `bilibili_provider.py:588-599,628,638,642` | 使用 `fnval=0` 而非 `fnval=1`、无 `.part` 原子落盘、不验 `Content-Length` 与 `ftyp` 头，任意 `>1024B` 截断流都会被永久当作有效缓存导致循环降级音频。 |
| **P1-6** | **有效西语 YouTube 字幕被「孤立连词」校验器整篇丢弃（`422 VALIDATION_FAILED`）** | Agent 05, 08 | `captions.py:791-794`, `segmenter.py:490-493`, `youtube.py:237` | BBC Mundo（43 cues / 77 句）与西语故事 `MmKK8EctSUY` 均因单句末尾出现西语 `y/que/pero` 被整篇丢弃为 0 句，还对新课误提示「已保留原有学习记录」。 |
| **P1-7** | **`media_cache` 仅按整型 `video_id` 命名且删课不清理，导致跨平台串片并篡改 `duration_ms`** | Agent 04 | `catalog.py:397-402,536`, `videos.py:921-934` | YouTube 俄语课 `id=2`（16:9, 472s）命中了残留的 `v2_video.mp4`（B 站 720×1280 竖屏 244s），前端随即把 DB 中的 `duration_ms` 篡改为 `244576`。 |
| **P1-8** | **YouTube 禁嵌入自动回退逻辑存在死代码：`embed_status='blocked'` 未持久化且删除视频误触发回退** | Agent 06 | `WorkbenchView.tsx:962-978,3084-3099` | 行 973 提前 `return` 跳过落库；回退流 502 后丢弃 `embedBlocked` 标志；已删除视频（`VIDEO_UNAVAILABLE`）仍误触发托管流拉取；`classify_ytdlp_error` 漏匹配 `"This video is unavailable"` 导致泄漏英文 raw 错误并二次重试（11.7s）。 |
| **P1-9** | **YouTube 坏代理被 `youtube_panel` 掩盖为 `REQUEST_BLOCKED`（「YouTube 要求访问验证」）** | Agent 09 | `youtube_panel.py:675-689,1499-1501` | CDP `Page.navigate` 丢弃 `ERR_PROXY_CONNECTION_FAILED`，把 `chrome-error://chromewebdata/` 当作非 YouTube 域名，误报 `REQUEST_BLOCKED` 误导用户排查方向。 |
| **P1-10** | **YouTube 直播流与超长视频下载无 `is_live` / 时长 / 体积熔断，失效 ID 与非视频域名创建幽灵课程** | Agent 06 | `youtube_provider.py:37-68`, `asr.py:202-276`, `videos.py:86-94`, `registry.py:51-53` | 24/7 直播流直接调用 `extract_info(download=True)`；不存在的 ID `aaaaaaaaaaa` 与 `example.com/not-a-video` 均返回 200 创建坏课。 |
| **P1-11** | **手动导入字幕三大断层：WebVTT 丢 100% 原生词轴、预览绿勾提交 400、不支持 B 站 CC JSON + 大文件锁库 38.4s** | Agent 07 | `captions.py:474-503,627,633,734`, `SubtitleImportModal.tsx:120-123,410`, `schemas.py:30-42` | WebVTT `<00:00:...><c>` 全部降级为 `estimated` 且保留滚动重复行；「字幕文件」页签 `auto` 预览返回 `plain` 200 但导入报 400；B 站 JSON 无法选文件且被拒；1,500 句 SRT 同步锁 SQLite 38.4s。 |
| **P1-12** | **内容质量与免费翻译/俄语重音准确性缺陷 + B 站封面图 100% 触发 Chrome ORB 拦截** | Agent 01, 04, 10 | `translation.py:969-992,1140-1164`, `russian_stress.py:303-337`, `LibraryView.tsx:1003,1068-1075`, `youtube.py:108-127` | ① 有道兜底把英文整句翻成 `"n. 英语字母表的第 1 个字母"`；② 俄语数词 `Три`（「三」）被 OpenRussian 覆盖成动词 `тереть`（「揉搓」）并标 `VERIFIED`；③ B 站封面 `http://i*.hdslb.com` 缺 `referrerPolicy="no-referrer"` 导致 Chrome 9/9 `ERR_BLOCKED_BY_ORB`；④ 取消重试已有字幕课程会将状态覆写为 `cancelled`。 |

---

### P2 Moderate（中等级 — 8 项）

1. **P2-1：YouTube 面板字幕 0% 真实逐词时间戳覆盖（`word_timing_source="estimated"`）**（Agent 04, 05）  
   `youtube.py:2082-2083` 对齐词流走的是被风控拦截的 API，而非直接从已打开的 CDP 浏览器捕获 `timedtext` `json3` 响应，导致全部 8 条成功的 YouTube 课程逐词高亮均为估算值。
2. **P2-2：工作台外链文案硬编码 `"YouTube"` + 书架粘贴 B 站链接完全跳过 `/resolve-meta` 自动预览**（Agent 01, 02, 03, 06, 08）  
   `WorkbenchView.tsx:2972-2980` 对所有 B 站与 generic 课程顶部链接均显示 `"YouTube"`；`LibraryView.tsx:264,1001` 硬编码仅对 `youtube` 调用元数据预览。
3. **P2-3：B 站多 P 课程丢失分 P 标题（`page["part"]`）+ 分享文案 `【...】` 覆写/截断 API 真标题 + `av`/`BV` 未归一去重**（Agent 02）  
   `bilibili_provider.py:317,491-500,602-611`、`videos.py:223`、`registry.py:39`。
4. **P2-4：链接解析边角缺陷：无空格中文粘连 YouTube URL 被误判为 `generic`；B 站番剧/直播被前端误标 `B站短链`；无协议头 `b23.tv/...` 被前端拒收**（Agent 02, 05）  
   `frontend/src/utils/{youtubeUrl,mediaUrl}.ts`、`backend/app/services/media_sources/registry.py:14`。
5. **P2-5：SRT 脏数据容错不足：未剥离 ASS `{\an8}` 标签与 HTML 实体、单条反转时间戳整篇报 400、双语 SRT 把中文混入外语分词**（Agent 07）  
   `backend/app/services/captions.py:101-104,350-353`。
6. **P2-6：512 MB 媒体缓存淘汰震荡 + 重复缓存同 BV 视频 + 已缓存 MP4 切音频仍耗 8–20s 重复下载 + 单进程并发下慢响应**（Agent 01, 03, 08）  
   31 分钟视频单文件 198.8 MB 挤占近 40% 缓存上限；后台 Whisper/下载任务期间 `/captions/cancel` 偶发卡顿 `12.2s`、`GET /api/videos` 达 `26s`。
7. **P2-7：备份导出 JSON 膨胀至 35.9 MB + 代理测试耗时 20.8s 泄漏原始英文异常**（Agent 07, 09）  
   `db.py:1013-1021` 导出全部可再生 `token_occurrences`/`raw_cues` 且前端 2 空格缩进；`youtube.py:437,1922-1923` 未对 `PROXY_ERROR` 短路且透出 urllib3/stdlib 英文异常。
8. **P2-8：空/取消字幕工作台重复堆叠两排恢复按钮 + `POST /api/videos` 返回 `enqueue()` 前陈旧状态 + `/captions/cancel` 对已失败课程谎报 `cancelled: true` + 1–2 词孤立断句尾行**（Agent 01, 05, 06, 07, 10）  
   `WorkbenchView.tsx:2608-2730,3835-3898`、`videos.py:284-289,372-379`。

---

### P3 Minor（轻微级 — 3 项）

1. **P3-1：YouTube `resolve-meta` 恒返回 `duration_ms=0`；`iframe` 产生 8–22 条 `postMessage` / `allowfullscreen` 控制台警告；切换路由未中止在途 `/media` 请求**（Agent 04, 05, 06, 08, 10）。
2. **P3-2：已有字幕课程的「导入字幕」入口藏在「阅读设置」二级菜单内；移动端书架头部高 148px 挤压输入框；Settings 弹窗缺 `role="dialog"`；后端 `/transcribe-cloud` 接口无前端调用方**（Agent 07, 08）。
3. **P3-3：B 站越界分 P（`?p=999`）静默返回 200 空元数据；`_clean_sessdata` 在校验控制字符前截断 `;` 与尾部换行；俄语词典缺失时 `gloss_zh` 全空**（Agent 02, 04, 09）。

---

## 5. 建议修复优先级路线图（Prioritized Fix Plan）

按「用户体感痛点最大 + 改动收益最高」排序，建议分三批推进：

### 第一批（立即止血 — 解决 B 站无画面、卡转写、YouTube 误杀与串片）
1. **B 站视频播放加固（P0-1, P1-1, P1-4, P1-5, P1-7）**：
   - `bilibili_provider.py`：WBI `playurl` 统一优先用 `video["bvid"]` 或 `avid=`（修 `av` 号 100% 退化音频）；改用 `fnval=1` + `.part` 原子写 + `Content-Length` 与 `ftyp` 校验；移除无 `ffmpeg` 时注定失败的 `yt-dlp` 混流回退或明确上报错误，避免静默降级纯音频。
   - `catalog.py` & `videos.py`：媒体缓存文件名改按 `(source_platform, source_id, mode)` 哈希命名，并在 `delete_video` 清理残留缓存（根治跨视频串片与重复缓存）。
   - `streamMediaAdapter.ts` & `WorkbenchView.tsx`：修复 `switchMode` 状态竞态与 `aria-busy` 死锁；若后端自动降级为音频，同步按钮状态并明确提示原因；将大文件拉取改为带进度/流式代理或异步预取而非阻塞 `resolve=json` 60s。
2. **B 站字幕登录提示与失效 `SESSDATA` 检测（P1-2, P1-3）**：
   - 无论本地是否缓存 Whisper，B 站明确返回 `need_login_subtitle=true`（或 `login_mid=0`）时，优先弹出**一键扫码登录 / SESSDATA 引导**并附带「改用本地语音识别」显式按钮，停止静默盲跑数分钟 CPU 转写。
   - `PUT /api/system/bilibili-settings` 保存时调 `/x/web-interface/nav` 验证 `isLogin`，并在 `fetch_captions` 中检测 `need_login_subtitle` + `login_mid=0` 报告「SESSDATA 已失效，请重新扫码」。
3. **YouTube 西语真字幕防误杀 + 坏代理/删除视频纠偏（P1-6, P1-8, P1-9, P1-10）**：
   - `captions.py` / `segmenter.py`：将 `orphan conjunction` 降级为软告警或合并相邻句，严禁丢弃已成功抓取的整篇有效字幕。
   - `youtube_panel.py`：检查 CDP `Page.navigate` 返回的 `errorText`（`ERR_PROXY_*` / `ERR_CONNECTION_*`），正确归类为 `PROXY_ERROR` 而非 `REQUEST_BLOCKED`。
   - `WorkbenchView.tsx` & `asr.py`：修复 `embed_status='blocked'` 死代码、`VIDEO_UNAVAILABLE` 不触发媒体回退、匹配 `"This video is unavailable"`、在 `YouTubeProvider.download_video` 增加 `is_live` 与体积/时长预检。

### 第二批（补齐字幕导出、修齐导入断层与高频 UI 体验）
4. **新增字幕与语料导出能力（P0-3）**：在工作台与语料抽屉增加导出 **SRT / WebVTT / 纯文本 / 双语对照** 与 **CSV/Anki 语料** 按钮及后端接口；`GET /api/backup/export` 剔除可再生 `token_occurrences` 瘦身备份体积。
5. **手动字幕导入全链路对齐（P1-11, P2-5）**：WebVTT 切至 `parse_vtt_with_words()` 保留逐词时间戳；统一 `preview` 与 `import` 的 `plain` 回退契约；新增 B 站 CC JSON 解析与 `.json` 选择；清理 ASS 标签、宽容修复单条反转时间戳、限制单次导入体积并优化批量写入避免锁库 38s。
6. **高频可见细节修复（P1-12, P2-2, P2-3, P2-4）**：B 站封面图统一加 `referrerPolicy="no-referrer"`；工作台外链文案按平台显示 `Bilibili`/`YouTube`；书架粘贴 B 站链接启用 `/resolve-meta` 预览并拼接多 P 分集名 `page["part"]`；修复有道单字词典误翻整句与俄语数词 `Три` 词元覆盖。

### 第三批（深度体验进阶）
7. **YouTube 面板顺带截获 `json3` 词轴（P2-1）**：利用已启动的 CDP 会话监听 `timedtext` 响应，将 YouTube 面板课程逐词时间戳覆盖率从 `0%` 提升至真实词级对齐。
8. **YouTube 托管流与播放体验（P0-2）**：优化 `iframe` 错误恢复引导（区分风控 `ec.auth`、禁嵌入 `150/152` 与网络超时），允许用户一键保持 iframe 重试、切换代理或快速挂载本地音视频，避免自动切到必败的 502 流造成黑屏死锁。
