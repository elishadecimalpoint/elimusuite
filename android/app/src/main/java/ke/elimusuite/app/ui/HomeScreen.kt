package ke.elimusuite.app.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AccountBalanceWallet
import androidx.compose.material.icons.filled.Badge
import androidx.compose.material.icons.filled.CalendarMonth
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.ChecklistRtl
import androidx.compose.material.icons.filled.Dashboard
import androidx.compose.material.icons.filled.EditNote
import androidx.compose.material.icons.filled.FamilyRestroom
import androidx.compose.material.icons.filled.Groups
import androidx.compose.material.icons.filled.LocalLibrary
import androidx.compose.material.icons.filled.MeetingRoom
import androidx.compose.material.icons.filled.Payments
import androidx.compose.material.icons.filled.ReceiptLong
import androidx.compose.material.icons.filled.School
import androidx.compose.material.icons.filled.Sync
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import ke.elimusuite.app.data.MenuData
import ke.elimusuite.app.data.MenuSection
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch
import ke.elimusuite.app.data.Children
import ke.elimusuite.app.data.Classes
import ke.elimusuite.app.data.Dashboard as DashboardData
import ke.elimusuite.app.data.Elimu
import ke.elimusuite.app.data.Exams
import ke.elimusuite.app.data.Me
import ke.elimusuite.app.data.Timetable
import java.time.LocalDate
import kotlin.math.roundToInt

data class Tile(val title: String, val hint: String, val icon: ImageVector, val color: Color, val route: String)

/** One number in the overview grid. */
private data class Overview(val label: String, val value: String, val icon: ImageVector, val color: Color, val route: String)

fun tilesFor(me: Me): List<Tile> {
    val f = me.features
    val t = mutableListOf<Tile>()
    if (f.family) t += Tile(if (me.kind == "learner") "My school" else "My children", "Fees, results, attendance", Icons.Filled.FamilyRestroom, Color(0xFF7C3AED), "children")
    if (f.dashboard) t += Tile("Dashboard", "Today at a glance", Icons.Filled.Dashboard, Info, "dashboard")
    if (f.attendance) t += Tile("Attendance", "Mark the class register", Icons.Filled.ChecklistRtl, Ok, "classes")
    if (f.marks) t += Tile("Marks", "Enter exam marks", Icons.Filled.EditNote, Color(0xFF0891B2), "exams")
    if (f.timetable && !f.family) t += Tile("My timetable", "Today's lessons", Icons.Filled.CalendarMonth, Color(0xFF9333EA), "timetable")
    if (f.gate) t += Tile("Gate desk", "Scan learners in and out", Icons.Filled.MeetingRoom, Color(0xFFEA580C), "gate")
    if (f.library) t += Tile("Library desk", "Issue and return books", Icons.Filled.LocalLibrary, Color(0xFF4F46E5), "library")
    if (f.learners) t += Tile("Learners", "Search profiles", Icons.Filled.Groups, Color(0xFF0D9488), "learners")
    if (f.recordPayment) t += Tile("Receive fees", "Record a payment", Icons.Filled.Payments, Ok, "pay")
    if (f.finance) t += Tile("Balances", "Who owes what", Icons.Filled.AccountBalanceWallet, Warn, "balances")
    if (f.finance) t += Tile("Receipts", "Recent payments", Icons.Filled.ReceiptLong, Color(0xFF475569), "payments")
    return t
}

@Composable
fun HomeScreen(padding: PaddingValues, open: (String) -> Unit) {
    val me by Elimu.me.collectAsState()
    LaunchedEffect(Unit) { runCatching { Elimu.refreshMe() }; runCatching { Elimu.outbox.flush() } }
    val m = me
    if (m != null) HomeContent(m, padding, open)
}

private fun <T> Loader<T>.data(): T? = (state as? Load.Ready<T>)?.data

@Composable
private fun HomeContent(m: Me, padding: PaddingValues, open: (String) -> Unit) {
    val outbox by Elimu.outbox.items.collectAsState()
    val scope = rememberCoroutineScope()
    val f = m.features
    // Each block only loads what this person's role allows; a block that cannot load is simply left out.
    val dash = rememberApi("dashboard", DashboardData.serializer(), enabled = f.dashboard).data()
    val classes = rememberApi("classes", Classes.serializer(), enabled = f.attendance).data()
    val exams = rememberApi("exams", Exams.serializer(), enabled = f.marks).data()
    val timetable = rememberApi("timetable/me", Timetable.serializer(), enabled = f.timetable && !f.family).data()
    val kids = rememberApi("children", Children.serializer(), enabled = f.family).data()

    val sections = rememberApi("menu", MenuData.serializer(), enabled = !f.family).data()?.sections.orEmpty()

    val fees = dash?.fees
    val today = LocalDate.now().dayOfWeek.value - 1
    val lessons = timetable?.entries?.filter { it.day == today }?.sortedBy { it.order }.orEmpty()
    val overview = buildList<Overview> {
        if (dash != null) {
            add(Overview("Learners", dash.learners.toString(), Icons.Filled.Groups, Info, if (f.learners) "learners" else "dashboard"))
            add(Overview("Staff", dash.staff.toString(), Icons.Filled.Badge, Color(0xFF7C3AED), "dashboard"))
        }
        if (classes != null) add(Overview("Classes", classes.classes.size.toString(), Icons.Filled.ChecklistRtl, Ok, "classes"))
        if (dash != null) {
            val rate = dash.attendanceToday.rate
            add(Overview("Attendance", if (rate != null) "${rate.roundToInt()}%" else "–", Icons.Filled.CheckCircle, Brand, "dashboard"))
        }
        if (exams != null) add(Overview("Exams", exams.exams.size.toString(), Icons.Filled.EditNote, Color(0xFF0891B2), "exams"))
        if (fees != null) add(Overview("Fees due", shortKes(fees.outstanding), Icons.Filled.AccountBalanceWallet, Warn, if (f.finance) "balances" else "dashboard"))
        if (timetable != null && timetable.published && !f.family) add(Overview("Lessons today", lessons.size.toString(), Icons.Filled.CalendarMonth, Color(0xFF9333EA), "timetable"))
        if (kids != null) {
            add(Overview(if (m.kind == "learner") "My school" else "Children", kids.children.size.toString(), Icons.Filled.FamilyRestroom, Color(0xFF7C3AED), "children"))
            add(Overview("Fees due", shortKes(kids.children.sumOf { it.balance }), Icons.Filled.AccountBalanceWallet, Warn, "children"))
        }
    }.take(6)
    val first = m.user.name.substringBefore(' ').ifBlank { m.user.username }

    LazyColumn(Modifier.fillMaxSize().padding(padding), contentPadding = PaddingValues(bottom = 24.dp)) {
        item {
            WelcomeBanner("Welcome back, $first", "Have a great day at ${m.school.name.ifBlank { "school" }}", Icons.Filled.School,
                          actionLabel = "All modules") { open("web") }
        }
        if (outbox.isNotEmpty()) item {
            val stuck = outbox.filter { it.error != null }
            Card(onClick = { scope.launch { Elimu.outbox.flush() } }, modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp),
                 colors = CardDefaults.cardColors(containerColor = if (stuck.isEmpty()) Color(0xFFFFF7ED) else Color(0xFFFEF2F2))) {
                Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Filled.Sync, null, tint = if (stuck.isEmpty()) Warn else Bad)
                    Spacer(Modifier.width(10.dp))
                    Column(Modifier.weight(1f)) {
                        Text("${outbox.size} saved on this phone, waiting to send", fontWeight = FontWeight.SemiBold)
                        Text(if (stuck.isEmpty()) "Sent automatically when the network returns. Tap to send now."
                             else stuck.joinToString("; ") { "${it.label}: ${it.error}" }, fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
            }
        }
        if (overview.isNotEmpty()) {
            item { SectionHeader("Overview") }
            items(overview.chunked(3)) { row ->
                Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 5.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    row.forEach { o -> OverviewTile(o.label, o.value, o.icon, o.color, Modifier.weight(1f)) { open(o.route) } }
                    repeat(3 - row.size) { Spacer(Modifier.weight(1f)) }
                }
            }
        }
        if (dash != null && dash.attendanceToday.marked > 0) {
            val a = dash.attendanceToday
            item { SectionHeader("Attendance today", "Details") { open("dashboard") } }
            item {
                Panel(onClick = { open("dashboard") }) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Donut(((a.rate ?: 0.0) / 100.0).toFloat(), if (a.rate != null) "${a.rate.roundToInt()}%" else "–")
                        Spacer(Modifier.width(20.dp))
                        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text("Present  ${a.present}", color = Ok, fontWeight = FontWeight.SemiBold)
                            Text("Absent  ${a.absent}", color = Bad, fontWeight = FontWeight.SemiBold)
                            Text("Marked  ${a.marked}", color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                }
            }
        }
        if (lessons.isNotEmpty()) {
            item { SectionHeader("Today's schedule", "View all") { open("timetable") } }
            items(lessons.take(4)) { l ->
                Panel(onClick = { open("timetable") }) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.width(64.dp)) {
                            Text(l.start, fontWeight = FontWeight.Bold)
                            Text(l.end, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        Column(Modifier.weight(1f)) {
                            Text(l.subject, fontWeight = FontWeight.SemiBold)
                            Text(listOf(l.classes, l.room).filter { it.isNotBlank() }.joinToString(" · "), fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        Text(l.period, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
            }
        }
        if (fees != null && fees.recent.isNotEmpty()) {
            item { SectionHeader("Recent payments", if (f.finance) "View all" else null) { open("payments") } }
            items(fees.recent.take(3)) { p ->
                Panel(onClick = if (f.finance) ({ open("payments") }) else null) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        AvatarCircle(p.name, tint = Ok)
                        Column(Modifier.weight(1f).padding(horizontal = 12.dp)) {
                            Text(p.name, fontWeight = FontWeight.SemiBold, maxLines = 1)
                            Text(listOf(p.receipt, p.date.take(10)).filter { it.isNotBlank() }.joinToString(" · "), fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        Text(kes(p.amount), fontWeight = FontWeight.Bold, color = Ok)
                    }
                }
            }
        }
        if (kids != null && kids.children.isNotEmpty()) {
            item { SectionHeader(if (m.kind == "learner") "My school" else "My children", "View all") { open("children") } }
            items(kids.children.take(3)) { c ->
                Panel(onClick = { open("child/${c.id}") }) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        AvatarCircle(c.name)
                        Column(Modifier.weight(1f).padding(horizontal = 12.dp)) {
                            Text(c.name, fontWeight = FontWeight.SemiBold, maxLines = 1)
                            Text(listOf(c.klass, c.adm).filter { it.isNotBlank() }.joinToString(" · "), fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        if (c.balance > 0) Pill(kes(c.balance), Warn) else Pill("Paid up", Ok)
                    }
                }
            }
        }
        // Staff get one grid of sections that all drop down. Families (and a phone that has not loaded the menu) keep the direct tiles.
        val quick = if (sections.isEmpty()) tilesFor(m) else emptyList()
        if (quick.isNotEmpty()) {
            item { SectionHeader("Quick actions") }
            items(quick.chunked(2)) { row ->
                Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 5.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    row.forEach { t ->
                        Card(onClick = { open(t.route) }, modifier = Modifier.weight(1f), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                             elevation = CardDefaults.cardElevation(1.dp)) {
                            Column(Modifier.fillMaxWidth().padding(14.dp)) {
                                IconBadge(t.icon, t.color)
                                Spacer(Modifier.height(10.dp))
                                Text(t.title, fontWeight = FontWeight.SemiBold, fontSize = 15.sp)
                                Text(t.hint, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                        }
                    }
                    repeat(2 - row.size) { Spacer(Modifier.weight(1f)) }
                }
            }
        }
        if (sections.isNotEmpty()) {
            // The app's own screens sit at the top of the matching section; any without one go under "Quick tools".
            val home = mapOf("classes" to "teaching", "exams" to "teaching", "timetable" to "teaching", "learners" to "people",
                             "pay" to "fees", "balances" to "fees", "payments" to "fees", "library" to "school", "dashboard" to "school", "gate" to "welfare")
            val keys = sections.map { it.key }.toSet()
            val shortcuts = tilesFor(m).groupBy({ t -> home[t.route]?.takeIf { it in keys } ?: "tools" }, { it.title to it.route })
            val all = if ("tools" in shortcuts) listOf(MenuSection("tools", "Quick tools")) + sections else sections
            item { SectionHeader("Modules") }
            item { SectionGrid(all, shortcuts, open) }
        }
        item {
            Card(onClick = { open("web") }, modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp),
                 colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.primaryContainer)) {
                Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Filled.Badge, null, tint = MaterialTheme.colorScheme.onPrimaryContainer)
                    Spacer(Modifier.width(12.dp))
                    Column {
                        Text("All esedu modules", fontWeight = FontWeight.SemiBold, color = MaterialTheme.colorScheme.onPrimaryContainer)
                        Text("Report cards, boarding, payroll, accounts and everything else your role allows", fontSize = 13.sp,
                             color = MaterialTheme.colorScheme.onPrimaryContainer)
                    }
                }
            }
        }
    }
}
