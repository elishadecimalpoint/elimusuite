package ke.elimusuite.app.data

import android.content.Context
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.util.UUID

/** One place for the server connection, sign-in, offline cache and outbox. */
object Elimu {
    lateinit var session: Session; private set
    lateinit var api: Api; private set
    lateinit var cache: Cache; private set
    lateinit var outbox: Outbox; private set
    private lateinit var appContext: Context

    private val _reloads = MutableStateFlow(0)
    /** Bumped after an SMS re-check so open screens fetch again. */
    val reloads: StateFlow<Int> = _reloads
    fun reloadAll() { _reloads.value++ }

    private val _me = MutableStateFlow<Me?>(null)
    val me: StateFlow<Me?> = _me

    fun init(context: Context) {
        if (::session.isInitialized) return
        appContext = context.applicationContext
        session = Session(appContext)
        api = Api(session)
        cache = Cache(appContext)
        outbox = Outbox(appContext, api)
        _me.value = session.meJson?.let { runCatching { api.json.decodeFromString(Me.serializer(), it) }.getOrNull() }
    }

    suspend fun refreshMe(): Me {
        val text = api.raw("me")
        val me = api.json.decodeFromString(Me.serializer(), text)
        session.meJson = text
        if (session.schoolId == null) session.schoolId = me.school.id
        _me.value = me
        return me
    }

    suspend fun switchSchool(id: Int) {
        api.raw("me/school", body = buildJsonObject { put("school_id", id) })
        session.schoolId = id
        cache.clear()
        refreshMe()
    }

    suspend fun signOut() {
        runCatching { api.raw("auth/logout", body = JsonObject(emptyMap())) }
        outbox.clear()
        cache.clear()
        session.signOut()
        _me.value = null
    }

    fun newClientId(): String = UUID.randomUUID().toString()

    /** Queue a write for later (offline) and ask the sync worker to send it when the network returns. */
    suspend fun queue(path: String, body: JsonElement, label: String) {
        outbox.add(OutboxItem(newClientId(), path, body, label, System.currentTimeMillis()))
        SyncWorker.schedule(appContext)
    }

    fun withClientId(body: JsonObject, id: String = newClientId()): JsonObject =
        JsonObject(body + ("client_id" to JsonPrimitive(id)))
}
