package ke.elimusuite.app.ui

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.core.content.FileProvider
import java.io.File

object Files {
    /** Saves a downloaded file privately and opens it in the phone's viewer (PDF reader etc.). */
    fun open(context: Context, bytes: ByteArray, name: String, mime: String = "application/pdf") {
        val dir = File(context.cacheDir, "docs").apply { mkdirs() }
        val f = File(dir, name.replace(Regex("[^A-Za-z0-9._-]"), "_"))
        f.writeBytes(bytes)
        val uri = FileProvider.getUriForFile(context, context.packageName + ".files", f)
        val view = Intent(Intent.ACTION_VIEW).setDataAndType(uri, mime).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        try {
            context.startActivity(Intent.createChooser(view, name))
        } catch (_: ActivityNotFoundException) {
            Toast.makeText(context, "No app on this phone can open this file.", Toast.LENGTH_LONG).show()
        }
    }

    fun share(context: Context, text: String) {
        val send = Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, text)
        context.startActivity(Intent.createChooser(send, null))
    }

    fun dial(context: Context, phone: String) = runCatching { context.startActivity(Intent(Intent.ACTION_DIAL, Uri.parse("tel:$phone"))) }

    fun whatsapp(context: Context, phone: String) {
        val digits = phone.filter { it.isDigit() }.let { if (it.startsWith("0")) "254" + it.drop(1) else it }
        runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://wa.me/$digits"))) }
    }
}
