package ke.elimusuite.app.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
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
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Login
import androidx.compose.material.icons.filled.Logout
import androidx.compose.material.icons.filled.Person
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import ke.elimusuite.app.data.ApiException
import ke.elimusuite.app.data.Borrower
import ke.elimusuite.app.data.Elimu
import ke.elimusuite.app.data.GateResult
import ke.elimusuite.app.data.GateToday
import ke.elimusuite.app.data.LibraryResult
import ke.elimusuite.app.scan.CameraScanner
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter

data class LogLine(val time: String, val text: String, val tone: String)

private fun now() = LocalTime.now().format(DateTimeFormatter.ofPattern("HH:mm"))

@Composable
fun GateScreen(onBack: () -> Unit) {
    var direction by remember { mutableStateOf("AUTO") }
    var manual by remember { mutableStateOf("") }
    val log = remember { mutableStateListOf<LogLine>() }
    val scope = rememberCoroutineScope()
    val today = rememberApi("gate/today", GateToday.serializer())
    val outbox by Elimu.outbox.items.collectAsState()
    val waiting = outbox.count { it.path == "gate/scan" }

    fun scan(code: String) {
        val body = Elimu.withClientId(buildJsonObject {
            put("code", code); put("direction", direction); put("at", OffsetDateTime.now().toString())
        })
        scope.launch {
            try {
                val r = Elimu.api.post("gate/scan", body, GateResult.serializer())
                log.add(0, LogLine(now(), r.message, r.tone))
                today.reload()
            } catch (e: ApiException) {
                if (e.offline || e.status >= 500) {
                    Elimu.queue("gate/scan", body, "Gate scan $code")
                    log.add(0, LogLine(now(), "Saved offline: $code (sent when the network returns)", "warning"))
                } else log.add(0, LogLine(now(), e.message ?: "Scan failed", "error"))
            }
        }
    }

    Screen("Gate desk", onBack, "Scan learner ID cards") { pad ->
        Column(Modifier.padding(pad)) {
            Box(Modifier.fillMaxWidth().height(260.dp).padding(12.dp).clip(RoundedCornerShape(16.dp))) {
                CameraScanner(Modifier.fillMaxWidth().height(260.dp)) { scan(it) }
            }
            Row(Modifier.padding(horizontal = 12.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                listOf("AUTO" to "Automatic", "IN" to "Arrivals", "OUT" to "Departures").forEach { (k, v) ->
                    FilterChip(selected = direction == k, onClick = { direction = k }, label = { Text(v) },
                               leadingIcon = { if (k == "IN") Icon(Icons.Filled.Login, null) else if (k == "OUT") Icon(Icons.Filled.Logout, null) })
                }
            }
            OutlinedTextField(manual, { manual = it }, label = { Text("Or type an admission number") }, singleLine = true,
                              modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 6.dp),
                              keyboardOptions = KeyboardOptions(imeAction = ImeAction.Go),
                              keyboardActions = KeyboardActions(onGo = { if (manual.isNotBlank()) { scan(manual.trim()); manual = "" } }))
            (today.state as? Load.Ready)?.data?.let { t ->
                Row(Modifier.padding(horizontal = 8.dp)) {
                    Stat("Arrived", "${t.arrived}", Modifier.weight(1f), Ok)
                    Stat("Late", "${t.late}", Modifier.weight(1f), Warn)
                    Stat("Not in", "${t.notArrived}", Modifier.weight(1f), Bad)
                    Stat("Left", "${t.left}", Modifier.weight(1f), Info)
                }
            }
            if (waiting > 0) OfflineBanner("$waiting scan(s) saved on this phone, waiting for network")
            LazyColumn(contentPadding = PaddingValues(bottom = 16.dp)) {
                items(log) { l ->
                    Row(Modifier.padding(horizontal = 16.dp, vertical = 6.dp)) {
                        Text(l.time, color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 13.sp, modifier = Modifier.width(48.dp))
                        Text(l.text, color = toneColor(l.tone), fontWeight = FontWeight.Medium, fontSize = 14.sp)
                    }
                    HorizontalDivider(Modifier.padding(horizontal = 16.dp))
                }
            }
        }
    }
}

@Composable
fun LibraryScreen(onBack: () -> Unit) {
    var borrower by remember { mutableStateOf<Borrower?>(null) }
    var manual by remember { mutableStateOf("") }
    var message by remember { mutableStateOf<LogLine?>(null) }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()

    fun send(code: String?, clear: Boolean = false) {
        if (busy) return
        busy = true
        val body = buildJsonObject {
            if (code != null) put("code", code)
            borrower?.let { put("borrower_kind", it.kind); put("borrower_id", it.id) }
            if (clear) put("clear", true)
        }
        scope.launch {
            try {
                val r = Elimu.api.post("library/scan", body, LibraryResult.serializer())
                borrower = r.borrower
                message = LogLine(now(), r.message, r.tone)
            } catch (e: ApiException) {
                message = LogLine(now(), if (e.offline) "No network. The library desk needs a connection to check books." else (e.message ?: "Scan failed"), "error")
            } finally { busy = false }
        }
    }


    Screen("Library desk", onBack, "Scan a borrower card, then the books") { pad ->
        Column(Modifier.padding(pad)) {
            Box(Modifier.fillMaxWidth().height(240.dp).padding(12.dp).clip(RoundedCornerShape(16.dp))) {
                CameraScanner(Modifier.fillMaxWidth().height(240.dp), paused = busy) { send(it) }
            }
            OutlinedTextField(manual, { manual = it }, label = { Text("Or type a code (book, admission or staff number)") }, singleLine = true,
                              modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp),
                              keyboardOptions = KeyboardOptions(imeAction = ImeAction.Go),
                              keyboardActions = KeyboardActions(onGo = { if (manual.isNotBlank()) { send(manual.trim()); manual = "" } }))
            message?.let { Text(it.text, color = toneColor(it.tone), fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(16.dp)) }
            val b = borrower
            if (b == null) Empty("Scan a learner or staff card to start issuing. Scanning a borrowed book returns it.")
            else {
                Panel {
                    Column {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            IconBadge(Icons.Filled.Person, Info)
                            Spacer(Modifier.width(10.dp))
                            Column(Modifier.weight(1f)) {
                                Text(b.name, fontWeight = FontWeight.SemiBold)
                                Text(b.detail, fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                            IconButton(onClick = { send(null, clear = true) }) { Icon(Icons.Filled.Close, "Next borrower") }
                        }
                        Text("${b.loans.size} book(s) out", modifier = Modifier.padding(top = 8.dp), fontWeight = FontWeight.Medium)
                        b.loans.forEach { l ->
                            Text("• ${l.title} (${l.accession}) — due ${l.due}" + if (l.overdue) " · OVERDUE" else "",
                                 color = if (l.overdue) Bad else MaterialTheme.colorScheme.onSurface, fontSize = 14.sp)
                        }
                    }
                }
                TextButton(onClick = { send(null, clear = true) }, modifier = Modifier.padding(horizontal = 12.dp)) { Text("Done — next borrower") }
            }
        }
    }
}
