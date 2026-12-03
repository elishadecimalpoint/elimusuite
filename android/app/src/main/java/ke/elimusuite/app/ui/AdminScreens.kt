package ke.elimusuite.app.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Call
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.Payments
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Share
import androidx.compose.material3.Button
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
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
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import ke.elimusuite.app.data.ApiException
import ke.elimusuite.app.data.Dashboard
import ke.elimusuite.app.data.Elimu
import ke.elimusuite.app.data.Payment
import ke.elimusuite.app.data.Payments
import ke.elimusuite.app.data.StudentDetail
import ke.elimusuite.app.data.StudentRow
import ke.elimusuite.app.data.Students
import ke.elimusuite.app.data.Terms

@Composable
fun DashboardScreen(onBack: () -> Unit, open: (String) -> Unit) {
    val loader = rememberApi("dashboard", Dashboard.serializer())
    Screen("Dashboard", onBack, (loader.state as? Load.Ready)?.data?.term) { pad ->
        LoadBox(loader, Modifier.padding(pad)) { d ->
            LazyColumn(contentPadding = PaddingValues(8.dp)) {
                item {
                    Row { Stat("Learners", "${d.learners}", Modifier.weight(1f)); Stat("Girls / boys", "${d.girls} / ${d.boys}", Modifier.weight(1f)); Stat("Staff", "${d.staff}", Modifier.weight(1f)) }
                }
                item {
                    val a = d.attendanceToday
                    Row {
                        Stat("Present today", if (a.marked == 0) "—" else "${a.present}", Modifier.weight(1f), Ok)
                        Stat("Absent today", if (a.marked == 0) "—" else "${a.absent}", Modifier.weight(1f), Bad)
                        Stat("Rate", a.rate?.let { "$it%" } ?: "not marked", Modifier.weight(1f))
                    }
                }
                if (d.gateArrivals != null) item { Row { Stat("Arrived at the gate today", "${d.gateArrivals}", Modifier.weight(1f), Info) } }
                d.fees?.let { f ->
                    item { SectionTitle("Fees") }
                    item { Row { Stat("Today", kes(f.today), Modifier.weight(1f), Ok); Stat("This week", kes(f.week), Modifier.weight(1f), Ok) } }
                    item { Row { Stat("This term", kes(f.term), Modifier.weight(1f)); Stat("Outstanding", kes(f.outstanding), Modifier.weight(1f), Bad) } }
                    item { SectionTitle("Latest receipts") }
                    items(f.recent) { p ->
                        Panel(onClick = { open("receipt/${p.id}") }) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Column(Modifier.weight(1f)) {
                                    Text(p.name, fontWeight = FontWeight.Medium)
                                    Text("${p.receipt} · ${p.date} · ${p.method}", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                }
                                Text(kes(p.amount), fontWeight = FontWeight.SemiBold, color = Ok)
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun StudentSearch(path: String, title: String, subtitle: String?, onBack: () -> Unit, onPick: (StudentRow) -> Unit, header: @Composable (Students) -> Unit = {}) {
    var q by remember { mutableStateOf("") }
    var query by remember { mutableStateOf("") }
    LaunchedEffect(q) { delay(350); query = q.trim() }
    val loader = rememberApi(path, Students.serializer(), mapOf("q" to query))
    Screen(title, onBack, subtitle) { pad ->
        Column(Modifier.padding(pad)) {
            OutlinedTextField(q, { q = it }, leadingIcon = { Icon(Icons.Filled.Search, null) }, placeholder = { Text("Name, admission number or parent's phone") },
                              singleLine = true, modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp))
            LoadBox(loader) { data ->
                header(data)
                if (data.learners.isEmpty()) Empty(if (query.isBlank()) "Nothing to show." else "No learner matches \"$query\".")
                LazyColumn(contentPadding = PaddingValues(bottom = 16.dp)) {
                    items(data.learners, key = { it.id }) { s ->
                        Panel(onClick = { onPick(s) }) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Column(Modifier.weight(1f)) {
                                    Text(s.name, fontWeight = FontWeight.SemiBold)
                                    Text("${s.adm} · ${s.klass}", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                }
                                s.balance?.let { Text(kes(it), fontWeight = FontWeight.SemiBold, color = if (it > 0) Bad else Ok) }
                                Icon(Icons.Filled.ChevronRight, null)
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun LearnersScreen(onBack: () -> Unit, open: (String) -> Unit) =
    StudentSearch("students", "Learners", null, onBack, { open("learner/${it.id}") }) { Text("${it.total} learners", modifier = Modifier.padding(horizontal = 16.dp), color = MaterialTheme.colorScheme.onSurfaceVariant) }

@Composable
fun BalancesScreen(onBack: () -> Unit, open: (String) -> Unit) =
    StudentSearch("balances", "Fee balances", "Highest first", onBack, { open("learner/${it.id}") }) {
        Text("${it.total} learners owe ${kes(it.outstanding)}", modifier = Modifier.padding(horizontal = 16.dp), fontWeight = FontWeight.SemiBold)
    }

@Composable
fun LearnerScreen(id: Int, onBack: () -> Unit, open: (String) -> Unit, canReceive: Boolean) {
    val loader = rememberApi("students/$id", StudentDetail.serializer())
    val context = LocalContext.current
    val d0 = (loader.state as? Load.Ready)?.data
    Screen(d0?.learner?.name ?: "Learner", onBack, d0?.learner?.let { "${it.adm} · ${it.klass}" }) { pad ->
        LoadBox(loader, Modifier.padding(pad)) { d ->
            LazyColumn(contentPadding = PaddingValues(bottom = 24.dp)) {
                item {
                    Panel {
                        Column {
                            Text(listOf(d.learner.gender, d.learner.dob.takeIf { it.isNotBlank() }?.let { "born $it" }, d.learner.admitted.takeIf { it.isNotBlank() }?.let { "admitted $it" })
                                     .filterNotNull().filter { it.isNotBlank() }.joinToString(" · "))
                            Text("Status: ${d.learner.status.lowercase()}", color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 13.sp)
                        }
                    }
                }
                d.fees?.let { f ->
                    item { SectionTitle("Fees") }
                    item {
                        Panel {
                            Column {
                                Text(kes(f.balance), fontSize = 26.sp, fontWeight = FontWeight.Bold, color = if (f.balance > 0) Bad else Ok)
                                Text("Billed ${kes(f.charged)} · Paid ${kes(f.paid)}", fontSize = 13.sp)
                                if (canReceive) Button(onClick = { open("pay?student=${d.learner.id}") }, modifier = Modifier.padding(top = 10.dp)) {
                                    Icon(Icons.Filled.Payments, null); Text("  Receive payment")
                                }
                            }
                        }
                    }
                    items(f.payments) { p ->
                        Row(Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 8.dp)) {
                            Column(Modifier.weight(1f)) {
                                Text(p.receipt, fontWeight = FontWeight.Medium)
                                Text("${p.date} · ${p.method}", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                            Text(kes(p.amount), color = Ok, fontWeight = FontWeight.SemiBold)
                        }
                        HorizontalDivider(Modifier.padding(horizontal = 20.dp))
                    }
                }
                item { SectionTitle("Attendance" + if (d.attendance.term.isNotBlank()) " · ${d.attendance.term}" else "") }
                item { AttendanceCard(d.attendance) }
                item { SectionTitle("Parents & guardians") }
                if (d.guardians.isEmpty()) item { Empty("No parent recorded.") }
                items(d.guardians) { g ->
                    Panel {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text(g.name, fontWeight = FontWeight.SemiBold)
                                Text(listOf(g.relationship, g.phone).filter { it.isNotBlank() }.joinToString(" · "), fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                            if (g.phone.isNotBlank()) {
                                IconButton(onClick = { Files.dial(context, g.phone) }) { Icon(Icons.Filled.Call, "Call") }
                                TextButtonSmall("WhatsApp") { Files.whatsapp(context, g.phone) }
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun TextButtonSmall(text: String, onClick: () -> Unit) = androidx.compose.material3.TextButton(onClick = onClick) { Text(text, fontSize = 13.sp) }

@Composable
fun PaymentsScreen(onBack: () -> Unit, open: (String) -> Unit) {
    var q by remember { mutableStateOf("") }
    var query by remember { mutableStateOf("") }
    LaunchedEffect(q) { delay(350); query = q.trim() }
    val loader = rememberApi("payments", Payments.serializer(), mapOf("q" to query))
    Screen("Receipts", onBack) { pad ->
        Column(Modifier.padding(pad)) {
            OutlinedTextField(q, { q = it }, leadingIcon = { Icon(Icons.Filled.Search, null) }, placeholder = { Text("Receipt, learner or M-Pesa code") },
                              singleLine = true, modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp))
            LoadBox(loader) { data ->
                if (data.payments.isEmpty()) Empty("No receipts found.")
                LazyColumn(contentPadding = PaddingValues(bottom = 16.dp)) {
                    items(data.payments, key = { it.id }) { p ->
                        Panel(onClick = { open("receipt/${p.id}") }) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Column(Modifier.weight(1f)) {
                                    Text(p.learner.name, fontWeight = FontWeight.SemiBold)
                                    Text("${p.receipt} · ${p.date} · ${p.method}", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                }
                                Column(horizontalAlignment = Alignment.End) {
                                    Text(kes(p.amount), fontWeight = FontWeight.SemiBold, color = if (p.status == "ACTIVE") Ok else Muted)
                                    if (p.status != "ACTIVE") Pill("Reversed", Bad)
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun RecordPaymentScreen(studentId: Int?, onBack: () -> Unit, open: (String) -> Unit) {
    if (studentId == null) {
        StudentSearch("students", "Receive fees", "Choose the learner", onBack, { open("pay?student=${it.id}") })
        return
    }
    val learner = rememberApi("students/$studentId", StudentDetail.serializer())
    val terms = rememberApi("terms", Terms.serializer())
    var amount by remember { mutableStateOf("") }
    var method by remember { mutableStateOf("CASH") }
    var reference by remember { mutableStateOf("") }
    var notes by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val clientId = remember { Elimu.newClientId() }
    val scope = rememberCoroutineScope()
    val snack = remember { SnackbarHostState() }
    val me by Elimu.me.collectAsState()
    val needsCode = me?.security?.transactionCodes == true
    var codeHint by remember { mutableStateOf<String?>(null) }
    var codeError by remember { mutableStateOf<String?>(null) }

    /** Sends the payment; the server may first ask for an SMS code (same client_id, so it is never recorded twice). */
    fun submit(otp: String?, adm: String) {
        busy = true; error = null
        val body = Elimu.withClientId(buildJsonObject {
            put("student", studentId); put("amount", amount); put("method", method); put("reference", reference); put("notes", notes)
            if (otp != null) put("otp", otp)
        }, clientId)
        scope.launch {
            try {
                val p = Elimu.api.post("payments/new", body, Payment.serializer())
                codeHint = null
                open("receipt/${p.id}?new=1")
            } catch (e: ApiException) {
                when {
                    e.needsCode -> { codeHint = e.phoneHint; codeError = null }
                    e.code == "step_up_failed" -> codeError = e.message
                    (e.offline || e.status >= 500) && codeHint == null && !needsCode -> {
                        Elimu.queue("payments/new", body, "Payment $adm KES $amount")
                        snack.showSnackbar("No network — the payment is saved on this phone and will be receipted when the network returns.")
                        onBack()
                    }
                    codeHint != null -> codeError = e.message
                    else -> error = e.message
                }
            } finally { busy = false }
        }
    }
    Screen("Receive fees", onBack, snackbar = snack) { pad ->
        LoadBox(learner, Modifier.padding(pad)) { d ->
            LazyColumn(contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                item {
                    Column {
                        Text(d.learner.name, fontWeight = FontWeight.Bold, fontSize = 20.sp)
                        Text("${d.learner.adm} · ${d.learner.klass}", color = MaterialTheme.colorScheme.onSurfaceVariant)
                        d.fees?.let { Text("Balance ${kes(it.balance)}", color = if (it.balance > 0) Bad else Ok, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 4.dp)) }
                    }
                }
                item {
                    OutlinedTextField(amount, { v -> amount = v.filter { it.isDigit() || it == '.' }.take(10) }, label = { Text("Amount received (KES)") },
                                      singleLine = true, modifier = Modifier.fillMaxWidth(), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal))
                }
                item {
                    val methods = (terms.state as? Load.Ready)?.data?.methods.orEmpty()
                    var open by remember { mutableStateOf(false) }
                    Column {
                        OutlinedButton(onClick = { open = true }, modifier = Modifier.fillMaxWidth()) {
                            Text("Paid by: " + (methods.firstOrNull { it.code == method }?.name ?: method))
                        }
                        DropdownMenu(open, { open = false }) {
                            methods.forEach { m -> DropdownMenuItem(text = { Text(m.name) }, onClick = { method = m.code; open = false }) }
                        }
                    }
                }
                item {
                    OutlinedTextField(reference, { reference = it.uppercase().take(40) },
                                      label = { Text(if (method == "MPESA") "M-Pesa code" else if (method == "CASH") "Reference (optional)" else "Slip / cheque number") },
                                      singleLine = true, modifier = Modifier.fillMaxWidth())
                }
                item { OutlinedTextField(notes, { notes = it.take(200) }, label = { Text("Notes (optional)") }, modifier = Modifier.fillMaxWidth()) }
                if (error != null) item { Text(error!!, color = MaterialTheme.colorScheme.error) }
                if (needsCode) item {
                    Text("Payments from this account are confirmed with an SMS code, so they need network.", fontSize = 13.sp,
                         color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                item {
                    Button(enabled = !busy && (amount.toDoubleOrNull() ?: 0.0) > 0, modifier = Modifier.fillMaxWidth().height(52.dp), onClick = {
                        submit(null, d.learner.adm)
                    }) { Text(if (busy) "Saving…" else "Record payment") }
                }
            }
            if (codeHint != null) ConfirmCodeDialog(codeHint!!, busy, codeError,
                onConfirm = { submit(it, d.learner.adm) },
                onResend = { codeError = null; submit(null, d.learner.adm) },
                onCancel = { codeHint = null; codeError = null })
        }
    }
}

@Composable
fun ReceiptScreen(id: Int, isNew: Boolean, onBack: () -> Unit) {
    val loader = rememberApi("payments/$id", Payment.serializer())
    val context = LocalContext.current
    Screen(if (isNew) "Payment recorded" else "Receipt", onBack) { pad ->
        LoadBox(loader, Modifier.padding(pad)) { p ->
            Column(Modifier.padding(16.dp)) {
                Panel {
                    Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.fillMaxWidth()) {
                        Text(p.school, fontWeight = FontWeight.Bold)
                        Text("Official receipt", color = MaterialTheme.colorScheme.onSurfaceVariant)
                        Spacer(Modifier.height(10.dp))
                        Text(kes(p.amount), fontSize = 32.sp, fontWeight = FontWeight.Bold, color = Ok)
                        Text(p.receipt, fontWeight = FontWeight.SemiBold)
                        Spacer(Modifier.height(10.dp))
                        listOf("Learner" to "${p.learner.name} (${p.learner.adm})", "Date" to p.date, "Paid by" to p.method, "Reference" to p.reference,
                               "Term" to p.term, "Received by" to p.receivedBy, "Balance now" to (p.balanceAfter?.let { kes(it) } ?: ""))
                            .filter { it.second.isNotBlank() }
                            .forEach { (k, v) ->
                                Row(Modifier.fillMaxWidth().padding(vertical = 3.dp)) {
                                    Text(k, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.weight(1f))
                                    Text(v, fontWeight = FontWeight.Medium)
                                }
                            }
                        if (p.status != "ACTIVE") Pill("This receipt was reversed", Bad)
                    }
                }
                Button(onClick = {
                    Files.share(context, "${p.school}\nReceipt ${p.receipt}\n${p.learner.name} (${p.learner.adm})\nAmount: ${kes(p.amount)} via ${p.method}" +
                        (if (p.reference.isNotBlank()) " (${p.reference})" else "") + "\nDate: ${p.date}" + (p.balanceAfter?.let { "\nBalance: ${kes(it)}" } ?: "") + "\nThank you.")
                }, modifier = Modifier.fillMaxWidth().padding(top = 12.dp)) { Icon(Icons.Filled.Share, null); Text("  Share receipt (WhatsApp, SMS)") }
            }
        }
    }
}
