package ke.elimusuite.app.ui

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Badge
import androidx.compose.material.icons.filled.Call
import androidx.compose.material.icons.filled.Chat
import androidx.compose.material.icons.filled.Email
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.Logout
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.Sms
import androidx.compose.material.icons.filled.School
import androidx.compose.material.icons.filled.Sync
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch
import ke.elimusuite.app.BuildConfig
import ke.elimusuite.app.data.Elimu
import androidx.fragment.app.FragmentActivity

@Composable
fun AccountScreen(padding: PaddingValues, onSignedOut: () -> Unit) {
    val me by Elimu.me.collectAsState()
    val outbox by Elimu.outbox.items.collectAsState()
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var confirm by remember { mutableStateOf(false) }
    var status by remember { mutableStateOf<String?>(null) }
    var lockOn by remember { mutableStateOf(Elimu.session.appLock) }
    val lockAvailable = remember { (context as? FragmentActivity)?.let { AppLock.available(it) } ?: false }
    val m = me ?: return
    LazyColumn(Modifier.padding(padding), contentPadding = PaddingValues(bottom = 24.dp)) {
        item {
            val display = m.user.name.ifBlank { m.user.username }
            Column(Modifier.fillMaxWidth().padding(top = 20.dp, bottom = 4.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                AvatarCircle(display, diameter = 84.dp)
                Text(display, fontSize = 22.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(top = 12.dp))
                Text(listOf(m.roles.joinToString(", "), m.school.name).filter { it.isNotBlank() }.joinToString(" · "),
                     color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 2.dp))
                Spacer(Modifier.height(8.dp))
                Pill("Active", Ok)
            }
        }
        item { SectionTitle("Information") }
        item {
            Panel {
                Column {
                    InfoRow(Icons.Filled.Person, "Username", m.user.username)
                    if (m.user.email.isNotBlank()) InfoRow(Icons.Filled.Email, "Email", m.user.email)
                    if (m.roles.isNotEmpty()) InfoRow(Icons.Filled.Badge, "Role", m.roles.joinToString(", "))
                    if (m.school.name.isNotBlank()) InfoRow(Icons.Filled.School, "School", m.school.name)
                }
            }
        }
        item { SectionTitle("School") }
        items(m.schools) { s ->
            Panel(onClick = if (s.id != m.school.id) ({ scope.launch { runCatching { Elimu.switchSchool(s.id) }.onFailure { status = it.message } } }) else null) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    IconBadge(Icons.Filled.School, Brand)
                    Text(s.name, modifier = Modifier.weight(1f).padding(start = 12.dp), fontWeight = if (s.id == m.school.id) FontWeight.SemiBold else FontWeight.Normal)
                    if (s.id == m.school.id) Icon(Icons.Filled.CheckCircle, "Current school", tint = Ok) else Text("Switch", color = Info)
                }
            }
        }
        item { SectionTitle("Security") }
        item {
            Panel {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    IconBadge(Icons.Filled.Sms, if (m.security.smsCodes) Ok else Warn)
                    Column(Modifier.weight(1f).padding(start = 12.dp)) {
                        Text(if (m.security.smsCodes) "SMS code: ${m.security.recheck}" else "SMS codes are not set up for this account", fontWeight = FontWeight.SemiBold)
                        Text(buildString {
                            append(if (m.security.smsCodes) "A code is sent to your phone as your school requires." else "Ask the school administrator to record your phone number.")
                            if (m.security.transactionCodes) append(" Each payment you record is also confirmed with a code.")
                        }, fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
            }
        }
        item {
            Panel {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    IconBadge(Icons.Filled.Lock, if (lockOn && lockAvailable) Ok else Warn)
                    Column(Modifier.weight(1f).padding(start = 12.dp)) {
                        Text("App lock", fontWeight = FontWeight.SemiBold)
                        Text(if (lockAvailable) "Ask for your fingerprint, face or phone PIN when the app opens or after 2 minutes away."
                             else "Set a screen lock (PIN, pattern or fingerprint) on this phone to use app lock.",
                             fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    Switch(checked = lockOn && lockAvailable, enabled = lockAvailable, onCheckedChange = { v ->
                        val act = context as? FragmentActivity
                        if (v || act == null) { lockOn = v; Elimu.session.appLock = v }
                        else AppLock.prompt(act) { lockOn = false; Elimu.session.appLock = false }   // turning it off needs the owner
                    })
                }
            }
        }
        item { SectionTitle("Offline work") }
        item {
            Panel(onClick = { scope.launch { val n = Elimu.outbox.flush(); status = if (n > 0) "Sent $n item(s)." else if (Elimu.outbox.items.value.isEmpty()) "Everything is sent." else "Still waiting for network." } }) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    IconBadge(Icons.Filled.Sync, if (outbox.isEmpty()) Ok else Warn)
                    Column(Modifier.weight(1f).padding(start = 12.dp)) {
                        Text(if (outbox.isEmpty()) "Everything is sent" else "${outbox.size} waiting to send", fontWeight = FontWeight.SemiBold)
                        Text("Attendance, marks, gate scans and payments saved without network are sent automatically.", fontSize = 13.sp,
                             color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
            }
        }
        items(outbox) { o ->
            Text("• ${o.label}" + (o.error?.let { " — $it" } ?: ""), fontSize = 13.sp, color = if (o.error != null) Bad else MaterialTheme.colorScheme.onSurface,
                 modifier = Modifier.padding(horizontal = 24.dp, vertical = 2.dp))
        }
        if (status != null) item { Text(status!!, modifier = Modifier.padding(20.dp), color = Info) }
        item { SectionTitle("Help") }
        item {
            Panel(onClick = { Files.whatsapp(context, m.support.whatsapp) }) {
                Row(verticalAlignment = Alignment.CenterVertically) { IconBadge(Icons.Filled.Chat, Ok); Text("WhatsApp esedu support", Modifier.padding(start = 12.dp)) }
            }
        }
        item {
            Panel(onClick = { Files.dial(context, m.support.phone) }) {
                Row(verticalAlignment = Alignment.CenterVertically) { IconBadge(Icons.Filled.Call, Info); Text("Call esedu support", Modifier.padding(start = 12.dp)) }
            }
        }
        item {
            Panel(onClick = { confirm = true }) {
                Row(verticalAlignment = Alignment.CenterVertically) { IconBadge(Icons.Filled.Logout, Bad); Text("Sign out", Modifier.padding(start = 12.dp), color = Bad) }
            }
        }
        item { Text("esedu for Android ${BuildConfig.VERSION_NAME}", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.fillMaxWidth().padding(20.dp)) }
    }
    if (confirm) AlertDialog(onDismissRequest = { confirm = false }, title = { Text("Sign out?") },
        text = { Text(if (outbox.isEmpty()) "You will need your password to sign in again." else "${outbox.size} item(s) saved offline have not been sent yet and will be lost.") },
        confirmButton = { TextButton(onClick = { confirm = false; scope.launch { Elimu.signOut(); onSignedOut() } }) { Text("Sign out", color = Bad) } },
        dismissButton = { TextButton(onClick = { confirm = false }) { Text("Cancel") } })
}
