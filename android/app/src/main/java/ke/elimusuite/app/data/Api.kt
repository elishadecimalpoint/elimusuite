package ke.elimusuite.app.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.DeserializationStrategy
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive
import ke.elimusuite.app.BuildConfig
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.IOException
import java.util.concurrent.TimeUnit

class ApiException(val status: Int, message: String, val code: String = "", val offline: Boolean = false, val phoneHint: String = "") : Exception(message) {
    /** The server wants a one-time SMS code before it will record this money transaction. */
    val needsCode: Boolean get() = status == 428 && code == "step_up"
    /** The account is still signed in, but the school's rules want a fresh SMS check first. */
    val needsReverify: Boolean get() = status == 401 && code == "reverify"
}

/** Talks to the ElimuSuite server's /api/v1 endpoints with the signed-in token. */
class Api(private val session: Session) {
    val json = Json { ignoreUnknownKeys = true; isLenient = true; explicitNulls = false; coerceInputValues = true; encodeDefaults = true }
    val base: String = BuildConfig.BASE_URL.trimEnd('/')

    val http: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(20, TimeUnit.SECONDS)
        .readTimeout(75, TimeUnit.SECONDS)   // the free server can take up to a minute to wake
        .writeTimeout(30, TimeUnit.SECONDS)
        .retryOnConnectionFailure(true)
        .build()

    private val jsonType = "application/json; charset=utf-8".toMediaType()

    private fun request(path: String, query: Map<String, String?> = emptyMap()): Request.Builder {
        val url = (base + "/api/v1/" + path.trimStart('/')).toHttpUrl().newBuilder().apply {
            query.forEach { (k, v) -> if (!v.isNullOrBlank()) addQueryParameter(k, v) }
        }.build()
        return Request.Builder().url(url).apply {
            header("Accept", "application/json")
            header("User-Agent", "ElimuSuiteApp/${BuildConfig.VERSION_NAME} (Android)")
            session.token?.let { header("Authorization", "Bearer $it") }
            session.schoolId?.let { header("X-School-Id", it.toString()) }
        }
    }

    suspend fun raw(path: String, query: Map<String, String?> = emptyMap(), body: JsonElement? = null): String = withContext(Dispatchers.IO) {
        val b = request(path, query)
        if (body != null) b.post(json.encodeToString(JsonElement.serializer(), body).toRequestBody(jsonType))
        val resp = try {
            http.newCall(b.build()).execute()
        } catch (e: IOException) {
            throw ApiException(0, "No connection to the school server. Check your data or Wi-Fi.", offline = true)
        }
        resp.use { r ->
            val text = r.body?.string().orEmpty()
            if (!r.isSuccessful) {
                val err = try { json.parseToJsonElement(text) as? JsonObject } catch (_: Exception) { null }
                val msg = err?.get("error")?.jsonPrimitive?.content ?: when (r.code) {
                    401 -> "Please sign in again."
                    403 -> "You do not have permission for this."
                    404 -> "Not found."
                    in 500..599 -> "The school server had a problem. Try again shortly."
                    else -> "Request failed (${r.code})."
                }
                val code = err?.get("code")?.jsonPrimitive?.content ?: ""
                if (r.code == 401) { if (code == "reverify") session.requireReverify() else session.onUnauthorized() }
                throw ApiException(r.code, msg, code, phoneHint = err?.get("phone_hint")?.jsonPrimitive?.content ?: "")
            }
            text
        }
    }

    suspend fun <T> get(path: String, de: DeserializationStrategy<T>, query: Map<String, String?> = emptyMap()): T =
        json.decodeFromString(de, raw(path, query))

    suspend fun <T> post(path: String, body: JsonElement, de: DeserializationStrategy<T>): T =
        json.decodeFromString(de, raw(path, body = body))

    /** Bytes of a file (e.g. a report card PDF) fetched with the token. */
    suspend fun bytes(absolutePath: String): ByteArray = withContext(Dispatchers.IO) {
        val b = Request.Builder().url(base + absolutePath).header("Authorization", "Bearer ${session.token}")
        session.schoolId?.let { b.header("X-School-Id", it.toString()) }
        val resp = try { http.newCall(b.build()).execute() } catch (e: IOException) {
            throw ApiException(0, "No connection to the school server.", offline = true)
        }
        resp.use { r ->
            if (r.code == 401) session.requireReverify()
            if (!r.isSuccessful) throw ApiException(r.code, if (r.code == 404) "File not found." else "Download failed (${r.code}).")
            r.body?.bytes() ?: ByteArray(0)
        }
    }
}
