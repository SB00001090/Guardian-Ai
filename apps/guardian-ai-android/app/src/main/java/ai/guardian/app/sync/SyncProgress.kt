package ai.guardian.app.sync

import org.json.JSONObject

enum class SyncStepState {
    PENDING,
    RUNNING,
    OK,
    FAILED,
}

data class SyncStep(
    val bundle: String,
    val state: SyncStepState,
    val detail: String = "",
)

/** Per-bundle progress for Guardian E2E upload. Details never include the passphrase. */
object SyncProgress {
    fun initial(bundles: Collection<String>): List<SyncStep> =
        bundles.map { SyncStep(it, SyncStepState.PENDING) }

    fun update(
        steps: List<SyncStep>,
        bundle: String,
        state: SyncStepState,
        detail: String = "",
    ): List<SyncStep> = steps.map { step ->
        if (step.bundle == bundle) step.copy(state = state, detail = detail.take(120)) else step
    }

    fun summary(steps: List<SyncStep>): String {
        if (steps.isEmpty()) return "未選擇 bundle"
        val ok = steps.count { it.state == SyncStepState.OK }
        val failed = steps.count { it.state == SyncStepState.FAILED }
        val running = steps.firstOrNull { it.state == SyncStepState.RUNNING }
        val total = steps.size
        return when {
            running != null -> "正在處理 ${running.bundle}（$ok / $total）"
            failed == 0 && ok == total -> "已完成 $ok / $total bundle"
            else -> "完成 $ok / $total · 失敗 $failed"
        }
    }

    fun failureDetail(result: JSONObject?): String {
        if (result == null) return "無法連線"
        val reason = result.optString("reason").ifBlank { result.optString("detail") }
        return reason.ifBlank { "unknown" }.take(120)
    }
}
