# Guardian Ai — Privacy Policy / 隱私政策

**Developed by Suckbob | Guardian Ai**  
**Last updated:** 2026-12-05

This policy matches the Android client in `apps/guardian-ai-android`. The app does not screen calls, read location, or monitor the SIM.

---

## English

### Who we are
Guardian Ai for Android is published by Suckbob. It connects to a Monster AI instance you run at home.

### Data on the device
- Cloudflare Tunnel URL, saved in app preferences
- Last `/health` response, saved under app files and shown only as a short summary
- OAuth provider, account id, and optional E2E passphrase, stored with Android Keystore (`EncryptedSharedPreferences`)
- Trial and one-time purchase flags
- A local crash log (`last_crash.txt`) if the app closes unexpectedly

The passphrase and sync identity are not written into notifications or the health-cache summary.

### Where data goes
- **USB:** `adb reverse` to `127.0.0.1:7860` on the phone. No LAN IP is entered.
- **Remote:** HTTPS to your Cloudflare Tunnel hostname only.
- **Sync:** bundles are encrypted for your home Monster AI instance (preferences, OC cards, chat sessions, training vault). The app does not upload them to a separate Guardian cloud account.
- **Google Play Billing:** purchase verification for the lifetime unlock.

### What this app does not do
- No call screening, call log, or threat database
- No location, Wi-Fi tracking, or SIM monitoring
- No Tailscale and no QR pairing

### Notifications
If you allow notifications, the app can tell you that the home connection dropped or that a background sync finished. The text does not include the tunnel URL or the passphrase.

---

## 繁體中文

### 資料留在哪裡
Tunnel URL、試用狀態與上次健康檢查存在本機。OAuth 身分與 E2E passphrase 放在 Android Keystore。健康檢查只以短摘要顯示，通知不會帶 Tunnel URL 或 passphrase。

### 連線
只使用 USB `adb reverse`（手機上的 `127.0.0.1`）或您自己的 Cloudflare Tunnel HTTPS。不使用 Tailscale，不手動輸入區網 IP。

### 同步
同步 bundle（preferences、oc_cards、chat_sessions、training_vault）送到您家中的 Monster AI，由 passphrase 做端到端加密。本 App 沒有另一套公開雲端帳號。

### 本 App 不做的事
無來電過濾、無位置、無 SIM 監控、無威脅庫。

### 付費
Google Play 一次性購買，7 日試用在 App 內計算，不是訂閱。
