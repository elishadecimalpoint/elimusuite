package ke.elimusuite.app

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.os.Build
import android.os.SystemClock
import androidx.fragment.app.FragmentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AccountCircle
import androidx.compose.material.icons.filled.Apps
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen
import androidx.navigation.NavHostController
import androidx.navigation.NavType
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import androidx.navigation.navArgument
import ke.elimusuite.app.data.Elimu
import ke.elimusuite.app.ui.*
import ke.elimusuite.app.web.WebScreen

class MainActivity : FragmentActivity() {
    private val deepLink = mutableStateOf<String?>(null)
    private val locked = mutableStateOf(false)
    private var leftAt = 0L

    override fun onCreate(savedInstanceState: Bundle?) {
        installSplashScreen()
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        deepLink.value = linkPath(intent)
        if (savedInstanceState == null) locked.value = lockWanted()
        // Keep school records out of the "recent apps" preview.
        if (Build.VERSION.SDK_INT >= 33) setRecentsScreenshotEnabled(false)
        setContent {
            ElimuTheme {
                val signedIn by Elimu.session.signedIn.collectAsState()
                val reverify by Elimu.session.reverify.collectAsState()
                Box(Modifier.fillMaxSize()) {
                    // The app stays underneath, so unlocking returns to the same screen.
                    AppRoot(deepLink.value) { deepLink.value = null }
                    if (signedIn && reverify) ReverifyScreen()
                    if (signedIn && locked.value) LockedScreen { AppLock.prompt(this@MainActivity) { locked.value = false } }
                }
            }
        }
    }

    private fun lockWanted(): Boolean = Elimu.session.token != null && Elimu.session.appLock && AppLock.available(this)

    override fun onStop() {
        super.onStop()
        leftAt = SystemClock.elapsedRealtime()
    }

    override fun onStart() {
        super.onStart()
        if (leftAt > 0 && SystemClock.elapsedRealtime() - leftAt > LOCK_AFTER_MS && !isChangingConfigurations) locked.value = lockWanted()
    }

    companion object { const val LOCK_AFTER_MS = 2 * 60 * 1000L }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        deepLink.value = linkPath(intent)
    }

    /** An ElimuSuite link (e.g. from SMS) opens that page of the full system inside the app. */
    private fun linkPath(intent: Intent?): String? {
        val uri: Uri = intent?.data ?: return null
        val base = Uri.parse(BuildConfig.BASE_URL)
        if (!uri.host.equals(base.host, ignoreCase = true)) return null
        return (uri.encodedPath ?: "/") + (uri.encodedQuery?.let { "?$it" } ?: "")
    }
}

@Composable
fun AppRoot(deepLink: String?, consumed: () -> Unit) {
    val signedIn by Elimu.session.signedIn.collectAsState()
    val nav = rememberNavController()
    LaunchedEffect(signedIn) {
        if (!signedIn) nav.navigate("login") { popUpTo(0) { inclusive = true } }
    }
    LaunchedEffect(deepLink, signedIn) {
        if (signedIn && deepLink != null) { nav.navigate("web?path=" + Uri.encode(deepLink)); consumed() }
    }
    val back: () -> Unit = { if (!nav.popBackStack()) nav.navigate("tabs") }
    val go: (String) -> Unit = { route -> nav.navigate(route) }
    NavHost(nav, startDestination = if (signedIn) "tabs" else "login") {
        composable("login") { LoginScreen { nav.navigate("tabs") { popUpTo(0) { inclusive = true } } } }
        composable("tabs") { Tabs(nav) }
        composable("web?path={path}", arguments = listOf(navArgument("path") { defaultValue = "/" })) { e ->
            Screen("ElimuSuite", back) { pad -> WebScreen(e.arguments?.getString("path") ?: "/", Modifier.padding(pad)) { back() } }
        }
        composable("timetable") { TimetableScreen("My timetable", "timetable/me", back) }
        composable("classes") { ClassesScreen(back) { id, name -> go("attendance/$id?name=" + Uri.encode(name)) } }
        composable("attendance/{id}?name={name}", arguments = listOf(navArgument("id") { type = NavType.IntType }, navArgument("name") { defaultValue = "Class" })) { e ->
            AttendanceScreen(e.arguments!!.getInt("id"), e.arguments?.getString("name") ?: "Class", back)
        }
        composable("exams") { ExamsScreen(back) { id, title -> go("marks/$id?title=" + Uri.encode(title)) } }
        composable("marks/{id}?title={title}", arguments = listOf(navArgument("id") { type = NavType.IntType }, navArgument("title") { defaultValue = "Exam" })) { e ->
            MarksScreen(e.arguments!!.getInt("id"), e.arguments?.getString("title") ?: "Exam", back)
        }
        composable("gate") { GateScreen(back) }
        composable("library") { LibraryScreen(back) }
        composable("dashboard") { DashboardScreen(back, go) }
        composable("learners") { LearnersScreen(back, go) }
        composable("learner/{id}", arguments = listOf(navArgument("id") { type = NavType.IntType })) { e ->
            val me by Elimu.me.collectAsState()
            LearnerScreen(e.arguments!!.getInt("id"), back, go, me?.features?.recordPayment == true)
        }
        composable("balances") { BalancesScreen(back, go) }
        composable("payments") { PaymentsScreen(back, go) }
        composable("pay?student={student}", arguments = listOf(navArgument("student") { type = NavType.IntType; defaultValue = 0 })) { e ->
            val sid = e.arguments?.getInt("student")?.takeIf { it > 0 }
            RecordPaymentScreen(sid, back) { route ->
                if (route.startsWith("receipt/")) nav.navigate(route) { popUpTo("tabs") } else nav.navigate(route)
            }
        }
        composable("receipt/{id}?new={new}", arguments = listOf(navArgument("id") { type = NavType.IntType }, navArgument("new") { defaultValue = "" })) { e ->
            ReceiptScreen(e.arguments!!.getInt("id"), e.arguments?.getString("new") == "1", back)
        }
        composable("children") { ChildrenScreen(back) { go("child/$it") } }
        composable("child/{id}", arguments = listOf(navArgument("id") { type = NavType.IntType })) { e -> ChildScreen(e.arguments!!.getInt("id"), back, go) }
        composable("statement/{id}", arguments = listOf(navArgument("id") { type = NavType.IntType })) { e -> StatementScreen(e.arguments!!.getInt("id"), back) }
        composable("childtimetable/{id}", arguments = listOf(navArgument("id") { type = NavType.IntType })) { e ->
            TimetableScreen("Class timetable", "children/${e.arguments!!.getInt("id")}/timetable", back)
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun Tabs(nav: NavHostController) {
    var tab by rememberSaveable { mutableStateOf(0) }
    val me by Elimu.me.collectAsState()
    val titles = listOf(me?.school?.name ?: "ElimuSuite", "Notices", "All modules", "Account")
    Scaffold(
        topBar = { if (tab != 2) TopAppBar(title = { Text(titles[tab]) }) },
        bottomBar = {
            NavigationBar {
                listOf(Icons.Filled.Home to "Home", Icons.Filled.Notifications to "Notices", Icons.Filled.Apps to "All modules", Icons.Filled.AccountCircle to "Account")
                    .forEachIndexed { i, (icon, label) -> NavigationBarItem(selected = tab == i, onClick = { tab = i }, icon = { Icon(icon, label) }, label = { Text(label) }) }
            }
        },
    ) { pad ->
        when (tab) {
            0 -> HomeScreen(pad) { route -> if (route == "web") tab = 2 else nav.navigate(route) }
            1 -> NoticesScreen(pad)
            2 -> WebScreen("/", Modifier.padding(pad)) { tab = 0 }
            else -> AccountScreen(pad) { }
        }
    }
}
