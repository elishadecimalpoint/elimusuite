package ke.elimusuite.app.data

import android.content.Context
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.JsonElement
import java.io.File
import java.security.MessageDigest

/** Last good answer for each screen, so lists still open without network. Cleared on sign-out. */
class Cache(context: Context) {
    private val dir = File(context.filesDir, "cache").apply { mkdirs() }
    private fun file(key: String): File {
        val h = MessageDigest.getInstance("SHA-256").digest(key.toByteArray()).joinToString("") { "%02x".format(it) }.take(32)
        return File(dir, "$h.json")
    }
    fun put(key: String, text: String) = try { file(key).writeText(text) } catch (_: Exception) {}
    fun get(key: String): Pair<String, Long>? = file(key).takeIf { it.exists() }?.let { it.readText() to it.lastModified() }
    fun clear() { dir.listFiles()?.forEach { it.delete() } }
}

@Serializable
data class OutboxItem(
    val id: String, val path: String, val body: JsonElement, val label: String, val created: Long,
    val error: String? = null, val attempts: Int = 0,
)

/**
 * Work saved while offline (attendance, marks, gate scans, payments). Each item carries a client_id, so the server
 * applies it once even if it is sent twice. Sent in order by [SyncWorker] when the network returns.
 */
class Outbox(context: Context, private val api: Api) {
    private companion object { const val NEEDS_CODE = "needs an SMS code" }
    private val file = File(context.filesDir, "outbox.json")
    private val lock = Mutex()
    private val serializer = ListSerializer(OutboxItem.serializer())
    private val _items = MutableStateFlow(load())
    val items: StateFlow<List<OutboxItem>> = _items

    private fun load(): List<OutboxItem> = try {
        if (file.exists()) api.json.decodeFromString(serializer, file.readText()) else emptyList()
    } catch (_: Exception) { emptyList() }

    private fun save(list: List<OutboxItem>) {
        file.writeText(api.json.encodeToString(serializer, list))
        _items.value = list
    }

    suspend fun add(item: OutboxItem) = lock.withLock { save(_items.value + item) }

    suspend fun remove(id: String) = lock.withLock { save(_items.value.filterNot { it.id == id }) }

    suspend fun clear() = lock.withLock { save(emptyList()) }

    /** Sends everything it can. Returns how many items were delivered. */
    suspend fun flush(): Int {
        var sent = 0
        for (item in _items.value.toList()) {
            if (item.error?.startsWith(NEEDS_CODE) == true) continue   // re-sending would only send another SMS
            try {
                api.raw(item.path, body = item.body)
                remove(item.id)
                sent++
            } catch (e: ApiException) {
                if (e.offline || e.status >= 500 || e.status == 401) break   // try again later, keep the order
                val note = if (e.needsCode) "$NEEDS_CODE — open Receive fees and record it again" else e.message
                lock.withLock { save(_items.value.map { if (it.id == item.id) it.copy(error = note, attempts = it.attempts + 1) else it }) }
            }
        }
        return sent
    }
}
