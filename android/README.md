# ElimuSuite Android app

A native Android app (Kotlin) for ElimuSuite. It opens your ElimuSuite server and adds what phones need:

* stays signed in; works for every role (principal, teacher, bursar, parent, learner)
* report cards, receipts, class-work files and Excel/CSV exports **download and open** in the phone's PDF/Office app
* **camera or gallery** uploads for class work, admissions documents and leave documents
* pull-to-refresh, progress bar, **offline screen** with retry, Android back button
* phone, email and other website links open in the right app
* ElimuSuite links (e.g. report-card verification QR codes) open straight in the app
* light/dark mode follows the phone; Android 7.0 (API 24) and newer
* security: HTTPS only (release), no cloud backup of the session, files kept in app storage

Every web module is available on day one, and anything you add to the website appears in the app automatically.

## 1. Set your server address

Edit `android/gradle.properties`:
```
elimuBaseUrl=https://www.elimusuite.co.ke
```

## 2a. Build in the cloud (no software to install)

1. Put the whole ElimuSuite folder in a **private GitHub repository** and push.
2. (Optional) Settings → Secrets and variables → Actions → **Variables** → `ELIMU_BASE_URL` = your server.
3. Open the **Actions** tab → *Android APK* → latest run → download **ElimuSuite-android** (contains `app-debug.apk`).
4. Copy the APK to a phone and install it (allow "Install unknown apps" for your file manager).

## 2b. Build on your Windows PC

1. Install **Android Studio** (it brings Java and the Android SDK).
2. File → Open → select the `android` folder. Let Gradle sync (first time downloads ~1 GB).
3. Plug in a phone with USB debugging, or start an emulator, and press **Run ▶**.
   Or: Build → Build App Bundle(s)/APK(s) → Build APK(s).

### Testing against ElimuSuite on your laptop
* Emulator: set `elimuBaseUrl=http://10.0.2.2:8000` and add `10.0.2.2` to `DJANGO_ALLOWED_HOSTS`.
* Real phone on the same Wi-Fi: run `python manage.py runserver 0.0.0.0:8000`, set `elimuBaseUrl=http://<laptop-IP>:8000`, add the IP to `DJANGO_ALLOWED_HOSTS`. (Plain HTTP works in **debug** builds only.)

## 3. Publish on Google Play

1. Create a signing key once (keep it safe forever — you need it for every update):
   `keytool -genkey -v -keystore elimusuite-release.jks -keyalg RSA -keysize 2048 -validity 10000 -alias elimusuite`
2. Create `android/keystore.properties` (never commit it):
   ```
   storeFile=../elimusuite-release.jks
   storePassword=...
   keyAlias=elimusuite
   keyPassword=...
   ```
   For GitHub builds instead, add the secrets `ANDROID_KEYSTORE_BASE64` (`base64 -w0 elimusuite-release.jks`), `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD`.
3. Build → Generate Signed Bundle → **Android App Bundle (.aab)** (or download `app-release.aab` from GitHub Actions).
4. Google Play Console (one-time US$25): create the app, upload the .aab, add the 512×512 icon (`play-store-icon-512.png`), screenshots, a privacy policy URL, and complete the **Data safety** form (the app handles names, school records and payment references).
5. So links open in the app without asking: on the server set `ANDROID_CERT_SHA256=<SHA-256 of your signing certificate>` (shown in Play Console → App integrity). ElimuSuite then serves `/.well-known/assetlinks.json` automatically.

Each update: increase `versionCode` (and `versionName`) in `app/build.gradle.kts`.

## Not included yet
* **Push notifications** (new results, fee reminders) — needs Firebase Cloud Messaging plus server-side sending; planned with the ElimuSuite REST API.
* **Offline data entry** (attendance without internet) — also needs the REST API.
The app needs an internet connection; it shows a friendly offline screen when there is none.
