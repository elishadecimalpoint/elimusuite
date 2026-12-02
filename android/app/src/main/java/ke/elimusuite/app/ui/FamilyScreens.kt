package ke.elimusuite.app.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CalendarMonth
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.Description
import androidx.compose.material.icons.filled.ReceiptLong
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import ke.elimusuite.app.data.ApiException
import ke.elimusuite.app.data.AttendanceSummary
import ke.elimusuite.app.data.ChildDetail
import ke.elimusuite.app.data.Children
import ke.elimusuite.app.data.Elimu
import ke.elimusuite.app.data.Notices
import ke.elimusuite.app.data.Ok as OkReply
import ke.elimusuite.app.data.Statement

@Composable
fun ChildrenScreen(onBack: () -> Unit, open: (Int) -> Unit) {
    val loader = rememberApi("children", Children.serializer())
    Screen("My children", onBack) { pad ->
        LoadBox(loader, Modifier.padding(pad)) { data ->
            if (data.children.isEmpty()) Empty("No learners are linked to your account. Ask the school to link them.")
            LazyColumn(contentPadding = PaddingValues(vertical = 8.dp)) {
                items(data.children) { c ->
                    Panel(onClick = { open(c.id) }) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text(c.name, fontWeight = FontWeight.SemiBold, fontSize = 17.sp)
                                Text("${c.adm} · ${c.klass}", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                            Column(horizontalAlignment = Alignment.End) {
                                Text(kes(c.balance), fontWeight = FontWeight.Bold, color = if (c.balance > 0) Bad else Ok)
                                Text(if (c.balance > 0) "fee balance" else "fully paid", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                            Icon(Icons.Filled.ChevronRight, null)
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun ChildScreen(id: Int, onBack: () -> Unit, open: (String) -> Unit) {
    val loader = rememberApi("children/$id", ChildDetail.serializer())
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val snack = remember { SnackbarHostState() }
    var paying by remember { mutableStateOf(false) }
    var downloading by remember { mutableStateOf<Int?>(null) }
    val title = (loader.state as? Load.Ready)?.data?.learner?.name ?: "Learner"
    Screen(title, onBack, (loader.state as? Load.Ready)?.data?.learner?.let { "${it.adm} · ${it.klass}" }, snackbar = snack) { pad ->
        LoadBox(loader, Modifier.padding(pad)) { d ->
            LazyColumn(contentPadding = PaddingValues(bottom = 24.dp)) {
                item { SectionTitle("Fees") }
                item {
                    Panel {
                        Column {
                            Text(kes(d.fees.balance), fontSize = 30.sp, fontWeight = FontWeight.Bold, color = if (d.fees.balance > 0) Bad else Ok)
                            Text(if (d.fees.balance > 0) "Balance to pay" else "Fully paid — thank you", color = MaterialTheme.colorScheme.onSurfaceVariant)
                            Spacer(Modifier.height(8.dp))
                            Text("Billed ${kes(d.fees.charged)} · Paid ${kes(d.fees.paid)}", fontSize = 13.sp)
                            Spacer(Modifier.height(12.dp))
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                if (d.fees.canPayMpesa) Button(onClick = { paying = true }) { Text("Pay with M-Pesa") }
                                OutlinedButton(onClick = { open("statement/$id") }) { Icon(Icons.Filled.ReceiptLong, null); Text(" Statement") }
                            }
                        }
                    }
                }
                if (d.fees.payments.isNotEmpty()) {
                    item { SectionTitle("Recent payments") }
                    items(d.fees.payments) { p ->
                        Row(Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 8.dp)) {
                            Column(Modifier.weight(1f)) {
                                Text(p.receipt, fontWeight = FontWeight.Medium)
                                Text("${p.date} · ${p.method}", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                            Text(kes(p.amount), fontWeight = FontWeight.SemiBold, color = Ok)
                        }
                        HorizontalDivider(Modifier.padding(horizontal = 20.dp))
                    }
                }
                item { SectionTitle("Attendance" + if (d.attendance.term.isNotBlank()) " · ${d.attendance.term}" else "") }
                item { AttendanceCard(d.attendance) }
                item { SectionTitle("Report cards") }
                if (d.reportCards.isEmpty()) item { Empty("No published report cards yet.") }
                items(d.reportCards) { c ->
                    Panel(onClick = {
                        if (downloading == null) {
                            downloading = c.id
                            scope.launch {
                                try { Files.open(context, Elimu.api.bytes(c.pdf), "report-card-${d.learner.adm}-${c.id}.pdf") }
                                catch (e: ApiException) { snack.showSnackbar(e.message ?: "Download failed.") }
                                finally { downloading = null }
                            }
                        }
                    }) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            IconBadge(Icons.Filled.Description, Info)
                            Spacer(Modifier.width(12.dp))
                            Text(c.title, fontWeight = FontWeight.Medium, modifier = Modifier.weight(1f))
                            Text(if (downloading == c.id) "Opening…" else "Open PDF", color = Info, fontSize = 13.sp)
                        }
                    }
                }
                item {
                    Panel(onClick = { open("childtimetable/$id") }) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            IconBadge(Icons.Filled.CalendarMonth, androidx.compose.ui.graphics.Color(0xFF9333EA))
                            Spacer(Modifier.width(12.dp))
                            Text("Class timetable", fontWeight = FontWeight.Medium, modifier = Modifier.weight(1f))
                            Icon(Icons.Filled.ChevronRight, null)
                        }
                    }
                }
            }
            if (paying) PayDialog(id, d, onDone = { msg -> paying = false; if (msg != null) scope.launch { snack.showSnackbar(msg) } })
        }
    }
}

@Composable
fun AttendanceCard(a: AttendanceSummary) {
    Panel {
        Column {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Pill("${a.present} present", Ok); Pill("${a.absent} absent", Bad); Pill("${a.late} late", Warn)
                if (a.excused > 0) Pill("${a.excused} excused", Info)
            }
            if (a.rate != null) Text("Attendance rate ${a.rate}%", modifier = Modifier.padding(top = 8.dp), fontWeight = FontWeight.Medium)
            if (a.recent.isNotEmpty()) Text("Last days: " + a.recent.take(7).joinToString("  ") { "${it.date.takeLast(5)} ${it.status.take(1)}" },
                                            fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 6.dp))
        }
    }
}

@Composable
private fun PayDialog(id: Int, d: ChildDetail, onDone: (String?) -> Unit) {
    var phone by remember { mutableStateOf(d.defaultPhone) }
    var amount by remember { mutableStateOf(if (d.fees.balance > 0) d.fees.balance.toLong().toString() else "") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()
    AlertDialog(onDismissRequest = { if (!busy) onDone(null) }, title = { Text("Pay with M-Pesa") }, text = {
        Column {
            Text("You will get a prompt on your phone to enter your M-Pesa PIN.", fontSize = 14.sp)
            Spacer(Modifier.height(12.dp))
            OutlinedTextField(phone, { phone = it }, label = { Text("M-Pesa phone number") }, singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone))
            Spacer(Modifier.height(8.dp))
            OutlinedTextField(amount, { v -> amount = v.filter { it.isDigit() }.take(7) }, label = { Text("Amount (KES)") }, singleLine = true,
                              keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
            if (error != null) Text(error!!, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(top = 8.dp))
        }
    }, confirmButton = {
        Button(enabled = !busy && phone.isNotBlank() && (amount.toLongOrNull() ?: 0) > 0, onClick = {
            busy = true; error = null
            scope.launch {
                try {
                    val r = Elimu.api.post("children/$id/pay", buildJsonObject { put("phone", phone); put("amount", amount) }, OkReply.serializer())
                    onDone(r.message.ifBlank { "Check your phone and enter your M-Pesa PIN." })
                } catch (e: ApiException) { error = e.message } finally { busy = false }
            }
        }) { Text(if (busy) "Sending…" else "Send prompt") }
    }, dismissButton = { TextButton(onClick = { onDone(null) }, enabled = !busy) { Text("Cancel") } })
}

@Composable
fun StatementScreen(id: Int, onBack: () -> Unit) {
    val loader = rememberApi("children/$id/statement", Statement.serializer())
    Screen("Fee statement", onBack) { pad ->
        LoadBox(loader, Modifier.padding(pad)) { s ->
            LazyColumn(contentPadding = PaddingValues(bottom = 24.dp)) {
                item {
                    Panel { Column { Text("Balance", color = MaterialTheme.colorScheme.onSurfaceVariant); Text(kes(s.balance), fontSize = 26.sp, fontWeight = FontWeight.Bold) } }
                }
                items(s.rows.reversed()) { r ->
                    Row(Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 8.dp)) {
                        Column(Modifier.weight(1f)) {
                            Text(r.item, fontWeight = FontWeight.Medium)
                            Text(r.date + " · balance " + kes(r.balance), fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        if (r.credit > 0) Text("−" + kes(r.credit), color = Ok, fontWeight = FontWeight.SemiBold)
                        else Text(kes(r.debit), fontWeight = FontWeight.SemiBold)
                    }
                    HorizontalDivider(Modifier.padding(horizontal = 20.dp))
                }
            }
        }
    }
}

@Composable
fun NoticesScreen(padding: PaddingValues) {
    val loader = rememberApi("notices", Notices.serializer())
    LoadBox(loader, Modifier.padding(padding)) { n ->
        if (n.items.isEmpty()) Empty("No messages from the school yet.")
        LazyColumn(contentPadding = PaddingValues(vertical = 8.dp)) {
            items(n.items, key = { it.id }) { item ->
                Panel {
                    Column {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text(item.title, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                            if (item.unread) Pill("New", Info)
                        }
                        Text(item.date.take(10) + (if (item.learner.isNotBlank()) " · ${item.learner}" else "") + (if (item.venue.isNotBlank()) " · ${item.venue}" else ""),
                             fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        if (item.body.isNotBlank()) Text(item.body, modifier = Modifier.padding(top = 6.dp))
                    }
                }
            }
        }
    }
}
