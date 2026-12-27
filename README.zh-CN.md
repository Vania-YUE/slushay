<div align="center">

# Слушай (Slushay)

**本地优先的俄语 / 西班牙语逐词精听工作台**

**简体中文** | **[English](./README.md)**

[![License: PolyForm Noncommercial 1.0.0](https://img.shields.io/badge/License-PolyForm_Noncommercial_1.0.0-blue.svg)](./LICENSE)
[![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux%20%7C%20Docker-informational)](#快速开始)
[![Privacy](https://img.shields.io/badge/Privacy-100%25%20本地运行%20%7C%20零遥测-brightgreen)](#隐私与数据说明)

</div>

<!-- 仓库公开后，可直接将宣传片 MP4 或界面截图拖入 GitHub README 网页编辑器自动生成嵌入展示，无需把几十 MB 视频提交到 Git 历史中。 -->

---

## 这是什么？

**Слушай（Slushay，俄语“听”）** 是一款面向**俄语（`ru`）与西班牙语（`es`）**学习者的本地沉浸式精听工具。把真实世界的 YouTube 视频或本地音视频文件变成“点词即播、逐词高亮、权威重音、随时复读”的精听工作台——**100% 本地运行、零数据回传、无需注册账号**。

### 核心亮点

- **俄语 / 西班牙语双语精听**：专为俄语与西班牙语设计，内置简体中文与英语辅助对照学习。
- **单词级点击跳转与高频同步**：单击字幕中的任意单词，即按可调提前量精准跳转原声播放；支持连续复读、单句/单词循环、多倍速（`0.5x` / `0.75x` / `1.0x` / `1.25x`）与无漂移实时逐词高亮。
- **权威离线俄语重音引擎**：基于 OpenRussian（CC BY-SA 4.0）与 `pymorphy3`（OpenCorpora）编译的离线词典查表，严格区分词典已验证词形与同形异义词，绝不靠 AI 编造重音；默认复制纯文本不污染剪贴板。
- **四级字幕获取与智能断句对齐**：粘贴常见 YouTube 链接（`watch?v=`、`youtu.be/`、`shorts/`、`live/`）自动完成人工原轨优先 → 自动原轨词轴 → `yt-dlp` 备用提取 → 本地 `faster-whisper` 语音识别，并进行自然语义断句与逐词时间轴对齐；同时支持导入本地 `.srt` / `.vtt` 字幕与本地音视频。
- **划词语境查词与个人语料库**：拖选任意词组查看语境释义，一键星标收藏与记笔记，支持间隔复习（10 分钟 / 1 天 / 7 天）。
- **5 种精听显示模式**：原文+中+英、原文+中文、原文+英文、仅原文、盲听隐藏（支持单句临时展开）。
- **100% 本地隐私优先**：学习数据库（`slushay.db`）、生词笔记与可选 AI API Key 全部保存在你的本机。

---

## 快速开始

### 方式一：Windows 一键安装包（推荐普通用户，完全免环境配置）

直接前往 [**GitHub Releases**](https://github.com/Vania-YUE/slushay/releases) 页面下载安装程序，**无需安装 Python 或 Node.js**：

| 版本 | 预计体积 | 适用人群 |
| :--- | :--- | :--- |
| **`Slushay-Setup-Full.exe`（完整版）** | 约 150–200 MB | **俄语学习者首选**。已内置预编译的离线俄语重音/释义词典与本地 Whisper 语音识别运行依赖，安装完开箱即用。 |
| **`Slushay-Setup-Lite.exe`（轻量版）** | 约 50–70 MB | 体积小巧。适合主学西班牙语，或习惯配置云端 API、不需要内置离线俄语词典的用户。 |

1. 在 Releases 页面下载 `Full` 或 `Lite` 安装包（可对照同页的 `SHA256SUMS.txt` 校验完整性）。
2. 双击运行安装向导。所有学习数据独立保存在 `%LOCALAPPDATA%\Slushay`，**日后覆盖安装新版不会丢失任何课程、收藏和笔记**。
3. 安装完成后，双击桌面或开始菜单中的 **Слушай** 图标，软件会自动在后台启动本机服务（`http://127.0.0.1:8765`）并打开浏览器。

> **关于 Windows SmartScreen 蓝屏提示**：由于个人开源安装包暂未购买商业代码签名证书，首次双击 `.exe` 时 Windows 可能会弹出「Windows 已保护你的电脑 / 未知发布者」。请点击 **「更多信息」→「仍要运行」** 即可继续安装。所有官方安装包均由本仓库公开的 GitHub Actions 流水线自动构建。

---

### 方式二：Docker 一键运行（macOS / Linux / Windows / NAS）

无需域名与反代，一条命令即可在本地 `8765` 端口启动：

```bash
git clone https://github.com/Vania-YUE/slushay.git
cd slushay
docker compose -f docker-compose.local.yml up -d --build
```

启动后浏览器访问 **http://127.0.0.1:8765**，所有数据持久化保存在当前目录的 `./data/` 下。

> 如需在 Docker 内启用离线俄语重音词典，启动后执行一次即可：
> ```bash
> docker compose -f docker-compose.local.yml exec app python scripts/build_ru_stress_lexicon.py
> ```

---

### 方式三：开发者源码运行（macOS / Linux / Windows）

**环境要求**：Python 3.11+（推荐 3.12）、Node.js 20+、[`uv`](https://docs.astral.sh/uv/)。

#### macOS / Linux

```bash
git clone https://github.com/Vania-YUE/slushay.git
cd slushay
chmod +x start.sh
./start.sh
```

#### Windows（PowerShell）

```powershell
git clone https://github.com/Vania-YUE/slushay.git
cd slushay
.\start.ps1 -Open
```

#### 编译离线俄语重音与释义词典（源码运行俄语用户推荐执行一次）

```bash
cd backend
uv run python scripts/build_ru_stress_lexicon.py
```

---

## 常见问题（FAQ）

<details>
<summary><strong>1. 不配置 AI API Key 也能用吗？</strong></summary>

可以。视频播放、字幕同步、点击单词跳转、离线俄语重音、本地词典释义、收藏与语料库复习均不依赖任何付费密钥。在右上角 **设置** 中填入任意 OpenAI 兼容接口（如 DeepSeek、智谱 GLM、OpenAI 等）的 Key 后，可开启全句翻译、划词深度语境释义与课程知识点解析。密钥仅保存在你的本机 SQLite 数据库中。

</details>

<details>
<summary><strong>2. 软件会收集我的学习记录或上传数据吗？</strong></summary>

**完全不会**。本软件坚持 100% 零遥测、无任何后台统计上报。仅在你主动加载 YouTube 视频、编译离线词典或调用你自己配置的 AI 翻译接口时，才会向对应服务发起请求。

</details>

<details>
<summary><strong>3. 换电脑时怎么备份和迁移学习记录？</strong></summary>

在软件右上角 **「…」** 菜单中点击导出 JSON 备份，在新电脑导入即可恢复全部课程、生词、笔记与进度；也可以直接备份本机的 `slushay.db` 文件。

</details>

<details>
<summary><strong>4. YouTube 字幕抓取失败或本地语音识别较慢怎么办？</strong></summary>

- 请确认当前网络环境可以正常访问 YouTube（必要时开启系统代理）。
- 任意课程均支持直接导入本地 `.srt` / `.vtt` 字幕，或直接选择本地音视频文件离线精听。
- 使用 `Full` 完整版首次触发无字幕本地 Whisper 识别时，会自动下载一次约 145 MB 的 `base` 语音模型并缓存在本地。

</details>

---

## 隐私与数据说明

- **零遥测**：无任何埋点、无崩溃上报、无需注册登录。
- **数据完全归你所有**：所有数据保存在标准 SQLite 文件（`slushay.db`），随时支持一键 JSON 导出与迁移。

---

## 开源协议与商业授权声明

- **源代码许可**：本项目源码采用 [**PolyForm Noncommercial License 1.0.0**](./LICENSE) 协议发布——**个人学习、研究、非营利组织及兴趣二次开发完全免费，严禁未经书面许可用于任何商业用途**。
- **商业授权**：如需用于付费软件打包销售、商业在线平台/SaaS 部署、营利性语言培训机构或集成到商业产品中，请务必先联系作者获取书面商业授权。详见 [COMMERCIAL_LICENSE.md](./COMMERCIAL_LICENSE.md)，联系邮箱：**`18311594013@163.com`**。
- **第三方组件与词典许可**：离线俄语词典数据（OpenRussian CC BY-SA 4.0、OpenCorpora CC BY-SA 3.0）、内置离线字体（SIL OFL 1.1）及开源依赖库的完整许可声明见 [THIRD_PARTY_LICENSES.md](./THIRD_PARTY_LICENSES.md)。
