import java.net.URI

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// The site the app opens. Override with -PbaseUrl=https://your.domain when you move to your own domain.
val baseUrl: String = (project.findProperty("baseUrl") as String?) ?: "https://elimusuite.onrender.com"
val baseHost: String = URI(baseUrl).host ?: "elimusuite.onrender.com"
val versionCodeProp: Int = ((project.findProperty("versionCode") as String?) ?: "1").toInt()
val versionNameProp: String = (project.findProperty("versionName") as String?) ?: "1.0.0"

android {
    namespace = "ke.elimusuite.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "ke.elimusuite.app"
        minSdk = 24
        targetSdk = 35
        versionCode = versionCodeProp
        versionName = versionNameProp
        buildConfigField("String", "BASE_URL", "\"$baseUrl\"")
        manifestPlaceholders["baseHost"] = baseHost
    }

    signingConfigs {
        create("release") {
            val ks = System.getenv("ANDROID_KEYSTORE_FILE")
            if (ks != null && file(ks).exists()) {
                storeFile = file(ks)
                storePassword = System.getenv("ANDROID_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("ANDROID_KEY_ALIAS")
                keyPassword = System.getenv("ANDROID_KEY_PASSWORD")
            } else {
                // No release key configured: sign with the shared testing key so the APK installs and updates in place.
                storeFile = file("../keystore/testing.jks")
                storePassword = "elimusuite-testing"
                keyAlias = "testing"
                keyPassword = "elimusuite-testing"
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            signingConfig = signingConfigs.getByName("release")
        }
        debug {
            applicationIdSuffix = ".debug"
            signingConfig = signingConfigs.getByName("release")
        }
    }

    buildFeatures {
        buildConfig = true
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.activity:activity-ktx:1.9.3")
    implementation("androidx.swiperefreshlayout:swiperefreshlayout:1.1.0")
    implementation("androidx.webkit:webkit:1.12.1")
    implementation("androidx.core:core-splashscreen:1.0.1")
    implementation("com.google.android.gms:play-services-code-scanner:16.1.0")
}
