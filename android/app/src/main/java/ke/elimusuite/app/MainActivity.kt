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
import androidx.compose.material.icons.filled.ChecklistRtl
import androidx.compose.material.icons.filled.FamilyRestroom
import androidx.compose.material.icons.filled.Groups
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Menu
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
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
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen
import androidx.navigation.NavHostController
import androidx.navigation.NavType
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import androidx.navigation.navArgument
import ke.elimusuite.app.data.Elimu
import ke.elimusuite.app.data.MenuData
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

    /** An esedu link (e.g. from SMS) opens that page of the full system inside the app. */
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
            Screen("esedu", back) { pad -> WebScreen(e.arguments?.getString("path") ?: "/", Modifier.padding(pad)) { back() } }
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

/** One button of the bottom bar: it either switches to a tab of the home screen (`tab`) or opens a screen (`route`). */
private data class BarItem(val label: String, val icon: ImageVector, val tab: Int? = null, val route: String? = null)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun Tabs(nav: NavHostController) {
    var tab by rememberSaveable { mutableStateOf(0) }   // 0 Home, 1 Notices, 2 All modules, 3 Profile
    val me by Elimu.me.collectAsState()
    val f = me?.features
    val titles = listOf("Dashboard", "Messages", "All modules", "Profile")
    // Which shortcuts appear depends on what the signed-in person may do, so every role gets a bar that works for them.
    val bar = buildList<BarItem> {
        add(BarItem("Home", Icons.Filled.Home, tab = 0))
        if (f?.learners == true) add(BarItem("Students", Icons.Filled.Groups, route = "learners"))
        else if (f?.family == true) add(BarItem(if (me?.kind == "learner") "My school" else "Children", Icons.Filled.FamilyRestroom, route = "children"))
        if (f?.attendance == true) add(BarItem("Classes", Icons.Filled.ChecklistRtl, route = "classes"))
        add(BarItem("Notices", Icons.Filled.Notifications, tab = 1))
        add(BarItem("Profile", Icons.Filled.AccountCircle, tab = 3))
    }
    val sections = rememberApi("menu", MenuData.serializer(), enabled = f != null && !f.family).let { (it.state as? Load.Ready)?.data?.sections.orEmpty() }
    var openMenu by remember { mutableStateOf<String?>(null) }
    Scaffold(
        topBar = {
            when (tab) {
                0 -> TopAppBar(
                    title = { Text(titles[0], fontWeight = FontWeight.SemiBold) },
                    navigationIcon = { IconButton(onClick = { tab = 2 }) { Icon(Icons.Filled.Menu, "All modules") } },
                    actions = { IconButton(onClick = { tab = 1 }) { Icon(Icons.Filled.Notifications, "Notices") } },
                )
                2 -> {}
                else -> TopAppBar(title = { Text(titles[tab], fontWeight = FontWeight.SemiBold) })
            }
        },
        bottomBar = {
            NavigationBar(containerColor = MaterialTheme.colorScheme.surface) {
                bar.forEach { item ->
                    // Students and Classes drop down the matching website section; the native screen stays first in the list.
                    val key = when (item.route) { "learners" -> "people"; "classes" -> "teaching"; else -> null }
                    val section = sections.firstOrNull { it.key == key }
                    NavigationBarItem(
                        selected = item.tab == tab,
                        onClick = {
                            val t = item.tab
                            val r = item.route
                            if (section != null) openMenu = section.key
                            else if (t != null) tab = t else if (r != null) nav.navigate(r)
                        },
                        icon = {
                            Box {
                                Icon(item.icon, item.label)
                                if (section != null) SectionDropdown(section, openMenu == section.key, { openMenu = null }, { nav.navigate(it) },
                                    first = listOf((if (item.route == "learners") "Search learners" else "Class registers") to item.route!!))
                            }
                        },
                        label = { Text(item.label) },
                        colors = NavigationBarItemDefaults.colors(
                            selectedIconColor = MaterialTheme.colorScheme.onPrimaryContainer,
                            selectedTextColor = MaterialTheme.colorScheme.primary,
                            indicatorColor = MaterialTheme.colorScheme.primaryContainer,
                        ),
                    )
                }
            }
        },
    ) { pad ->
        when (tab) {
            0 -> HomeScreen(pad) { route -> if (route == "web") tab = 2 else nav.navigate(route) }
            1 -> MessagesScreen(pad)
            2 -> WebScreen("/", Modifier.padding(pad)) { tab = 0 }
            else -> AccountScreen(pad) { }
        }
    }
}
