# Keep the JavaScript bridge used by the WebView.
-keepclassmembers class ke.elimusuite.app.AppBridge {
    @android.webkit.JavascriptInterface <methods>;
}
