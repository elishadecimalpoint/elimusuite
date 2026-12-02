# The JavaScript bridge methods are called by name from the web pages.
-keepclassmembers class ke.elimusuite.app.AppBridge {
    @android.webkit.JavascriptInterface <methods>;
}
-keepattributes JavascriptInterface
