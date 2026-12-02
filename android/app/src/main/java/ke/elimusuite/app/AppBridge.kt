package ke.elimusuite.app

import android.content.Intent
import android.net.Uri
import android.webkit.JavascriptInterface
import android.widget.Toast
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import org.json.JSONObject

/**
 * Exposed to ElimuSuite pages as `window.ElimuApp`. Only answers pages from the ElimuSuite site.
 *
 *   ElimuApp.isApp()                    -> true
 *   ElimuApp.version()                  -> "1.0.0"
 *   ElimuApp.scan("callbackName")       -> opens the camera scanner; calls window.callbackName(code) (or with null when cancelled)
 *   ElimuApp.share(text)                -> Android share sheet (WhatsApp, SMS, email …)
 */
class AppBridge(private val activity: MainActivity) {

    private val callbackName = Regex("^[A-Za-z_][A-Za-z0-9_]{0,40}$")

    @JavascriptInterface
    fun isApp(): Boolean = true

    @JavascriptInterface
    fun version(): String = BuildConfig.VERSION_NAME

    @JavascriptInterface
    fun scan(callback: String) {
        if (!callbackName.matches(callback)) return
        activity.runOnUiThread {
            val url = activity.web.url ?: return@runOnUiThread
            if (!activity.isOwnSite(Uri.parse(url))) return@runOnUiThread
            val options = GmsBarcodeScannerOptions.Builder()
                .setBarcodeFormats(Barcode.FORMAT_QR_CODE, Barcode.FORMAT_CODE_128, Barcode.FORMAT_CODE_39, Barcode.FORMAT_EAN_13, Barcode.FORMAT_EAN_8)
                .build()
            GmsBarcodeScanning.getClient(activity, options).startScan()
                .addOnSuccessListener { code -> reply(callback, code.rawValue) }
                .addOnCanceledListener { reply(callback, null) }
                .addOnFailureListener {
                    Toast.makeText(activity, R.string.scan_failed, Toast.LENGTH_SHORT).show()
                    reply(callback, null)
                }
        }
    }

    @JavascriptInterface
    fun share(text: String) {
        val clean = text.take(2000)
        activity.runOnUiThread {
            val url = activity.web.url ?: return@runOnUiThread
            if (!activity.isOwnSite(Uri.parse(url))) return@runOnUiThread
            val send = Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, clean)
            activity.startActivity(Intent.createChooser(send, null))
        }
    }

    private fun reply(callback: String, value: String?) {
        val arg = if (value == null) "null" else JSONObject.quote(value)
        activity.web.evaluateJavascript("window['$callback'] && window['$callback']($arg);", null)
    }
}
