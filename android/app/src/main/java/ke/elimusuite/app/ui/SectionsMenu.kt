package ke.elimusuite.app.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowDropDown
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import android.net.Uri
import ke.elimusuite.app.data.MenuSection

fun webRoute(url: String): String = "web?path=" + Uri.encode(url)

/** The drop-down list of one section. `first` holds the app's own screens, shown above the web pages. */
@Composable
fun SectionDropdown(section: MenuSection, expanded: Boolean, onDismiss: () -> Unit, open: (String) -> Unit, first: List<Pair<String, String>> = emptyList()) {
    DropdownMenu(expanded = expanded, onDismissRequest = onDismiss) {
        first.forEach { (label, route) -> DropdownMenuItem(text = { Text(label, fontWeight = FontWeight.SemiBold) }, onClick = { onDismiss(); open(route) }) }
        section.entries.forEach { e ->
            if (e.heading != null) {
                Text(e.heading.uppercase(), Modifier.padding(horizontal = 12.dp, vertical = 6.dp), fontSize = 11.sp,
                     fontWeight = FontWeight.Bold, color = MaterialTheme.colorScheme.onSurfaceVariant)
            } else if (e.url != null) {
                DropdownMenuItem(text = { Text(e.label.orEmpty()) }, onClick = { onDismiss(); open(webRoute(e.url)) })
            }
        }
    }
}

/** Sections as a two-column grid; tapping a tile drops down its pages. */
@Composable
fun SectionGrid(sections: List<MenuSection>, shortcuts: Map<String, List<Pair<String, String>>>, open: (String) -> Unit) {
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        sections.chunked(2).forEach { row ->
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                row.forEach { s ->
                    Box(Modifier.weight(1f)) {
                        var expanded by remember { mutableStateOf(false) }
                        Card(onClick = { expanded = true }, modifier = Modifier.fillMaxWidth(),
                             colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface), elevation = CardDefaults.cardElevation(1.dp)) {
                            Row(Modifier.fillMaxWidth().padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                                Text(s.title, Modifier.weight(1f), fontWeight = FontWeight.SemiBold, fontSize = 15.sp)
                                Icon(Icons.Filled.ArrowDropDown, "Show pages")
                            }
                        }
                        SectionDropdown(s, expanded, { expanded = false }, open, shortcuts[s.key].orEmpty())
                    }
                }
                if (row.size == 1) Spacer(Modifier.weight(1f))
            }
        }
    }
}
