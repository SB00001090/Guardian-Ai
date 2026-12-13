package ai.guardian.app.notify

import ai.guardian.app.R
import ai.guardian.app.ui.MainActivity
import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat

/**
 * Local notifications for tunnel loss and E2E sync.
 * Bodies stay generic: no passphrase, tunnel URL, or raw health JSON.
 */
object GuardianNotifier {
    private const val CHANNEL_CONNECTION = "guardian_connection"
    private const val CHANNEL_SYNC = "guardian_sync"
    const val ID_CONNECTION = 4101
    const val ID_SYNC = 4102

    fun connectionLost(context: Context, cacheHint: String?) {
        val extra = cacheHint?.take(80)?.let { " $it" }.orEmpty()
        post(
            context,
            channelId = CHANNEL_CONNECTION,
            notificationId = ID_CONNECTION,
            title = "Guardian Ai 連線中斷",
            text = "家中 Monster AI 暫時連不上。可繼續查看離線快取。$extra".trim(),
        )
    }

    fun clearConnection(context: Context) {
        if (!canPost(context)) return
        NotificationManagerCompat.from(context).cancel(ID_CONNECTION)
    }

    fun syncResult(context: Context, ok: Boolean, detail: String) {
        val safe = detail.take(80)
        if (ok) {
            post(
                context,
                channelId = CHANNEL_SYNC,
                notificationId = ID_SYNC,
                title = "Guardian 同步完成",
                text = safe.ifBlank { "加密 bundle 已上傳" },
            )
        } else {
            post(
                context,
                channelId = CHANNEL_CONNECTION,
                notificationId = ID_SYNC,
                title = "Guardian 同步未完成",
                text = safe.ifBlank { "請開啟 App 檢查 Tunnel 或 USB" },
            )
        }
    }

    private fun post(
        context: Context,
        channelId: String,
        notificationId: Int,
        title: String,
        text: String,
    ) {
        if (!canPost(context)) return
        ensureChannels(context)
        val open = PendingIntent.getActivity(
            context,
            notificationId,
            Intent(context, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
            },
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val notification = NotificationCompat.Builder(context, channelId)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setContentIntent(open)
            .setAutoCancel(true)
            .setOnlyAlertOnce(true)
            .build()
        NotificationManagerCompat.from(context).notify(notificationId, notification)
    }

    private fun ensureChannels(context: Context) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val manager = context.getSystemService(NotificationManager::class.java) ?: return
        manager.createNotificationChannel(
            NotificationChannel(
                CHANNEL_CONNECTION,
                "連線狀態",
                NotificationManager.IMPORTANCE_DEFAULT,
            ).apply { description = "USB 或 Cloudflare Tunnel 中斷時通知" },
        )
        manager.createNotificationChannel(
            NotificationChannel(
                CHANNEL_SYNC,
                "雲端同步",
                NotificationManager.IMPORTANCE_LOW,
            ).apply { description = "Guardian E2E 同步結果" },
        )
    }

    private fun canPost(context: Context): Boolean {
        if (Build.VERSION.SDK_INT < 33) return true
        return ContextCompat.checkSelfPermission(
            context,
            Manifest.permission.POST_NOTIFICATIONS,
        ) == PackageManager.PERMISSION_GRANTED
    }
}
