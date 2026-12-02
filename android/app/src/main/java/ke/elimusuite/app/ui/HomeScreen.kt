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
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AccountBalanceWallet
import androidx.compose.material.icons.filled.Badge
import androidx.compose.material.icons.filled.CalendarMonth
import androidx.compose.material.icons.filled.ChecklistRtl
import androidx.compose.material.icons.filled.Dashboard
import androidx.compose.material.icons.filled.EditNote
import androidx.compose.material.icons.filled.FamilyRestroom
import androidx.compose.material.icons.filled.Groups
import androidx.compose.material.icons.filled.LocalLibrary
import androidx.compose.material.icons.filled.MeetingRoom
import androidx.compose.material.icons.filled.Payments
import androidx.compose.material.icons.filled.ReceiptLong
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
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch
import ke.elimusuite.app.data.Elimu
import ke.elimusuite.app.data.Me

data class Tile(val title: String, val hint: String, val icon: ImageVector, val color: Color, val route: String)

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
    val outbox by Elimu.outbox.items.collectAsState()
    val scope = rememberCoroutineScope()
    LaunchedEffect(Unit) { runCatching { Elimu.refreshMe() }; runCatching { Elimu.outbox.flush() } }
    val m = me ?: return
    val tiles = tilesFor(m)
    LazyVerticalGrid(GridCells.Adaptive(160.dp), Modifier.fillMaxSize().padding(padding), contentPadding = PaddingValues(12.dp),
                     horizontalArrangement = Arrangement.spacedBy(10.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item(span = { GridItemSpan(maxLineSpan) }) {
            Column(Modifier.padding(horizontal = 4.dp, vertical = 8.dp)) {
                Text(greeting() + ", " + m.user.name.substringBefore(' '), fontSize = 24.sp, fontWeight = FontWeight.Bold)
                Text(listOf(m.school.name, m.roles.joinToString(", ")).filter { it.isNotBlank() }.joinToString(" · "),
                     color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        if (outbox.isNotEmpty()) item(span = { GridItemSpan(maxLineSpan) }) {
            val stuck = outbox.filter { it.error != null }
            Card(onClick = { scope.launch { Elimu.outbox.flush() } }, colors = CardDefaults.cardColors(containerColor = if (stuck.isEmpty()) Color(0xFFFFF7ED) else Color(0xFFFEF2F2))) {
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
        items(tiles) { t ->
            Card(onClick = { open(t.route) }, colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), elevation = CardDefaults.cardElevation(1.dp)) {
                Column(Modifier.fillMaxWidth().padding(16.dp)) {
                    IconBadge(t.icon, t.color)
                    Spacer(Modifier.height(12.dp))
                    Text(t.title, fontWeight = FontWeight.SemiBold, fontSize = 16.sp)
                    Text(t.hint, fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
        item(span = { GridItemSpan(maxLineSpan) }) {
            Card(onClick = { open("web") }, colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.primaryContainer)) {
                Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Filled.Badge, null, tint = MaterialTheme.colorScheme.onPrimaryContainer)
                    Spacer(Modifier.width(12.dp))
                    Column {
                        Text("All ElimuSuite modules", fontWeight = FontWeight.SemiBold, color = MaterialTheme.colorScheme.onPrimaryContainer)
                        Text("Report cards, boarding, payroll, accounts and everything else your role allows", fontSize = 13.sp,
                             color = MaterialTheme.colorScheme.onPrimaryContainer)
                    }
                }
            }
        }
    }
}

private fun greeting(): String {
    val h = java.util.Calendar.getInstance().get(java.util.Calendar.HOUR_OF_DAY)
    return when { h < 12 -> "Good morning"; h < 17 -> "Good afternoon"; else -> "Good evening" }
}
