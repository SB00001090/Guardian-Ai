package ai.guardian.app.sync

import ai.guardian.app.network.ConnectionManager
import ai.guardian.app.network.ConnectionState
import ai.guardian.app.notify.GuardianNotifier
import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters

/** Background USB / Tunnel probe. Notifies only after a real connection drop. */
class ConnectionHealthWorker(appContext: Context, params: WorkerParameters) :
    CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result {
        val cm = ConnectionManager.get(applicationContext)
        val hasTunnel = cm.getTunnelUrl() != null
        val hadSuccess = cm.lastOkAt.value != null
        if (!hasTunnel && !hadSuccess) return Result.success()

        val wasUp = cm.state.value == ConnectionState.CONNECTED || hadSuccess
        return if (cm.probeHealth()) {
            GuardianNotifier.clearConnection(applicationContext)
            Result.success()
        } else {
            if (wasUp) GuardianNotifier.connectionLost(applicationContext, cm.cacheSummary.value)
            Result.retry()
        }
    }
}
