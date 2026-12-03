package ke.elimusuite.app.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.CloudOff
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.serialization.DeserializationStrategy
import ke.elimusuite.app.data.ApiException
import ke.elimusuite.app.data.Elimu
import java.text.DateFormat
import java.text.NumberFormat
import java.util.Date
import java.util.Locale

/** State of a screen's data: loading, loaded (possibly an offline copy), or failed. */
sealed interface Load<out T> {
    data object Loading : Load<Nothing>
    data class Ready<T>(val data: T, val offlineSince: Long? = null) : Load<T>
    data class Failed(val message: String, val offline: Boolean) : Load<Nothing>
}

class Loader<T>(val state: Load<T>, val reload: () -> Unit)

/**
 * Loads `path` from the server; on failure falls back to the last copy saved on this phone.
 * Every successful answer is cached for offline use.
 */
@Composable
fun <T> rememberApi(path: String, de: DeserializationStrategy<T>, query: Map<String, String?> = emptyMap(), enabled: Boolean = true): Loader<T> {
    var tick by remember { mutableIntStateOf(0) }
    var state by remember(path, query) { mutableStateOf<Load<T>>(Load.Loading) }
    val key = path + "?" + query.entries.sortedBy { it.key }.joinToString("&") { "${it.key}=${it.value ?: ""}" }
    val reloads by Elimu.reloads.collectAsState()
    LaunchedEffect(key, tick, enabled, reloads) {
        if (!enabled) return@LaunchedEffect
        if (state !is Load.Ready) state = Load.Loading
        state = try {
            val text = Elimu.api.raw(path, query)
            Elimu.cache.put(key, text)
            Load.Ready(Elimu.api.json.decodeFromString(de, text))
        } catch (e: ApiException) {
            val cached = if (e.offline || e.status >= 500) Elimu.cache.get(key) else null
            if (cached != null) Load.Ready(Elimu.api.json.decodeFromString(de, cached.first), offlineSince = cached.second)
            else Load.Failed(e.message ?: "Something went wrong.", e.offline)
        } catch (e: Exception) {
            Load.Failed("Could not read the server's answer. Update the app if this continues.", false)
        }
    }
    return Loader(state) { tick++ }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun Screen(title: String, onBack: (() -> Unit)?, subtitle: String? = null, snackbar: SnackbarHostState? = null, actions: @Composable () -> Unit = {},
           content: @Composable (PaddingValues) -> Unit) {
    Scaffold(snackbarHost = { if (snackbar != null) SnackbarHost(snackbar) }, topBar = {
        TopAppBar(
            title = {
                Column {
                    Text(title, maxLines = 1, overflow = TextOverflow.Ellipsis, fontWeight = FontWeight.SemiBold)
                    if (!subtitle.isNullOrBlank()) Text(subtitle, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1)
                }
            },
            navigationIcon = { if (onBack != null) IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back") } },
            actions = { actions() },
        )
    }, content = content)
}

@Composable
fun <T> LoadBox(loader: Loader<T>, modifier: Modifier = Modifier, content: @Composable ColumnScope.(T) -> Unit) {
    when (val s = loader.state) {
        is Load.Loading -> Box(modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
        is Load.Failed -> ErrorBox(s.message, s.offline, loader.reload, modifier)
        is Load.Ready -> Column(modifier.fillMaxSize()) {
            if (s.offlineSince != null) OfflineBanner("Offline copy from ${DateFormat.getDateTimeInstance(DateFormat.MEDIUM, DateFormat.SHORT).format(Date(s.offlineSince))}", loader.reload)
            content(s.data)
        }
    }
}

@Composable
fun ErrorBox(message: String, offline: Boolean, retry: () -> Unit, modifier: Modifier = Modifier) {
    Column(modifier.fillMaxSize().padding(32.dp), verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally) {
        Icon(if (offline) Icons.Filled.CloudOff else Icons.Filled.Refresh, null, tint = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.size(48.dp))
        Spacer(Modifier.height(12.dp))
        Text(message, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Spacer(Modifier.height(16.dp))
        Button(onClick = retry) { Text("Try again") }
    }
}

@Composable
fun OfflineBanner(text: String, retry: (() -> Unit)? = null) {
    Row(
        Modifier.fillMaxWidth().background(Color(0xFFFFF7ED)).padding(horizontal = 16.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(Icons.Filled.CloudOff, null, tint = Warn, modifier = Modifier.size(18.dp))
        Spacer(Modifier.width(8.dp))
        Text(text, color = Color(0xFF9A3412), fontSize = 13.sp, modifier = Modifier.weight(1f))
        if (retry != null) Text("Refresh", color = Info, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.clickable { retry() })
    }
}

@Composable
fun SectionTitle(text: String, modifier: Modifier = Modifier) {
    Text(text.uppercase(), style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
         fontWeight = FontWeight.SemiBold, modifier = modifier.padding(start = 16.dp, end = 16.dp, top = 18.dp, bottom = 6.dp))
}

@Composable
fun Panel(modifier: Modifier = Modifier, onClick: (() -> Unit)? = null, content: @Composable () -> Unit) {
    val m = modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 5.dp)
    val colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
    val shape = RoundedCornerShape(14.dp)
    if (onClick != null) Card(onClick = onClick, modifier = m, colors = colors, shape = shape, elevation = CardDefaults.cardElevation(1.dp)) { Box(Modifier.padding(14.dp)) { content() } }
    else Card(modifier = m, colors = colors, shape = shape, elevation = CardDefaults.cardElevation(1.dp)) { Box(Modifier.padding(14.dp)) { content() } }
}

@Composable
fun Stat(label: String, value: String, modifier: Modifier = Modifier, color: Color = MaterialTheme.colorScheme.onSurface) {
    Card(modifier.padding(4.dp), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), shape = RoundedCornerShape(14.dp),
         elevation = CardDefaults.cardElevation(1.dp)) {
        Column(Modifier.padding(14.dp)) {
            Text(value, fontSize = 22.sp, fontWeight = FontWeight.Bold, color = color, maxLines = 1)
            Text(label, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1)
        }
    }
}

@Composable
fun IconBadge(icon: ImageVector, tint: Color, modifier: Modifier = Modifier) {
    Box(modifier.size(42.dp).background(tint.copy(alpha = 0.12f), CircleShape), contentAlignment = Alignment.Center) {
        Icon(icon, null, tint = tint, modifier = Modifier.size(22.dp))
    }
}

@Composable
fun Pill(text: String, color: Color) {
    Text(text, color = color, fontSize = 12.sp, fontWeight = FontWeight.SemiBold,
         modifier = Modifier.background(color.copy(alpha = 0.12f), RoundedCornerShape(20.dp)).padding(horizontal = 10.dp, vertical = 3.dp))
}

@Composable
fun Empty(text: String) {
    Box(Modifier.fillMaxWidth().padding(32.dp), contentAlignment = Alignment.Center) {
        Text(text, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

fun kes(v: Double?): String = "KES " + NumberFormat.getNumberInstance(Locale.US).apply { maximumFractionDigits = 0 }.format(v ?: 0.0)

fun toneColor(tone: String): Color = when (tone) { "success" -> Ok; "warning" -> Warn; "error" -> Bad; else -> Info }

fun statusColor(status: String): Color = when (status) { "PRESENT" -> Ok; "LATE" -> Warn; "ABSENT" -> Bad; "EXCUSED" -> Info; else -> Muted }
