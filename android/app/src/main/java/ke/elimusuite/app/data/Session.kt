package ke.elimusuite.app.data

import android.content.Context
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

/** Who is signed in on this phone. The token is stored encrypted; profile details are cached for offline start. */
class Session(context: Context) {
    private val store = SecureStore(context)
    private val _signedIn = MutableStateFlow(store.get("token") != null)
    val signedIn: StateFlow<Boolean> = _signedIn
    private val _reverify = MutableStateFlow(false)
    /** True while the app waits for a periodic SMS re-check (bursars twice a week, others monthly, per school rules). */
    val reverify: StateFlow<Boolean> = _reverify

    /** Whether the phone's screen lock / fingerprint is asked when the app is opened (on by default). */
    var appLock: Boolean
        get() = store.get("lock") != "0"
        set(v) = store.put("lock", if (v) "1" else "0")

    val token: String? get() = store.get("token")
    var schoolId: Int?
        get() = store.get("school")?.toIntOrNull()
        set(v) = store.put("school", v?.toString())
    var meJson: String?
        get() = store.get("me")
        set(v) = store.put("me", v)

    fun signIn(token: String) {
        store.put("token", token)
        _signedIn.value = true
    }

    fun signOut() {
        val lock = store.get("lock")
        store.clear()
        lock?.let { store.put("lock", it) }
        _reverify.value = false
        _signedIn.value = false
    }

    fun requireReverify() { if (token != null) _reverify.value = true }
    fun reverified() { _reverify.value = false }

    fun onUnauthorized() {
        if (token != null) signOut()
    }
}
