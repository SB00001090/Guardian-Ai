# Guardian Ai — GitHub Release 描述模板

**Developed by Suckbob | Guardian Ai**

複製以下內容至 [GitHub Releases](https://github.com/SB00001090/Guardian-Ai/releases) 建立新版本。

**重要警告**：不建議完全覆蓋整個庫或舊 Release。使用新版本標籤以保留可回滾點，避免資料損失或部署中斷。

---

## Release title

```
Guardian Ai v1.1.0-threat-intel-20261230
```

## Release body

```markdown
## Guardian Ai v1.1.0-threat-intel-20261230

**Developed by Suckbob | Guardian Ai**

### 威脅情報更新（Grok 4.7 分析 2026-12-30）

- 新增 `deploy/guardian/THREAT_INTEL_2026-12-30.md`：最新 AI Agentic (ARTEX) 大規模利用、ByteDance UI-TARS CVE-2026-81735 (CVSS 10.0 missing auth RCE, npm 仍未修)、NemesIIS 等 unauth RCE、CISA KEV 新增、Deepfake/假冒詐騙浪潮。
- 強化方案：Threat Intel 入取、行為異常偵測（對抗 AI 代理）、反詐騙/Deepfake 對抗、Self-Healing 人工關卡、供應鏈扫描。
- 優先 local-first、最小權限、可逆性、用戶可控。

### 新功能（保留以往）

- 幼兒教育式學習系統 — 由淺入深、正面鼓勵、溫和糾正
- Grok 監督整個學習週期
- 自主網絡學習 + 藝術品質分診
- OC 反抄襲指紋 + GDA- 不可見浮水印
- 訓練檔案全面 AES-256-GCM 加密
- E2E 雲端同步（Google / GitHub OAuth + passphrase）
- 硬編碼免責聲明（含幼兒學習提醒）

### 已移除

- Call Guard 全部功能
- Tailscale 連線
- QR Code 配對

### 安裝

- 桌面: run.bat → http://127.0.0.1:7860
- 遠端: Cloudflare Tunnel + 手動貼上 HTTPS URL
- Android: GitHub Releases APK + USB adb install

Docs: [THREAT_INTEL_2026-12-30.md](deploy/guardian/THREAT_INTEL_2026-12-30.md) · [ARCHITECTURE.md](deploy/guardian/ARCHITECTURE.md)
```

## 建議操作

1. 在 GitHub UI 或使用 gh CLI 建立新 Release，使用以上標題與內容。
2. 不要刪除舊的 v1.0.0-guardian-ai 或 v1.3.1 tag/版本，以保留回滾。
3. 完全覆蓋庫內容風險高，已避免執行破壞性更新。本次僅更新威脅情報檔案與模板。

## Repo description（保持）

Guardian Ai — local-first AI platform with toddler-style learning, OC anti-plagiarism, encrypted training vault, E2E sync. Developed by Suckbob | Guardian Ai. Call Guard removed.
