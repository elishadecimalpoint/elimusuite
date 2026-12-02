package ke.elimusuite.app.web

import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.webkit.JavascriptInterface
import android.webkit.WebView
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import org.json.JSONObject
import ke.elimusuite.app.BuildConfig

/** `window.ElimuApp` for ElimuSuite web pages opened inside the app: isApp(), version(), scan(callback), share(text). */
class AppBridge(private val activity: Activity, private val web: WebView) {
    private val callbackName = Regex("^[A-Za-z_][A-Za-z0-9_]{0,40}$")
    private val host = Uri.parse(BuildConfig.BASE_URL).host

    private fun ownPage(): Boolean = Uri.parse(web.url ?: "").host.equals(host, ignoreCase = true)

    @JavascriptInterface fun isApp(): Boolean = true
    @JavascriptInterface fun version(): String = BuildConfig.VERSION_NAME

    @JavascriptInterface
    fun scan(callback: String) {
        if (!callbackName.matches(callback)) return
        activity.runOnUiThread {
            if (!ownPage()) return@runOnUiThread
            val opts = GmsBarcodeScannerOptions.Builder()
                .setBarcodeFormats(Barcode.FORMAT_QR_CODE, Barcode.FORMAT_CODE_128, Barcode.FORMAT_CODE_39, Barcode.FORMAT_EAN_13).build()
            GmsBarcodeScanning.getClient(activity, opts).startScan()
                .addOnSuccessListener { reply(callback, it.rawValue) }
                .addOnCanceledListener { reply(callback, null) }
                .addOnFailureListener { reply(callback, null) }
        }
    }

    @JavascriptInterface
    fun share(text: String) {
        activity.runOnUiThread {
            if (!ownPage()) return@runOnUiThread
            activity.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, text.take(2000)), null))
        }
    }

    private fun reply(callback: String, value: String?) {
        web.evaluateJavascript("window['$callback'] && window['$callback'](${if (value == null) "null" else JSONObject.quote(value)});", null)
    }
}
