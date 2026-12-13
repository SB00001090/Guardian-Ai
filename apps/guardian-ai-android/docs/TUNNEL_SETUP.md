# Cloudflare Tunnel 設定 — Guardian Ai

**Developed by Suckbob | Guardian Ai**

## 架構

```
[Android App] ──HTTPS──► [*.trycloudflare.com] ──cloudflared──► [127.0.0.1:7860 main.py]
[Web UI]      ──HTTPS──► [monster-ai.pages.dev]  ──VITE_MONSTER_API_URL──► 同上 Tunnel
```

- **唔使輸入 IP**
- **完全唔用 Tailscale**
- 所有請求走 **HTTPS**（TLS 由 Cloudflare 終止）

## 電腦端步驟

### 1. 啟動 Monster AI 後端

```bat
cd C:\MonsterAI\monster-ai
python main.py
```

確認：`http://127.0.0.1:7860/health` → `{"status":"ok",...}`

### 2. 啟動 Quick Tunnel

```bat
run-tunnel.bat
```

或：

```bat
python scripts\deploy_cloudflare.py --tunnel
```

複製輸出中的 URL，例如：

```
https://requirements-controversy-length-pam.trycloudflare.com
```

### 3. 儲存 URL（可選）

Tunnel URL 由 `run-tunnel.bat` 印出。在 App 的 Cloudflare Tunnel URL 欄貼上並儲存。

## Android App 設定

1. 安裝 Guardian Ai APK（`apps/guardian-ai-android`，`gradlew assembleRelease`）
2. 開啟 App → **Cloudflare Tunnel URL** 欄位
3. 貼上完整 `https://xxx.trycloudflare.com`（**勿加 :7860**）
4. 按 **儲存 Tunnel URL** → **測試連線**
5. 首頁會顯示上次成功時間、離線快取，並在斷線後自動重試 USB 與 Tunnel

## 連線範例（Kotlin / Retrofit）

```kotlin
// TunnelConnection.normalizeUrl() 驗證 URL
val baseUrl = "https://xxx.trycloudflare.com/"

val client = OkHttpClient.Builder()
    .connectTimeout(8, TimeUnit.SECONDS)
    .readTimeout(12, TimeUnit.SECONDS)
    .addInterceptor(RetryInterceptor(maxRetries = 3))
    .build()

val api = Retrofit.Builder()
    .baseUrl(baseUrl)
    .client(client)
    .addConverterFactory(ScalarsConverterFactory.create())
    .build()
    .create(MonsterApiService::class.java)

// 健康檢查
val health = client.newCall(
    Request.Builder().url("${baseUrl}health").get().build()
).execute()
```

## 自動重連與離線快取

| 機制 | 說明 |
|------|------|
| `RetryInterceptor` | 手動測試與同步：瞬斷重試 3 次 |
| 前景自動重試 | 未連線時 5s 起指數退避，上限 60s；已連線每 60s 輕量探測 |
| `ConnectionHealthWorker` | 每 30 分鐘背景探測 `/health`，中斷時通知 |
| `last_health.json` | 只在畫面上顯示摘要，不顯示原始 JSON |
| 連線狀態 UI | CONNECTED / CONNECTING / DEGRADED / OFFLINE / NOT_CONFIGURED |

## 注意事項

- Quick Tunnel **無 SLA**，重啟 cloudflared 後 URL 會變
- 生產環境建議使用 [Named Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-apps/)
- `config.yaml` → `web.cors_origins` 加入 `https://monster-ai.pages.dev`