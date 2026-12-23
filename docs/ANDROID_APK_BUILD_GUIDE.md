# Слушай (Slushay) Android APK 自动构建与真机测试指南

> 本指南对应 Phase 4 交付：通过 Capacitor 将 React 19 + Vite 6 前端打包为原生 Android `.apk`，由 GitHub Actions 在云端自动编译并签名（Windows 本机无需安装重型 Android Studio）。

---

## 1. 已集成的原生 Android 能力

1. **云端域名动态配置 + 编译期注入**：
   - 支持构建时通过 `VITE_API_BASE_URL` 固化云端域名（如 `https://learn.example.top`）；
   - 也支持在 APK 登录页或设置内动态修改云端服务器地址，一个 APK 即可自由切换不同部署节点。
2. **原生级 30 天持久登录**：
   - 登录令牌与 Refresh Token 同时持久化至 Android 原生 `SharedPreferences`（`@capacitor/preferences`）与 `localStorage`，杀后台或低内存清理 WebView 后自动恢复登录态并静默续签。
3. **系统分享一键建课（`ACTION_SEND`）**：
   - 已在 `AndroidManifest.xml` 注册 `text/plain` 分享接收器，在 **B站 App** 或 **YouTube App** 点击「分享 → Слушай」即可直接提取链接（支持 `BV` / `b23.tv` / `youtu.be` / 播客 / 直链）并自动切换到「我的书架」开始导入。
4. **锁屏后台精听与音画无缝切换**：
   - 配置 `androidScheme: 'https'`（Origin 为 `https://localhost`，已提前兼容后端 `SLUSHAY_ALLOWED_ORIGINS` 与 R2/COS/OSS CORS）、`setMediaPlaybackRequiresUserGesture(false)` 及 Web Media Session 元数据，支持托管精选课与 B站/播客音频模式在锁屏通知栏控制播放、暂停与快进退。

---

## 2. 一次性配置签名密钥（Release APK 推荐）

> 如果暂未配置密钥，GitHub Actions 在 `build_type=auto` 下也会自动降级编译可安装的 **Debug APK** 供真机抢先测试；长期分发与覆盖升级建议生成一次正式签名 Keystore 并妥善双份备份。

### 2.1 生成 Keystore（任意已装 JDK 的机器或 WSL / VPS）

```bash
keytool -genkeypair -v -keystore slushay-release.keystore \
  -alias slushay -keyalg RSA -keysize 2048 -validity 10000
```

> ⚠️ 请把 `slushay-release.keystore` 与口令双份备份至密码管理器 / 离线网盘。一旦丢失，后续新版 APK 将无法覆盖安装，只能卸载重装。

### 2.2 转为 Base64 并写入 GitHub Secrets

Linux / macOS：
```bash
base64 -w 0 slushay-release.keystore
```
Windows PowerShell：
```powershell
[Convert]::ToBase64String([IO.File]::ReadAllBytes("slushay-release.keystore")) | Set-Clipboard
```

在 GitHub 仓库 `Vania-YUE/slushay` → **Settings → Secrets and variables → Actions** 配置：
- **Variables（仓库变量）**：
  - `SLUSHAY_API_BASE_URL`：你的云端域名，例如 `https://learn.example.top`（末尾不加 `/`）
- **Secrets（机密，4 项）**：
  - `ANDROID_KEYSTORE_BASE64`：上一步生成的 Base64 字符串
  - `ANDROID_KEYSTORE_PASSWORD`：Keystore 密码
  - `ANDROID_KEY_ALIAS`：`slushay`
  - `ANDROID_KEY_PASSWORD`：Key 密码

---

## 3. 触发构建并下载 APK

- **方式 A（手动一键构建）**：打开 GitHub 仓库 → **Actions → Build Android APK → Run workflow**，可按需覆盖 `api_base_url`，约 3–5 分钟后在本次 Run 底部的 **Artifacts** 下载 `slushay-android-apk-*.zip`。
- **方式 B（打 Tag 自动发 Release）**：
  ```bash
  git tag v0.4.0
  git push origin v0.4.0
  ```
  构建完成后会自动在 **Releases** 页面附带签名 `.apk` 直接供小圈子成员手机下载安装。

---

## 4. 安卓真机无 VPN 逐项验收清单

- [ ] 安装 APK，首次启动在登录页确认或填入云端域名（如 `https://learn.example.top`），用账号登录成功；
- [ ] 彻底划掉后台重新打开 App：保持登录态不掉线；
- [ ] 打开「精选发现」→ 选主题/难度 → 点击托管精选课：2 秒内起播、拖动流畅、点击「切音频 / 看视频」毫秒进度与倍速不丢失；
- [ ] 在音频模式下锁屏：后台持续播放，锁屏通知栏可正常暂停/继续/快退；
- [ ] 打开 **B站 App** → 任意视频点「分享 → 更多 → Слушай」：自动跳回 App 并提取链接建课；
- [ ] 开启手机飞行模式：已学课程字幕、重音与个人语料库仍可离线阅读与复习。
