# release-staging/（更新包前兆）

本目录用于收集 **尚未打包发布给外部用户** 的日常小更新、体验优化与缺陷修复记录（简称「更新包前兆」），避免每次小改动都重复构建大体积 Windows/macOS 安装包。

## 标准协作流程（所有 Agent：Antigravity 1 / Antigravity 2 / Codex 必须遵守）

1. **日常小更新（用户未明确要求发新版本时）**：
   - 代码改动按正常流程验证并提交推送到 `main`（同时按需部署本机 `8765`）；
   - **禁止**擅自升版本号、构建 `.exe` 安装包、打 `v*` tag 或发布 GitHub Release；
   - **必须**将本次对用户可见的改动同步登记到 [`PENDING_RELEASE.md`](./PENDING_RELEASE.md) 对应分类（`Features` / `Improvements` / `Fixes`）下，写明日期、简明改动描述、关键文件与提交短 SHA（同一次提交或紧随追加）。
   - 注意：严禁将源代码文件复制进本目录，本目录只存变更登记与发版前兆说明。

2. **集中打包发版（仅当用户明确下达发新版本指令时）**：
   - 读取 [`PENDING_RELEASE.md`](./PENDING_RELEASE.md) 中累积的全部条目，去重归类并整理写入 `CHANGELOG.md` 与新版本 Release 说明；
   - 升级版本号，在本机运行 `packaging/windows/build_windows.ps1` 构建并冒烟测试最新 `Full` & `Lite` 安装包；
   - 发布新 GitHub Release（保留本地完整 `Full` 包、等待 macOS bundle CI 附加）、更新 `README.md` / `README.zh-CN.md` 下载直链与大小，并清理被取代的旧版 Release 与旧 `v*` tag（保留 `media-v1`）；
   - 发版完成后，将 [`PENDING_RELEASE.md`](./PENDING_RELEASE.md) 重置清空，更新「上次已发布基线版本」为新版本号，继续收集下一波前兆。
