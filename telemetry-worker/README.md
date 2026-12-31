# Slushay Telemetry Relay (Cloudflare Worker)

轻量、无状态的匿名聚合使用统计中转服务。仅接收用户明确同意后发送的白名单计数 JSON，丢弃来源 IP 与未知字段，按天累加写入私有仓库 `Vania-YUE/slushay-feedback` 的 `用户数据反馈/YYYY-MM/YYYY-MM-DD.json`。

## 首次部署（3 步）

1. 在 GitHub 生成一个仅限 `Vania-YUE/slushay-feedback` 仓库、`Contents: Read and write` 权限的 Fine-Grained Personal Access Token：
   https://github.com/settings/personal-access-tokens/new
2. 在本目录部署 Worker 并写入 Token（Token 仅存 Cloudflare 加密 Secret，绝不进入代码库或安装包）：
   ```powershell
   cd telemetry-worker
   npx wrangler login
   npx wrangler deploy
   npx wrangler secret put GITHUB_TOKEN
   ```
3. 记下部署输出的 `https://slushay-telemetry.<subdomain>.workers.dev`，如需在客户端固定该地址，填入 `backend/app/services/telemetry.py` 的 `DEFAULT_TELEMETRY_ENDPOINT`（或通过环境变量 `SLUSHAY_TELEMETRY_URL` 指定）。

## 本地测试

```powershell
node --test telemetry-worker/test/worker.test.mjs
```
