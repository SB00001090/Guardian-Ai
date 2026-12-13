package ai.guardian.app

import ai.guardian.app.sync.SyncProgress
import ai.guardian.app.sync.SyncStepState
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class SyncProgressTest {
    @Test
    fun tracksEachBundleAndSummarizes() {
        val selected = listOf("preferences", "oc_cards")
        var steps = SyncProgress.initial(selected)
        assertEquals("未選擇 bundle", SyncProgress.summary(emptyList()))
        steps = SyncProgress.update(steps, "preferences", SyncStepState.RUNNING)
        assertEquals("正在處理 preferences（0 / 2）", SyncProgress.summary(steps))
        steps = SyncProgress.update(steps, "preferences", SyncStepState.OK)
        steps = SyncProgress.update(steps, "oc_cards", SyncStepState.FAILED, "decrypt_failed")
        assertEquals("完成 1 / 2 · 失敗 1", SyncProgress.summary(steps))
        assertEquals(SyncStepState.FAILED, steps[1].state)
        assertEquals("已完成 2 / 2 bundle", SyncProgress.summary(
            SyncProgress.update(steps, "oc_cards", SyncStepState.OK),
        ))
    }

    @Test
    fun failureDetailNeverEchoesPassphrase() {
        assertEquals("無法連線", SyncProgress.failureDetail(null))
        val body = JSONObject()
            .put("ok", false)
            .put("reason", "bad_passphrase")
            .put("passphrase", "should-not-appear")
        val detail = SyncProgress.failureDetail(body)
        assertEquals("bad_passphrase", detail)
        assertTrue(!detail.contains("should-not-appear"))
    }
}
