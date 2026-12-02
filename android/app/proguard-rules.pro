# JavaScript bridge methods are called by name from the web pages.
-keepclassmembers class ke.elimusuite.app.web.AppBridge {
    @android.webkit.JavascriptInterface <methods>;
}
-keepattributes JavascriptInterface, *Annotation*, InnerClasses, Signature

# kotlinx.serialization
-keepclassmembers @kotlinx.serialization.Serializable class ke.elimusuite.app.** {
    *** Companion;
    kotlinx.serialization.KSerializer serializer(...);
}
-keep,includedescriptorclasses class ke.elimusuite.app.**$$serializer { *; }
-dontwarn org.slf4j.**
