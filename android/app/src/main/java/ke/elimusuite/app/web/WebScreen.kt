package ke.elimusuite.app.web

import android.annotation.SuppressLint
import android.app.Activity
import android.app.DownloadManager
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.view.ViewGroup
import android.webkit.CookieManager
import android.webkit.MimeTypeMap
import android.webkit.URLUtil
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Toast
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.FileProvider
import ke.elimusuite.app.BuildConfig
import ke.elimusuite.app.data.Elimu
import ke.elimusuite.app.ui.ErrorBox
import java.io.File

private val baseUri: Uri = Uri.parse(BuildConfig.BASE_URL)
private fun own(uri: Uri) = uri.scheme == baseUri.scheme && uri.host.equals(baseUri.host, ignoreCase = true)

/**
 * The full esedu web system inside the app, already signed in: the app's token is exchanged for a web session
 * (`/api/v1/auth/web-session`). Uploads, downloads, phone/WhatsApp links and the scanner bridge work as in a native app.
 */
@SuppressLint("SetJavaScriptEnabled")
@Composable
fun WebScreen(path: String, modifier: Modifier = Modifier, onExit: (() -> Unit)? = null) {
    val context = LocalContext.current
    val activity = context as Activity
    var progress by remember { mutableIntStateOf(0) }
    var failed by remember { mutableStateOf(false) }
    var fileCallback by remember { mutableStateOf<ValueCallback<Array<Uri>>?>(null) }
    var cameraUri by remember { mutableStateOf<Uri?>(null) }
    var canBack by remember { mutableStateOf(false) }

    val chooser = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        val cb = fileCallback
        fileCallback = null
        var uris: Array<Uri>? = null
        if (result.resultCode == Activity.RESULT_OK) {
            val data = result.data
            val clip = data?.clipData
            uris = when {
                clip != null && clip.itemCount > 0 -> Array(clip.itemCount) { clip.getItemAt(it).uri }
                data?.data != null -> arrayOf(data.data!!)
                else -> cameraUri?.takeIf { u -> runCatching { context.contentResolver.openFileDescriptor(u, "r")?.use { it.statSize > 0 } == true }.getOrDefault(false) }?.let { arrayOf(it) }
            }
        }
        cameraUri = null
        cb?.onReceiveValue(uris)
    }

    val web = remember {
        WebView(context).apply {
            // Without an explicit size the WebView treats itself as wrap-content and CSS screen-height units become 0.
            layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
            with(settings) {
                javaScriptEnabled = true
                domStorageEnabled = true
                loadWithOverviewMode = true
                useWideViewPort = true
                setSupportZoom(true); builtInZoomControls = true; displayZoomControls = false
                allowFileAccess = false
                mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
                userAgentString = "$userAgentString ElimuSuiteApp/${BuildConfig.VERSION_NAME}"
            }
            CookieManager.getInstance().setAcceptCookie(true)
            addJavascriptInterface(AppBridge(activity, this), "ElimuApp")
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                    val uri = request.url
                    if (own(uri)) {
                        if (uri.path?.startsWith("/accounts/logout") == true) { onExit?.invoke(); return true }
                        return false
                    }
                    openOutside(context, uri)
                    return true
                }
                override fun onPageFinished(view: WebView, url: String?) { canBack = view.canGoBack(); CookieManager.getInstance().flush() }
                override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) { if (request.isForMainFrame) failed = true }
            }
            webChromeClient = object : WebChromeClient() {
                override fun onProgressChanged(view: WebView, newProgress: Int) { progress = newProgress }
                override fun onShowFileChooser(view: WebView, callback: ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
                    fileCallback?.onReceiveValue(null)
                    fileCallback = callback
                    val types = params.acceptTypes.flatMap { it.split(",") }.map { it.trim() }.filter { it.isNotEmpty() }
                        .map { if (it.startsWith(".")) MimeTypeMap.getSingleton().getMimeTypeFromExtension(it.substring(1).lowercase()) ?: "*/*" else it }.distinct()
                    val pick = Intent(Intent.ACTION_GET_CONTENT).apply {
                        addCategory(Intent.CATEGORY_OPENABLE)
                        type = if (types.size == 1) types[0] else "*/*"
                        if (types.size > 1) putExtra(Intent.EXTRA_MIME_TYPES, types.toTypedArray())
                        if (params.mode == FileChooserParams.MODE_OPEN_MULTIPLE) putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
                    }
                    val extras = mutableListOf<Intent>()
                    // The app declares CAMERA (for the desks), so the camera app may only be offered once that permission is granted.
                    val cameraOk = androidx.core.content.ContextCompat.checkSelfPermission(context, android.Manifest.permission.CAMERA) == android.content.pm.PackageManager.PERMISSION_GRANTED
                    if (cameraOk && (types.isEmpty() || types.any { it.startsWith("image") })) {
                        runCatching {
                            val dir = File(context.cacheDir, "camera").apply { mkdirs() }
                            val uri = FileProvider.getUriForFile(context, context.packageName + ".files", File.createTempFile("photo_", ".jpg", dir))
                            cameraUri = uri
                            extras += Intent(MediaStore.ACTION_IMAGE_CAPTURE).putExtra(MediaStore.EXTRA_OUTPUT, uri)
                                .addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION or Intent.FLAG_GRANT_READ_URI_PERMISSION)
                        }
                    }
                    return try {
                        chooser.launch(Intent.createChooser(pick, "Choose a photo or file").putExtra(Intent.EXTRA_INITIAL_INTENTS, extras.toTypedArray()))
                        true
                    } catch (_: ActivityNotFoundException) {
                        fileCallback = null; callback.onReceiveValue(null); false
                    }
                }
            }
            setDownloadListener { url, ua, cd, mime, _ -> download(context, url, ua, cd, mime) }
            open(this, path)
        }
    }
    DisposableEffect(Unit) { onDispose { web.destroy() } }
    BackHandler(enabled = canBack) { web.goBack(); canBack = web.canGoBack() }

    Box(modifier.fillMaxSize()) {
        if (failed) ErrorBox("Could not open the page. Check your connection.", true, { failed = false; web.reload() })
        else AndroidView(factory = { web }, modifier = Modifier.fillMaxSize())
        if (progress in 1..99) LinearProgressIndicator(progress = { progress / 100f }, modifier = Modifier.fillMaxWidth().align(Alignment.TopCenter))
    }
}

private fun open(web: WebView, path: String) {
    val headers = mutableMapOf<String, String>()
    Elimu.session.token?.let { headers["Authorization"] = "Bearer $it" }
    Elimu.session.schoolId?.let { headers["X-School-Id"] = it.toString() }
    web.loadUrl(BuildConfig.BASE_URL.trimEnd('/') + "/api/v1/auth/web-session?next=" + Uri.encode(path), headers)
}

private fun openOutside(context: Context, uri: Uri) {
    val intent = when (uri.scheme) {
        "tel" -> Intent(Intent.ACTION_DIAL, uri)
        "mailto", "sms", "smsto" -> Intent(Intent.ACTION_SENDTO, uri)
        "intent" -> runCatching { Intent.parseUri(uri.toString(), Intent.URI_INTENT_SCHEME).apply { selector = null; component = null } }.getOrNull()
        else -> Intent(Intent.ACTION_VIEW, uri)
    } ?: return
    try { context.startActivity(intent) } catch (_: ActivityNotFoundException) {
        Toast.makeText(context, "No app on this phone can open this link.", Toast.LENGTH_SHORT).show()
    }
}

private fun download(context: Context, url: String, ua: String?, cd: String?, mime: String?) {
    val uri = Uri.parse(url)
    if (!own(uri)) { openOutside(context, uri); return }
    val name = URLUtil.guessFileName(url, cd, mime)
    val req = DownloadManager.Request(uri).apply {
        CookieManager.getInstance().getCookie(url)?.let { addRequestHeader("Cookie", it) }
        if (ua != null) addRequestHeader("User-Agent", ua)
        if (mime != null) setMimeType(mime)
        setTitle(name)
        setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, "esedu/$name")
        else setDestinationInExternalFilesDir(context, Environment.DIRECTORY_DOWNLOADS, name)
    }
    try {
        (context.getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager).enqueue(req)
        Toast.makeText(context, "Downloading $name — it will appear in your notifications.", Toast.LENGTH_LONG).show()
    } catch (_: Exception) { openOutside(context, uri) }
}
