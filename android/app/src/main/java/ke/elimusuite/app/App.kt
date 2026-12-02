package ke.elimusuite.app

import android.app.Application
import ke.elimusuite.app.data.Elimu
import ke.elimusuite.app.data.SyncWorker

class App : Application() {
    override fun onCreate() {
        super.onCreate()
        Elimu.init(this)
        if (Elimu.outbox.items.value.isNotEmpty()) SyncWorker.schedule(this)
    }
}
