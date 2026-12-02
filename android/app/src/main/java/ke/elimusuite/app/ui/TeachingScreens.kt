package ke.elimusuite.app.ui

import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CalendarMonth
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.DoneAll
import androidx.compose.material3.Button
import androidx.compose.material3.DatePicker
import androidx.compose.material3.DatePickerDialog
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.ScrollableTabRow
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Tab
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberDatePickerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import ke.elimusuite.app.data.ApiException
import ke.elimusuite.app.data.AttendanceSheet
import ke.elimusuite.app.data.Classes
import ke.elimusuite.app.data.Elimu
import ke.elimusuite.app.data.Exams
import ke.elimusuite.app.data.MarksSheet
import ke.elimusuite.app.data.Saved
import ke.elimusuite.app.data.Timetable
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter

// ------------------------------------------------------------------ timetable

@Composable
fun TimetableScreen(title: String, path: String, onBack: () -> Unit) {
    val loader = rememberApi(path, Timetable.serializer())
    Screen(title, onBack) { pad ->
        LoadBox(loader, Modifier.padding(pad)) { tt ->
            if (!tt.published) Empty("The school has not published a timetable yet.")
            else if (tt.entries.isEmpty()) Empty("No lessons on the timetable for you.")
            else TimetableDays(tt)
        }
    }
}

@Composable
fun TimetableDays(tt: Timetable) {
    val days = tt.entries.map { it.day to it.dayName }.distinct().sortedBy { it.first }
    val today = (LocalDate.now().dayOfWeek.value - 1).coerceIn(0, 6)
    var tab by remember { mutableIntStateOf(days.indexOfFirst { it.first == today }.coerceAtLeast(0)) }
    Column(Modifier.fillMaxSize()) {
        ScrollableTabRow(selectedTabIndex = tab, edgePadding = 8.dp) {
            days.forEachIndexed { i, d -> Tab(selected = tab == i, onClick = { tab = i }, text = { Text(d.second) }) }
        }
        val list = tt.entries.filter { it.day == days.getOrNull(tab)?.first }.sortedBy { it.order }
        LazyColumn(contentPadding = PaddingValues(vertical = 8.dp)) {
            items(list) { l ->
                Panel {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.width(64.dp)) {
                            Text(l.start, fontWeight = FontWeight.Bold)
                            Text(l.end, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        Column(Modifier.weight(1f)) {
                            Text(l.subject, fontWeight = FontWeight.SemiBold)
                            Text(listOf(l.classes, l.teacher, l.room).filter { it.isNotBlank() }.joinToString(" · "), fontSize = 13.sp,
                                 color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        Text(l.period, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
            }
        }
    }
}

// ------------------------------------------------------------------ attendance

@Composable
fun ClassesScreen(onBack: () -> Unit, open: (Int, String) -> Unit) {
    val loader = rememberApi("classes", Classes.serializer())
    Screen("Attendance", onBack, "Choose a class") { pad ->
        LoadBox(loader, Modifier.padding(pad)) { data ->
            LazyColumn(contentPadding = PaddingValues(vertical = 8.dp)) {
                val mine = data.classes.filter { it.mine }
                if (mine.isNotEmpty()) item { SectionTitle("My classes") }
                items(mine) { c -> ClassRow(c.name, c.learners) { open(c.id, c.name) } }
                item { SectionTitle(if (mine.isEmpty()) "Classes" else "All classes") }
                items(data.classes.filterNot { it.mine }) { c -> ClassRow(c.name, c.learners) { open(c.id, c.name) } }
            }
        }
    }
}

@Composable
private fun ClassRow(name: String, learners: Int, onClick: () -> Unit) {
    Panel(onClick = onClick) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(name, fontWeight = FontWeight.SemiBold)
                Text("$learners learners", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Icon(Icons.Filled.ChevronRight, null)
        }
    }
}

private val STATUSES = listOf("PRESENT" to "P", "ABSENT" to "A", "LATE" to "L", "EXCUSED" to "E")

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AttendanceScreen(streamId: Int, name: String, onBack: () -> Unit) {
    var date by remember { mutableStateOf(LocalDate.now()) }
    var picking by remember { mutableStateOf(false) }
    val loader = rememberApi("attendance", AttendanceSheet.serializer(), mapOf("stream" to streamId.toString(), "date" to date.toString()))
    val marks = remember(date, loader.state) { mutableStateMapOf<Int, String>() }
    val snack = remember { SnackbarHostState() }
    val scope = rememberCoroutineScope()
    var saving by remember { mutableStateOf(false) }

    LaunchedEffect(loader.state) {
        val s = loader.state
        if (s is Load.Ready) s.data.learners.forEach { marks[it.id] = it.status.ifBlank { "PRESENT" } }
    }

    fun save(sheet: AttendanceSheet) {
        saving = true
        val body = Elimu.withClientId(buildJsonObject {
            put("date", date.toString())
            put("records", JsonArray(sheet.learners.map { l -> buildJsonObject { put("student", l.id); put("status", marks[l.id] ?: "PRESENT") } }))
        })
        scope.launch {
            try {
                val r = Elimu.api.post("attendance/save", body, Saved.serializer())
                snack.showSnackbar("Saved ${r.saved} learners for ${date.format(DateTimeFormatter.ofPattern("EEE d MMM"))}.")
                loader.reload()
            } catch (e: ApiException) {
                if (e.offline || e.status >= 500) {
                    Elimu.queue("attendance/save", body, "Attendance $name ${date}")
                    snack.showSnackbar("No network — saved on this phone. It will be sent automatically.")
                } else snack.showSnackbar(e.message ?: "Could not save.")
            } finally { saving = false }
        }
    }

    run {
        Screen(name, onBack, "Attendance · " + date.format(DateTimeFormatter.ofPattern("EEEE d MMM yyyy")), snackbar = snack, actions = {
            IconButton(onClick = { picking = true }) { Icon(Icons.Filled.CalendarMonth, "Change date") }
        }) { pad ->
            LoadBox(loader, Modifier.padding(pad)) { sheet ->
                val counts = STATUSES.associate { (k, _) -> k to sheet.learners.count { marks[it.id] == k } }
                Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    Pill("${counts["PRESENT"]} present", Ok); Pill("${counts["ABSENT"]} absent", Bad); Pill("${counts["LATE"]} late", Warn)
                    Spacer(Modifier.weight(1f))
                    TextButton(onClick = { sheet.learners.forEach { marks[it.id] = "PRESENT" } }) { Icon(Icons.Filled.DoneAll, null); Text(" All present") }
                }
                LazyColumn(Modifier.weight(1f), contentPadding = PaddingValues(bottom = 8.dp)) {
                    items(sheet.learners, key = { it.id }) { l ->
                        Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text(l.name, fontWeight = FontWeight.Medium)
                                Text(l.adm, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                            STATUSES.forEach { (code, short) ->
                                FilterChip(selected = marks[l.id] == code, onClick = { marks[l.id] = code }, label = { Text(short) },
                                           modifier = Modifier.padding(start = 4.dp))
                            }
                        }
                        HorizontalDivider()
                    }
                }
                Button(onClick = { save(sheet) }, enabled = !saving && sheet.learners.isNotEmpty(), modifier = Modifier.fillMaxWidth().padding(16.dp).height(52.dp)) {
                    Text(if (saving) "Saving…" else "Save register (${sheet.learners.size})")
                }
            }
        }
    }
    if (picking) {
        val state = rememberDatePickerState(initialSelectedDateMillis = date.atStartOfDay().toInstant(ZoneOffset.UTC).toEpochMilli())
        DatePickerDialog(onDismissRequest = { picking = false }, confirmButton = {
            TextButton(onClick = {
                state.selectedDateMillis?.let { ms -> val d = Instant.ofEpochMilli(ms).atZone(ZoneOffset.UTC).toLocalDate(); if (!d.isAfter(LocalDate.now())) date = d }
                picking = false
            }) { Text("OK") }
        }, dismissButton = { TextButton(onClick = { picking = false }) { Text("Cancel") } }) { DatePicker(state) }
    }
}

// ------------------------------------------------------------------ marks

@Composable
fun ExamsScreen(onBack: () -> Unit, open: (Int, String) -> Unit) {
    val loader = rememberApi("exams", Exams.serializer())
    var filter by remember { mutableStateOf("") }
    Screen("Marks entry", onBack, "Choose an exam") { pad ->
        LoadBox(loader, Modifier.padding(pad)) { data ->
            Column {
                OutlinedTextField(filter, { filter = it }, label = { Text("Filter by grade or exam") }, singleLine = true,
                                  modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp))
                val list = data.exams.filter { filter.isBlank() || (it.name + " " + it.grade).contains(filter, ignoreCase = true) }
                if (list.isEmpty()) Empty("No exams found.")
                LazyColumn {
                    items(list, key = { it.id }) { e ->
                        Panel(onClick = { open(e.id, "${e.grade} · ${e.name}") }) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Column(Modifier.weight(1f)) {
                                    Text("${e.grade} · ${e.name}", fontWeight = FontWeight.SemiBold)
                                    Text("${e.term} ${e.year} · " + when (e.mode) { "BOTH" -> "written + project"; "PROJECT" -> "project"; else -> "out of ${e.max}" },
                                         fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                }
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
private fun Picker(label: String, value: String, options: List<Pair<String, String>>, onPick: (String) -> Unit, modifier: Modifier = Modifier) {
    var open by remember { mutableStateOf(false) }
    Column(modifier) {
        OutlinedButton(onClick = { open = true }, modifier = Modifier.fillMaxWidth()) {
            Text("$label: " + (options.firstOrNull { it.first == value }?.second ?: "choose"), maxLines = 1)
        }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            options.forEach { (k, v) -> DropdownMenuItem(text = { Text(v) }, onClick = { onPick(k); open = false }) }
        }
    }
}

@Composable
fun MarksScreen(examId: Int, title: String, onBack: () -> Unit) {
    var subject by remember { mutableStateOf("") }
    var stream by remember { mutableStateOf("") }
    val loader = rememberApi("exams/$examId/marks", MarksSheet.serializer(), mapOf("subject" to subject, "stream" to stream))
    val written = remember(subject, stream) { mutableStateMapOf<Int, String>() }
    val project = remember(subject, stream) { mutableStateMapOf<Int, String>() }
    val status = remember(subject, stream) { mutableStateMapOf<Int, String>() }
    val snack = remember { SnackbarHostState() }
    val scope = rememberCoroutineScope()
    var saving by remember { mutableStateOf(false) }

    LaunchedEffect(loader.state) {
        val s = loader.state
        if (s is Load.Ready) {
            if (subject.isBlank() && s.data.subjects.isNotEmpty()) subject = s.data.subjects.first().id.toString()
            s.data.learners.forEach { l ->
                written.putIfAbsent(l.id, l.written?.let { fmt(it) } ?: "")
                project.putIfAbsent(l.id, l.project?.let { fmt(it) } ?: "")
                status.putIfAbsent(l.id, l.status)
            }
        }
    }

    fun save(sheet: MarksSheet) {
        saving = true
        val body = Elimu.withClientId(buildJsonObject {
            put("subject", subject.toInt())
            put("entries", JsonArray(sheet.learners.map { l ->
                buildJsonObject {
                    put("student", l.id)
                    val st = status[l.id].orEmpty()
                    put("status", st)
                    put("written", if (st.isNotEmpty()) JsonNull else (written[l.id]?.takeIf { it.isNotBlank() }?.let { JsonPrimitive(it) } ?: JsonNull))
                    put("project", if (st.isNotEmpty()) JsonNull else (project[l.id]?.takeIf { it.isNotBlank() }?.let { JsonPrimitive(it) } ?: JsonNull))
                }
            }))
        })
        scope.launch {
            try {
                val r = Elimu.api.post("exams/$examId/marks/save", body, Saved.serializer())
                snack.showSnackbar(if (r.errors.isEmpty()) "Saved ${r.saved} learners." else "Saved ${r.saved}. Check: " + r.errors.take(3).joinToString("; "))
            } catch (e: ApiException) {
                if (e.offline || e.status >= 500) {
                    Elimu.queue("exams/$examId/marks/save", body, "Marks $title")
                    snack.showSnackbar("No network — marks saved on this phone and will be sent automatically.")
                } else snack.showSnackbar(e.message ?: "Could not save.")
            } finally { saving = false }
        }
    }

    run {
        Screen(title, onBack, "Marks entry", snackbar = snack) { pad ->
            LoadBox(loader, Modifier.padding(pad)) { sheet ->
                Row(Modifier.padding(horizontal = 16.dp, vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Picker("Subject", subject, sheet.subjects.map { it.id.toString() to it.name }, { subject = it }, Modifier.weight(1f))
                    Picker("Stream", stream, listOf("" to "All streams") + sheet.streams.map { it.id.toString() to it.name }, { stream = it }, Modifier.weight(1f))
                }
                val mode = sheet.exam.mode
                Text(buildString {
                    if (mode != "PROJECT") append("Written out of ${sheet.writtenMax}")
                    if (mode == "BOTH") append(" · ")
                    if (mode != "WRITTEN") append("Project out of ${sheet.projectMax}")
                    append(" · tap X for absent, Y for irregularity")
                }, fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(horizontal = 16.dp))
                LazyColumn(Modifier.weight(1f)) {
                    items(sheet.learners, key = { it.id }) { l ->
                        Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text(l.name, fontWeight = FontWeight.Medium, maxLines = 1)
                                Text("${l.adm} · ${l.stream}", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                            val st = status[l.id].orEmpty()
                            if (st.isEmpty()) {
                                if (mode != "PROJECT") ScoreField(written[l.id].orEmpty(), sheet.writtenMax) { written[l.id] = it }
                                if (mode != "WRITTEN") ScoreField(project[l.id].orEmpty(), sheet.projectMax) { project[l.id] = it }
                            }
                            listOf("X", "Y").forEach { code ->
                                FilterChip(selected = st == code, onClick = { status[l.id] = if (st == code) "" else code }, label = { Text(code) },
                                           modifier = Modifier.padding(start = 4.dp))
                            }
                        }
                        HorizontalDivider()
                    }
                }
                val entered = sheet.learners.count { status[it.id].orEmpty().isNotEmpty() || written[it.id].orEmpty().isNotBlank() || project[it.id].orEmpty().isNotBlank() }
                Button(onClick = { save(sheet) }, enabled = !saving && subject.isNotBlank() && sheet.learners.isNotEmpty(),
                       modifier = Modifier.fillMaxWidth().padding(16.dp).height(52.dp)) {
                    Text(if (saving) "Saving…" else "Save marks ($entered of ${sheet.learners.size} entered)")
                }
            }
        }
    }
}

@Composable
private fun ScoreField(value: String, max: Int, onChange: (String) -> Unit) {
    val bad = value.toDoubleOrNull()?.let { it < 0 || it > max } ?: value.isNotBlank()
    OutlinedTextField(value, { v -> onChange(v.filter { it.isDigit() || it == '.' }.take(6)) }, singleLine = true, isError = bad,
                      placeholder = { Text("/$max", fontSize = 12.sp) }, modifier = Modifier.width(84.dp).padding(start = 4.dp),
                      keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal))
}

private fun fmt(d: Double): String = if (d % 1.0 == 0.0) d.toLong().toString() else d.toString()
