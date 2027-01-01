<div align="center">

<img src="./frontend/public/slushay-192.png" alt="Слушай (Slushay) Logo" width="84" height="84" />

# Слушай · Slushay

**面向外语学习者的本地优先逐词精听工作台**

**简体中文** | **[English + 双语主页](./README.md)**

<p>
  <a href="https://github.com/Vania-YUE/slushay/releases/latest"><img src="https://img.shields.io/github/v/release/Vania-YUE/slushay?style=flat-square&label=最新版本&color=111827" alt="Latest Release" /></a>
  <a href="https://github.com/Vania-YUE/slushay/releases"><img src="https://img.shields.io/github/downloads/Vania-YUE/slushay/total?style=flat-square&label=累计下载&color=0f766e" alt="Downloads" /></a>
  <a href="./LICENSE"><img src="https://img.shields.io/badge/协议-PolyForm_Noncommercial_1.0.0-4b5563?style=flat-square" alt="License" /></a>
  <a href="#-隐私与默认零遥测"><img src="https://img.shields.io/badge/隐私-100%25_本地运行_%C2%B7_默认零遥测-16a34a?style=flat-square" alt="Privacy" /></a>
</p>

</div>

---

### 🌐 项目核心定位（中 / 英 / 俄）

> 🇨🇳 **中文**：**Слушай（俄语「听」）**是一款**面向外语学习者的本地优先逐词精听工作台**（现内置俄语、西班牙语与英语深度支持）——粘贴视频链接或导入本地音视频，即可体验毫秒级点词即播、82 万词典权威俄语重音、离线六格变格表、盲听训练与个人语料库复习；100% 本地运行，默认零遥测（可选匿名使用统计，默认关闭）、免注册。
>
> 🇺🇸 **English**: **Слушай (Slushay)** is a **local-first, word-level intensive listening workbench for foreign language learners** (built-in support for Russian, Spanish, and English) — click-to-seek word replay, 820k-form dictionary-verified Russian stress marks, offline declension tables, blind listening, and personal SRS corpus review with zero telemetry by default (opt-in anonymous stats, off by default).
>
> 🇷🇺 **Русский**: **Слушай (Slushay)** — локальная платформа для пословного аудирования для изучающих иностранные языки (встроенная поддержка русского, испанского и английского): точное воспроизведение любого слова по клику, словарные ударения (820 тыс. форм), оффлайн-склонения и параллельные субтитры без сбора данных по умолчанию.

---

## 🎬 视频与功能动图演示

<div align="center">

<a href="https://github.com/Vania-YUE/slushay/releases/download/media-v1/slushay-promo-v4-tchaikovsky-full.mp4">
  <img src="https://github.com/Vania-YUE/slushay/releases/download/media-v1/01-hero-overview.gif" alt="Слушай 全景演示" width="880" />
</a>

<br />

**▶️ [点击观看 / 下载完整 72 秒 1080p 原声演示视频（柴可夫斯基配乐版 · MP4, 21 MB）](https://github.com/Vania-YUE/slushay/releases/download/media-v1/slushay-promo-v4-tchaikovsky-full.mp4)**

</div>

### ✨ 核心亮点一览

| 功能亮点 | 实机演示 |
| :--- | :---: |
| **🎯 逐词高亮 · 点词即播 · 0.75x 循环**<br/>单击任意单词提前 ~140ms 精准切入原声，右键支持单词循环、词+语境与倍速微调 | <img src="https://github.com/Vania-YUE/slushay/releases/download/media-v1/02-word-seek-loop.gif" width="460" /> |
| **📚 82 万词典权威俄语重音 · 离线六格变格**<br/>基于 OpenRussian 词典核实，拒绝 AI 瞎标；悬停秒出释义，点开离线查单复数六格变格表 | <img src="https://github.com/Vania-YUE/slushay/releases/download/media-v1/03-russian-stress-cases.gif" width="460" /> |
| **⚡ 一键导入 · 5 档字幕模式 · 盲听训练**<br/>支持四级自动字幕提取 + 本地 `faster-whisper` + 手动导入 SRT/VTT 与本地媒体；支持盲听隐藏与单句揭晓 | <img src="https://github.com/Vania-YUE/slushay/releases/download/media-v1/04-import-modes-blind.gif" width="460" /> |
| **🧠 课程表达洞察 · 个人语料库间隔复习**<br/>划词收藏与笔记，按 `10 分钟 / 1 天 / 7 天` 节律复习，一键 JSON 导出备份 | <img src="https://github.com/Vania-YUE/slushay/releases/download/media-v1/05-insights-corpus.gif" width="460" /> |
| **🌍 俄 / 西 / 英多语种无缝精听**<br/>双语/三语共用精听引擎且严格语言隔离，西语自动隐藏俄语专属重音设置 | <img src="https://github.com/Vania-YUE/slushay/releases/download/media-v1/06-multilingual-es-en.gif" width="460" /> |
| **🎨 极简黑白主题 · 16-bit 文学像素手写体彩蛋**<br/>径向平滑深浅切换，开课邂逅俄语经典名著像素小人与离线手写体名句 | <img src="https://github.com/Vania-YUE/slushay/releases/download/media-v1/07-theme-literary-splash.gif" width="460" /> |

---

## 📥 快速下载安装

### 方式一：Windows 一键安装包（推荐普通用户，完全免装环境）

所有学习数据独立保存在 `%LOCALAPPDATA%\Slushay`，覆盖升级不丢任何历史记录：

| 版本 | 体积 | 说明 | 直接下载 |
| :--- | :---: | :--- | :---: |
| **`Full` 完整版** *(俄语首选)* | **393.5 MiB** | 内置独立 Python 3.12 + 82 万离线俄语重音/释义库 + 大俄汉离线词典（Dabruks）+ FreeDict + 本地 Whisper base 多语种模型（支持设置页按需升级 `small` / `large-v3-turbo`），公开音轨可离线转写（依赖兼容时可增量更新，本次补丁约 **10.2 MiB**） | [**⬇️ 下载 Full.exe**](https://github.com/Vania-YUE/slushay/releases/download/v1.0.33/Slushay-Setup-1.0.33-Full.exe) |
| **`Lite` 轻量版** | **81.8 MiB** | 体积更小，不含离线俄语重音库与本地 Whisper | [**⬇️ 下载 Lite.exe**](https://github.com/Vania-YUE/slushay/releases/download/v1.0.33/Slushay-Setup-1.0.33-Lite.exe) |

> **首次安装**：Windows 安装包暂未签名。请从本仓库的 [正式发布页](https://github.com/Vania-YUE/slushay/releases/latest) 下载，并对照 [SHA256SUMS.txt](https://github.com/Vania-YUE/slushay/releases/download/v1.0.33/SHA256SUMS.txt) 核对文件。来源不明或校验不一致时请勿运行。
>
> **第一次精听**：建议先用示例课熟悉点词和续学。YouTube 可能要求在同一浏览器登录验证，部分视频仅能在原站观看。B 站出画后字幕可能还在转写，也可以导入 SRT 或 VTT。

### 方式二：macOS 一键安装（M1–M4 与 Intel 通用，免装 Python / Node / Homebrew）

打开 **终端（Terminal）** 粘贴 1 行命令即可自动在「应用程序」生成 **`Слушай.app`**（本机创建，无苹果 Gatekeeper 拦截，数据保存在 `~/Library/Application Support/Slushay` 升级不丢记录）：

```bash
# 完整版（俄语首选，含 82 万离线重音词典与本地 Whisper）
curl -fsSL https://raw.githubusercontent.com/Vania-YUE/slushay/main/packaging/macos/install_macos.sh | bash

# 轻量版（体积更小）
curl -fsSL https://raw.githubusercontent.com/Vania-YUE/slushay/main/packaging/macos/install_macos.sh | bash -s -- --lite
```

### 方式三：Docker 一键运行（macOS / Linux / Windows / NAS）

```bash
git clone https://github.com/Vania-YUE/slushay.git
cd slushay
docker compose -f docker-compose.local.yml up -d --build
# 浏览器打开 http://127.0.0.1:8765
```

### 方式三：开发者源码运行

```bash
# macOS / Linux
chmod +x start.sh && ./start.sh

# Windows PowerShell
.\start.ps1 -Open
```

---

## 🔒 隐私与默认零遥测

100% 本地优先运行，默认不上传任何数据，学习记录与 AI API Key 全部存在本机 `slushay.db`。首次启动提供可选的「匿名使用数据分享」（默认关闭、可随时拒绝或在「设置 → 偏好」中开关与预览报文），仅包含版本号、系统大类、语种/主题偏好与纯功能/报错计数，**绝不涉及个人隐私、视频链接、标题、本地文件路径、生词笔记或设备 ID**。

## ⚖️ 许可与商业授权

- 源码遵循 [**PolyForm Noncommercial License 1.0.0**](./LICENSE)：个人学习、研究与非商用修改免费，**未经书面许可严禁商用**。
- 商业授权请联系作者：邮箱 **`18311594013@163.com`** / QQ **`1736660235`**（详见 [COMMERCIAL_LICENSE.md](./COMMERCIAL_LICENSE.md)）。
- 第三方开源组件与词典许可署名见 [THIRD_PARTY_LICENSES.md](./THIRD_PARTY_LICENSES.md)。

## 💬 联系作者

- **个人 QQ**：`1736660235`
- **邮箱**：`18311594013@163.com`
- **反馈与建议**：[GitHub Issues](https://github.com/Vania-YUE/slushay/issues)
