# ElimuSuite for Android

A native Android app (Kotlin) for every ElimuSuite user: principals, teachers, bursars, gate officers, parents and learners. Each person sees exactly what their role allows, the same as on the website. New web features appear in the app automatically.

## What the app adds to the website
- **Camera scanning:** the gate desk and library desk get a "Scan with camera" button that uses Google's scanner. It reads QR codes and barcodes and needs no camera permission.
- **Photos and files:** portfolios, admissions, class work, logos and CSV imports can use the camera or the gallery.
- **Downloads** of report cards, receipts, ID cards, backups and Excel/CSV files, made with the signed-in session. They are saved to *Downloads/ElimuSuite* and open in the phone's PDF/Office app.
- **Offline:** the offline screen has a retry button. Attendance and marks saved without network stay on the phone and are sent when the network returns.
- **Links:** phone, WhatsApp, email and other links open in the right app, and ElimuSuite links from SMS or WhatsApp can open in the app.
- **Phone basics:** pull to refresh, a progress bar, and the Android back button (press twice to close).
- **Security:** HTTPS only, no cloud backup of sign-in cookies or offline drafts, and the JavaScript bridge only answers ElimuSuite pages.
- **Compatibility:** Android 7.0 (API 24) or newer.

JavaScript bridge (`window.ElimuApp`): `isApp()`, `version()`, `scan(callbackName)`, `share(text)`.

## Getting the app
Every push to `main` that changes `android/` builds the app on GitHub Actions (**Android app** workflow). It then puts the files on the **Android app (latest)** release of the repository:
- `ElimuSuite-4.4.N.apk`: install this on phones (allow "Install unknown apps" when asked).
- `ElimuSuite-4.4.N.aab`: upload this to Google Play.

Without release-key secrets, the app is signed with the shared **testing key** (`keystore/testing.jks`). Phones can install and update it, but it must not be used on Google Play.

## Server address
The default is `https://elimusuite.onrender.com`. After moving to your own domain, build with `-PbaseUrl=https://www.yourdomain.co.ke`, or change the default in `app/build.gradle.kts`.

## Publishing on Google Play
1. Create a release key once and keep it safe forever, because every update needs it:
   `keytool -genkey -v -keystore elimusuite-release.jks -keyalg RSA -keysize 2048 -validity 10000 -alias elimusuite`
2. In GitHub, add the Actions secrets `ANDROID_KEYSTORE_BASE64` (`base64 -w0 elimusuite-release.jks`), `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS` and `ANDROID_KEY_PASSWORD`. The next build is signed with that key.
3. In the Play Console (a one-time US$25 fee), create the app and upload the `.aab`. Also add:
   - the 512×512 icon (`play-store-icon-512.png`)
   - screenshots
   - a privacy policy URL
   - the **Data safety** form (names, school records, payment references)
4. So that links open in the app without asking, set `ANDROID_CERT_SHA256` on the server (from Play Console → App integrity). ElimuSuite then serves `/.well-known/assetlinks.json`.

Note: phones that installed the testing-key build must uninstall it once before installing the Play Store version.

## Building on a PC
Open the `android` folder in Android Studio and press **Run**. To test against a laptop (debug builds allow plain HTTP), use `-PbaseUrl=http://192.168.x.x:8000` and add that IP to `DJANGO_ALLOWED_HOSTS`.

## Not included yet
Push notifications (new results, fee reminders) need Firebase Cloud Messaging and server-side sending.
