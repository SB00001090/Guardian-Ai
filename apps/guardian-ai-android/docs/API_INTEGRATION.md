# Guardian Ai Android — API Integration

**Base URL:** `https://<your-tunnel>.trycloudflare.com` or USB `http://127.0.0.1:7860` after `adb reverse`.

Developed by Suckbob | Guardian Ai

Call screening, threat-db, and `/api/callguard/*` are not part of this client.

## Endpoints the app calls

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/health` | Liveness. Cached locally as a short offline hint |
| GET | `/api/guardian/status` | Platform status |
| GET | `/api/guardian/connection` | Tunnel policy |
| GET | `/api/guardian/sync/list` | E2E manifest |
| POST | `/api/guardian/sync/upload` | Encrypted bundle upload |
| POST | `/api/guardian/sync/download` | Encrypted bundle download |
| GET | `/api/guardian/training/export` | Encrypted training vault |
| POST | `/api/guardian/training/import` | Restore training vault |

Passphrases stay in Android Keystore (`GuardianCredentials`). Requests send the passphrase so the home instance can decrypt; the app does not log it.

## Android client stack

- **OkHttp** + `RetryInterceptor` (manual tests and sync)
- **Fast probe** for auto-reconnect (about 1.5s, no stacked retries)
- **Retrofit** `MonsterApiService` — `/health` and `/api/guardian/*` only
- **WorkManager** — health probe every 30 minutes, preferences sync every 12 hours
- **Notifications** — connection drop and sync result. No tunnel URL in the text
- **Offline cache** — `files/last_health.json`, summarized on the home screen

## Dify / Make / Sentry

- Make: `deploy/make/SCENARIO.md`
- Sentry: `client/src/lib/sentry.ts` + backend `integrations.sentry_dsn`