package ai.guardian.app.sync

import ai.guardian.app.guardian.GuardianCredentials
import ai.guardian.app.guardian.GuardianSyncClient
import ai.guardian.app.network.ConnectionManager
import ai.guardian.app.notify.GuardianNotifier
import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * Background Guardian preferences sync when the E2E passphrase is remembered.
 * Developed by Suckbob | Guardian Ai
 */
class GuardianSyncWorker(
    context: Context,
    params: WorkerParameters,
) : CoroutineWorker(context, params) {

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val creds = GuardianCredentials(applicationContext)
        if (!creds.isConfigured()) return@withContext Result.success()

        val passphrase = creds.getPassphrase()
        if (passphrase.isNullOrBlank() || passphrase.length < 8) {
            return@withContext Result.success()
        }

        val provider = creds.getProvider() ?: return@withContext Result.success()
        val sub = creds.getProviderSub() ?: return@withContext Result.success()
        val client = GuardianSyncClient(applicationContext)
        val tunnel = ConnectionManager.get(applicationContext).getTunnelUrl()
        val payload = GuardianSyncClient.buildPreferencesPayload(applicationContext, tunnel)

        val result = client.uploadBundle(
            provider = provider,
            providerSub = sub,
            passphrase = passphrase,
            bundleType = "preferences",
            payload = payload,
            deviceId = creds.deviceId(applicationContext),
        )

        val ok = result?.optBoolean("ok") == true
        val detail = if (ok) "preferences 已加密上傳" else SyncProgress.failureDetail(result)
        GuardianNotifier.syncResult(applicationContext, ok, detail)
        if (ok) Result.success() else Result.retry()
    }
}
