# Google Play 上架指南 — Guardian Ai

**Developed by Suckbob | Guardian Ai**

## 1. 生成 AAB

```bash
cd apps/guardian-ai-android
gradlew.bat bundleRelease
```

產物：`app/build/outputs/bundle/release/app-release.aab`

## 2. Play Console 設定

### App 內容
- [ ] 隱私政策 URL（上傳 `PRIVACY_POLICY.md` 至 GitHub Pages 或網站）
- [ ] 資料安全表單：本機偏好、E2E 同步 bundle。無位置、無通話紀錄

### 一次性產品
- Product ID: `guardian_ai_lifetime`
- 類型：In-app product (one-time)
- **區域定價建議：**
  - 香港 HKD 88
  - 台灣 TWD 299
  - 美國 USD 12.99
  - 印度 INR 低價 tier
  - 使用 Console **Price templates** + per-country override

### 試用說明
試用由 App 內 `TrialManager` 實現（7 日），**非** Play 訂閱試用。

## 3. Policy Checklist

| 項目 | 狀態 |
|------|------|
| 無 Call Screening / 無位置權限 | 商店描述不要寫來電過濾或防盜追蹤 |
| POST_NOTIFICATIONS | 連線中斷與同步結果，Android 13+ |
| Billing permission | `com.android.vending.BILLING` |
| 無誤導性一次性付費描述 | 強調無訂閱 |
| targetSdk 34 | ✅ |
| 64-bit ABI | ✅ (bundle splits) |

## 4. 商店描述要點（中英）

**EN:** One-time purchase. 7-day free trial. Connects to your home Monster AI over Cloudflare Tunnel HTTPS or USB. End-to-end encrypted sync.

**ZH:** 一次付費永久使用，無訂閱。7 日免費試用。以 Cloudflare Tunnel 或 USB 連接家中 Monster AI，端到端加密同步。

## 5. 截圖 Placeholder

1. Home — neon dashboard + trial countdown
2. Paywall — regional price + lifetime unlock
3. Privacy — transparency dashboard
4. Guardian sync — bundle progress
5. Privacy — security notice

## 6. 內部測試軌道

1. Upload AAB to Internal testing
2. Add license testers
3. Verify billing with test card
4. Promote to Production